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
from app.agents.researcher import ResearchedResource, ResearchBundle, ResourceResearcher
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


if __name__ == "__main__":
    unittest.main()
