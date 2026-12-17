"""Milestone 3 tests for Auth, Security, Feedback, Analytics, FastAPI routes, and End-to-End Sarah Lee workflow."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from pydantic import ValidationError as PydanticValidationError

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.agent import SupportAgent
from app.api.deps import get_current_actor, require_admin
from app.core.config import Settings
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    DuplicateError,
    MemoryUnavailableError,
    NotFoundError,
    RateLimitError,
)
from app.core.security import (
    SlidingWindowRateLimiter,
    create_access_token,
    decode_access_token,
)
from app.database.connection import DatabaseManager
from app.main import create_app
from app.memory.memory import HindsightMemoryClient
from app.schemas.analytics import UpdateWorkspaceSettingsRequest
from app.schemas.auth import ChangePasswordRequest, LoginRequest, RegisterRequest
from app.schemas.chat import ChatMessageRequest
from app.schemas.customer import CreateCustomerRequest, UpdateCustomerRequest, UpdatePreferencesRequest
from app.schemas.feedback import FeedbackSubmitRequest
from app.services.analytics_service import AnalyticsService
from app.services.auth_service import AuthService
from app.services.conversation_service import ConversationService
from app.services.customer_service import CustomerService
from app.services.feedback_service import FeedbackService
from app.services.seed_service import seed_initial_accounts
from app.services.settings_service import SettingsService


class InMemoryHindsightSDK:
    """Deterministic in-memory fake of Hindsight SDK preserving per-bank isolation."""

    def __init__(self, fail_retain: bool = False):
        self.banks: dict[str, list[dict]] = {}
        self.fail_retain = fail_retain

    def create_bank(self, bank_id: str, name: str | None = None):
        self.banks.setdefault(bank_id, [])
        return SimpleNamespace(bank_id=bank_id, name=name)

    def retain(self, bank_id: str, content: str, metadata: dict | None = None, tags: list | None = None, **kwargs):
        if self.fail_retain:
            raise RuntimeError("Hindsight write failed")
        self.banks.setdefault(bank_id, []).append(
            {
                "id": f"mem-{len(self.banks[bank_id]) + 1}",
                "text": content,
                "metadata": metadata or {},
                "tags": tags or [],
                "timestamp": kwargs.get("timestamp"),
            }
        )
        return SimpleNamespace(success=True, items_count=1)

    def recall(self, bank_id: str, query: str, **kwargs):
        items = self.banks.get(bank_id, [])
        results = [
            SimpleNamespace(
                id=item["id"],
                text=item["text"],
                metadata=item["metadata"],
                tags=item["tags"],
                mentioned_at=item["timestamp"],
                occurred_start=None,
                scores=SimpleNamespace(final=0.9),
            )
            for item in items
        ]
        return SimpleNamespace(results=results)

    def reflect(self, bank_id: str, query: str, **kwargs):
        items = self.banks.get(bank_id, [])
        failures = [i["text"] for i in items if i["metadata"].get("outcome_status") == "failed"]
        return SimpleNamespace(
            text=f"Summary of {len(items)} records for {bank_id}.",
            structured_output={
                "summary_text": f"Synthesized {len(items)} memories ({len(failures)} confirmed failures).",
                "recurring_problems": ["Account login"],
                "attempted_solutions": failures,
                "confirmed_failures": failures,
                "confirmed_successes": [],
                "unresolved_issues": ["Account login"] if failures else [],
                "customer_preferences": [],
                "patterns": [],
                "missing_information": [],
            },
            based_on=SimpleNamespace(memories=[SimpleNamespace(id=i["id"]) for i in items]),
        )


def _mock_groq_sequence(responses: list[dict]):
    call_idx = {"i": 0}

    def _create(**kwargs):
        idx = min(call_idx["i"], len(responses) - 1)
        call_idx["i"] += 1
        payload = responses[idx]
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))],
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=50, total_tokens=150),
        )

    client = MagicMock()
    client.chat.completions.create = MagicMock(side_effect=_create)
    return client


class TestBackendAndE2E(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "test_recalldesk.db"
        self.settings = Settings(
            database_url=f"sqlite:///{db_path.as_posix()}",
            jwt_secret_key="unit-test-jwt-secret-key-do-not-use-in-prod",
            groq_api_key="test-groq-key-99999",
            hindsight_api_key="test-hindsight-key-99999",
            hindsight_max_retries=0,
            groq_max_retries=0,
            enable_external_research=False,
        )
        self.db = DatabaseManager(self.settings)
        self.db.run_migrations()
        seed_initial_accounts(self.db)
        self.sdk = InMemoryHindsightSDK()
        self.memory_client = HindsightMemoryClient(settings=self.settings, client=self.sdk)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _login_actor(self, email: str, password: str):
        auth = AuthService(self.db, self.settings)
        resp = auth.login(LoginRequest(email=email, password=password))
        claims = decode_access_token(resp.access_token, self.settings)
        return resp, auth.get_actor_from_claims(claims)

    def test_fastapi_app_registers_all_expected_routes(self):
        app = create_app(self.settings)
        schema = app.openapi()
        paths = set(schema["paths"].keys())
        expected = {
            "/api/auth/register",
            "/api/auth/login",
            "/api/auth/account",
            "/api/auth/change-password",
            "/api/chat/message",
            "/api/chat/message/stream",
            "/api/chat/feedback",
            "/api/conversations",
            "/api/conversations/{conversation_id}",
            "/api/customers",
            "/api/customers/me",
            "/api/customers/me/memory",
            "/api/customers/me/preferences",
            "/api/customers/me/data",
            "/api/customers/{customer_id}",
            "/api/customers/{customer_id}/archive",
            "/api/customers/{customer_id}/memory",
            "/api/analytics/overview",
            "/api/analytics/issues",
            "/api/analytics/workspace-overview",
            "/api/intelligence/overview",
            "/api/settings",
            "/api/health",
        }
        self.assertTrue(expected.issubset(paths))

    def test_auth_security_token_isolation_and_rate_limiting(self):
        auth = AuthService(self.db, self.settings)

        # Registration creates isolated customer and preserves bank convention
        reg = auth.register(
            RegisterRequest(
                full_name="Jordan Blake",
                email="jordan@example.com",
                password="StrongPassword1!",
            )
        )
        self.assertEqual(reg.user.bank_id, "customer-jordan-blake")

        # Duplicate registration rejected
        with self.assertRaises(DuplicateError):
            auth.register(
                RegisterRequest(
                    full_name="Jordan Blake",
                    email="jordan@example.com",
                    password="StrongPassword1!",
                )
            )

        # Invalid password rejected
        with self.assertRaises(AuthenticationError):
            auth.login(LoginRequest(email="jordan@example.com", password="WrongPassword!"))

        # Expired / tampered tokens rejected
        expired_token = create_access_token(
            user_id=reg.user.user_id,
            email=reg.user.email,
            role="customer",
            customer_id=reg.user.customer_id,
            bank_id=reg.user.bank_id,
            settings=self.settings,
            expires_in_minutes=-5,
        )
        with self.assertRaises(AuthenticationError):
            decode_access_token(expired_token, self.settings)
        with self.assertRaises(AuthenticationError):
            decode_access_token(reg.access_token + "tamper", self.settings)

        # Missing credentials rejected by dependency
        with self.assertRaises(AuthenticationError):
            get_current_actor(credentials=None, db=self.db, settings=self.settings)

        # Non-admin rejected from admin-only dependency
        _, sarah_actor = self._login_actor("sarah.lee@example.com", "RecallDemoUser1!")
        self.assertEqual(sarah_actor.bank_id, "customer-sarah-lee")
        with self.assertRaises(AuthorizationError):
            require_admin(sarah_actor)

        # Rate limiter blocks burst above limit
        limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60)
        limiter.check("client-1")
        limiter.check("client-1")
        with self.assertRaises(RateLimitError):
            limiter.check("client-1")

    def test_cross_customer_isolation_conversations_and_feedback(self):
        _, sarah = self._login_actor("sarah.lee@example.com", "RecallDemoUser1!")
        _, alex = self._login_actor("alex.morgan@example.com", "RecallDemoUser1!")

        groq = _mock_groq_sequence(
            [
                {
                    "customer_message": "Please try resetting your password.",
                    "issue_category": "authentication",
                    "relevant_history": "None",
                    "recommended_action": "Resetting the account password",
                    "reason_for_recommendation": "Standard first step.",
                    "clarification_required": False,
                    "confidence": "medium",
                }
            ]
        )
        agent = SupportAgent(settings=self.settings, memory_client=self.memory_client, groq_client=groq)
        conv_service = ConversationService(self.db, agent=agent)
        fb_service = FeedbackService(self.db, memory_client=self.memory_client)

        turn = conv_service.handle_message_sync(sarah, ChatMessageRequest(message="I cannot log in"))

        # Alex cannot read Sarah's conversation
        with self.assertRaises(AuthorizationError):
            conv_service.get_conversation_detail(alex, turn.conversation_id)

        # Alex's conversation list does not include Sarah's conversation
        alex_list = conv_service.list_conversations(alex)
        self.assertEqual(alex_list.total, 0)

        # Alex cannot submit feedback for Sarah's recommendation
        with self.assertRaises(AuthorizationError):
            fb_service.submit_feedback_sync(
                alex,
                FeedbackSubmitRequest(
                    recommendation_id=turn.recommendation_id,
                    outcome="failed",
                    customer_statement="Trying to spoof feedback",
                ),
            )

        # Sarah's memory bank is isolated from Alex's
        self.assertIn("customer-sarah-lee", self.sdk.banks)
        self.assertNotIn("customer-alex-morgan", self.sdk.banks)

    def test_feedback_validation_duplicates_and_memory_failure(self):
        _, sarah = self._login_actor("sarah.lee@example.com", "RecallDemoUser1!")
        groq = _mock_groq_sequence(
            [
                {
                    "customer_message": "Try clearing your browser cache.",
                    "issue_category": "authentication",
                    "relevant_history": "None",
                    "recommended_action": "Clear browser cache",
                    "reason_for_recommendation": "Clears stale tokens.",
                    "clarification_required": False,
                    "confidence": "medium",
                }
            ]
        )
        agent = SupportAgent(settings=self.settings, memory_client=self.memory_client, groq_client=groq)
        conv_service = ConversationService(self.db, agent=agent)
        turn = conv_service.handle_message_sync(sarah, ChatMessageRequest(message="Login loop error"))

        # Invalid outcome rejected by Pydantic
        with self.assertRaises(PydanticValidationError):
            FeedbackSubmitRequest(recommendation_id=turn.recommendation_id, outcome="invalid_state")  # type: ignore

        fb_service = FeedbackService(self.db, memory_client=self.memory_client)

        # Unknown recommendation raises NotFoundError
        with self.assertRaises(NotFoundError):
            fb_service.submit_feedback_sync(
                sarah,
                FeedbackSubmitRequest(recommendation_id="rec_missing", outcome="failed"),
            )

        # Attempted does NOT mark issue resolved
        fb_attempt = fb_service.submit_feedback_sync(
            sarah,
            FeedbackSubmitRequest(
                recommendation_id=turn.recommendation_id,
                outcome="attempted",
                customer_statement="Trying it right now.",
                idempotency_key="idem-1",
            ),
        )
        self.assertEqual(fb_attempt.issue_status, "in_progress")
        self.assertFalse(fb_attempt.duplicate_ignored)

        # Duplicate idempotency_key is ignored cleanly
        fb_dup = fb_service.submit_feedback_sync(
            sarah,
            FeedbackSubmitRequest(
                recommendation_id=turn.recommendation_id,
                outcome="attempted",
                idempotency_key="idem-1",
            ),
        )
        self.assertTrue(fb_dup.duplicate_ignored)

        # Memory write failure raises MemoryUnavailableError instead of reporting silent success
        failing_sdk = InMemoryHindsightSDK(fail_retain=True)
        failing_client = HindsightMemoryClient(settings=self.settings, client=failing_sdk)
        failing_fb_service = FeedbackService(self.db, memory_client=failing_client)
        with self.assertRaises(MemoryUnavailableError):
            failing_fb_service.submit_feedback_sync(
                sarah,
                FeedbackSubmitRequest(
                    recommendation_id=turn.recommendation_id,
                    outcome="failed",
                    customer_statement="Still failing.",
                ),
            )

    def test_end_to_end_sarah_lee_cross_session_workflow_and_analytics(self):
        _, sarah = self._login_actor("sarah.lee@example.com", "RecallDemoUser1!")
        _, admin = self._login_actor("admin@recalldesk.ai", "RecallDemoAdmin1!")

        # Initial analytics: no issues yet -> resolution & success rates must be None (never fabricated!)
        analytics = AnalyticsService(self.db)
        empty_overview = analytics.get_overview()
        self.assertEqual(empty_overview.total_issues, 0)
        self.assertIsNone(empty_overview.issue_resolution_rate_pct)
        self.assertIsNone(empty_overview.average_resolution_time_minutes)

        # Step 1-4: Sarah reports login issue; AI suggests password reset as unconfirmed recommendation
        groq = _mock_groq_sequence(
            [
                {
                    "customer_message": "I understand you're unable to log in. Let's start by resetting your account password and let me know if that lets you sign in.",
                    "issue_category": "authentication",
                    "relevant_history": "No prior verified history relevant to this issue.",
                    "recommended_action": "Resetting the account password",
                    "reason_for_recommendation": "First-line check for credential mismatch.",
                    "clarification_required": False,
                    "confidence": "medium",
                },
                {
                    "customer_message": "Since you already confirmed that resetting your password did not resolve the login problem, let's avoid repeating that step. Please check if the login screen displays a specific error message or 2FA prompt.",
                    "issue_category": "authentication",
                    "relevant_history": "Customer confirmed password reset failed.",
                    "recommended_action": "Check the exact error message or 2FA prompt on the login screen",
                    "reason_for_recommendation": "Avoids confirmed failed password reset and isolates auth lock/MFA causes.",
                    "clarification_required": True,
                    "confidence": "high",
                },
            ]
        )

        agent = SupportAgent(settings=self.settings, memory_client=self.memory_client, groq_client=groq)
        conv_service = ConversationService(self.db, agent=agent)
        fb_service = FeedbackService(self.db, memory_client=self.memory_client)
        cust_service = CustomerService(self.db, memory_client=self.memory_client)

        turn1 = conv_service.handle_message_sync(
            sarah,
            ChatMessageRequest(message="I am unable to log into my account."),
        )
        self.assertEqual(turn1.recommended_action, "Resetting the account password")

        # Verify recommendation is stored as unconfirmed ai_suggested (NOT confirmed)
        rec1 = self.db.fetch_one("SELECT * FROM recommendations WHERE id = ?", (turn1.recommendation_id,))
        self.assertEqual(rec1["status"], "ai_suggested")

        # Step 5-6: Sarah reports she tried password reset and it failed
        fb1 = fb_service.submit_feedback_sync(
            sarah,
            FeedbackSubmitRequest(
                recommendation_id=turn1.recommendation_id,
                outcome="failed",
                customer_statement="I reset my password, but I still cannot log in.",
            ),
        )
        self.assertEqual(fb1.issue_status, "unresolved")

        # Verify verified_outcomes row and Hindsight memory record both exist
        vo_rows = self.db.fetch_all("SELECT * FROM verified_outcomes WHERE customer_id = ?", (sarah.customer_id,))
        self.assertEqual(len(vo_rows), 1)
        self.assertEqual(vo_rows[0]["outcome_status"], "failed")
        self.assertEqual(vo_rows[0]["solution_text"], "Resetting the account password")

        # Step 7-10: Sarah starts a brand new conversation
        turn2 = conv_service.handle_message_sync(
            sarah,
            ChatMessageRequest(message="I still cannot log into my account today. What should I try next?"),
        )
        self.assertNotEqual(turn2.conversation_id, turn1.conversation_id)
        self.assertIn("Resetting the account password", turn2.blocked_failed_solutions)
        self.assertIsNone(turn2.repeated_failure_warning)
        self.assertNotIn("reset", turn2.recommended_action.lower())

        # Sarah tries the alternative step and confirms it worked!
        fb2 = fb_service.submit_feedback_sync(
            sarah,
            FeedbackSubmitRequest(
                recommendation_id=turn2.recommendation_id,
                outcome="successful",
                customer_statement="Found it was an expired 2FA code; synced time and logged in!",
            ),
        )
        self.assertEqual(fb2.issue_status, "resolved")

        # Verify customer memory panel & preferences & analytics
        panel = cust_service.get_memory_panel_sync(sarah, include_reflection=True)
        self.assertTrue(panel.memory_available)
        self.assertEqual(len(panel.confirmed_failures), 1)
        self.assertEqual(len(panel.confirmed_successes), 1)
        self.assertIsNotNone(panel.reflection)

        updated_profile = cust_service.update_preferences(
            sarah,
            UpdatePreferencesRequest(preferences={"timezone": "UTC"}, constraints=["No SMS codes"]),
        )
        self.assertEqual(updated_profile.preferences["timezone"], "UTC")

        overview = analytics.get_overview()
        self.assertEqual(overview.total_conversations, 2)
        self.assertEqual(overview.total_issues, 2)
        self.assertEqual(overview.resolved_issues, 1)
        self.assertEqual(overview.unresolved_issues, 1)
        self.assertEqual(overview.issue_resolution_rate_pct, 50.0)
        self.assertEqual(overview.confirmed_failed_recommendations, 1)
        self.assertEqual(overview.confirmed_successful_recommendations, 1)
        self.assertEqual(overview.repeated_failed_recommendations_prevented, 1)
        self.assertEqual(overview.total_tokens_used, 300)

        issues_breakdown = analytics.get_issue_breakdown()
        self.assertEqual(issues_breakdown.most_frequent_categories[0].category, "authentication")
        self.assertEqual(issues_breakdown.repeat_customers[0].customer_name, "Sarah Lee")

        # Verify conversation search, category filtering, and customer data deletion workflow
        auth_convs = conv_service.list_conversations(sarah, search="account", issue_category="authentication")
        self.assertEqual(auth_convs.total, 2)
        login_phrase_convs = conv_service.list_conversations(sarah, search="log into")
        self.assertEqual(login_phrase_convs.total, 2)
        payment_convs = conv_service.list_conversations(sarah, issue_category="payment")
        self.assertEqual(payment_convs.total, 0)

        deleted = cust_service.delete_my_history(sarah)
        self.assertTrue(deleted["deleted"])
        self.assertEqual(deleted["counts"]["conversations"], 2)
        self.assertEqual(conv_service.list_conversations(sarah).total, 0)

    def test_customer_management_timeline_settings_and_intelligence(self):
        _, sarah = self._login_actor("sarah.lee@example.com", "RecallDemoUser1!")
        _, alex = self._login_actor("alex.morgan@example.com", "RecallDemoUser1!")
        _, admin = self._login_actor("admin@recalldesk.ai", "RecallDemoAdmin1!")

        cust_service = CustomerService(self.db, memory_client=self.memory_client)

        # Customer cannot list all customers or read another customer's memory by ID
        with self.assertRaises(AuthorizationError):
            cust_service.list_customers(sarah)
        with self.assertRaises(AuthorizationError):
            cust_service.get_memory_panel_sync(alex, customer_id=sarah.customer_id)

        # Admin can list, create, edit, and archive customers
        listed = cust_service.list_customers(admin, status="active")
        self.assertGreaterEqual(listed.total, 2)

        created = cust_service.create_customer(
            admin,
            CreateCustomerRequest(
                full_name="Maya Lin",
                email="maya.lin@example.com",
                tier="enterprise",
                constraints=["Email only"],
            ),
        )
        self.assertEqual(created.bank_id, "customer-maya-lin")
        updated = cust_service.update_customer_by_id(
            admin,
            created.customer_id,
            UpdateCustomerRequest(tier="pro", constraints=["Email only", "No phone calls"]),
        )
        self.assertEqual(updated.tier, "pro")
        archived = cust_service.set_customer_archived(admin, created.customer_id, True)
        self.assertTrue(archived.is_archived)

        # Admin can inspect Intelligence Center & Settings
        analytics = AnalyticsService(self.db, settings=self.settings)
        intel = analytics.get_intelligence_center_data(hindsight_health={"status": "healthy", "available": True})
        self.assertEqual(intel["model_config"]["model"], self.settings.groq_model)

        settings_svc = SettingsService(self.db, settings=self.settings)
        with self.assertRaises(AuthorizationError):
            settings_svc.update_workspace_settings(sarah, UpdateWorkspaceSettingsRequest(workspace_name="Hacked"))
        ws = settings_svc.update_workspace_settings(admin, UpdateWorkspaceSettingsRequest(workspace_name="RecallDesk SaaS"))
        self.assertEqual(ws.workspace_name, "RecallDesk SaaS")

        # Password change workflow
        auth = AuthService(self.db, self.settings)
        auth.change_password(sarah, ChangePasswordRequest(current_password="RecallDemoUser1!", new_password="NewPassword99!"))
        with self.assertRaises(AuthenticationError):
            auth.login(LoginRequest(email="sarah.lee@example.com", password="RecallDemoUser1!"))
        auth.login(LoginRequest(email="sarah.lee@example.com", password="NewPassword99!"))

    def test_cross_chat_thinking_passes_previous_conversations_into_new_session(self):
        _, sarah = self._login_actor("sarah.lee@example.com", "RecallDemoUser1!")
        groq = _mock_groq_sequence(
            [
                {
                    "customer_message": "First, let's check your API webhook secret.",
                    "issue_category": "technical_error",
                    "is_troubleshooting": True,
                    "relevant_history": "None",
                    "recommended_action": "Verify webhook signing secret",
                    "reason_for_recommendation": "Common mismatch cause.",
                    "clarification_required": False,
                    "confidence": "medium",
                },
                {
                    "customer_message": "Building on your earlier webhook chat, here is a beginner-to-advanced step-by-step guide.",
                    "issue_category": "general_inquiry",
                    "is_troubleshooting": False,
                    "relevant_history": "Previous chat covered webhook signing secrets.",
                    "recommended_action": "Verify HMAC signature step by step",
                    "reason_for_recommendation": "Connects new question to prior chat.",
                    "clarification_required": False,
                    "confidence": "high",
                },
            ]
        )
        agent = SupportAgent(settings=self.settings, memory_client=self.memory_client, groq_client=groq)
        conv_service = ConversationService(self.db, agent=agent)

        conv_service.handle_message_sync(
            sarah,
            ChatMessageRequest(message="My payment webhook fails signature validation with HTTP 401."),
        )
        # Start a brand-new conversation (conversation_id=None)
        conv_service.handle_message_sync(
            sarah,
            ChatMessageRequest(message="Can you explain HMAC signatures step by step from beginner to advanced?"),
        )
        second_prompt = groq.chat.completions.create.call_args_list[1].kwargs["messages"][1]["content"]
        self.assertIn("<previous_chats_continuity>", second_prompt)
        self.assertIn("payment webhook fails signature validation", second_prompt)

    def test_returning_issue_remembers_environment_and_frustration_days_later(self):
        _, sarah = self._login_actor("sarah.lee@example.com", "RecallDemoUser1!")
        groq = _mock_groq_sequence(
            [
                {
                    "customer_message": "Let's check your browser cookie settings on Chrome / Windows 11.",
                    "issue_category": "authentication",
                    "is_troubleshooting": True,
                    "frustration_level": "calm",
                    "relevant_history": "Customer is on Windows 11 using Chrome.",
                    "recommended_action": "Clear site cookies in Chrome",
                    "reason_for_recommendation": "Resolves stale session cookies.",
                    "clarification_required": False,
                    "confidence": "high",
                },
                {
                    "customer_message": "I completely understand how frustrating it is to see this login issue return on Windows 11 Chrome. Since we already know your environment, let's check 2FA token sync.",
                    "issue_category": "authentication",
                    "is_troubleshooting": True,
                    "frustration_level": "critical",
                    "relevant_history": "Returning authentication issue on Windows 11 / Chrome.",
                    "recommended_action": "Verify 2FA time sync",
                    "reason_for_recommendation": "Acknowledges returning ticket and environment.",
                    "clarification_required": False,
                    "confidence": "high",
                },
            ]
        )
        agent = SupportAgent(settings=self.settings, memory_client=self.memory_client, groq_client=groq)
        conv_service = ConversationService(self.db, agent=agent)
        cust_service = CustomerService(self.db, memory_client=self.memory_client)

        turn1 = conv_service.handle_message_sync(
            sarah,
            ChatMessageRequest(message="I cannot log in on Windows 11 using Chrome."),
        )
        self.assertEqual(turn1.customer_environment.get("os"), "Windows 11")
        self.assertEqual(turn1.customer_environment.get("browser"), "Chrome")
        self.assertFalse(turn1.returning_issue_detected)

        # Days later, customer opens a brand-new ticket without repeating OS/browser
        turn2 = conv_service.handle_message_sync(
            sarah,
            ChatMessageRequest(message="The same login problem came back again! This is ridiculous, still not fixed!!"),
        )
        self.assertTrue(turn2.returning_issue_detected)
        self.assertEqual(turn2.frustration_level, "critical")
        self.assertEqual(turn2.customer_environment.get("os"), "Windows 11")
        self.assertEqual(turn2.customer_environment.get("browser"), "Chrome")

        second_prompt = groq.chat.completions.create.call_args_list[1].kwargs["messages"][1]["content"]
        self.assertIn("ISSUE CONTINUITY: recurring_issue (returning=True)", second_prompt)
        self.assertIn("Windows 11", second_prompt)

        # Persisted in customer memory panel preferences for the UI sidebar
        panel = cust_service.get_memory_panel_sync(sarah)
        self.assertEqual(panel.preferences.get("frustration_level"), "critical")
        self.assertEqual(panel.preferences.get("environment", {}).get("os"), "Windows 11")


if __name__ == "__main__":
    unittest.main(verbosity=2)
