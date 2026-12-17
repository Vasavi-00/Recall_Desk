"""Automated tests for RecallDesk Real-Time Autonomous Customer Support Intelligence Platform."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.agent import SupportAgent, _sanitize_customer_message
from app.agents.issue_classifier import detect_intent_and_diagram
from app.api.deps import get_database, get_hindsight_client
from app.core.config import Settings
from app.core.exceptions import AuthorizationError, ValidationError
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.database.repositories import (
    ConversationRepository,
    CustomerRepository,
    IssueAndFeedbackRepository,
    ResolutionDNARepository,
    new_id,
)
from app.intelligence.collective_radar import CollectiveAndRadarService
from app.intelligence.digital_twin import CustomerDigitalTwinService
from app.intelligence.effort_shield import EffortAndFrustrationEngine
from app.intelligence.handoff_dna import HandoffDNAService
from app.intelligence.promise_ledger import PromiseLedgerService
from app.intelligence.simulator_replay import SimulatorAndReplayService
from app.intelligence.truth_engine import MemoryTruthEngine
from app.main import create_app
from app.memory.memory import HindsightMemoryClient
from app.realtime.event_bus import RealtimeEventBus
from app.resolution_dna.fingerprinter import IssueFingerprinter
from app.resolution_dna.history_tracker import TroubleshootingHistoryTracker
from app.resolution_dna.knowledge import ResolutionKnowledgeEngine
from app.resolution_dna.models import AttemptOutcomeState
from app.services.seed_service import seed_initial_accounts


class TestIntelligencePlatform(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(self.tmpdir.name) / "test_intel.db"
        self.settings = Settings(
            app_env="test",
            database_url=f"sqlite:///{db_path.as_posix()}",
            groq_api_key="test-groq-key",
            hindsight_api_key="test-hindsight-key",
            groq_max_retries=0,
            hindsight_max_retries=0,
            enable_external_research=False,
            jwt_secret_key="test-secret-key-intel-platform",
        )
        self.db = DatabaseManager(self.settings)
        self.db.run_migrations()
        seed_initial_accounts(self.db)
        self.bus = RealtimeEventBus()

        self.cust_repo = CustomerRepository(self.db)
        self.conv_repo = ConversationRepository(self.db)
        self.issue_repo = IssueAndFeedbackRepository(self.db)
        self.dna_repo = ResolutionDNARepository(self.db)
        self.tracker = TroubleshootingHistoryTracker(self.db)

        self.sarah = self.cust_repo.get_by_bank_id("customer-sarah-lee")
        self.alex = self.cust_repo.get_by_bank_id("customer-alex-morgan")
        assert self.sarah is not None
        assert self.alex is not None

        self.sarah_actor = AuthenticatedActor(
            user_id="usr_sarah",
            email=self.sarah["email"],
            full_name=self.sarah["full_name"],
            role="customer",
            customer_id=self.sarah["id"],
            bank_id=self.sarah["bank_id"],
        )
        self.alex_actor = AuthenticatedActor(
            user_id="usr_alex",
            email=self.alex["email"],
            full_name=self.alex["full_name"],
            role="customer",
            customer_id=self.alex["id"],
            bank_id=self.alex["bank_id"],
        )
        self.admin_actor = AuthenticatedActor(
            user_id="usr_admin",
            email="admin@recalldesk.ai",
            full_name="Support Lead",
            role="admin",
            customer_id=None,
            bank_id=None,
        )

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_conversational_intent_and_no_unsolicited_mermaid(self) -> None:
        intent, wants_diagram = detect_intent_and_diagram("Why am I unable to log in?")
        self.assertEqual(intent, "troubleshooting")
        self.assertFalse(wants_diagram)

        _, explicit_diagram = detect_intent_and_diagram("Can you show a Mermaid flowchart of how login works?")
        self.assertTrue(explicit_diagram)

        raw = (
            "I can help you check that.\n\n"
            "```mermaid\nflowchart TD\nA[Start] --> B[End]\n```\n\n"
            "Let me know if you see an error message."
        )
        cleaned = _sanitize_customer_message(raw, wants_diagram=False)
        self.assertNotIn("```mermaid", cleaned)
        self.assertIn("I can help you check that.", cleaned)
        self.assertIn("Let me know if you see an error message.", cleaned)

        preserved = _sanitize_customer_message(raw, wants_diagram=True)
        self.assertIn("```mermaid", preserved)

    def test_greeting_fast_path_skips_heavy_machinery(self) -> None:
        fake_mem = MagicMock()
        mock_groq = MagicMock()
        mock_groq.chat.completions.create.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content='{"customer_message": "Hi Sarah! How can I help you today?", "issue_category": "general_inquiry", "is_troubleshooting": false, "recommended_action": "Reply with your question", "reason_for_recommendation": "Greeting", "clarification_required": false, "escalation_recommended": false, "confidence": 0.95, "suggested_replies": ["Login help", "Check past ticket"]}'
                    )
                )
            ],
            usage=SimpleNamespace(prompt_tokens=30, completion_tokens=20, total_tokens=50),
        )
        agent = SupportAgent(settings=self.settings, memory_client=fake_mem, groq_client=mock_groq)
        res = agent.generate_response_sync(
            customer_id=self.sarah["id"],
            customer_name=self.sarah["full_name"],
            bank_id=self.sarah["bank_id"],
            customer_message="Hello!",
        )
        self.assertFalse(res.is_troubleshooting)
        self.assertEqual(res.issue_category, "general_inquiry")
        self.assertNotIn("```mermaid", res.customer_message)
        fake_mem.recall.assert_not_called()

    def test_truth_engine_provenance_and_contradiction_tracking(self) -> None:
        truth = MemoryTruthEngine(self.db)
        f1 = truth.record_fact(
            customer_id=self.sarah["id"],
            subject_key="environment.os",
            fact_text="os: Windows 10",
            truth_status="customer_reported",
            source="customer_statement",
            confidence=0.85,
        )
        f2 = truth.record_fact(
            customer_id=self.sarah["id"],
            subject_key="environment.os",
            fact_text="os: Windows 11",
            truth_status="customer_reported",
            source="customer_statement",
            confidence=0.9,
        )
        self.assertEqual(f2["conflicts_with_id"], f1["id"])

        facts = {r["id"]: r for r in truth.list_facts(self.sarah["id"])}
        self.assertEqual(facts[f1["id"]]["truth_status"], "contradicted")
        self.assertEqual(facts[f2["id"]]["truth_status"], "customer_reported")

        corrected = truth.correct_fact(
            customer_id=self.sarah["id"],
            fact_id=f2["id"],
            subject_key="environment.os",
            new_fact_text="os: macOS Sonoma",
            actor_label="Support Lead",
        )
        self.assertEqual(corrected["truth_status"], "confirmed")
        facts_after = {r["id"]: r for r in truth.list_facts(self.sarah["id"])}
        self.assertEqual(facts_after[f2["id"]]["truth_status"], "outdated")

    def test_promise_ledger_overdue_detection_and_rbac(self) -> None:
        ledger = PromiseLedgerService(self.db, event_bus=self.bus)
        with self.assertRaises(ValidationError):
            ledger.create_promise(
                self.admin_actor,
                customer_id=self.sarah["id"],
                promise_text="Unconfirmed promise",
                confirmed=False,
            )

        past_due = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
        prm = ledger.create_promise(
            self.admin_actor,
            customer_id=self.sarah["id"],
            promise_text="Engineering to check OAuth token expiration logs",
            responsible_team="Auth Engineering",
            due_at=past_due,
            confirmed=True,
        )
        self.assertEqual(prm["status"], "PENDING")

        listed = ledger.list_promises(self.sarah_actor)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["status"], "OVERDUE")

        # Customer Alex cannot list or mutate Sarah's promise
        self.assertEqual(ledger.list_promises(self.alex_actor), [])
        with self.assertRaises(AuthorizationError):
            ledger.update_promise(self.alex_actor, promise_id=prm["id"], status="COMPLETED")

        events = self.bus.get_recent(customer_id=self.sarah["id"], is_admin=False)
        ev_types = [e["type"] for e in events]
        self.assertIn("promise.created", ev_types)
        self.assertIn("promise.updated", ev_types)

    def _save_fp_and_failed_attempt(
        self, customer_id: str, issue_id: str, conv_id: str, fp, proposed_solution: str, feedback: str
    ):
        fp_rec = self.dna_repo.upsert_fingerprint(
            fingerprint_id=new_id("fp"),
            customer_id=customer_id,
            issue_id=issue_id,
            conversation_id=conv_id,
            issue_category=fp.issue_category,
            primary_issue=fp.primary_issue,
            product_app=fp.product_app,
            symptoms=fp.symptoms,
            error_codes=fp.error_codes,
            environment=fp.environment,
            trigger_condition=fp.trigger_condition,
            frequency=fp.frequency,
            severity=fp.severity,
            fingerprint_hash=fp.fingerprint_hash,
        )
        att, _ = self.tracker.record_suggested_attempt(
            customer_id=customer_id,
            issue_id=issue_id,
            ticket_id=conv_id,
            recommendation_id=None,
            fingerprint_id=fp_rec["id"],
            proposed_solution=proposed_solution,
            expected_outcome="Resolve issue",
        )
        self.dna_repo.update_attempt_outcome(
            attempt_id=att.id,
            outcome_state=AttemptOutcomeState.FAILED.value,
            customer_feedback=feedback,
        )
        return fp_rec, att

    def test_effort_shield_and_digital_twin_isolation(self) -> None:
        conv = self.conv_repo.create_conversation(
            conversation_id=new_id("conv"),
            customer_id=self.sarah["id"],
            title="App crashes",
            issue_category="application_crash",
        )
        issue = self.issue_repo.create_issue(
            issue_id=new_id("iss"),
            customer_id=self.sarah["id"],
            conversation_id=conv["id"],
            title="App crashes on startup",
            category="application_crash",
        )
        fp = IssueFingerprinter().extract_fingerprint("My app crashes on Windows 11 startup")
        self._save_fp_and_failed_attempt(
            self.sarah["id"], issue["id"], conv["id"], fp, "Clear browser cache and cookies", "Still crashing"
        )
        self._save_fp_and_failed_attempt(
            self.sarah["id"], issue["id"], conv["id"], fp, "Reinstall desktop app", "Reinstall also failed"
        )

        # Past due promise boosts frustration debt into urgent tier
        past_due = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        PromiseLedgerService(self.db, event_bus=self.bus).create_promise(
            self.admin_actor,
            customer_id=self.sarah["id"],
            promise_text="Escalate crash dump review",
            due_at=past_due,
            confirmed=True,
        )

        twin_svc = CustomerDigitalTwinService(self.db)
        twin = twin_svc.get_twin(self.sarah_actor, self.sarah["id"])
        self.assertGreaterEqual(twin["effort_shield"]["frustration_debt_score"], 50.0)
        self.assertGreaterEqual(len(twin["effort_shield"]["avoid_repeating_steps"]), 2)
        self.assertEqual(len(twin["pending_promises"]), 1)

        with self.assertRaises(AuthorizationError):
            twin_svc.get_twin(self.alex_actor, self.sarah["id"])

    def test_handoff_dna_agent_join_collective_radar_and_simulator_replay(self) -> None:
        fp_tool = IssueFingerprinter()
        auth_candidate = ResolutionKnowledgeEngine().get_candidates("authentication")[0].action

        # Simulate recurring identical fingerprint across 2 customers (Sarah & Alex) + failures
        conv_s = self.conv_repo.create_conversation(
            conversation_id=new_id("conv"),
            customer_id=self.sarah["id"],
            title="OAuth invalid_grant login",
            issue_category="authentication",
        )
        self.conv_repo.add_message(
            message_id=new_id("msg"),
            conversation_id=conv_s["id"],
            customer_id=self.sarah["id"],
            sender_type="customer",
            content="Login fails with invalid_grant",
        )
        issue_s = self.issue_repo.create_issue(
            issue_id=new_id("iss"),
            customer_id=self.sarah["id"],
            conversation_id=conv_s["id"],
            title="OAuth invalid_grant",
            category="authentication",
        )
        fp_s = fp_tool.extract_fingerprint("OAuth login fails with invalid_grant error on Windows 11 v2.4")
        self._save_fp_and_failed_attempt(
            self.sarah["id"], issue_s["id"], conv_s["id"], fp_s, auth_candidate, "Tried that, still invalid_grant"
        )

        conv_a = self.conv_repo.create_conversation(
            conversation_id=new_id("conv"),
            customer_id=self.alex["id"],
            title="Login invalid_grant",
            issue_category="authentication",
        )
        issue_a = self.issue_repo.create_issue(
            issue_id=new_id("iss"),
            customer_id=self.alex["id"],
            conversation_id=conv_a["id"],
            title="OAuth invalid_grant error",
            category="authentication",
        )
        fp_a = fp_tool.extract_fingerprint("OAuth login fails with invalid_grant error on Windows 11 v2.4")
        self._save_fp_and_failed_attempt(
            self.alex["id"], issue_a["id"], conv_a["id"], fp_a, auth_candidate, "Also failed"
        )

        # Escalate Sarah's conversation & verify Handoff DNA + admin join event
        handoff_svc = HandoffDNAService(self.db, event_bus=self.bus)
        esc = handoff_svc.create_escalation(
            self.sarah_actor,
            conversation_id=conv_s["id"],
            reason="Customer blocked after password reset failed",
        )
        self.assertEqual(esc["status"], "OPEN")
        self.assertIn("handoff_package", esc)
        self.assertTrue(len(esc["handoff_package"]["confirmed_outcomes"]["failed"]) >= 1)

        with self.assertRaises(AuthorizationError):
            handoff_svc.update_escalation(
                self.sarah_actor, escalation_id=esc["id"], status="AGENT_CONNECTED"
            )

        joined = handoff_svc.update_escalation(
            self.admin_actor,
            escalation_id=esc["id"],
            status="AGENT_CONNECTED",
            agent_name="Elena Rostova",
        )
        self.assertEqual(joined["status"], "AGENT_CONNECTED")
        self.assertEqual(joined["assigned_agent_name"], "Elena Rostova")

        # Collective Intelligence & Proactive Radar (strictly PII-stripped)
        col_svc = CollectiveAndRadarService(self.db)
        collective = col_svc.get_collective_intelligence()
        self.assertGreaterEqual(collective["total_clusters"], 1)
        serialized = str(collective)
        self.assertNotIn("sarah", serialized.lower())
        self.assertNotIn("@", serialized)

        radar = col_svc.get_proactive_radar()
        self.assertGreaterEqual(radar["summary"]["active_alerts"], 1)

        # Simulator & Resolution Replay
        sim_svc = SimulatorAndReplayService(self.db)
        sim = sim_svc.simulate_actions(
            self.sarah_actor,
            customer_id=self.sarah["id"],
            issue_text="OAuth invalid_grant login failure",
        )
        self.assertTrue(any(opt["blocked_by_history"] for opt in sim["simulations"]))

        replay = sim_svc.get_resolution_replay(self.sarah_actor, customer_id=self.sarah["id"])
        stages = {e["stage"] for e in replay["events"]}
        self.assertIn("issue_reported", stages)
        self.assertIn("escalation_handoff", stages)
        with self.assertRaises(AuthorizationError):
            sim_svc.get_resolution_replay(self.alex_actor, customer_id=self.sarah["id"])

    def test_realtime_event_bus_isolation_and_reconnect_replay(self) -> None:
        e1 = self.bus.publish(event_type="message.started", customer_id=self.sarah["id"], data={"seq": 1}, db=self.db)
        e2 = self.bus.publish(event_type="message.completed", customer_id=self.sarah["id"], data={"seq": 2}, db=self.db)
        self.bus.publish(event_type="message.completed", customer_id=self.alex["id"], data={"seq": 3}, db=self.db)

        sarah_only = self.bus.get_recent(customer_id=self.sarah["id"], is_admin=False)
        self.assertTrue(all(e["customer_id"] == self.sarah["id"] for e in sarah_only))

        replay_after = self.bus.get_recent(customer_id=self.sarah["id"], is_admin=False, after_id=e1["id"])
        self.assertEqual([e["id"] for e in replay_after], [e2["id"]])

    def test_api_endpoints_knowledge_and_rbac_enforcement(self) -> None:
        fake_mem = HindsightMemoryClient(settings=self.settings, client=object())
        app = create_app(settings=self.settings)
        app.dependency_overrides[get_database] = lambda: self.db
        app.dependency_overrides[get_hindsight_client] = lambda: fake_mem
        with TestClient(app) as client:
            # Login as Sarah (customer) and admin
            login_cust = client.post(
                "/api/auth/login",
                json={"email": "sarah.lee@example.com", "password": "RecallDemoUser1!"},
            )
            self.assertEqual(login_cust.status_code, 200)
            cust_token = login_cust.json()["access_token"]
            cust_headers = {"Authorization": f"Bearer {cust_token}"}

            login_adm = client.post(
                "/api/auth/login",
                json={"email": "admin@recalldesk.ai", "password": "RecallDemoAdmin1!"},
            )
            self.assertEqual(login_adm.status_code, 200)
            adm_headers = {"Authorization": f"Bearer {login_adm.json()['access_token']}"}

            # Knowledge base returns seeded articles
            kb_res = client.get("/api/knowledge?q=OAuth", headers=cust_headers)
            self.assertEqual(kb_res.status_code, 200)
            self.assertGreaterEqual(len(kb_res.json()["items"]), 1)

            # Customer cannot access admin-only Collective Intelligence or Proactive Radar
            self.assertEqual(client.get("/api/collective-intelligence", headers=cust_headers).status_code, 403)
            self.assertEqual(client.get("/api/radar", headers=cust_headers).status_code, 403)

            # Admin receives intelligence_summary in workspace-overview
            ov = client.get("/api/analytics/workspace-overview?days=30", headers=adm_headers)
            self.assertEqual(ov.status_code, 200)
            self.assertIn("intelligence_summary", ov.json())

            # Customer Twin endpoint works for authenticated owner
            twin_res = client.get("/api/twin/me", headers=cust_headers)
            self.assertEqual(twin_res.status_code, 200)
            self.assertIn("effort_shield", twin_res.json())


if __name__ == "__main__":
    unittest.main()
