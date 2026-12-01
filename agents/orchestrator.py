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

import copy
import logging
import uuid
from contextlib import closing
from typing import Optional

from agents.analysis import AnalysisAgent
from agents.intake import IntakeAgent
from agents.research import ResearchAgent
from agents.synthesis import SynthesisAgent
from config import get_api_key
from utils.llm import make_client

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
    """Runs the four agents in turn on one document and builds the citizen report."""

    def __init__(self, api_key: Optional[str] = None):
        # api_key is optional so the FastAPI service (env-configured key) and a
        # bring-your-own-key demo (visitor-supplied key, never touches the server's
        # own quota) can share this same orchestrator unmodified. Without one,
        # config.get_api_key() raises ConfigurationError.
        self.api_key = api_key or get_api_key()

    async def run(
        self,
        document_text: Optional[str] = None,
        raw_bytes: Optional[bytes] = None,
        mime_type: Optional[str] = None,
    ) -> dict:
        """
        Run the full pipeline and return the report. Nothing is kept afterwards.

        Raises UnreadableDocumentError or DocumentTooLongError before any model
        call, ModelOutputError when a reply has the wrong shape, and
        openai.APIError when the provider refuses a call.
        """
        # An id for this run only, made here so a request refused before the run
        # starts (no API key, for one) gets none. It marks the run's log lines;
        # no data is stored under it.
        run_id = str(uuid.uuid4())

        # One client for the four agents, with explicit limits, closed at the end.
        with closing(make_client(self.api_key)) as client:
            intake = await IntakeAgent(self.api_key, client).run(
                document_text=document_text, raw_bytes=raw_bytes, mime_type=mime_type
            )
            logger.info("Run %s: intake done", run_id)

            research = await ResearchAgent(self.api_key, client).run(
                document_type=intake["document_type"], entities=intake["entities"]
            )
            logger.info("Run %s: research done, %d statutes", run_id, len(research["statutes"]))

            # The original document and the knowledge-base statute text, not a
            # model's retyped copy of either.
            analysis = await AnalysisAgent(self.api_key, client).run(
                document_text=intake["document_text"], entities=intake["entities"], statutes=research["statutes"]
            )
            logger.info(
                "Run %s: analysis done, %d risks, %d deadlines",
                run_id,
                len(analysis["risks"]),
                len(analysis["deadlines"]),
            )

            synthesis = await SynthesisAgent(self.api_key, client).run(
                document_type=intake["document_type"], entities=intake["entities"], analysis=analysis
            )
            logger.info("Run %s: complete", run_id)

        return _build_report(run_id, intake, analysis, synthesis)


def _build_report(run_id: str, intake: dict, analysis: dict, synthesis: dict) -> dict:
    """The report the API and the demo show, put together from the stages' results."""
    return {
        "session_id": run_id,
        "document_type": intake["document_type"],
        "summary": synthesis["summary"],
        "your_rights": synthesis["your_rights"],
        "risks": analysis["risks"],
        "deadlines": analysis["deadlines"],
        "next_steps": synthesis["next_steps"],
        # A copy, so a caller that edits its report cannot change the next one.
        "legal_referrals": copy.deepcopy(LEGAL_REFERRALS),
        "disclaimer": DISCLAIMER,
    }
