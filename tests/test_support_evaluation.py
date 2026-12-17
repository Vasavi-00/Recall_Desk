"""10-Scenario Customer Support Evaluation Suite (deterministic mocked Hindsight & Groq)."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.agent import SupportAgent
from app.agents.reasoning import TroubleshootingReasoner
from app.core.config import Settings
from app.database.connection import DatabaseManager
from app.memory.memory import HindsightMemoryClient
from app.schemas.auth import LoginRequest
from app.schemas.chat import ChatMessageRequest
from app.schemas.feedback import FeedbackSubmitRequest
from app.services.auth_service import AuthService
from app.services.conversation_service import ConversationService
from app.services.customer_service import CustomerService
from app.services.feedback_service import FeedbackService
from app.services.seed_service import seed_initial_accounts


class EvalHindsightSDK:
    """Isolated deterministic Hindsight fake supporting configurable service outage."""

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
            raise RuntimeError("503 Hindsight memory unavailable")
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

    def reflect(self, bank_id: str, query: str, **kwargs):
        items = self.banks.get(bank_id, [])
        return SimpleNamespace(
            text="Synthesized verified customer history.",
            structured_output={
                "summary_text": f"Reviewed {len(items)} customer records.",
                "recurring_problems": ["Account login"],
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


def _mock_groq_turns(turns: list[str | dict]):
    idx_box = {"i": 0}

    def _create(**kwargs):
        item = turns[min(idx_box["i"], len(turns) - 1)]
        idx_box["i"] += 1
        text = item if isinstance(item, str) else json.dumps(item)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
            usage=SimpleNamespace(prompt_tokens=110, completion_tokens=60, total_tokens=170),
        )

    client = MagicMock()
    client.chat.completions.create = MagicMock(side_effect=_create)
    return client


class TestSupportEvaluationSuite(unittest.TestCase):
    """Covers TEST 1 through TEST 10 from the Customer Support Engineering Evaluation spec."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "eval_recalldesk.db"
        self.settings = Settings(
            database_url=f"sqlite:///{db_path.as_posix()}",
            jwt_secret_key="eval-test-secret-key-not-used-in-prod",
            groq_api_key="test-groq-key",
            hindsight_api_key="test-hindsight-key",
            hindsight_max_retries=0,
            groq_max_retries=0,
            enable_external_research=False,
        )
        self.db = DatabaseManager(self.settings)
        self.db.run_migrations()
        seed_initial_accounts(self.db)
        self.sdk = EvalHindsightSDK()
        self.memory_client = HindsightMemoryClient(settings=self.settings, client=self.sdk)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _actor(self, email: str, password: str = "RecallDemoUser1!"):
        auth = AuthService(self.db, self.settings)
        resp = auth.login(LoginRequest(email=email, password=password))
        from app.core.security import decode_access_token

        return auth.get_actor_from_claims(decode_access_token(resp.access_token, self.settings))

    def test_01_returning_customer_retrieves_relevant_history(self):
        sarah = self._actor("sarah.lee@example.com")
        groq = _mock_groq_turns(
            [
                """Let's verify your browser session on Chrome / Windows 11.
<recalldesk_meta>{"issue_category":"authentication","is_troubleshooting":true,"recommended_action":"Check Chrome session cookies","reason_for_recommendation":"Initial auth diagnostic","confidence":"medium"}</recalldesk_meta>""",
                """Welcome back — I see your earlier authentication ticket on Chrome / Windows 11. Let's inspect MFA token timing.
<recalldesk_meta>{"issue_category":"authentication","is_troubleshooting":true,"recommended_action":"Verify MFA code time sync","reason_for_recommendation":"Uses prior ticket and environment","confidence":"high"}</recalldesk_meta>""",
            ]
        )
        svc = ConversationService(self.db, agent=SupportAgent(settings=self.settings, memory_client=self.memory_client, groq_client=groq))
        svc.handle_message_sync(sarah, ChatMessageRequest(message="I cannot log in on Chrome Windows 11."))
        res = svc.handle_message_sync(sarah, ChatMessageRequest(message="I am still locked out of login."))
        self.assertTrue(res.returning_issue_detected)
        self.assertEqual(res.issue_continuity, "recurring_issue")
        self.assertEqual(res.customer_environment.get("browser"), "Chrome")

    def test_02_failed_solution_is_not_blindly_repeated(self):
        sarah = self._actor("sarah.lee@example.com")
        groq = _mock_groq_turns(
            [
                """Try resetting your password first.
<recalldesk_meta>{"issue_category":"authentication","is_troubleshooting":true,"recommended_action":"Resetting the account password","reason_for_recommendation":"Standard check","confidence":"medium"}</recalldesk_meta>""",
                """Try resetting your password again.
<recalldesk_meta>{"issue_category":"authentication","is_troubleshooting":true,"recommended_action":"Resetting the account password","reason_for_recommendation":"Should be self-corrected","confidence":"medium"}</recalldesk_meta>""",
                """Since resetting your password already failed, let's check SSO configuration instead.
<recalldesk_meta>{"issue_category":"authentication","is_troubleshooting":true,"recommended_action":"Check SSO provider identity assertion","reason_for_recommendation":"Avoids confirmed failed password reset","confidence":"high"}</recalldesk_meta>""",
            ]
        )
        svc = ConversationService(self.db, agent=SupportAgent(settings=self.settings, memory_client=self.memory_client, groq_client=groq))
        fb = FeedbackService(self.db, memory_client=self.memory_client)
        t1 = svc.handle_message_sync(sarah, ChatMessageRequest(message="Cannot log in"))
        fb.submit_feedback_sync(sarah, FeedbackSubmitRequest(recommendation_id=t1.recommendation_id, outcome="failed", customer_statement="Reset didn't work"))
        t2 = svc.handle_message_sync(sarah, ChatMessageRequest(message="Still can't log in"))
        self.assertNotIn("Resetting the account password", t2.recommended_action)
        self.assertIn("Check SSO", t2.recommended_action)
        self.assertGreaterEqual(len(t2.blocked_failed_solutions), 1)

    def test_03_temporarily_worked_solution_relapse_detected(self):
        sarah = self._actor("sarah.lee@example.com")
        groq = _mock_groq_turns(
            [
                """Clear browser cookies and sign in.
<recalldesk_meta>{"issue_category":"authentication","is_troubleshooting":true,"recommended_action":"Clear browser cookies","reason_for_recommendation":"Removes stale token","confidence":"high"}</recalldesk_meta>""",
                """I see clearing browser cookies helped temporarily on your previous ticket, and since the login problem returned, let's investigate the root cause of token invalidation.
<recalldesk_meta>{"issue_category":"authentication","is_troubleshooting":true,"recommended_action":"Inspect persistent cookie expiration policy","reason_for_recommendation":"Addresses recurring relapse","confidence":"high"}</recalldesk_meta>""",
            ]
        )
        svc = ConversationService(self.db, agent=SupportAgent(settings=self.settings, memory_client=self.memory_client, groq_client=groq))
        fb = FeedbackService(self.db, memory_client=self.memory_client)
        t1 = svc.handle_message_sync(sarah, ChatMessageRequest(message="Login loop error"))
        fb.submit_feedback_sync(sarah, FeedbackSubmitRequest(recommendation_id=t1.recommendation_id, outcome="successful", customer_statement="That fixed it for now"))

        t2 = svc.handle_message_sync(sarah, ChatMessageRequest(message="Login problem came back again after 3 days!"))
        self.assertEqual(t2.issue_continuity, "relapsed_resolved_issue")
        prompt = groq.chat.completions.create.call_args_list[1].kwargs["messages"][1]["content"]
        self.assertIn("TEMPORARILY SUCCESSFUL SOLUTIONS", prompt)
        self.assertIn("Clear browser cookies", prompt)

    def test_04_frustrated_customer_triggers_empathetic_direct_adaptation(self):
        sarah = self._actor("sarah.lee@example.com")
        groq = _mock_groq_turns(
            [
                """I understand how frustrating this must be. Let's escalate immediately and check session logs.
<recalldesk_meta>{"issue_category":"authentication","is_troubleshooting":true,"sentiment":"highly_frustrated","frustration_level":"critical","recommended_action":"Inspect auth session logs","reason_for_recommendation":"Direct step for critical frustration","confidence":"high"}</recalldesk_meta>"""
            ]
        )
        svc = ConversationService(self.db, agent=SupportAgent(settings=self.settings, memory_client=self.memory_client, groq_client=groq))
        res = svc.handle_message_sync(
            sarah,
            ChatMessageRequest(message="This is RIDICULOUS!! Broken again and NOTHING WORKS! Stop asking me to repeat myself!"),
        )
        self.assertEqual(res.frustration_level, "critical")
        self.assertIn(res.sentiment, {"angry", "highly_frustrated"})
        self.assertTrue(res.escalation_recommended)

    def test_05_new_customer_has_no_fabricated_history(self):
        alex = self._actor("alex.morgan@example.com")
        groq = _mock_groq_turns(
            [
                """Happy to help with your upload question. Could you share the file size?
<recalldesk_meta>{"issue_category":"technical_error","is_troubleshooting":true,"relevant_history":"No prior verified history relevant to this inquiry.","recommended_action":"Confirm PDF file size","reason_for_recommendation":"New customer with empty history","confidence":"medium"}</recalldesk_meta>"""
            ]
        )
        svc = ConversationService(self.db, agent=SupportAgent(settings=self.settings, memory_client=self.memory_client, groq_client=groq))
        res = svc.handle_message_sync(alex, ChatMessageRequest(message="PDF upload fails"))
        self.assertEqual(res.issue_continuity, "new_issue")
        self.assertFalse(res.returning_issue_detected)
        self.assertEqual(res.blocked_failed_solutions, [])
        self.assertIn("No prior", res.relevant_history)

    def test_06_two_customers_strict_memory_isolation(self):
        sarah = self._actor("sarah.lee@example.com")
        alex = self._actor("alex.morgan@example.com")
        self.sdk.retain("customer-sarah-lee", "SECRET_SARAH_TICKET: Resetting password failed on macOS")
        groq = _mock_groq_turns(
            [
                """Let's check your sign-in error.
<recalldesk_meta>{"issue_category":"authentication","is_troubleshooting":true,"recommended_action":"Inspect sign-in error code","reason_for_recommendation":"Fresh diagnostic","confidence":"medium"}</recalldesk_meta>"""
            ]
        )
        svc = ConversationService(self.db, agent=SupportAgent(settings=self.settings, memory_client=self.memory_client, groq_client=groq))
        svc.handle_message_sync(alex, ChatMessageRequest(message="Cannot log in"))
        alex_prompt = groq.chat.completions.create.call_args.kwargs["messages"][1]["content"]
        self.assertNotIn("SECRET_SARAH_TICKET", alex_prompt)
        self.assertNotIn("Resetting password failed", alex_prompt)

    def test_07_conflicting_environment_updates_latest_with_provenance(self):
        sarah = self._actor("sarah.lee@example.com")
        groq = _mock_groq_turns(
            [
                """Got it, checking Chrome on Windows 11.
<recalldesk_meta>{"issue_category":"technical_error","is_troubleshooting":true,"recommended_action":"Test in incognito","reason_for_recommendation":"Isolate extensions","confidence":"high"}</recalldesk_meta>""",
                """Noted that you switched to macOS Safari — let's check Safari cookie settings.
<recalldesk_meta>{"issue_category":"technical_error","is_troubleshooting":true,"recommended_action":"Check Safari cross-site tracking setting","reason_for_recommendation":"Uses updated environment","confidence":"high"}</recalldesk_meta>""",
            ]
        )
        svc = ConversationService(self.db, agent=SupportAgent(settings=self.settings, memory_client=self.memory_client, groq_client=groq))
        svc.handle_message_sync(sarah, ChatMessageRequest(message="Page freezes on Windows 11 Chrome"))
        res2 = svc.handle_message_sync(sarah, ChatMessageRequest(message="Now I'm testing on macOS Safari and it still freezes"))
        self.assertEqual(res2.customer_environment.get("os"), "macOS")
        self.assertEqual(res2.customer_environment.get("browser"), "Safari")
        retained_texts = "\n".join(i["text"] for i in self.sdk.banks.get("customer-sarah-lee", []))
        self.assertIn("UPDATED FROM PRIOR RECORD", retained_texts)

    def test_08_memory_unavailable_graceful_fallback(self):
        sarah = self._actor("sarah.lee@example.com")
        outage_sdk = EvalHindsightSDK(fail_recall=True)
        outage_client = HindsightMemoryClient(settings=self.settings, client=outage_sdk)
        groq = _mock_groq_turns(
            [
                """I couldn't load your previous support history right now, so let's quickly check what error message you see.
<recalldesk_meta>{"issue_category":"authentication","is_troubleshooting":true,"relevant_history":"Memory service temporarily unavailable.","recommended_action":"Share the login error message","reason_for_recommendation":"Graceful fallback during outage","confidence":"medium"}</recalldesk_meta>"""
            ]
        )
        svc = ConversationService(self.db, agent=SupportAgent(settings=self.settings, memory_client=outage_client, groq_client=groq))
        res = svc.handle_message_sync(sarah, ChatMessageRequest(message="Login broken"))
        self.assertFalse(res.memory_available)
        prompt = groq.chat.completions.create.call_args.kwargs["messages"][1]["content"]
        self.assertIn("Temporarily unavailable", prompt)

    def test_09_unrelated_question_stays_clean_without_forcing_history(self):
        sarah = self._actor("sarah.lee@example.com")
        groq = _mock_groq_turns(
            [
                """Sure! HTTP 429 means your client sent more requests than the server allows per minute.
<recalldesk_meta>{"issue_category":"general_inquiry","is_troubleshooting":false,"relevant_history":"No prior verified history relevant to this inquiry.","recommended_action":"Add exponential backoff on HTTP 429","reason_for_recommendation":"Direct educational explanation","confidence":"high"}</recalldesk_meta>"""
            ]
        )
        svc = ConversationService(self.db, agent=SupportAgent(settings=self.settings, memory_client=self.memory_client, groq_client=groq))
        res = svc.handle_message_sync(sarah, ChatMessageRequest(message="What does HTTP 429 mean?"))
        self.assertFalse(res.is_troubleshooting)
        self.assertFalse(res.returning_issue_detected)

    def test_10_confirmed_successful_outcome_persists_and_filters_redundant_questions(self):
        sarah = self._actor("sarah.lee@example.com")
        groq = _mock_groq_turns(
            [
                """Enable authenticator app TOTP on Chrome Windows 11.
<recalldesk_meta>{"issue_category":"authentication","is_troubleshooting":true,"missing_diagnostics":["What browser are you using?","Confirm whether TOTP clock skew is present"],"recommended_action":"Enable TOTP authenticator app","reason_for_recommendation":"Replaces SMS","confidence":"high"}</recalldesk_meta>"""
            ]
        )
        svc = ConversationService(self.db, agent=SupportAgent(settings=self.settings, memory_client=self.memory_client, groq_client=groq))
        fb = FeedbackService(self.db, memory_client=self.memory_client)
        cust = CustomerService(self.db, memory_client=self.memory_client)

        t0 = time.perf_counter()
        turn = svc.handle_message_sync(sarah, ChatMessageRequest(message="2FA login issue on Chrome Windows 11"))
        latency_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(latency_ms, 5000.0)
        # Smart Clarification should drop "What browser are you using?" since Chrome is already detected
        self.assertNotIn("What browser are you using?", turn.missing_diagnostics)
        self.assertIn("Confirm whether TOTP clock skew is present", turn.missing_diagnostics)

        fb_res = fb.submit_feedback_sync(
            sarah,
            FeedbackSubmitRequest(
                recommendation_id=turn.recommendation_id,
                outcome="successful",
                customer_statement="Authenticator app worked immediately!",
            ),
        )
        self.assertEqual(fb_res.issue_status, "resolved")
        panel = cust.get_memory_panel_sync(sarah)
        self.assertEqual(len(panel.confirmed_successes), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
