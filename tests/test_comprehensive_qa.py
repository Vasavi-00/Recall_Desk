"""Comprehensive 20-Area QA, AI Evaluation, Resilience & Security Test Suite for RecallDesk."""

from __future__ import annotations

import asyncio
import json
import sqlite3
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

from app.agents.agent import SupportAgent, _enforce_grounded_claims, _sanitize_customer_message
from app.agents.issue_classifier import detect_intent_and_diagram
from app.api.deps import get_agent, get_database, get_hindsight_client, reset_rate_limiter
from app.core.config import Settings, get_settings
from app.core.exceptions import LLMServiceError
from app.database.connection import DatabaseManager
from app.database.repositories import CustomerRepository
from app.main import create_app
from app.memory.memory import HindsightMemoryClient
from app.realtime.event_bus import get_event_bus
from app.schemas.chat import ChatMessageRequest
from app.services.conversation_service import ConversationService
from app.services.seed_service import seed_initial_accounts


class IsolatedFakeHindsight:
    """Thread/async-safe deterministic Hindsight SDK stub enforcing strict bank isolation."""

    def __init__(self, *, fail_recall: bool = False, fail_health: bool = False):
        self.banks: dict[str, list[dict]] = {}
        self.fail_recall = fail_recall
        self.fail_health = fail_health

    def create_bank(self, bank_id: str, name: str | None = None):
        self.banks.setdefault(bank_id, [])
        return SimpleNamespace(bank_id=bank_id, name=name)

    async def acreate_bank(self, bank_id: str, name: str | None = None):
        return self.create_bank(bank_id=bank_id, name=name)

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

    async def aretain(self, bank_id: str, content: str, metadata: dict | None = None, tags: list | None = None, **kwargs):
        return self.retain(bank_id=bank_id, content=content, metadata=metadata, tags=tags, **kwargs)

    def recall(self, bank_id: str, query: str, **kwargs):
        if self.fail_recall:
            raise RuntimeError("503 Hindsight service unavailable")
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
                    scores=SimpleNamespace(final=0.92),
                )
                for i in items
            ]
        )

    async def arecall(self, bank_id: str, query: str, **kwargs):
        return self.recall(bank_id=bank_id, query=query, **kwargs)

    def reflect(self, bank_id: str, query: str, **kwargs):
        items = self.banks.get(bank_id, [])
        return SimpleNamespace(
            text="Synthesized customer history.",
            structured_output={
                "summary_text": f"Reviewed {len(items)} customer memory records.",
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

    async def areflect(self, bank_id: str, query: str, **kwargs):
        return self.reflect(bank_id=bank_id, query=query, **kwargs)

    async def aget_version(self):
        if self.fail_health:
            raise RuntimeError("Hindsight unreachable")
        return SimpleNamespace(api_version="0.2.0-fake")


def _make_dual_groq_client(payloads: list[dict], *, stream_chunks_per_msg: int = 3):
    """Creates sync + async mocked Groq clients recording prompts for verification."""
    state = {"idx": 0, "prompts": []}

    def _next_json_str(messages):
        state["prompts"].append(messages)
        p = payloads[min(state["idx"], len(payloads) - 1)]
        state["idx"] += 1
        return json.dumps(p)

    def _sync_create(**kwargs):
        raw = _next_json_str(kwargs.get("messages", []))
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=raw))],
            usage=SimpleNamespace(prompt_tokens=90, completion_tokens=45, total_tokens=135),
        )

    async def _async_create(**kwargs):
        raw = _next_json_str(kwargs.get("messages", []))
        if kwargs.get("stream"):
            # Stream JSON body cleanly or <recalldesk_meta> formatted output if custom string provided
            step = max(1, len(raw) // stream_chunks_per_msg)
            parts = [raw[i : i + step] for i in range(0, len(raw), step)]

            async def _gen():
                for idx, part in enumerate(parts):
                    u = (
                        SimpleNamespace(prompt_tokens=90, completion_tokens=45, total_tokens=135)
                        if idx == len(parts) - 1
                        else None
                    )
                    yield SimpleNamespace(
                        choices=[SimpleNamespace(delta=SimpleNamespace(content=part))],
                        usage=u,
                    )

            return _gen()
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=raw))],
            usage=SimpleNamespace(prompt_tokens=90, completion_tokens=45, total_tokens=135),
        )

    sync_client = MagicMock()
    sync_client.chat.completions.create = MagicMock(side_effect=_sync_create)

    async_client = MagicMock()
    async_client.chat.completions.create = MagicMock(side_effect=_async_create)
    return sync_client, async_client, state


