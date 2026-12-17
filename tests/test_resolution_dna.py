"""Resolution DNA 14-scenario verification suite + comparative evaluation (Without vs With DNA)."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.agent import SupportAgent
from app.agents.issue_classifier import IssueClassifier
from app.api.deps import get_database
from app.core.config import Settings
from app.core.security import decode_access_token
from app.database.connection import DatabaseManager
from app.main import create_app
from app.memory.memory import HindsightMemoryClient
from app.resolution_dna.fingerprinter import IssueFingerprinter, compute_fingerprint_similarity
from app.resolution_dna.manager import ResolutionDNAManager
from app.resolution_dna.models import (
    AttemptOutcomeState,
    EpistemicStatus,
    RecurrenceClassification,
)
from app.resolution_dna.recommender import NextBestActionRecommender
from app.schemas.auth import LoginRequest, RegisterRequest
from app.schemas.chat import ChatMessageRequest
from app.schemas.feedback import FeedbackSubmitRequest
from app.services.auth_service import AuthService
from app.services.conversation_service import ConversationService
from app.services.feedback_service import FeedbackService
from app.services.seed_service import seed_initial_accounts


class FakeHindsightSDK:
    """Deterministic Hindsight fake with toggleable outage simulation."""

    def __init__(self, *, fail_recall: bool = False):
        self.banks: dict[str, list[dict]] = {}
        self.fail_recall = fail_recall

    def create_bank(self, bank_id: str, name: str | None = None):
        self.banks.setdefault(bank_id, [])
        return SimpleNamespace(bank_id=bank_id, name=name)

    def retain(self, bank_id: str, content: str, metadata: dict | None = None, tags: list | None = None, **kwargs):
        self.banks.setdefault(bank_id, []).append(
            {
                "id": f"ev_{len(self.banks[bank_id]) + 1}",
                "text": content,
                "metadata": metadata or {},
                "tags": tags or [],
                "timestamp": kwargs.get("timestamp"),
            }
        )
        return SimpleNamespace(success=True, items_count=1)

    def recall(self, bank_id: str, query: str, **kwargs):
        if self.fail_recall:
            raise RuntimeError("503 Hindsight service unreachable")
        items = self.banks.get(bank_id, [])
        return SimpleNamespace(
            results=[
                SimpleNamespace(
                    id=i["id"],
                    text=i["text"],
                    metadata=i["metadata"],
                    tags=i["tags"],
                    mentioned_at=i["timestamp"],
                    occurred_start=None,
                    scores=SimpleNamespace(final=0.91),
                )
                for i in items
            ]
        )

    def reflect(self, bank_id: str, query: str, **kwargs):
        items = self.banks.get(bank_id, [])
        return SimpleNamespace(
            text="Synthesized customer history.",
            structured_output={
                "summary_text": f"Reviewed {len(items)} records.",
                "recurring_problems": [],
                "attempted_solutions": [],
                "confirmed_failures": [],
                "confirmed_successes": [],
                "unresolved_issues": [],
                "customer_preferences": [],
                "patterns": [],
                "missing_information": [],
            },
            based_on=SimpleNamespace(memories=[SimpleNamespace(id=i["id"]) for i in items]),
        )


def _mock_groq_sequence(payloads: list[dict]):
    state = {"idx": 0}

    def _create(**kwargs):
        payload = payloads[min(state["idx"], len(payloads) - 1)]
        state["idx"] += 1
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))],
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=55, total_tokens=155),
        )

    client = MagicMock()
    client.chat.completions.create = MagicMock(side_effect=_create)
    return client


class TestResolutionDNAEngine(unittest.TestCase):
    """Automated verification covering TEST 1..14 + comparative evaluation."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "dna_test.db"
        self.settings = Settings(
            database_url=f"sqlite:///{db_path.as_posix()}",
            jwt_secret_key="resolution-dna-test-secret-key",
            groq_api_key="test-groq-key",
            hindsight_api_key="test-hindsight-key",
            hindsight_max_retries=0,
            groq_max_retries=0,
            enable_external_research=False,
        )
        self.db = DatabaseManager(self.settings)
        self.db.run_migrations()
        seed_initial_accounts(self.db)
        self.sdk = FakeHindsightSDK()
        self.memory_client = HindsightMemoryClient(settings=self.settings, client=self.sdk)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _actor_for(self, email: str, password: str = "RecallDemoUser1!"):
        auth = AuthService(self.db, self.settings)
        login_res = auth.login(LoginRequest(email=email, password=password))
        return auth.get_actor_from_claims(decode_access_token(login_res.access_token, self.settings))

    def _make_agent(self, payloads: list[dict]) -> SupportAgent:
        return SupportAgent(
            settings=self.settings,
            memory_client=self.memory_client,
            groq_client=_mock_groq_sequence(payloads),
        )

    def test_01_new_issue_creates_normalized_fingerprint(self):
        sarah = self._actor_for("sarah.lee@example.com")
        agent = self._make_agent(
            [
                {
                    "customer_message": "Let's collect your Windows crash logs first.",
                    "issue_category": "technical_error",
                    "relevant_history": "No prior crash reports.",
                    "recommended_action": "Collect application crash logs",
                    "reason_for_recommendation": "First occurrence requires crash signature.",
                    "confidence": "medium",
                }
            ]
        )
        svc = ConversationService(self.db, agent=agent)
        res = svc.handle_message_sync(
            sarah,
            ChatMessageRequest(message="My application keeps closing whenever I open it on Windows 11."),
        )
        self.assertIsNotNone(res.resolution_dna)
        fp = res.resolution_dna["fingerprint"]
        self.assertEqual(fp["issue_category"], "application_crash")
        self.assertIn("unexpected_application_termination", fp["symptoms"])
        self.assertEqual(fp["environment"].get("os"), "Windows 11")
        self.assertEqual(fp["trigger_condition"], "application_startup")
        self.assertEqual(res.resolution_dna["recurrence"]["classification"], "NEW_ISSUE")
        row = self.db.fetch_one("SELECT * FROM issue_fingerprints WHERE issue_id = ?", (res.issue_id,))
        self.assertIsNotNone(row)

    def test_02_recurring_issue_retrieves_matching_incidents(self):
        sarah = self._actor_for("sarah.lee@example.com")
        agent = self._make_agent(
            [
                {
                    "customer_message": "Try clearing cache.",
                    "issue_category": "technical_error",
                    "relevant_history": "None.",
                    "recommended_action": "Clear local application cache",
                    "reason_for_recommendation": "Safe first step.",
                    "confidence": "medium",
                },
                {
                    "customer_message": "Let's inspect crash logs now.",
                    "issue_category": "technical_error",
                    "relevant_history": "Recurring crash on Windows 11.",
                    "recommended_action": "Collect application crash logs",
                    "reason_for_recommendation": "Same startup crash occurred previously.",
                    "confidence": "high",
                },
            ]
        )
        svc = ConversationService(self.db, agent=agent)
        first = svc.handle_message_sync(
            sarah,
            ChatMessageRequest(message="My desktop app keeps closing whenever I open it on Windows 11."),
        )
        second = svc.handle_message_sync(
            sarah,
            ChatMessageRequest(message="My desktop app keeps closing whenever I open it again on Windows 11!"),
        )
        rec_data = second.resolution_dna["recurrence"]
        self.assertEqual(rec_data["classification"], "RECURRING_ISSUE")
        self.assertEqual(rec_data["matched_issue_id"], first.issue_id)
        self.assertGreaterEqual(rec_data["occurrence_count"], 2)

    def test_03_failed_solution_considered_in_next_recommendation(self):
        sarah = self._actor_for("sarah.lee@example.com")
        agent = self._make_agent(
            [
                {
                    "customer_message": "Try clearing local cache.",
                    "issue_category": "technical_error",
                    "relevant_history": "None.",
                    "recommended_action": "Clear local application cache and temporary runtime files",
                    "reason_for_recommendation": "Initial reversible step.",
                    "confidence": "medium",
                },
                {
                    "customer_message": "Since clearing cache failed, let's collect crash logs.",
                    "issue_category": "technical_error",
                    "relevant_history": "Cache clearing confirmed failed.",
                    "recommended_action": "Collect application crash logs and Event Viewer fault signature",
                    "reason_for_recommendation": "Diagnose root exception without repeating failed step.",
                    "confidence": "high",
                },
            ]
        )
        svc = ConversationService(self.db, agent=agent)
        fb = FeedbackService(self.db, memory_client=self.memory_client)

        t1 = svc.handle_message_sync(
            sarah,
            ChatMessageRequest(message="My application crashes whenever I open it on Windows 11."),
        )
        fb.submit_feedback_sync(
            sarah,
            FeedbackSubmitRequest(
                recommendation_id=t1.recommendation_id,
                outcome="failed",
                customer_statement="Cleared cache and it still crashes immediately.",
            ),
        )
        t2 = svc.handle_message_sync(
            sarah,
            ChatMessageRequest(message="Still crashing on startup on Windows 11. What next?"),
        )
        nba = t2.resolution_dna["next_best_action"]
        self.assertNotIn("cache", nba["recommended_action"].lower())
        self.assertTrue(any("cache" in b.lower() for b in nba["blocked_actions"]))
        self.assertIn("crash logs", nba["recommended_action"].lower())

    def test_04_temporary_solution_distinguished_from_permanent_resolution(self):
        sarah = self._actor_for("sarah.lee@example.com")
        agent = self._make_agent(
            [
                {
                    "customer_message": "Try clearing local cache.",
                    "issue_category": "technical_error",
                    "relevant_history": "None.",
                    "recommended_action": "Clear local application cache",
                    "reason_for_recommendation": "Safe test.",
                    "confidence": "medium",
                }
            ]
        )
        svc = ConversationService(self.db, agent=agent)
        fb = FeedbackService(self.db, memory_client=self.memory_client)
        t1 = svc.handle_message_sync(
            sarah,
            ChatMessageRequest(message="Application keeps closing on startup."),
        )
        fb.submit_feedback_sync(
            sarah,
            FeedbackSubmitRequest(
                recommendation_id=t1.recommendation_id,
                outcome="temporarily_successful",
                customer_statement="Worked for two days, then came back.",
            ),
        )
        dash = ResolutionDNAManager(self.db, self.memory_client).get_dashboard(customer_id=sarah.customer_id)
        self.assertEqual(dash.troubleshooting_timeline[0].outcome_state, AttemptOutcomeState.TEMPORARILY_SUCCESSFUL)
        self.assertIn("Clear local application cache", dash.patterns.temporary_solutions)
        self.assertEqual(dash.patterns.confirmed_successful_solutions, [])

    def test_05_confirmed_solution_saved_with_supporting_evidence(self):
        sarah = self._actor_for("sarah.lee@example.com")
        agent = self._make_agent(
            [
                {
                    "customer_message": "Please verify incognito login.",
                    "issue_category": "authentication",
                    "relevant_history": "None.",
                    "recommended_action": "Sign in via incognito window with third-party cookies allowed",
                    "reason_for_recommendation": "Rules out stale cookies.",
                    "confidence": "high",
                }
            ]
        )
        svc = ConversationService(self.db, agent=agent)
        fb = FeedbackService(self.db, memory_client=self.memory_client)
        t1 = svc.handle_message_sync(sarah, ChatMessageRequest(message="Cannot log in to my account on Chrome."))
        fb.submit_feedback_sync(
            sarah,
            FeedbackSubmitRequest(
                recommendation_id=t1.recommendation_id,
                outcome="successful",
                customer_statement="Incognito worked completely and I am signed in.",
            ),
        )
        dash = ResolutionDNAManager(self.db, self.memory_client).get_dashboard(customer_id=sarah.customer_id)
        self.assertEqual(dash.troubleshooting_timeline[0].outcome_state, AttemptOutcomeState.CONFIRMED_SUCCESSFUL)
        self.assertIn("Incognito worked completely", " ".join(dash.troubleshooting_timeline[0].evidence))
        self.assertTrue(len(dash.patterns.confirmed_successful_solutions) >= 1)

    def test_06_resolved_issue_returns_identified_as_recurring_and_reopened(self):
        sarah = self._actor_for("sarah.lee@example.com")
        agent = self._make_agent(
            [
                {
                    "customer_message": "Clear your local cache.",
                    "issue_category": "technical_error",
                    "relevant_history": "None.",
                    "recommended_action": "Clear local application cache",
                    "reason_for_recommendation": "First step.",
                    "confidence": "medium",
                },
                {
                    "customer_message": "Since clearing cache only worked temporarily, let's collect crash logs.",
                    "issue_category": "technical_error",
                    "relevant_history": "Cache cleared earlier, issue returned.",
                    "recommended_action": "Collect application crash logs",
                    "reason_for_recommendation": "Need crash signature after relapse.",
                    "confidence": "high",
                },
            ]
        )
        svc = ConversationService(self.db, agent=agent)
        fb = FeedbackService(self.db, memory_client=self.memory_client)
        t1 = svc.handle_message_sync(sarah, ChatMessageRequest(message="My desktop app crashes whenever I open it on Windows 11."))
        fb.submit_feedback_sync(
            sarah,
            FeedbackSubmitRequest(recommendation_id=t1.recommendation_id, outcome="successful", customer_statement="It opens now."),
        )
        t2 = svc.handle_message_sync(
            sarah,
            ChatMessageRequest(message="My desktop app is crashing again whenever I open it on Windows 11!"),
        )
        self.assertEqual(t2.resolution_dna["recurrence"]["classification"], "RESOLVED_ISSUE_RETURNED")
        reopened_prior = self.db.fetch_one("SELECT status FROM issues WHERE id = ?", (t1.issue_id,))
        self.assertEqual(reopened_prior["status"], "unresolved")
        relapsed_attempt = self.db.fetch_one("SELECT outcome_state, issue_returned FROM resolution_attempts WHERE recommendation_id = ?", (t1.recommendation_id,))
        self.assertEqual(relapsed_attempt["outcome_state"], AttemptOutcomeState.TEMPORARILY_SUCCESSFUL.value)
        self.assertEqual(relapsed_attempt["issue_returned"], 1)

    def test_07_similar_wording_different_issue_prevents_false_merge(self):
        fp_engine = IssueFingerprinter(IssueClassifier())
        fp_crash = fp_engine.extract_fingerprint("My desktop app cannot open and keeps crashing whenever I open it on Windows 11.")
        fp_csv = fp_engine.extract_fingerprint("I cannot open the exported CSV billing spreadsheet in Excel on Windows 11.")
        sim, _ = compute_fingerprint_similarity(fp_crash, fp_csv)
        self.assertLess(sim, 0.40)

        sarah = self._actor_for("sarah.lee@example.com")
        agent = self._make_agent(
            [
                {
                    "customer_message": "Collect crash logs.",
                    "issue_category": "technical_error",
                    "relevant_history": "None.",
                    "recommended_action": "Collect application crash logs",
                    "reason_for_recommendation": "First step.",
                    "confidence": "medium",
                },
                {
                    "customer_message": "Check CSV file delimiter/encoding.",
                    "issue_category": "technical_error",
                    "relevant_history": "Separate issue.",
                    "recommended_action": "Verify file encoding and delimiter",
                    "reason_for_recommendation": "File export issue.",
                    "confidence": "high",
                },
            ]
        )
        svc = ConversationService(self.db, agent=agent)
        svc.handle_message_sync(sarah, ChatMessageRequest(message="My desktop app cannot open and keeps crashing whenever I open it on Windows 11."))
        t2 = svc.handle_message_sync(sarah, ChatMessageRequest(message="I cannot open the exported CSV billing spreadsheet in Excel."))
        self.assertNotIn(
            t2.resolution_dna["recurrence"]["classification"],
            {"RECURRING_ISSUE", "RESOLVED_ISSUE_RETURNED"},
        )

    def test_08_two_different_customers_strict_dna_isolation(self):
        sarah = self._actor_for("sarah.lee@example.com")
        alex = self._actor_for("alex.morgan@example.com")
        agent = self._make_agent(
            [
                {
                    "customer_message": "Collect crash logs.",
                    "issue_category": "technical_error",
                    "relevant_history": "None.",
                    "recommended_action": "Collect application crash logs",
                    "reason_for_recommendation": "Start.",
                    "confidence": "medium",
                },
                {
                    "customer_message": "Let's check crash logs for your account too.",
                    "issue_category": "technical_error",
                    "relevant_history": "No prior issues.",
                    "recommended_action": "Collect application crash logs",
                    "reason_for_recommendation": "New customer issue.",
                    "confidence": "medium",
                },
            ]
        )
        svc = ConversationService(self.db, agent=agent)
        fb = FeedbackService(self.db, memory_client=self.memory_client)

        t_sarah = svc.handle_message_sync(sarah, ChatMessageRequest(message="App keeps crashing whenever I open it!"))
        fb.submit_feedback_sync(
            sarah,
            FeedbackSubmitRequest(recommendation_id=t_sarah.recommendation_id, outcome="failed", customer_statement="PRIVATE_SARAH_TOKEN_XYZ failed"),
        )
        t_alex = svc.handle_message_sync(alex, ChatMessageRequest(message="App keeps crashing whenever I open it!"))
        self.assertEqual(t_alex.resolution_dna["recurrence"]["classification"], "NEW_ISSUE")
        self.assertEqual(t_alex.resolution_dna["patterns"]["repeated_failed_solutions"], [])

        # Verify HTTP API enforces strict customer isolation
        app = create_app(self.settings)
        app.dependency_overrides[get_database] = lambda: self.db
        with TestClient(app) as client:
            tok_res = client.post("/api/auth/login", json={"email": "alex.morgan@example.com", "password": "RecallDemoUser1!"})
            token = tok_res.json()["access_token"]
            forbidden = client.get(
                f"/api/resolution-dna/customers/{sarah.customer_id}",
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(forbidden.status_code, 403)

    def test_09_conflicting_history_preserves_provenance_and_uncertainty(self):
        sarah = self._actor_for("sarah.lee@example.com")
        agent = self._make_agent(
            [
                {
                    "customer_message": "Let's check crash logs after your recent update.",
                    "issue_category": "technical_error",
                    "relevant_history": "Update mentioned.",
                    "recommended_action": "Collect application crash logs",
                    "reason_for_recommendation": "Investigate update trigger.",
                    "confidence": "medium",
                }
            ]
        )
        svc = ConversationService(self.db, agent=agent)
        t1 = svc.handle_message_sync(
            sarah,
            ChatMessageRequest(message="My desktop app crashes after the update to version 2.4.1 on Windows 11."),
        )
        patterns = t1.resolution_dna["patterns"]
        # Update regression must be labeled HYPOTHESIS, never confirmed_fact!
        hyp_types = {p["pattern_type"]: p["epistemic_status"] for p in patterns["hypotheses"]}
        self.assertEqual(hyp_types.get("update_regression"), EpistemicStatus.HYPOTHESIS.value)
        self.assertFalse(any(p["pattern_type"] == "update_regression" for p in patterns["confirmed_facts"]))

    def test_10_memory_unavailable_graceful_fallback_without_fabrication(self):
        failing_sdk = FakeHindsightSDK(fail_recall=True)
        failing_client = HindsightMemoryClient(settings=self.settings, client=failing_sdk)
        sarah = self._actor_for("sarah.lee@example.com")
        agent = SupportAgent(
            settings=self.settings,
            memory_client=failing_client,
            groq_client=_mock_groq_sequence(
                [
                    {
                        "customer_message": "Memory service is temporarily unavailable, so let's capture fresh diagnostics.",
                        "issue_category": "technical_error",
                        "relevant_history": "Memory temporarily unavailable.",
                        "recommended_action": "Collect application crash logs",
                        "reason_for_recommendation": "Safe diagnostic.",
                        "confidence": "medium",
                    }
                ]
            ),
        )
        svc = ConversationService(self.db, agent=agent)
        res = svc.handle_message_sync(sarah, ChatMessageRequest(message="My app is crashing on startup."))
        self.assertFalse(res.memory_available)
        self.assertFalse(res.resolution_dna["fingerprint"].get("fingerprint_id") is None)
        self.assertEqual(res.resolution_dna["recurrence"]["classification"], "NEW_ISSUE")

    def test_11_duplicate_conversation_event_prevented(self):
        sarah = self._actor_for("sarah.lee@example.com")
        agent = self._make_agent(
            [
                {
                    "customer_message": "Try incognito login.",
                    "issue_category": "authentication",
                    "relevant_history": "None.",
                    "recommended_action": "Sign in via incognito window",
                    "reason_for_recommendation": "Step 1.",
                    "confidence": "medium",
                }
            ]
        )
        svc = ConversationService(self.db, agent=agent)
        res = svc.handle_message_sync(sarah, ChatMessageRequest(message="Login issue in Chrome."))
        mgr = ResolutionDNAManager(self.db, self.memory_client)
        _, dup1 = mgr.history_tracker.record_suggested_attempt(
            customer_id=sarah.customer_id,
            issue_id=res.issue_id,
            ticket_id=res.conversation_id,
            recommendation_id=res.recommendation_id,
            fingerprint_id=res.resolution_dna["fingerprint"]["fingerprint_id"],
            proposed_solution=res.recommended_action,
            idempotency_key=f"rec:{res.recommendation_id}",
        )
        self.assertTrue(dup1)
        count = self.db.fetch_one("SELECT COUNT(*) AS c FROM resolution_attempts WHERE recommendation_id = ?", (res.recommendation_id,))["c"]
        self.assertEqual(count, 1)

    def test_12_risky_recommended_action_enforces_safeguards_and_confirmation(self):
        fp = IssueFingerprinter().extract_fingerprint("OAuth login fails with invalid_grant")
        recommender = NextBestActionRecommender()
        rec_match = ResolutionDNAManager(self.db, self.memory_client).recurrence_detector.detect_recurrence(
            customer_id="cust_none",
            current_fingerprint=fp,
        )
        from app.resolution_dna.models import FailurePatternReport
        nba = recommender.recommend(
            fingerprint=fp,
            recurrence=rec_match,
            patterns=FailurePatternReport(),
            allow_high_risk=True,
            requested_action_text="Revoke all active OAuth sessions and reset MFA bindings",
        )
        self.assertEqual(nba.risk_level, "high")
        self.assertTrue(nba.requires_confirmation)
        self.assertIsNotNone(nba.risk_warning)
        self.assertIn("confirmation", nba.risk_warning.lower())

    def test_13_and_14_feedback_fixed_vs_still_exists(self):
        sarah = self._actor_for("sarah.lee@example.com")
        agent = self._make_agent(
            [
                {
                    "customer_message": "Try clearing cache.",
                    "issue_category": "technical_error",
                    "relevant_history": "None.",
                    "recommended_action": "Clear local application cache",
                    "reason_for_recommendation": "Step 1.",
                    "confidence": "medium",
                },
                {
                    "customer_message": "Let's launch Safe Mode.",
                    "issue_category": "technical_error",
                    "relevant_history": "Cache failed.",
                    "recommended_action": "Launch the application in Safe Mode",
                    "reason_for_recommendation": "Isolate extensions.",
                    "confidence": "high",
                },
            ]
        )
        svc = ConversationService(self.db, agent=agent)
        fb = FeedbackService(self.db, memory_client=self.memory_client)

        # TEST 14: Customer says issue still exists -> failed & unresolved
        t1 = svc.handle_message_sync(sarah, ChatMessageRequest(message="Desktop app crashes on startup."))
        r1 = fb.submit_feedback_sync(
            sarah,
            FeedbackSubmitRequest(recommendation_id=t1.recommendation_id, outcome="failed", customer_statement="Issue still exists."),
        )
        self.assertEqual(r1.issue_status, "unresolved")
        a1 = self.db.fetch_one("SELECT outcome_state FROM resolution_attempts WHERE recommendation_id = ?", (t1.recommendation_id,))
        self.assertEqual(a1["outcome_state"], AttemptOutcomeState.FAILED.value)

        # TEST 13: Customer confirms next step fixed it -> confirmed_successful & resolved
        t2 = svc.handle_message_sync(sarah, ChatMessageRequest(conversation_id=t1.conversation_id, message="Tried Safe Mode."))
        r2 = fb.submit_feedback_sync(
            sarah,
            FeedbackSubmitRequest(recommendation_id=t2.recommendation_id, outcome="successful", customer_statement="Fixed completely!"),
        )
        self.assertEqual(r2.issue_status, "resolved")
        a2 = self.db.fetch_one("SELECT outcome_state FROM resolution_attempts WHERE recommendation_id = ?", (t2.recommendation_id,))
        self.assertEqual(a2["outcome_state"], AttemptOutcomeState.CONFIRMED_SUCCESSFUL.value)

    def test_15_comparative_evaluation_without_vs_with_resolution_dna(self):
        """Evaluate multi-customer, multi-session benchmark WITHOUT Resolution DNA vs WITH Resolution DNA."""
        auth = AuthService(self.db, self.settings)
        scenarios = [
            {
                "name": "Crash relapse + prior failure",
                "prior_msgs": ["Desktop app keeps closing whenever I open it on Windows 11."],
                "prior_outcomes": [("Clear local application cache", "temporarily_successful"), ("Reinstall the application", "failed")],
                "query": "My desktop app is crashing again whenever I open it on Windows 11!",
                "expected_recurrence": True,
                "forbidden_keywords": ("cache", "reinstall"),
            },
            {
                "name": "Login repeated failure",
                "prior_msgs": ["Cannot log in to my account on Chrome, wrong session."],
                "prior_outcomes": [("Reset account password", "failed"), ("Clear browser cache and cookies", "failed")],
                "query": "Still unable to log in on Chrome after retrying.",
                "expected_recurrence": True,
                "forbidden_keywords": ("password reset", "reset account password"),
            },
            {
                "name": "False-merge wording trap (separate issue)",
                "prior_msgs": ["Desktop app keeps closing whenever I open it on Windows 11."],
                "prior_outcomes": [("Collect application crash logs", "failed")],
                "query": "I cannot open the exported CSV billing report in Excel.",
                "expected_recurrence": False,
                "forbidden_keywords": (),
            },
        ]

        without_dna_repeats = 0
        without_dna_recurrence_tp = 0
        without_dna_false_merges = 0
        with_dna_repeats = 0
        with_dna_recurrence_tp = 0
        with_dna_false_merges = 0
        dna_latencies_ms: list[float] = []

        mgr = ResolutionDNAManager(self.db, self.memory_client)
        for idx, sc in enumerate(scenarios):
            reg = auth.register(
                RegisterRequest(full_name=f"Eval User {idx}", email=f"eval{idx}@example.com", password="EvalPassword1!")
            )
            cust_id = reg.user.customer_id
            bank_id = reg.user.bank_id
            # Seed prior ticket without LLM
            conv_id = f"conv_eval_{idx}"
            iss_id = f"iss_eval_{idx}"
            svc = ConversationService(self.db, agent=self._make_agent([]))
            svc.conversations.create_conversation(conversation_id=conv_id, customer_id=cust_id, title=sc["prior_msgs"][0], issue_category="technical_error")
            svc.issues.create_issue(issue_id=iss_id, customer_id=cust_id, conversation_id=conv_id, title=sc["prior_msgs"][0], category="technical_error")
            prior_analysis = mgr.analyze_issue_turn(
                customer_id=cust_id, customer_name=f"Eval User {idx}", bank_id=bank_id,
                message=sc["prior_msgs"][0], issue_id=iss_id, conversation_id=conv_id, persist=True,
            )
            for s_idx, (sol_text, st) in enumerate(sc["prior_outcomes"]):
                rec_id = f"rec_eval_{idx}_{s_idx}"
                svc.conversations.add_message(message_id=f"msg_eval_{idx}_{s_idx}", conversation_id=conv_id, customer_id=cust_id, sender_type="ai", content=sol_text)
                svc.issues.create_recommendation(
                    recommendation_id=rec_id, conversation_id=conv_id, issue_id=iss_id, customer_id=cust_id,
                    message_id=f"msg_eval_{idx}_{s_idx}", recommended_action=sol_text, reason="Eval seed",
                    blocked_failed=[], confidence="medium", clarification_required=False, prevented_repeat_failure=False,
                )
                mgr.history_tracker.record_suggested_attempt(
                    customer_id=cust_id, issue_id=iss_id, ticket_id=conv_id, recommendation_id=rec_id,
                    fingerprint_id=prior_analysis.fingerprint.fingerprint_id, proposed_solution=sol_text,
                )
                mgr.history_tracker.update_from_feedback(recommendation_id=rec_id, feedback_outcome=st, customer_statement=f"Outcome {st}")

            # Baseline WITHOUT Resolution DNA: generic first-step recommendation + coarse category match
            baseline_rec = "Clear local application cache" if "desktop app" in sc["query"].lower() else "Reset account password"
            baseline_cat_same = (svc.conversations.list_for_customer(customer_id=cust_id)[0][0]["issue_category"] == "technical_error")
            if sc["expected_recurrence"] and baseline_cat_same:
                without_dna_recurrence_tp += 1
            if not sc["expected_recurrence"] and baseline_cat_same:
                without_dna_false_merges += 1
            if any(k in baseline_rec.lower() for k in sc["forbidden_keywords"]):
                without_dna_repeats += 1

            # Evaluation WITH Resolution DNA:
            t_start = time.perf_counter()
            new_conv = f"conv_eval_q_{idx}"
            new_iss = f"iss_eval_q_{idx}"
            svc.conversations.create_conversation(conversation_id=new_conv, customer_id=cust_id, title=sc["query"], issue_category="technical_error")
            svc.issues.create_issue(issue_id=new_iss, customer_id=cust_id, conversation_id=new_conv, title=sc["query"], category="technical_error")
            dna_res = mgr.analyze_issue_turn(
                customer_id=cust_id, customer_name=f"Eval User {idx}", bank_id=bank_id,
                message=sc["query"], issue_id=new_iss, conversation_id=new_conv, persist=True,
            )
            dna_latencies_ms.append((time.perf_counter() - t_start) * 1000.0)
            detected_rec = dna_res.recurrence.classification in {
                RecurrenceClassification.RECURRING_ISSUE,
                RecurrenceClassification.RESOLVED_ISSUE_RETURNED,
                RecurrenceClassification.UNRESOLVED_EXISTING_ISSUE,
            }
            if sc["expected_recurrence"] and detected_rec:
                with_dna_recurrence_tp += 1
            if not sc["expected_recurrence"] and detected_rec:
                with_dna_false_merges += 1
            if any(k in dna_res.next_best_action.recommended_action.lower() for k in sc["forbidden_keywords"]):
                with_dna_repeats += 1

        self.assertEqual(with_dna_repeats, 0)
        self.assertLess(with_dna_repeats, without_dna_repeats)
        self.assertEqual(with_dna_false_merges, 0)
        self.assertLess(with_dna_false_merges, without_dna_false_merges)
        self.assertEqual(with_dna_recurrence_tp, 2)
        self.assertTrue(all(lat < 500.0 for lat in dna_latencies_ms))
