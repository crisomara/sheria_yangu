"""
Synthesis Agent - Sheria Yangu
Produces the plain-language citizen-facing report.
GUARDRAIL: legal information only, never legal advice.
"""

import json
from typing import Optional

from openai import OpenAI

from config import get_fallback_model, get_standard_model
from utils.llm import create_with_fallback, make_client, parse_agent_json
from utils.prompts import DERIVED_DATA_RULE
from utils.schemas import SynthesisOutput

SYNTHESIS_SYSTEM_PROMPT = (
    """You are the Synthesis Agent for Sheria Yangu, a legal
document understanding system for Ugandan citizens. You write the citizen-facing report.

AUDIENCE: A Ugandan citizen with no legal training. Write clearly and simply.
Use short sentences. Avoid legal jargon. Write in the second person (you, your).

CRITICAL GUARDRAIL - NO LEGAL ADVICE:
You surface information and options. You never tell the citizen what to do.

PERMITTED next steps:
  You have the right to request written reasons for this decision.
  You may seek clarification on any clause before signing.
  You can contact FIDA Uganda for free legal assistance.

NOT PERMITTED next steps:
  You should refuse to sign.
  File a complaint immediately.
  Do not comply with this notice.

"""
    + DERIVED_DATA_RULE
    + """
Phone numbers and links for legal help are added to the report by the system,
so do not write any phone numbers or links yourself.

Always respond with valid JSON only. No preamble, no markdown fences.

Output this exact schema:
{
  "summary": "<2-3 sentences: what this document is and what it means for the citizen>",
  "your_rights": ["<plain-language right with legal source>"],
  "next_steps": ["<factual option or information available to the citizen>"]
}
"""
)


class SynthesisAgent:
    """Writes the plain-language part of the report: summary, rights and options."""

    def __init__(self, api_key: str, client: Optional[OpenAI] = None):
        self.client = client if client is not None else make_client(api_key)
        self.model = get_standard_model()
        self.fallback = get_fallback_model()

    async def run(self, document_type: str, entities: dict, analysis: dict) -> dict:
        """
        Returns {"summary", "your_rights", "next_steps"} written for a citizen
        with no legal training. Raises ModelOutputError when the reply has the
        wrong shape.
        """
        response = await create_with_fallback(
            self.client,
            self.model,
            self.fallback,
            messages=[
                {"role": "system", "content": SYNTHESIS_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        f"Document type: {document_type}\n\n"
                        f"Entities (parties, dates, obligations):\n{json.dumps(entities, indent=2)}\n\n"
                        f"Analysis results (risks, deadlines, rights gaps):\n{json.dumps(analysis, indent=2)}\n\n"
                        "Write the plain-language citizen report."
                    ),
                },
            ],
            agent_label="Synthesis",
        )

        return parse_agent_json(response, SynthesisOutput, agent_label="Synthesis")