class TestComprehensiveQA(unittest.TestCase):
    def setUp(self) -> None:
        reset_rate_limiter()
        self.tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(self.tmpdir.name) / "qa_suite.db"
        self.settings = Settings(
            app_env="test",
            database_url=f"sqlite:///{db_path.as_posix()}",
            groq_api_key="gsk_test_secret_1234567890",
            hindsight_api_key="hs_test_secret_1234567890",
            groq_max_retries=0,
            hindsight_max_retries=0,
            enable_external_research=False,
            jwt_secret_key="qa-suite-jwt-secret-key",
        )
        self.db = DatabaseManager(self.settings)
        self.db.run_migrations()
        seed_initial_accounts(self.db)
        self.sdk = IsolatedFakeHindsight()
        self.memory_client = HindsightMemoryClient(settings=self.settings, client=self.sdk)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def _app_with_agent(self, payloads: list[dict], memory_client: HindsightMemoryClient | None = None):
        sync_g, async_g, state = _make_dual_groq_client(payloads)
        mem = memory_client or self.memory_client
        agent = SupportAgent(
            settings=self.settings,
            memory_client=mem,
            groq_client=sync_g,
            async_groq_client=async_g,
        )
        app = create_app(settings=self.settings)
        app.dependency_overrides[get_database] = lambda: self.db
        app.dependency_overrides[get_hindsight_client] = lambda: mem
        app.dependency_overrides[get_agent] = lambda: agent
        return app, agent, state

    @staticmethod
    def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
        res = client.post("/api/auth/login", json={"email": email, "password": password})
        assert res.status_code == 200, res.text
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    def test_qa_01_03_09_10_conversational_quality_and_no_unwanted_flowcharts(self) -> None:
        """QA-01, QA-03, QA-09, QA-10: Greeting, troubleshooting, natural response evaluation, diagram gating."""
        app, _, state = self._app_with_agent(
            [
                {
                    "customer_message": "Hi Sarah! How can I help you today?",
                    "issue_category": "general_inquiry",
                    "is_troubleshooting": False,
                    "recommended_action": "Ask how we can help",
                    "reason_for_recommendation": "Greeting",
                    "clarification_required": False,
                    "confidence": "high",
                    "suggested_replies": ["Login help", "Billing question"],
                },
                {
                    "customer_message": (
                        "I can help with that. Here is a diagram:\n\n"
                        "```mermaid\nflowchart TD\nA-->B\n```\n\n"
                        "First, let's verify whether clearing cookies in Chrome resolves the error."
                    ),
                    "issue_category": "authentication",
                    "is_troubleshooting": True,
                    "recommended_action": "Clear browser cookies in Chrome and retry login",
                    "reason_for_recommendation": "Corrupted session cookies block login.",
                    "clarification_required": True,
                    "confidence": "high",
                    "suggested_replies": ["Cleared cookies, still fails", "That worked!"],
                },
                {
                    "customer_message": (
                        "Here is the OAuth flow you asked for:\n\n"
                        "```mermaid\nflowchart TD\nApp-->AuthServer\n```"
                    ),
                    "issue_category": "authentication",
                    "is_troubleshooting": False,
                    "recommended_action": "Review the diagram",
                    "reason_for_recommendation": "Explicit diagram request.",
                    "clarification_required": False,
                    "confidence": "high",
                },
            ]
        )
        with TestClient(app) as client:
            headers = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")

            # Greeting check (skips heavy Hindsight recall)
            r1 = client.post("/api/chat/message", headers=headers, json={"message": "Hello!"})
            self.assertEqual(r1.status_code, 200)
            b1 = r1.json()
            self.assertFalse(b1["is_troubleshooting"])
            self.assertLess(len(b1["customer_message"]), 400)
            self.assertEqual(len(self.sdk.banks.get("customer-sarah-lee", [])), 0)

            # Ordinary troubleshooting question MUST NOT emit Mermaid flowchart even if LLM tries
            r2 = client.post(
                "/api/chat/message",
                headers=headers,
                json={"message": "Why am I unable to log in on Windows 11 Chrome?"},
            )
            self.assertEqual(r2.status_code, 200)
            b2 = r2.json()
            self.assertTrue(b2["is_troubleshooting"])
            self.assertNotIn("```mermaid", b2["customer_message"])
            self.assertIn("clearing cookies", b2["customer_message"].lower())
            self.assertEqual(b2["customer_environment"].get("os"), "Windows 11")
            self.assertEqual(b2["customer_environment"].get("browser"), "Chrome")

            # Explicit diagram request SHOULD preserve Mermaid diagram
            r3 = client.post(
                "/api/chat/message",
                headers=headers,
                json={"message": "Please show a Mermaid flowchart of OAuth login."},
            )
            self.assertEqual(r3.status_code, 200)
            self.assertIn("```mermaid", r3.json()["customer_message"])

    def test_qa_02_04_05_06_07_08_multi_session_memory_recurrence_and_outcomes(self) -> None:
        """QA-02, QA-04, QA-05, QA-06, QA-07, QA-08: Multi-session persistence, failed step blocking, temp vs confirmed."""
        app, _, state = self._app_with_agent(
            [
                # Session 1 Turn 1: suggests password reset
                {
                    "customer_message": "Let's start by resetting your account password and checking your inbox.",
                    "issue_category": "authentication",
                    "is_troubleshooting": True,
                    "recommended_action": "Reset your account password",
                    "reason_for_recommendation": "Common authentication check.",
                    "clarification_required": True,
                    "confidence": "high",
                },
                # Session 2 Turn 1: first draft mistakenly repeats password reset -> corrective regen runs!
                {
                    "customer_message": "Try resetting your password again.",
                    "issue_category": "authentication",
                    "is_troubleshooting": True,
                    "recommended_action": "Reset your account password",
                    "reason_for_recommendation": "Repeat draft.",
                    "clarification_required": True,
                    "confidence": "medium",
                },
                # Corrective regeneration replacement:
                {
                    "customer_message": (
                        "Since you confirmed resetting your password didn't solve this, "
                        "let's check an Incognito window without extensions.\n\n```mermaid\nflowchart TD\nX-->Y\n```"
                    ),
                    "issue_category": "authentication",
                    "is_troubleshooting": True,
                    "recommended_action": "Test sign-in in an Incognito window with extensions disabled",
                    "reason_for_recommendation": "Avoid failed password reset.",
                    "clarification_required": True,
                    "confidence": "high",
                },
            ]
        )
        with TestClient(app) as client:
            sarah_headers = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            alex_headers = self._login(client, "alex.morgan@example.com", "RecallDemoUser1!")

            # Session 1
            s1 = client.post(
                "/api/chat/message",
                headers=sarah_headers,
                json={"message": "I cannot log into my account on Windows 11 Chrome."},
            ).json()
            rec1_id = s1["recommendation_id"]

            # Recommendation starts unconfirmed -> NOT counted as resolved
            ov_before = client.get("/api/analytics/workspace-overview?days=30", headers=self._login(client, "admin@recalldesk.ai", "RecallDemoAdmin1!")).json()
            self.assertEqual(ov_before["overview"]["resolved_issues"], 0)

            # Customer confirms password reset FAILED
            fb_fail = client.post(
                "/api/chat/feedback",
                headers=sarah_headers,
                json={
                    "recommendation_id": rec1_id,
                    "outcome": "failed",
                    "customer_statement": "Password reset did not work.",
                },
            )
            self.assertEqual(fb_fail.status_code, 200)
            self.assertEqual(fb_fail.json()["issue_status"], "unresolved")

            # Session 2 (brand new conversation_id) — verifies persistence, recurrence, no repeat, AND sanitization on retry!
            s2 = client.post(
                "/api/chat/message",
                headers=sarah_headers,
                json={"message": "Login still failing today! What next?"},
            ).json()
            self.assertNotEqual(s2["conversation_id"], s1["conversation_id"])
            self.assertTrue(s2["returning_issue_detected"])
            self.assertNotIn("reset your account password", s2["recommended_action"].lower())
            self.assertNotIn("```mermaid", s2["customer_message"])
            self.assertGreaterEqual(len(s2["blocked_failed_solutions"]), 1)

            # Temporary success does NOT resolve issue permanently
            fb_temp = client.post(
                "/api/chat/feedback",
                headers=sarah_headers,
                json={"recommendation_id": s2["recommendation_id"], "outcome": "temporarily_successful"},
            )
            self.assertEqual(fb_temp.status_code, 200)
            self.assertNotEqual(fb_temp.json()["issue_status"], "resolved")

            # Confirmed success marks issue resolved and updates analytics
            fb_ok = client.post(
                "/api/chat/feedback",
                headers=sarah_headers,
                json={"recommendation_id": s2["recommendation_id"], "outcome": "successful"},
            )
            self.assertEqual(fb_ok.status_code, 200)
            self.assertEqual(fb_ok.json()["issue_status"], "resolved")

            # Bank isolation check: Alex's memory bank contains ZERO Sarah data
            alex_mem = client.get("/api/customers/me/memory", headers=alex_headers).json()
            self.assertEqual(alex_mem["confirmed_failures"], [])
            self.assertEqual(self.sdk.banks.get("customer-alex-morgan", []), [])

    def test_qa_11_12_13_hallucination_guard_promises_and_effort_shield(self) -> None:
        """QA-11, QA-12, QA-13: Unexecuted claim rewriting, Promise Ledger overdue, Effort Shield."""
        hallucinated = (
            "I've escalated your ticket #99123 to engineering. "
            "Your ticket #99123 is now marked resolved! "
            "I've issued your refund of $50."
        )
        safe = _sanitize_customer_message(hallucinated, wants_diagram=False)
        self.assertNotIn("marked resolved", safe.lower())
        self.assertNotIn("issued your refund", safe.lower())
        self.assertIn("no automatic escalation has been submitted yet", safe.lower())

        # Unconfirmed promise rejection + overdue transition + Effort Shield priority
        app, _, _ = self._app_with_agent([])
        with TestClient(app) as client:
            sarah_h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            admin_h = self._login(client, "admin@recalldesk.ai", "RecallDemoAdmin1!")

            bad_p = client.post(
                "/api/promises",
                headers=admin_h,
                json={"customer_id": "cust_sarah_lee", "promise_text": "Unconfirmed", "confirmed": False},
            )
            self.assertEqual(bad_p.status_code, 422)

            past_due = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
            ok_p = client.post(
                "/api/promises",
                headers=admin_h,
                json={
                    "customer_id": "cust_sarah_lee",
                    "promise_text": "Inspect auth gateway session TTL",
                    "responsible_team": "Platform Eng",
                    "due_at": past_due,
                    "confirmed": True,
                },
            )
            self.assertEqual(ok_p.status_code, 200)
            twin = client.get("/api/twin/me", headers=sarah_h).json()
            self.assertEqual(twin["pending_promises"][0]["status"], "OVERDUE")
            self.assertGreaterEqual(twin["effort_shield"]["overdue_promises_count"], 1)
            self.assertGreaterEqual(twin["effort_shield"]["frustration_debt_score"], 20.0)

    def test_qa_14_tenant_isolation_and_rbac_security(self) -> None:
        """QA-14: Cross-customer RBAC boundaries across every intelligence and ticket endpoint."""
        app, _, _ = self._app_with_agent(
            [
                {
                    "customer_message": "Checking your billing issue.",
                    "issue_category": "payment",
                    "is_troubleshooting": True,
                    "recommended_action": "Verify card billing ZIP code",
                    "reason_for_recommendation": "Common card decline cause.",
                    "clarification_required": True,
                    "confidence": "high",
                }
            ]
        )
        with TestClient(app) as client:
            sarah_h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            alex_h = self._login(client, "alex.morgan@example.com", "RecallDemoUser1!")

            s_conv = client.post(
                "/api/chat/message", headers=sarah_h, json={"message": "My card failed."}
            ).json()
            conv_id = s_conv["conversation_id"]

            # Alex tries accessing every single Sarah/admin endpoint -> all 403!
            self.assertEqual(client.get(f"/api/conversations/{conv_id}", headers=alex_h).status_code, 403)
            self.assertEqual(client.get("/api/customers/cust_sarah_lee/memory", headers=alex_h).status_code, 403)
            self.assertEqual(client.get("/api/twin/customers/cust_sarah_lee", headers=alex_h).status_code, 403)
            self.assertEqual(client.get("/api/replay/customers/cust_sarah_lee", headers=alex_h).status_code, 403)
            self.assertEqual(
                client.post(
                    "/api/escalations",
                    headers=alex_h,
                    json={"conversation_id": conv_id, "reason": "Unauthorized escalation"},
                ).status_code,
                403,
            )
            self.assertEqual(client.get("/api/collective-intelligence", headers=alex_h).status_code, 403)
            self.assertEqual(client.get("/api/radar", headers=alex_h).status_code, 403)
            self.assertEqual(client.get("/api/analytics/overview", headers=alex_h).status_code, 403)

    def test_qa_15_16_17_streaming_cancellation_reconnect_and_duplicate_prevention(self) -> None:
        """QA-15, QA-16, QA-17: SSE streaming, empty-turn cancellation cleanup, SSE reconnect, idempotency."""
        app, _, state = self._app_with_agent(
            [
                {
                    "customer_message": "Here is step 1 to fix your issue.",
                    "issue_category": "technical_error",
                    "is_troubleshooting": True,
                    "recommended_action": "Restart desktop sync agent",
                    "reason_for_recommendation": "Clears stale lock.",
                    "clarification_required": True,
                    "confidence": "high",
                }
            ]
        )
        with TestClient(app) as client:
            sarah_h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")

            # 1) Streaming request persists + deduplicates when repeated with identical idempotency_key
            idem_key = "qa_idem_stream_001"
            with client.stream(
                "POST",
                "/api/chat/message/stream",
                headers=sarah_h,
                json={"message": "Desktop sync stuck", "idempotency_key": idem_key},
            ) as resp:
                self.assertEqual(resp.status_code, 200)
                body = resp.read().decode("utf-8")

            events = []
            for frame in body.split("\n\n"):
                for line in frame.split("\n"):
                    if line.startswith("data:"):
                        events.append(json.loads(line[5:].strip()))

            ev_types = [e["type"] for e in events]
            self.assertIn("status", ev_types)
            self.assertIn("done", ev_types)
            first_done = next(e["response"] for e in events if e["type"] == "done")
            self.assertEqual(len(state["prompts"]), 1)

            # Duplicate replay with identical idempotency_key via sync endpoint must NOT call Groq or create new rows
            dup = client.post(
                "/api/chat/message",
                headers=sarah_h,
                json={"message": "Desktop sync stuck", "idempotency_key": idem_key},
            )
            self.assertEqual(dup.status_code, 200)
            self.assertEqual(dup.json()["message_id"], first_done["message_id"])
            self.assertEqual(dup.json()["conversation_id"], first_done["conversation_id"])
            self.assertEqual(len(state["prompts"]), 1)

            # Reconnect / recent events endpoint filters strictly to customer
            recent = client.get("/api/events/recent", headers=sarah_h).json()["items"]
            self.assertTrue(any(e["type"] == "message.completed" for e in recent))

        # 2) Direct cancellation simulation leaves ZERO orphan conversations in DB
        async def _cancelled_stream(**kwargs):
            yield {"type": "status", "stage": "thinking", "message": "Checking..."}
            raise asyncio.CancelledError()

        mock_agent = MagicMock()
        mock_agent._memory_client = self.memory_client
        mock_agent.agenerate_stream = MagicMock(side_effect=_cancelled_stream)
        svc = ConversationService(self.db, agent=mock_agent)
        sarah_actor = CustomerRepository(self.db).get_by_bank_id("customer-sarah-lee")
        from app.core.security import AuthenticatedActor

        actor = AuthenticatedActor(
            user_id="usr_sarah_lee",
            email=sarah_actor["email"],
            full_name=sarah_actor["full_name"],
            role="customer",
            customer_id=sarah_actor["id"],
            bank_id=sarah_actor["bank_id"],
        )

        before_cnt = int(self.db.fetch_one("SELECT COUNT(*) AS c FROM conversations")["c"])

        async def _consume():
            async for _ in svc.ahandle_message_stream(actor, ChatMessageRequest(message="Aborted question")):
                pass

        with self.assertRaises(asyncio.CancelledError):
            asyncio.run(_consume())

        after_cnt = int(self.db.fetch_one("SELECT COUNT(*) AS c FROM conversations")["c"])
        self.assertEqual(after_cnt, before_cnt)

    def test_qa_18_19_dashboard_sync_escalation_and_knowledge(self) -> None:
        """QA-18, QA-19: Dashboard telemetry, Handoff DNA join -> AGENT_CONNECTED event sync, Knowledge search."""
        app, _, _ = self._app_with_agent(
            [
                {
                    "customer_message": "Try signing in again after clearing site data.",
                    "issue_category": "authentication",
                    "is_troubleshooting": True,
                    "recommended_action": "Clear site data and retry",
                    "reason_for_recommendation": "Clears broken local token.",
                    "clarification_required": True,
                    "confidence": "high",
                }
            ]
        )
        with TestClient(app) as client:
            sarah_h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            admin_h = self._login(client, "admin@recalldesk.ai", "RecallDemoAdmin1!")

            msg_res = client.post("/api/chat/message", headers=sarah_h, json={"message": "Can't login"}).json()
            conv_id = msg_res["conversation_id"]

            esc = client.post(
                "/api/escalations",
                headers=sarah_h,
                json={"conversation_id": conv_id, "reason": "Need specialist help"},
            )
            self.assertEqual(esc.status_code, 200)
            esc_id = esc.json()["id"]

            joined = client.patch(
                f"/api/escalations/{esc_id}",
                headers=admin_h,
                json={"status": "AGENT_CONNECTED", "agent_name": "Specialist Maya"},
            )
            self.assertEqual(joined.status_code, 200)
            self.assertEqual(joined.json()["status"], "AGENT_CONNECTED")

            events = client.get("/api/events/recent", headers=sarah_h).json()["items"]
            self.assertTrue(any(e["type"] == "agent.connected" for e in events))

            ov = client.get("/api/analytics/workspace-overview?days=7", headers=admin_h).json()
            self.assertEqual(ov["intelligence_summary"]["escalations"]["connected"], 1)
            self.assertGreaterEqual(len(client.get("/api/knowledge?q=OAuth", headers=sarah_h).json()["items"]), 1)

    def test_qa_20_outage_resilience_groq_hindsight_and_db_unavailable(self) -> None:
        """QA-20: Graceful degradation and safe error output when Hindsight, Groq, or DB fails."""
        # 1) Hindsight down: agent still responds, marks memory_available=False, health=degraded
        down_sdk = IsolatedFakeHindsight(fail_recall=True, fail_health=True)
        down_mem = HindsightMemoryClient(settings=self.settings, client=down_sdk)
        app, _, _ = self._app_with_agent(
            [
                {
                    "customer_message": "I can help you troubleshoot that right away.",
                    "issue_category": "technical_error",
                    "is_troubleshooting": True,
                    "recommended_action": "Check network connection",
                    "reason_for_recommendation": "Baseline check while memory unavailable.",
                    "clarification_required": True,
                    "confidence": "medium",
                }
            ],
            memory_client=down_mem,
        )
        with TestClient(app) as client:
            sarah_h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            r = client.post("/api/chat/message", headers=sarah_h, json={"message": "App freezes on export"})
            self.assertEqual(r.status_code, 200)
            self.assertFalse(r.json()["memory_available"])

            health = client.get("/api/health").json()
            self.assertEqual(health["status"], "degraded")

        # 2) Groq down: streaming emits redacted error (secret NEVER leaked) and leaves 0 orphan conversations
        failing_sync = MagicMock()
        failing_sync.chat.completions.create.side_effect = RuntimeError("401 Unauthorized using gsk_test_secret_1234567890")
        failing_async = MagicMock()
        failing_async.chat.completions.create.side_effect = RuntimeError("401 Unauthorized using gsk_test_secret_1234567890")
        broken_agent = SupportAgent(
            settings=self.settings,
            memory_client=self.memory_client,
            groq_client=failing_sync,
            async_groq_client=failing_async,
        )
        app2 = create_app(settings=self.settings)
        app2.dependency_overrides[get_database] = lambda: self.db
        app2.dependency_overrides[get_hindsight_client] = lambda: self.memory_client
        app2.dependency_overrides[get_agent] = lambda: broken_agent

        before_cnt = int(self.db.fetch_one("SELECT COUNT(*) AS c FROM conversations")["c"])
        with TestClient(app2) as client:
            sarah_h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            with client.stream("POST", "/api/chat/message/stream", headers=sarah_h, json={"message": "Help"}) as s_resp:
                text = s_resp.read().decode("utf-8")
            self.assertIn('"type": "error"', text)
            self.assertNotIn("gsk_test_secret_1234567890", text)
        after_cnt = int(self.db.fetch_one("SELECT COUNT(*) AS c FROM conversations")["c"])
        self.assertEqual(after_cnt, before_cnt)

        # 3) Database unavailable: /api/health returns unavailable and protected routes return clean 503 JSON
        broken_db = MagicMock()
        broken_db.health_check.return_value = {"status": "unavailable", "available": False, "backend": "sqlite"}
        broken_db.fetch_one.side_effect = sqlite3.OperationalError("database is locked or unreachable")
        broken_db.fetch_all.side_effect = sqlite3.OperationalError("database is locked or unreachable")
        app3 = create_app(settings=self.settings)
        app3.dependency_overrides[get_database] = lambda: broken_db
        app3.dependency_overrides[get_settings] = lambda: self.settings
        with TestClient(app3, raise_server_exceptions=False) as client:
            h_res = client.get("/api/health").json()
            self.assertEqual(h_res["status"], "unavailable")
            self.assertFalse(h_res["components"]["database"]["available"])

            # Protected route hitting DB fails gracefully with 503 JSON, zero raw traceback
            from app.core.security import create_access_token

            tok = create_access_token(
                user_id="usr_sarah_lee",
                email="sarah.lee@example.com",
                role="customer",
                customer_id="cust_sarah_lee",
                bank_id="customer-sarah-lee",
                settings=self.settings,
            )
            api_res = client.get("/api/conversations", headers={"Authorization": f"Bearer {tok}"})
            self.assertEqual(api_res.status_code, 503)
            self.assertEqual(api_res.json()["error"], "database_unavailable")
            self.assertNotIn("OperationalError", json.dumps(api_res.json()))


if __name__ == "__main__":
    unittest.main()
