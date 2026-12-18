"""Regression tests TEST A..J + Problem 10 diagnostics for AI Intelligence, Memory Accuracy & Live Info."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.agent import SupportAgent
from app.agents.followup_resolver import FollowUpResolver
from app.agents.issue_classifier import extract_reported_failed_attempts
from app.agents.reasoning import TroubleshootingReasoner
from app.agents.researcher import ResearchedResource, ResearchBundle, ResourceResearcher
from app.agents.validator import MemoryAndResponseValidator, ValidatedMemoryBundle
from app.api.deps import get_agent, get_database, get_hindsight_client, reset_rate_limiter
from app.core.config import Settings
from app.database.connection import DatabaseManager
from app.main import create_app
from app.memory.memory import HindsightMemoryClient
from app.services.seed_service import seed_initial_accounts


class ProvenanceFakeHindsight:
    """Deterministic Hindsight stub preserving metadata, tags, and customer bank isolation."""

    def __init__(self, *, fail_recall: bool = False):
        self.banks: dict[str, list[dict]] = {}
        self.fail_recall = fail_recall

    def create_bank(self, bank_id: str, name: str | None = None):
        self.banks.setdefault(bank_id, [])
        return SimpleNamespace(bank_id=bank_id, name=name)

    async def acreate_bank(self, bank_id: str, name: str | None = None):
        return self.create_bank(bank_id=bank_id, name=name)

    def retain(self, bank_id: str, content: str, metadata: dict | None = None, tags: list | None = None, **kwargs):
        self.banks.setdefault(bank_id, []).append(
            {
                "id": f"mem_{len(self.banks[bank_id]) + 1}",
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
                    scores=SimpleNamespace(final=0.93),
                )
                for i in items
            ]
        )

    async def arecall(self, bank_id: str, query: str, **kwargs):
        return self.recall(bank_id=bank_id, query=query, **kwargs)

    def reflect(self, bank_id: str, query: str, **kwargs):
        return SimpleNamespace(text="Synthesized.", structured_output={}, based_on=SimpleNamespace(memories=[]))

    async def areflect(self, bank_id: str, query: str, **kwargs):
        return self.reflect(bank_id=bank_id, query=query, **kwargs)

    async def aget_version(self):
        return SimpleNamespace(api_version="0.2.0-fake")


def _dual_groq(payloads: list[dict]):
    state = {"idx": 0, "prompts": []}

    def _next(messages):
        state["prompts"].append(messages)
        p = payloads[min(state["idx"], len(payloads) - 1)]
        state["idx"] += 1
        return json.dumps(p)

    def _sync(**kwargs):
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=_next(kwargs.get("messages", []))))],
            usage=SimpleNamespace(prompt_tokens=80, completion_tokens=40, total_tokens=120),
        )

    async def _async(**kwargs):
        return _sync(**kwargs)

    sc = MagicMock()
    sc.chat.completions.create = MagicMock(side_effect=_sync)
    ac = MagicMock()
    ac.chat.completions.create = MagicMock(side_effect=_async)
    return sc, ac, state


class TestAIIntelligenceFixes(unittest.TestCase):
    def setUp(self) -> None:
        reset_rate_limiter()
        self.tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(self.tmpdir.name) / "ai_fixes.db"
        self.settings = Settings(
            app_env="test",
            database_url=f"sqlite:///{db_path.as_posix()}",
            groq_api_key="gsk_test_key_1234",
            hindsight_api_key="hs_test_key_1234",
            groq_max_retries=0,
            hindsight_max_retries=0,
            enable_external_research=False,
            jwt_secret_key="ai-fixes-secret-key",
        )
        self.db = DatabaseManager(self.settings)
        self.db.run_migrations()
        seed_initial_accounts(self.db)
        self.sdk = ProvenanceFakeHindsight()
        self.mem = HindsightMemoryClient(settings=self.settings, client=self.sdk)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def _app(self, payloads: list[dict], *, settings: Settings | None = None, researcher: ResourceResearcher | None = None, sdk=None):
        cfg = settings or self.settings
        used_sdk = sdk or self.sdk
        mem = HindsightMemoryClient(settings=cfg, client=used_sdk)
        sc, ac, state = _dual_groq(payloads)
        agent = SupportAgent(
            settings=cfg,
            memory_client=mem,
            researcher=researcher or ResourceResearcher(cfg),
            groq_client=sc,
            async_groq_client=ac,
        )
        app = create_app(settings=cfg)
        app.dependency_overrides[get_database] = lambda: self.db
        app.dependency_overrides[get_hindsight_client] = lambda: mem
        app.dependency_overrides[get_agent] = lambda: agent
        return app, state

    @staticmethod
    def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
        res = client.post("/api/auth/login", json={"email": email, "password": password})
        assert res.status_code == 200, res.text
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    def test_a_unknown_budget_never_invented(self) -> None:
        """TEST A — Unknown budget must never be fabricated (even if raw LLM draft tries)."""
        app, state = self._app(
            [
                {
                    "customer_message": "Based on the budget you mentioned (₹50,000), consider the iPhone SE.",
                    "issue_category": "product",
                    "is_troubleshooting": False,
                    "recommended_action": "Share your budget range",
                    "reason_for_recommendation": "Draft hallucination test",
                    "confidence": "medium",
                },
                {
                    "customer_message": "I don't have a budget on file for you yet—what price range in INR works best so I can recommend suitable iPhone options?",
                    "issue_category": "product",
                    "is_troubleshooting": False,
                    "recommended_action": "Ask customer for preferred budget",
                    "reason_for_recommendation": "Avoid inventing budget",
                    "confidence": "high",
                },
            ]
        )
        with TestClient(app) as client:
            headers = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            res = client.post("/api/chat/message", headers=headers, json={"message": "I want to buy an iPhone. Suggest some options."})
            self.assertEqual(res.status_code, 200)
            msg = res.json()["customer_message"]
            self.assertNotIn("50,000", msg)
            self.assertNotIn("budget you mentioned", msg.lower())
            self.assertEqual(len(state["prompts"]), 2)  # Corrective regeneration triggered

    def test_b_and_j_memory_provenance_budget_retrieval_and_contradiction_update(self) -> None:
        """TEST B & TEST J — Cross-session budget & preference retrieval + contradiction superseding ₹50,000 -> ₹80,000."""
        app, state = self._app(
            [
                {
                    "customer_message": "Got it—I've noted your budget of ₹50,000 and Apple preference.",
                    "issue_category": "product",
                    "is_troubleshooting": False,
                    "recommended_action": "Note customer budget",
                    "reason_for_recommendation": "Explicit statement",
                    "confidence": "high",
                },
                {
                    "customer_message": "Updated! I've noted your new budget of ₹80,000.",
                    "issue_category": "product",
                    "is_troubleshooting": False,
                    "recommended_action": "Update customer budget",
                    "reason_for_recommendation": "Latest explicit budget overrides older value",
                    "confidence": "high",
                },
                # First draft mistakenly cites stale ₹50,000 -> validator must reject and regenerate with ₹80,000!
                {
                    "customer_message": "Based on your ₹50,000 budget, I suggest the older model.",
                    "issue_category": "product",
                    "is_troubleshooting": False,
                    "recommended_action": "Recommend phone",
                    "reason_for_recommendation": "Stale budget draft",
                    "confidence": "medium",
                },
                {
                    "customer_message": "With your updated budget of ₹80,000 and preference for Apple products, here are compatible options.",
                    "issue_category": "product",
                    "is_troubleshooting": False,
                    "recommended_action": "Recommend Apple phones near ₹80,000",
                    "reason_for_recommendation": "Uses latest verified budget & preference",
                    "confidence": "high",
                },
            ]
        )
        with TestClient(app) as client:
            sarah_h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            admin_h = self._login(client, "admin@recalldesk.ai", "RecallDemoAdmin1!")

            # Session 1: ₹50,000 + Apple preference
            r1 = client.post("/api/chat/message", headers=sarah_h, json={"message": "My budget is ₹50,000. I prefer Apple products."})
            self.assertEqual(r1.status_code, 200)

            # Verify Hindsight provenance stored with customer_id & source_conversation_id & explicitly_stated=true
            sarah_bank = self.sdk.banks["customer-sarah-lee"]
            self.assertTrue(any(m["metadata"].get("explicitly_stated") == "true" and m["metadata"].get("source_conversation_id") == r1.json()["conversation_id"] for m in sarah_bank))

            # Update budget in same or new session -> ₹80,000 supersedes ₹50,000
            r2 = client.post("/api/chat/message", headers=sarah_h, json={"message": "My budget has increased to ₹80,000."})
            self.assertEqual(r2.status_code, 200)

            # Session 2 (brand new conversation): Ask as Admin on behalf of Sarah to inspect execution_diagnostics too
            r3 = client.post(
                "/api/chat/message",
                headers=admin_h,
                json={"customer_id": "cust_sarah_lee", "message": "Suggest a phone for me."},
            )
            self.assertEqual(r3.status_code, 200)
            b3 = r3.json()
            self.assertIn("80,000", b3["customer_message"])
            self.assertNotIn("50,000", b3["customer_message"])
            diag = b3["execution_diagnostics"]
            self.assertIsNotNone(diag)
            self.assertEqual(diag["context_summary_passed_to_groq"]["verified_budget"], "₹80,000")
            self.assertGreaterEqual(diag["excluded_outdated_count"], 1)

    def test_c_and_h_followup_resolution_and_ordinal_pronouns(self) -> None:
        """TEST C & TEST H — Follow-up references ('iPhone SE options', 'second option', 'Is it cheaper?', 'Give me its purchase link.')."""
        resolver = FollowUpResolver()
        hist = (
            "CUSTOMER: Suggest Apple phone options.\n"
            "AI: Here are two options:\n"
            "1. **iPhone 16 Pro** — Flagship Pro camera\n"
            "2. **iPhone SE (3rd Gen)** — Compact budget option\n"
        )
        r_ord = resolver.resolve("What about the second option?", conversation_history_text=hist)
        self.assertTrue(r_ord.is_followup)
        self.assertEqual(r_ord.resolved_entity, "iPhone SE (3rd Gen)")
        self.assertIn("iPhone SE (3rd Gen)", r_ord.resolved_search_query)

        hist_after_se = hist + "CUSTOMER: Show me iPhone SE options.\nAI: iPhone SE (3rd Gen) starts around the entry tier."
        r_cheap = resolver.resolve("Is it cheaper?", conversation_history_text=hist_after_se)
        self.assertTrue(r_cheap.is_followup)
        self.assertIn("iPhone SE", r_cheap.resolved_entity)

        r_link = resolver.resolve("Give me its purchase link.", conversation_history_text=hist_after_se)
        self.assertTrue(r_link.is_followup)
        self.assertIn("iPhone SE", r_link.resolved_entity)
        self.assertIn("buy link", r_link.resolved_search_query.lower())

    def test_d_e_i_live_product_search_url_guard_and_no_false_availability(self) -> None:
        """TEST D, TEST E, TEST I — Live HTML search parsing, unverified URL removal, and unannounced/offline guard."""
        # 1) Verify DDG HTML parser ranks official Apple India & Amazon India links + extracts real price
        sample_html = """
        <div class="result">
          <a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.amazon.in%2Fdp%2FB0CHX">Amazon.in: Apple iPhone SE</a>
          <a class="result__snippet">Buy Apple iPhone SE starting ₹49,900. In stock at authorized seller.</a>
        </div>
        <div class="result">
          <a class="result__a" href="https://www.apple.com/in/shop/buy-iphone">Buy iPhone - Apple (India)</a>
          <a class="result__snippet">Official Apple Store India pricing ₹49,900. Add to bag today.</a>
        </div>
        """
        parsed_res = ResourceResearcher._parse_ddg_html(sample_html, "2026-12-17T09:00:00+00:00")
        self.assertEqual(parsed_res[0].authority, "official_manufacturer")
        self.assertEqual(parsed_res[0].url, "https://www.apple.com/in/shop/buy-iphone")
        self.assertIn("₹49,900", parsed_res[0].observed_prices)

        # 2) Mock live researcher returning only Apple India search page while LLM tries to invent a fake URL -> Validator strips fake URL!
        live_settings = self.settings.model_copy(update={"enable_external_research": True})
        fake_researcher = MagicMock()

        async def _aresearch(**kwargs):
            return ResearchBundle(
                query="iPhone 18 Pro India price official store",
                external_attempted=True,
                live_product_verified=True,
                retrieved_at="2026-12-17T09:00:00+00:00",
                sources_checked=["Live Web Search"],
                resources=[
                    ResearchedResource(
                        source="Live Web Search",
                        title="iPhone 18 Pro Rumors & Expected Launch",
                        snippet="iPhone 18 Pro is not yet announced by Apple.",
                        url="https://www.apple.com/in/iphone/",
                        authority="official_manufacturer",
                        availability_signal="unannounced_or_rumored",
                        retrieved_at="2026-12-17T09:00:00+00:00",
                    )
                ],
            )

        fake_researcher.aresearch = MagicMock(side_effect=_aresearch)
        app, state = self._app(
            [
                {
                    "customer_message": (
                        "iPhone 18 Pro is not yet announced. Check the official Apple page: https://www.apple.com/in/iphone/ "
                        "or fake link https://fake-apple-india-order.example/buy"
                    ),
                    "issue_category": "product",
                    "is_troubleshooting": False,
                    "recommended_action": "Check official Apple announcements",
                    "reason_for_recommendation": "Live check showed unannounced status",
                    "confidence": "high",
                }
            ],
            settings=live_settings,
            researcher=fake_researcher,
        )
        with TestClient(app) as client:
            h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            r = client.post("/api/chat/message", headers=h, json={"message": "I want to buy iPhone 18 Pro. Give me the latest price in India and purchase link."})
            self.assertEqual(r.status_code, 200)
            msg = r.json()["customer_message"]
            self.assertIn("https://www.apple.com/in/iphone/", msg)
            self.assertNotIn("fake-apple-india-order.example", msg)

        # 3) TEST E / TEST I when offline (no live resources): claims of ₹ prices get explicit transparency disclaimer
        app_off, _ = self._app(
            [
                {
                    "customer_message": "Current India Price: ₹1,34,900. You can buy it right now.",
                    "issue_category": "product",
                    "is_troubleshooting": False,
                    "recommended_action": "Verify official store stock",
                    "reason_for_recommendation": "Offline test",
                    "confidence": "low",
                }
            ]
        )
        with TestClient(app_off) as client:
            h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            r = client.post("/api/chat/message", headers=h, json={"message": "Can I buy this product right now? Give me price."})
            self.assertEqual(r.status_code, 200)
            self.assertIn("could not be verified", r.json()["customer_message"].lower())

    def test_f_and_g_failed_memory_and_strict_customer_isolation(self) -> None:
        """TEST F & TEST G — Failed Hindsight handled transparently; poisoned cross-customer memory filtered out."""
        # TEST F: Hindsight failure
        failing_sdk = ProvenanceFakeHindsight(fail_recall=True)
        app_fail, state_fail = self._app(
            [
                {
                    "customer_message": "I couldn't load your earlier history right now, so let's start fresh—which device are you using?",
                    "issue_category": "authentication",
                    "is_troubleshooting": True,
                    "recommended_action": "Ask device info",
                    "reason_for_recommendation": "Memory unavailable",
                    "confidence": "medium",
                }
            ],
            sdk=failing_sdk,
        )
        with TestClient(app_fail) as client:
            h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            r = client.post("/api/chat/message", headers=h, json={"message": "Still cannot log in"})
            self.assertEqual(r.status_code, 200)
            self.assertFalse(r.json()["memory_available"])
            prompt_sent = state_fail["prompts"][0][1]["content"]
            self.assertIn("Temporarily unavailable", prompt_sent)

        # TEST G: Poison Sarah's bank with a cross-customer memory belonging to cust_alex_morgan -> MUST be filtered!
        self.sdk.banks.setdefault("customer-sarah-lee", []).append(
            {
                "id": "poison_1",
                "text": "CUSTOMER BUDGET STATED BY CUSTOMER (Alex Morgan): budget=₹99,999",
                "metadata": {"customer_id": "cust_alex_morgan", "category": "customer_identity_preference"},
                "tags": [],
                "timestamp": "2026-12-17T00:00:00+00:00",
            }
        )
        app_iso, state_iso = self._app(
            [
                {
                    "customer_message": "What phone features matter most to you?",
                    "issue_category": "product",
                    "is_troubleshooting": False,
                    "recommended_action": "Ask preferences",
                    "reason_for_recommendation": "No cross-leak",
                    "confidence": "high",
                }
            ]
        )
        with TestClient(app_iso) as client:
            sarah_h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            r = client.post("/api/chat/message", headers=sarah_h, json={"message": "Suggest a phone for me."})
            self.assertEqual(r.status_code, 200)
            prompt_sent = state_iso["prompts"][0][1]["content"]
            self.assertNotIn("99,999", prompt_sent)
            self.assertNotIn("Alex Morgan", prompt_sent)
            # Customer MUST NOT see execution_diagnostics, and gets 403 on admin endpoint
            self.assertIsNone(r.json()["execution_diagnostics"])
            self.assertEqual(client.get("/api/intelligence/execution-diagnostics", headers=sarah_h).status_code, 403)

            # Admin CAN inspect diagnostics endpoint
            admin_h = self._login(client, "admin@recalldesk.ai", "RecallDemoAdmin1!")
            diag_res = client.get("/api/intelligence/execution-diagnostics", headers=admin_h)
            self.assertEqual(diag_res.status_code, 200)
            self.assertGreaterEqual(len(diag_res.json()["items"]), 1)

    def test_k_knowledge_base_retrieval_and_two_conversation_followup_memory(self) -> None:
        """TEST K — Knowledge Base articles are retrieved into prompt & Conversation 2 vague follow-up retrieves Conversation 1 memory."""
        app, state = self._app(
            [
                {
                    "customer_message": "Let's collect your desktop crash logs first before trying Safe Mode.",
                    "issue_category": "technical_error",
                    "is_troubleshooting": True,
                    "recommended_action": "Collect application crash logs from Event Viewer",
                    "reason_for_recommendation": "From Knowledge Base playbook kb_app_crash_diagnostics",
                    "confidence": "high",
                },
                {
                    "customer_message": "Since collecting crash logs didn't resolve the Windows 11 startup crash, please test Safe Mode next and check for custom SSO timeouts.",
                    "issue_category": "technical_error",
                    "is_troubleshooting": True,
                    "recommended_action": "Launch the application in Safe Mode with third-party plugins disabled",
                    "reason_for_recommendation": "Skipped confirmed failed crash log collection and used KB + custom playbook",
                    "confidence": "high",
                },
            ]
        )
        with TestClient(app) as client:
            admin_h = self._login(client, "admin@recalldesk.ai", "RecallDemoAdmin1!")
            sarah_h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")

            # Admin publishes a new Knowledge Base playbook via API
            kb_res = client.post(
                "/api/knowledge",
                headers=admin_h,
                json={
                    "title": "Windows Desktop Startup Freeze After Sync",
                    "category": "technical_error",
                    "product_version": "2.5.0",
                    "summary": "Playbook when desktop app freezes on startup after background sync.",
                    "steps": [
                        "Launch in Safe Mode with --disable-sync flag.",
                        "Inspect sync_state.json for locked cache.",
                    ],
                    "symptom_keywords": ["startup", "crash", "windows", "sync", "freeze"],
                },
            )
            self.assertEqual(kb_res.status_code, 200)
            created_kb_id = kb_res.json()["id"]

            # Conversation 1: Sarah reports issue & confirms failed attempt
            c1 = client.post(
                "/api/chat/message",
                headers=sarah_h,
                json={"message": "My desktop app keeps crashing on startup on Windows 11 after sync."},
            )
            self.assertEqual(c1.status_code, 200)
            c1_data = c1.json()
            self.assertTrue(len(c1_data["knowledge_sources"]) >= 1)
            c1_prompt = state["prompts"][0][1]["content"]
            self.assertIn("<knowledge_base_context>", c1_prompt)
            self.assertIn(created_kb_id, c1_prompt)

            fb = client.post(
                "/api/chat/feedback",
                headers=sarah_h,
                json={
                    "recommendation_id": c1_data["recommendation_id"],
                    "outcome": "failed",
                    "customer_statement": "Collecting crash logs did not fix the startup crash.",
                },
            )
            self.assertEqual(fb.status_code, 200)

            # Conversation 2: Brand new conversation (no conversation_id), vague follow-up without repeating original details
            c2 = client.post(
                "/api/chat/message",
                headers=admin_h,
                json={
                    "customer_id": "cust_sarah_lee",
                    "message": "It is still happening. What should I try next?",
                },
            )
            self.assertEqual(c2.status_code, 200)
            c2_data = c2.json()
            c2_prompt = state["prompts"][1][1]["content"]
            self.assertIn("<previous_chats_continuity>", c2_prompt)
            self.assertIn("crashing on startup on Windows 11", c2_prompt)
            self.assertIn("CONFIRMED FAILED SOLUTIONS TO AVOID REPEATING", c2_prompt)
            self.assertIn("Collect application crash logs from Event Viewer", c2_prompt)
            self.assertIn("<knowledge_base_context>", c2_prompt)
            diag = c2_data["execution_diagnostics"]
            self.assertTrue(diag["knowledge_retrieval_attempted"])
            self.assertGreaterEqual(diag["knowledge_articles_retrieved_count"], 1)
            self.assertGreaterEqual(diag["relevant_memories_retrieved_count"], 1)

    def test_l_advanced_accuracy_guards_and_model_fallback(self) -> None:
        """TEST L — Inline failure extraction/retention, prose zero-repeat guard, redundant OS guard, 429 fallback, and vague follow-up anchoring."""
        # 1) Inline failed attempt extraction
        extracted = extract_reported_failed_attempts(
            "My VPN keeps disconnecting on Windows 11. I already tried restarting my laptop and reinstalling the app, neither worked."
        )
        joined = " | ".join(extracted).lower()
        self.assertIn("restarting", joined)
        self.assertIn("reinstalling", joined)

        # 2) Prose-level confirmed failure detection
        reasoner = TroubleshootingReasoner()
        repeated = reasoner.repeats_confirmed_failure_in_response(
            recommended_action="Inspect VPN MTU configuration",
            customer_message="Please start by restarting your laptop to clear any stuck socket.",
            blocked_failed_solutions=["restarting my laptop"],
        )
        self.assertIsNotNone(repeated)

        # 3) Redundant environment question guard
        val = MemoryAndResponseValidator().validate_response(
            response_text="Could you tell me what OS you are running before we proceed?",
            intent="followup",
            validated_memories=ValidatedMemoryBundle(verified_facts={"os": "Windows 11"}),
            current_message="It is still happening.",
        )
        self.assertTrue(val.needs_regeneration)
        self.assertIn("redundant_environment_question:os", val.issues_detected)

        # 4) Automatic Groq fallback from primary model (429) to groq_fallback_model
        fb_cfg = self.settings.model_copy(
            update={
                "groq_model": "openai/gpt-oss-120b",
                "groq_fallback_model": "openai/gpt-oss-20b",
                "groq_max_retries": 0,
            }
        )
        seen_models: list[str] = []

        def _fallback_sync(**kwargs):
            model = kwargs.get("model", "")
            seen_models.append(model)
            if model == "openai/gpt-oss-120b":
                raise RuntimeError("Error code: 429 - Rate limit reached for model openai/gpt-oss-120b")
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "customer_message": "Next, test IKEv2 over TCP 443 and inspect event ID 20225.",
                                    "issue_category": "technical_error",
                                    "is_troubleshooting": True,
                                    "recommended_action": "Switch VPN tunnel protocol to IKEv2 over TCP 443",
                                    "reason_for_recommendation": "Fallback model diagnostic after primary 429",
                                    "confidence": "high",
                                }
                            )
                        )
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=60, completion_tokens=30, total_tokens=90),
            )

        async def _fallback_async(**kwargs):
            return _fallback_sync(**kwargs)

        fb_sc = MagicMock()
        fb_sc.chat.completions.create = MagicMock(side_effect=_fallback_sync)
        fb_ac = MagicMock()
        fb_ac.chat.completions.create = MagicMock(side_effect=_fallback_async)
        fb_agent = SupportAgent(
            settings=fb_cfg,
            memory_client=self.mem,
            researcher=ResourceResearcher(fb_cfg),
            groq_client=fb_sc,
            async_groq_client=fb_ac,
        )
        fb_res = fb_agent.generate_response_sync(
            bank_id="customer:cust_fallback_check",
            customer_name="Fallback Tester",
            customer_id="cust_fallback_check",
            customer_message="My desktop app throws connection timeout 504.",
        )
        self.assertEqual(seen_models, ["openai/gpt-oss-120b", "openai/gpt-oss-20b"])
        self.assertEqual(fb_res.model, "openai/gpt-oss-20b")
        self.assertEqual(
            fb_res.execution_diagnostics["model_response_generated"]["model"],
            "openai/gpt-oss-20b",
        )

        # 5) End-to-end: inline CONFIRMED_FAILURE persistence + prose zero-repeat regeneration + vague follow-up RECURRING_ISSUE anchoring
        fresh_sdk = ProvenanceFakeHindsight()
        app, state = self._app(
            [
                {
                    "customer_message": "Noted that restarting your laptop and reinstalling didn't fix it. Let's inspect split-tunnel DNS on Windows 11.",
                    "issue_category": "technical_error",
                    "is_troubleshooting": True,
                    "recommended_action": "Inspect split-tunnel DNS settings on Windows 11",
                    "reason_for_recommendation": "Avoided inline failed attempts",
                    "confidence": "high",
                },
                {
                    # Draft accidentally repeats a failed step in prose (even with a different recommended_action)
                    "customer_message": "First try restarting your laptop, then check VPN adapter drivers.",
                    "issue_category": "technical_error",
                    "is_troubleshooting": True,
                    "recommended_action": "Check VPN adapter driver bindings",
                    "reason_for_recommendation": "Should trigger prose zero-repeat guard",
                    "confidence": "medium",
                },
                {
                    "customer_message": "Because restarting your laptop and reinstalling the app already failed on Windows 11, disable IPv6 on the VPN TAP adapter and test MTU 1380.",
                    "issue_category": "technical_error",
                    "is_troubleshooting": True,
                    "recommended_action": "Disable IPv6 on the VPN TAP adapter and set MTU to 1380",
                    "reason_for_recommendation": "Regenerated without repeating confirmed failures",
                    "confidence": "high",
                },
            ],
            sdk=fresh_sdk,
        )
        with TestClient(app) as client:
            sarah_h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            c1 = client.post(
                "/api/chat/message",
                headers=sarah_h,
                json={
                    "message": "My VPN keeps disconnecting on Windows 11. I already tried restarting my laptop and reinstalling the app, neither worked."
                },
            )
            self.assertEqual(c1.status_code, 200)

            bank_items = fresh_sdk.banks.get("customer-sarah-lee", [])
            confirmed_failures = [
                it for it in bank_items
                if (it.get("metadata") or {}).get("category") == "confirmed_failure"
            ]
            self.assertGreaterEqual(len(confirmed_failures), 2)

            # Brand new conversation, vague follow-up
            c2 = client.post(
                "/api/chat/message",
                headers=sarah_h,
                json={"message": "It is still happening. What should I try next?"},
            )
            self.assertEqual(c2.status_code, 200)
            c2_data = c2.json()
            self.assertEqual(len(state["prompts"]), 3)
            self.assertIn("disable IPv6 on the VPN TAP adapter", c2_data["customer_message"])
            self.assertTrue(c2_data["returning_issue_detected"])
            self.assertIn(
                c2_data["resolution_dna"]["recurrence"]["classification"],
                ("UNRESOLVED_EXISTING_ISSUE", "RECURRING_ISSUE"),
            )

    def test_m_diagnostic_strategy_kb_playbooks_and_validation_cleanup(self) -> None:
        """TEST M — Tailored diagnostic_strategy injection, prose em-dash cleanup, redundant channel guard, and seeded KB retrieval."""
        from app.database.repositories import KnowledgeRepository

        # 1) Seeded KB playbooks retrieve accurately on proxy 429 & webhook HMAC queries
        kb = KnowledgeRepository(self.db)
        proxy_hits = kb.retrieve_relevant("Our Nginx reverse proxy throws HTTP 429 and drops session cookies")
        self.assertGreaterEqual(len(proxy_hits), 1)
        self.assertEqual(proxy_hits[0]["id"], "kb_proxy_429_cookies")

        webhook_hits = kb.retrieve_relevant("Webhook HMAC signature mismatch and 504 timeout retries")
        self.assertGreaterEqual(len(webhook_hits), 1)
        self.assertEqual(webhook_hits[0]["id"], "kb_webhook_signature_timeout")

        # 2) Validator cleans prose em dashes while preserving fenced code blocks + catches redundant channel
        val = MemoryAndResponseValidator().validate_response(
            response_text=(
                "The login error occurs because cookies are blocked \u2014 let's fix that now.\n\n"
                "```bash\n# keep \u2014 inside code\necho ok\n```\n\n"
                "Are you using the desktop app or web?"
            ),
            intent="followup",
            validated_memories=ValidatedMemoryBundle(verified_facts={"channel": "desktop app"}),
            current_message="Still failing.",
        )
        self.assertTrue(val.needs_regeneration)
        self.assertIn("redundant_environment_question:channel", val.issues_detected)
        self.assertNotIn("blocked \u2014", val.cleaned_text)
        self.assertIn("# keep \u2014 inside code", val.cleaned_text)

        # 3) Diagnostic strategy is injected into the LLM prompt when 2+ failed attempts exist
        app, state = self._app(
            [
                {
                    "customer_message": "Skipped restart and reinstall. Launch with --disable-sync next.",
                    "issue_category": "technical_error",
                    "is_troubleshooting": True,
                    "recommended_action": "Launch desktop executable with --disable-sync",
                    "reason_for_recommendation": "KB + Layer-2 isolation",
                    "confidence": "high",
                }
            ]
        )
        with TestClient(app) as client:
            sarah_h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            r = client.post(
                "/api/chat/message",
                headers=sarah_h,
                json={
                    "message": "Desktop sync keeps crashing on Windows 11. Already tried restarting and reinstalling, both failed."
                },
            )
            self.assertEqual(r.status_code, 200)
            prompt_txt = state["prompts"][0][1]["content"]
            self.assertIn("DIAGNOSTIC STRATEGY:", prompt_txt)
            self.assertIn("Layer-2 isolation", prompt_txt)
            self.assertIn("kb_desktop_sync_lock", prompt_txt)

    def test_n_definition_example_and_conditional_diagram(self) -> None:
        """TEST N — Explanation/definition intent preserves Mermaid diagrams for workflow explanations without triggering on ordinary troubleshooting."""
        from app.agents.issue_classifier import detect_intent_and_diagram

        # Troubleshooting keeps wants_diagram=False
        i_tr, d_tr = detect_intent_and_diagram("Why am I unable to log in?")
        self.assertEqual(i_tr, "troubleshooting")
        self.assertFalse(d_tr)

        # Pure definition without flow keeps wants_diagram=False unless requested
        i_def, d_def = detect_intent_and_diagram("Define HTTP 429 and give an example")
        self.assertEqual(i_def, "explanation")
        self.assertFalse(d_def)

        # Flow / architecture explanation automatically sets wants_diagram=True
        i_flow, d_flow = detect_intent_and_diagram("What is OAuth2 PKCE and how does the auth flow work?")
        self.assertEqual(i_flow, "explanation")
        self.assertTrue(d_flow)

        app, state = self._app(
            [
                {
                    "customer_message": (
                        "**Definition:** OAuth2 PKCE adds a dynamic secret per login attempt.\n\n"
                        "### Example\n```bash\ncode_verifier=abc123\n```\n\n"
                        "### Visual flow\n```mermaid\nsequenceDiagram\n"
                        "    Client->>Auth: Authorize + code_challenge\n"
                        "    Auth-->>Client: code + token\n```"
                    ),
                    "issue_category": "authentication",
                    "is_troubleshooting": False,
                    "recommended_action": "Use PKCE for public OAuth clients",
                    "reason_for_recommendation": "Explanation with example and flow diagram",
                    "confidence": "high",
                }
            ]
        )
        with TestClient(app) as client:
            sarah_h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            r = client.post(
                "/api/chat/message",
                headers=sarah_h,
                json={"message": "What is OAuth2 PKCE and how does the auth flow work?"},
            )
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertIn("```mermaid", body["customer_message"])
            self.assertIn("DIAGRAM REQUESTED: True", state["prompts"][0][1]["content"])

    def test_o_telugu_tenglish_support_and_voice_transcription(self) -> None:
        """TEST O — Telugu/Tenglish detection, bilingual prompt adaptation, and /api/chat/transcribe Whisper endpoint."""
        import base64
        from app.agents.issue_classifier import detect_response_language, IssueClassifier

        self.assertEqual(detect_response_language("నా లాగిన్ పని చేయడం లేదు"), "telugu")
        self.assertEqual(detect_response_language("Explain OAuth in Telugu"), "telugu")
        self.assertEqual(detect_response_language("Naku login pani cheyatledu, OTP ravatledu"), "tenglish")
        self.assertEqual(detect_response_language("Please check my OAuth settings"), "english")

        cls_te = IssueClassifier().classify("నా యాప్ క్రాష్ అవుతుంది, లాగిన్ కావడం లేదు")
        self.assertEqual(cls_te.detected_language, "telugu")
        self.assertIn(cls_te.category.value, ("authentication", "technical_error"))

        app, state = self._app(
            [
                {
                    "customer_message": "మీరు లాగిన్ చేయలేకపోవడానికి కారణం సెషన్ కుకీ (Session Cookie) బ్లాక్ అవ్వడం కావచ్చు.",
                    "issue_category": "authentication",
                    "is_troubleshooting": True,
                    "recommended_action": "Incognito విండోలో లాగిన్ టెస్ట్ చేయండి",
                    "reason_for_recommendation": "Bilingual Telugu support verification",
                    "confidence": "high",
                }
            ]
        )

        # Attach mock Whisper transcription handler on AsyncGroq
        agent = app.dependency_overrides[get_agent]()

        async def _mock_transcribe(**kwargs):
            self.assertEqual(kwargs.get("language"), "te")
            self.assertEqual(kwargs.get("model"), "whisper-large-v3-turbo")
            return SimpleNamespace(text="నా లాగిన్ పని చేయడం లేదు")

        agent._get_async_groq().audio.transcriptions.create = MagicMock(side_effect=_mock_transcribe)

        with TestClient(app) as client:
            sarah_h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            r = client.post(
                "/api/chat/message",
                headers=sarah_h,
                json={"message": "నా లాగిన్ పని చేయడం లేదు"},
            )
            self.assertEqual(r.status_code, 200)
            self.assertIn("language=telugu", state["prompts"][0][1]["content"])

            sample_b64 = base64.b64encode(b"fake-webm-audio-payload").decode("ascii")
            tr = client.post(
                "/api/chat/transcribe",
                headers=sarah_h,
                json={"audio_base64": sample_b64, "mime_type": "audio/webm", "language": "te-IN"},
            )
            self.assertEqual(tr.status_code, 200)
            tr_data = tr.json()
            self.assertEqual(tr_data["text"], "నా లాగిన్ పని చేయడం లేదు")
            self.assertEqual(tr_data["language"], "te")

    def test_p_telugu_unicode_kb_autonomous_learning_and_lookup(self) -> None:
        """TEST P — Universal Telugu/Tenglish comprehension, Unicode KB retrieval, and autonomous KB learning."""
        from app.agents.issue_classifier import (
            IssueClassifier,
            detect_response_language,
            extract_bilingual_search_terms,
            extract_reported_failed_attempts,
        )
        from app.agents.orchestrator import IntentToolRouter
        from app.database.repositories import KnowledgeRepository, _tokenize_kb
        from app.services.seed_service import seed_initial_accounts

        # 1) Universal Tenglish suffix & Telugu Unicode comprehension
        self.assertEqual(detect_response_language("App crash avtundi, sync sarigga avvatledu"), "tenglish")
        self.assertEqual(detect_response_language("విండోస్ 11 లో నా యాప్ క్రాష్ అవుతుంది"), "telugu")

        cls_pay = IssueClassifier().classify("నా కార్డు నుండి రెండు సార్లు డబ్బులు కట్ అయ్యాయి, రీఫండ్ ఎలా వస్తుంది?")
        self.assertEqual(cls_pay.category.value, "payment")
        self.assertEqual(cls_pay.detected_language, "telugu")
        self.assertIn("refund", cls_pay.english_search_terms)
        self.assertIn("payment", cls_pay.english_search_terms)

        # Telugu & Tenglish reported failed-attempt extraction
        failed_te = extract_reported_failed_attempts("రీస్టార్ట్ చేశాను కానీ పని చేయట్లేదు")
        self.assertTrue(any("రీస్టార్ట్" in f for f in failed_te))
        failed_tg = extract_reported_failed_attempts("cache clear chesanu kani work avvaledu")
        self.assertTrue(any("cache clear" in f.lower() for f in failed_tg))
        self.assertIn("వెబ్‌హుక్", _tokenize_kb("వెబ్‌హుక్ HMAC signature"))

        # 2) Bilingual KB retrieval: purely Telugu query matches seeded English KB articles
        kb = KnowledgeRepository(self.db)
        te_kb_hits = kb.retrieve_relevant(
            "విండోస్ 11 లో సింక్ తర్వాత క్రాష్ అవుతుంది, రీస్టార్ట్ చేశాను",
            issue_category="technical_error",
            limit=3,
        )
        self.assertGreaterEqual(len(te_kb_hits), 1)
        self.assertTrue(any("sync" in h["title"].lower() for h in te_kb_hits))

        # 3) Router enables autonomous external knowledge lookup for general/troubleshooting/explanation queries
        router = IntentToolRouter()
        self.assertTrue(router.route(intent="explanation", is_technical=False).use_external_search)
        self.assertTrue(router.route(intent="troubleshooting", is_technical=False).use_external_search)

        # 4) Autonomous self-learning: verified successful resolution -> auto-saved to KB -> retrieved in Telugu
        app, state = self._app(
            [
                {
                    "customer_message": "Disable VPN split-tunneling for `auth.recalldesk.app` and flush DNS (`ipconfig /flushdns`).",
                    "issue_category": "technical_error",
                    "is_troubleshooting": True,
                    "recommended_action": "Exclude auth.recalldesk.app from VPN split-tunneling and flush DNS",
                    "reason_for_recommendation": "VPN DNS hijack blocks OAuth callback",
                    "confidence": "high",
                },
                {
                    "customer_message": "మీ వీపీఎన్ (VPN) సెట్టింగ్స్ లో auth.recalldesk.app మినహాయించి DNS ఫ్లష్ చేయండి.",
                    "issue_category": "technical_error",
                    "is_troubleshooting": True,
                    "recommended_action": "VPN split-tunneling మినహాయించి DNS flush చేయండి",
                    "reason_for_recommendation": "Matches learned KB article",
                    "confidence": "high",
                },
            ]
        )
        with TestClient(app) as client:
            sarah_h = self._login(client, "sarah.lee@example.com", "RecallDemoUser1!")
            c1 = client.post(
                "/api/chat/message",
                headers=sarah_h,
                json={"message": "SSO callback hangs after connecting corporate VPN split-tunnel"},
            )
            self.assertEqual(c1.status_code, 200)
            rec_id = c1.json()["recommendation_id"]

            fb = client.post(
                "/api/chat/feedback",
                headers=sarah_h,
                json={
                    "recommendation_id": rec_id,
                    "outcome": "successful",
                    "customer_statement": "Excluding auth domain from VPN split-tunnel fixed SSO immediately!",
                },
            )
            self.assertEqual(fb.status_code, 200)

            # Verify KB automatically learned a Verified Resolution article
            kb_list = client.get("/api/knowledge?q=VPN", headers=sarah_h)
            self.assertEqual(kb_list.status_code, 200)
            learned = kb_list.json()["items"]
            self.assertTrue(any("vpn" in a["title"].lower() and a["verified_count"] >= 1 for a in learned))

            # Verify a follow-up query matches the newly auto-learned KB article inside prompt context
            c2 = client.post(
                "/api/chat/message",
                headers=sarah_h,
                json={"message": "VPN కనెక్ట్ చేశాక SSO సమస్య వస్తుంది"},
            )
            self.assertEqual(c2.status_code, 200)
            self.assertGreaterEqual(len(c2.json()["knowledge_sources"]), 1)
            self.assertIn("VPN", state["prompts"][1][1]["content"])

            # Verify reinforcement updates existing learned article rather than duplicating
            kb_repo = KnowledgeRepository(self.db)
            before_count = len(kb_repo.list_articles(q="VPN"))
            reinforced = kb_repo.learn_from_resolution(
                title="SSO callback hangs after connecting corporate VPN split-tunnel",
                category="technical_error",
                summary="Confirmed again by enterprise team",
                steps=["Exclude auth.recalldesk.app from VPN split-tunneling"],
                symptom_keywords=["vpn", "sso"],
                increment_verified=True,
            )
            self.assertIsNotNone(reinforced)
            self.assertGreaterEqual(reinforced["verified_count"], 2)
            self.assertEqual(len(kb_repo.list_articles(q="VPN")), before_count)

            # 5) Deeper Telugu/Tenglish comprehension: budget, brand, detail pref, bilingual playbooks & prompt exemplars
            from app.agents.prompts import SYSTEM_PROMPT
            cls_pref = IssueClassifier().classify("నా బడ్జెట్ ₹80,000, నాకు యాపిల్ ఐఫోన్ కావాలి వివరంగా చెప్పండి")
            self.assertEqual(cls_pref.detected_language, "telugu")
            self.assertEqual(cls_pref.explicit_customer_facts.get("budget"), "₹80,000")
            self.assertEqual(cls_pref.explicit_customer_facts.get("brand_preference"), "Apple")
            self.assertEqual(cls_pref.detail_preference, "detailed")

            cls_short = IssueClassifier().classify("క్లుప్తంగా చెప్పు: నా యూపీఐ పేమెంట్ పెండింగ్ లో ఉంది")
            self.assertEqual(cls_short.detail_preference, "concise")
            upi_hits = kb_repo.retrieve_relevant(
                "నా యూపీఐ పేమెంట్ పెండింగ్ లో ఉంది, రీఫండ్ ఎప్పుడు వస్తుంది?",
                issue_category="payment",
                limit=3,
            )
            self.assertTrue(any("upi" in h["title"].lower() or "refund" in h["title"].lower() for h in upi_hits))
            cors_hits = kb_repo.retrieve_relevant(
                "బ్రౌజర్ లో కార్స్ ప్రీఫ్లైట్ ఎర్రర్ వస్తుంది",
                issue_category="technical_error",
                limit=3,
            )
            self.assertTrue(any("cors" in h["title"].lower() for h in cors_hits))
            self.assertIn("EXEMPLAR D", SYSTEM_PROMPT)
            self.assertIn("EXEMPLAR E", SYSTEM_PROMPT)

            # 6) Confirm UI composer removed manual TE/EN options and EN/తెలుగు placeholder
            root = Path(__file__).resolve().parents[1]
            voice_jsx = (root / "frontend" / "src" / "components" / "ui" / "VoiceInputButton.jsx").read_text(encoding="utf-8")
            workspace_jsx = (root / "frontend" / "src" / "components" / "SupportWorkspace.jsx").read_text(encoding="utf-8")
            self.assertNotIn("voice-lang-switch", voice_jsx)
            self.assertNotIn("SPEECH_LANGS", voice_jsx)
            self.assertIn('placeholder="Describe your issue or ask your support agent..."', workspace_jsx)


if __name__ == "__main__":
    unittest.main()
