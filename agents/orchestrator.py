"""
Orchestrator Agent - Sheria Yangu

Coordinates the four specialist agents:
  1. IntakeAgent    - classify document, extract entities
  2. ResearchAgent  - find relevant Ugandan law via MCP server
  3. AnalysisAgent  - compare the document with the law (reasoning model)
  4. SynthesisAgent - plain-language citizen report

PRIVACY: the pipeline is stateless. The document and every stage's result
live only in local variables of one run; nothing is stored between requests,
and the log lines carry counts and a run id, never document text.
"""

import logging
import uuid
from typing import Optional

from agents.analysis import AnalysisAgent
from agents.intake import IntakeAgent
from agents.research import ResearchAgent
from agents.synthesis import SynthesisAgent
from config import get_api_key

logger = logging.getLogger(__name__)

DISCLAIMER = (
    "Sheria Yangu provides legal information based on Ugandan law, "
    "not legal advice. For advice specific to your situation, consult "
    "a qualified advocate or contact the Uganda Law Society (0414-254848) "
    "or Legal Aid Service Providers Network (LASPNET)."
)

LEGAL_REFERRALS = [
    {
        "name": "Uganda Law Society",
        "phone": "0414-254848",
        "url": "https://www.uls.or.ug",
        "notes": "Can refer you to a qualified advocate.",
    },
    {
        "name": "FIDA Uganda",
        "phone": "0414-530848",
        "url": "https://fidauganda.or.ug",
        "notes": "Free legal aid for women and vulnerable groups.",
    },
    {"name": "LASPNET", "url": "https://www.laspnet.org", "notes": "Network of legal aid providers across Uganda."},
    {
        "name": "Uganda Human Rights Commission",
        "phone": "0800-200-500",
        "url": "https://www.uhrc.ug",
        "notes": "Toll-free. For human rights violations.",
    },
]


class OrchestratorAgent:
    def __init__(self, api_key: Optional[str] = None):
        # api_key is optional so the FastAPI service (env-configured key) and a
        # bring-your-own-key demo (visitor-supplied key, never touches the server's
        # own quota) can share this same orchestrator unmodified.
        self.api_key = api_key or get_api_key()

    async def run(
        self,
        document_text: Optional[str] = None,
        raw_bytes: Optional[bytes] = None,
        mime_type: Optional[str] = None,
    ) -> dict:
        """Run the full pipeline and return the report. Nothing is kept afterwards."""
        # An id for this run only, made here so a request refused before the run
        # starts (no API key, for one) gets none. It marks the run's log lines;
        # no data is stored under it.
        run_id = str(uuid.uuid4())

        intake = IntakeAgent(api_key=self.api_key)
        intake_result = await intake.run(
            document_text=document_text,
            raw_bytes=raw_bytes,
            mime_type=mime_type,
        )
        logger.info("Run %s: intake done", run_id)

        research = ResearchAgent(api_key=self.api_key)
        research_result = await research.run(
            document_type=intake_result["document_type"],
            entities=intake_result["entities"],
        )
        logger.info("Run %s: research done, %d statutes", run_id, len(research_result["statutes"]))

        analysis = AnalysisAgent(api_key=self.api_key)
        analysis_result = await analysis.run(
            # The original document and the knowledge-base statute text, not
            # a model's retyped copy of either.
            document_text=intake_result["document_text"],
            entities=intake_result["entities"],
            statutes=research_result["statutes"],
        )
        logger.info(
            "Run %s: analysis done, %d risks, %d deadlines",
            run_id,
            len(analysis_result["risks"]),
            len(analysis_result["deadlines"]),
        )

        synthesis = SynthesisAgent(api_key=self.api_key)
        synthesis_result = await synthesis.run(
            document_type=intake_result["document_type"],
            entities=intake_result["entities"],
            analysis=analysis_result,
        )
        logger.info("Run %s: complete", run_id)

        return {
            "session_id": run_id,
            "document_type": intake_result["document_type"],
            "summary": synthesis_result["summary"],
            "your_rights": synthesis_result["your_rights"],
            "risks": analysis_result["risks"],
            "deadlines": analysis_result["deadlines"],
            "next_steps": synthesis_result["next_steps"],
            "legal_referrals": LEGAL_REFERRALS,
            "disclaimer": DISCLAIMER,
        }
