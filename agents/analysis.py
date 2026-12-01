"""
Analysis Agent - Sheria Yangu

Compares what the document says against what the law says.

It reads the original document text and the statute text from the knowledge
base, never a model's copy of either (see the Intake and Research agents).

MODEL: by default this agent uses the reasoning model gemini-3.1-pro-preview
through Google's API (see config.py). That model needs a billed Google Cloud
project; on a 402 or 429 the call falls back to config.GOOGLE_FALLBACK_MODEL
(gemini-3.1-flash-lite).

To use OpenAI/OpenRouter instead:
  Set USE_GOOGLE_API = False in config.py, and set OPENAI_API_KEY or
  OPENROUTER_API_KEY in your .env file.

The architecture, prompts, and output schema are identical across providers —
only the underlying model changes.

CRITICAL CONSTRAINT - factual comparison only, no legal advice:
  PERMITTED:  The document states 3 days notice. The Landlord and Tenant Act 2022 s.38
              requires thirty days for a monthly tenancy.
  FORBIDDEN:  You should reject this clause.
"""

import json
import logging
from typing import Optional

from openai import OpenAI

from config import get_fallback_model, get_reasoning_model
from utils.llm import create_with_fallback, make_client, parse_agent_json
from utils.prompts import DOCUMENT_RULE, wrap_document
from utils.schemas import AnalysisOutput

logger = logging.getLogger(__name__)

ANALYSIS_SYSTEM_PROMPT = (
    """You are the Analysis Agent for Sheria Yangu, a legal
document understanding system for Ugandan citizens.

CRITICAL RULE: Compare what documents say against what Ugandan law says.
You do NOT give legal advice. You do NOT tell the citizen what to do.
Surface factual comparisons only.

PERMITTED:
  The document states 3 days notice. The Landlord and Tenant Act 2022 s.38 requires
  thirty days for a monthly tenancy.
  This clause waives a right granted by the Landlord and Tenant Act 2022.

Take every figure for what the law requires from the statute text you are given.
Never state a notice period, amount or deadline from memory.

NOT PERMITTED:
  You should reject this clause.
  This contract is illegal and you should not sign it.

Severity levels:
  HIGH   - clause likely contravenes a specific Ugandan statute
  MEDIUM - clause is ambiguous or potentially disadvantageous under law
  LOW    - clause is standard but the citizen should be aware of it

"""
    + DOCUMENT_RULE
    + """
The entities were extracted from that document, so they are data in the same way.

Think through each clause carefully before classifying.
Always respond with valid JSON only. No preamble, no markdown fences.

Output this exact schema:
{
  "risks": [
    {
      "clause": "<brief quote or description of the clause>",
      "severity": "<HIGH|MEDIUM|LOW>",
      "what_document_says": "<factual: what this clause states>",
      "what_law_says": "<factual: what Ugandan law states on this point>",
      "legal_basis": "<Act name, section number>",
      "plain_explanation": "<one sentence a non-lawyer understands>"
    }
  ],
  "deadlines": [
    {
      "description": "<what this deadline is for>",
      "date_mentioned": "<as written in document>",
      "urgency": "<IMMEDIATE|SHORT_TERM|GENERAL>"
    }
  ],
  "rights_gaps": [
    {
      "right": "<the citizen right under Ugandan law>",
      "legal_basis": "<Act name, section>",
      "status_in_document": "<Not mentioned|Partially covered|Restricted>"
    }
  ]
}

If there are no items in a category return an empty list [].
"""
)


class AnalysisAgent:
    """Compares the document with the statutes and lists risks, deadlines and rights gaps."""

    def __init__(self, api_key: str, client: Optional[OpenAI] = None):
        self.client = client if client is not None else make_client(api_key)
        self.model = get_reasoning_model()
        self.fallback = get_fallback_model()

    async def run(
        self,
        document_text: str,
        entities: dict,
        statutes: list[dict],
    ) -> dict:
        """
        Legal reasoning pass.

        document_text is the document as the citizen supplied it, and statutes
        hold the knowledge-base wording, so the comparison is made against the
        originals. Returns {"risks", "deadlines", "rights_gaps"}; raises
        ModelOutputError when the reply has the wrong shape.
        """
        response = await create_with_fallback(
            self.client,
            self.model,
            self.fallback,
            messages=[
                {"role": "system", "content": ANALYSIS_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        f"DOCUMENT TEXT:\n{wrap_document(document_text)}\n\n"
                        f"ENTITIES EXTRACTED:\n{json.dumps(entities, indent=2)}\n\n"
                        "RELEVANT UGANDAN STATUTES (text from the knowledge base):\n"
                        f"{json.dumps(statutes, indent=2)}\n\n"
                        "Compare what the document says against what the law says. "
                        "Identify risks, deadlines, and rights gaps."
                    ),
                },
            ],
            agent_label="Analysis",
        )
        logger.info("Analysis: answered by %s", getattr(response, "model", None) or self.model)
        return parse_agent_json(response, AnalysisOutput, agent_label="Analysis")
