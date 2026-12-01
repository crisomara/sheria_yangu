"""Live end-to-end pipeline test against a real LLM provider.

Left out of a plain "pytest" run by the -m "not live" in pytest.ini, so a key
in .env does not make the offline suite call a provider. It runs only when a
developer opts in locally, and still skips itself without GOOGLE_API_KEY:

    GOOGLE_API_KEY=... pytest -m live
"""

import asyncio
import os

import pytest

from agents.orchestrator import OrchestratorAgent
from knowledge.samples import EVICTION_NOTICE

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not os.environ.get("GOOGLE_API_KEY"), reason="GOOGLE_API_KEY not set"),
]


def test_eviction_notice_end_to_end():
    orchestrator = OrchestratorAgent()
    result = asyncio.run(orchestrator.run(document_text=EVICTION_NOTICE))
    for key in ("document_type", "summary", "your_rights", "risks", "deadlines", "next_steps"):
        assert key in result
    assert result["disclaimer"]
