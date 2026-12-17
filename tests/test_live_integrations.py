r"""Optional live integration tests for real Hindsight and Groq APIs.

Run manually in PowerShell when network access and real API keys are available:
    $env:RUN_LIVE_TESTS = "1"
    .\venv\Scripts\python.exe -m unittest tests.test_live_integrations -v
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.agent import SupportAgent
from app.core.config import get_settings
from app.memory.memory import HindsightMemoryClient, get_customer_bank_id
from app.memory.retrieval import MemoryRetrievalService


@unittest.skipUnless(os.getenv("RUN_LIVE_TESTS") == "1", "Set RUN_LIVE_TESTS=1 to run live Hindsight and Groq tests")
class TestLiveIntegrations(unittest.TestCase):
    def test_existing_customer_banks_accessible(self):
        settings = get_settings()
        self.assertTrue(settings.hindsight_api_key, "HINDSIGHT_API_KEY must be set")
        client = HindsightMemoryClient(settings=settings)
        retrieval = MemoryRetrievalService(client=client, settings=settings)

        try:
            alex_ctx = retrieval.retrieve_context_sync(
                bank_id=get_customer_bank_id("Alex Morgan"),
                customer_name="Alex Morgan",
                query="PDF upload issues and failed solutions",
            )
            sarah_ctx = retrieval.retrieve_context_sync(
                bank_id=get_customer_bank_id("Sarah Lee"),
                customer_name="Sarah Lee",
                query="Login issues and password reset",
            )
            self.assertTrue(alex_ctx.available)
            self.assertTrue(sarah_ctx.available)
        finally:
            client.close()

    def test_live_groq_generation_without_mutating_existing_banks(self):
        settings = get_settings()
        self.assertTrue(settings.groq_api_key, "GROQ_API_KEY must be set")
        agent = SupportAgent(settings=settings)
        try:
            resp = agent.generate_response_sync(
                bank_id="customer-sarah-lee",
                customer_name="Sarah Lee",
                customer_message="What should I try next to fix my login problem?",
                store_interaction=False,
            )
            self.assertTrue(resp.customer_message)
            self.assertTrue(resp.recommended_action)
        finally:
            agent._memory_client.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
