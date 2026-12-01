"""
Research Agent - Sheria Yangu
Retrieves relevant Ugandan statutes via the MCP knowledge base.

The model only chooses: it answers with the ids of the statutes that apply and
one sentence on why. The statutes passed on are then taken from the knowledge
base by id, so the Analysis Agent reads the statute text exactly as it is in
the knowledge base, and an id that was not offered is dropped.
"""

import json
import logging
from typing import Optional

from fastmcp import Client
from openai import OpenAI

from config import get_fallback_model, get_standard_model
from mcp_tools.server import mcp as statute_mcp_server
from utils.llm import create_with_fallback, make_client, parse_agent_json
from utils.prompts import DERIVED_DATA_RULE
from utils.schemas import ResearchOutput

logger = logging.getLogger(__name__)

MAX_STATUTES = 6

RESEARCH_SYSTEM_PROMPT = (
    """You are the Research Agent for Sheria Yangu, a legal
document understanding system for Ugandan citizens.

You have been given a document type, extracted entities, and statute excerpts from
the knowledge base, each with an id. Select which statutes are DIRECTLY relevant to
this document. Do not invent statutes. Only use ids from the list you are given.

For each relevant statute, write ONE sentence explaining why it applies.

"""
    + DERIVED_DATA_RULE
    + """

Always respond with valid JSON only. No preamble, no markdown fences.

Output this exact schema:
{
  "statutes": [
    {
      "id": <the id of the statute, a number from the list>,
      "relevance": "<one sentence: why this applies to this specific document>"
    }
  ]
}

If no statute is relevant, return {"statutes": []}.
Maximum 6 statutes. Prioritise the most directly applicable ones.
"""
)


class ResearchAgent:
    """Picks the statutes that apply to the document from the knowledge base, through the MCP tool."""

    def __init__(self, api_key: str, client: Optional[OpenAI] = None):
        self.client = client if client is not None else make_client(api_key)
        self.model = get_standard_model()
        self.fallback = get_fallback_model()

    async def run(self, document_type: str, entities: dict) -> dict:
        """
        Returns {"statutes": [...]}: each chosen statute's act, section, title
        and text as the knowledge base words them, with the model's one-line
        relevance. Raises ModelOutputError when the reply has the wrong shape.
        """
        candidate_statutes = await self._lookup_statutes_via_mcp(
            document_type=document_type,
            entities=entities,
        )

        if not candidate_statutes:
            return {"statutes": []}

        offered = [
            {key: statute[key] for key in ("id", "act", "section", "title", "text")} for statute in candidate_statutes
        ]
        response = await create_with_fallback(
            self.client,
            self.model,
            self.fallback,
            messages=[
                {"role": "system", "content": RESEARCH_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        f"Document type: {document_type}\n\n"
                        f"Entities extracted:\n{json.dumps(entities, indent=2)}\n\n"
                        f"Available statutes from knowledge base:\n{json.dumps(offered, indent=2)}\n\n"
                        "Select and annotate the relevant statutes."
                    ),
                },
            ],
            agent_label="Research",
        )

        choices = parse_agent_json(response, ResearchOutput, agent_label="Research")["statutes"]
        return {"statutes": _join_to_knowledge_base(choices, candidate_statutes)}

    async def _lookup_statutes_via_mcp(self, document_type: str, entities: dict) -> list[dict]:
        """Calls the lookup_statutes tool on the real MCP server (in-process transport)."""
        context_terms = entities.get("obligations", []) + entities.get("parties", [])
        context = " ".join(context_terms) if context_terms else None

        async with Client(statute_mcp_server) as client:
            result = await client.call_tool(
                "lookup_statutes",
                {"document_type": document_type, "context": context},
            )
            return result.data


def _join_to_knowledge_base(choices: list[dict], candidates: list[dict]) -> list[dict]:
    """The chosen statutes, worded as in the knowledge base, in the order chosen."""
    by_id = {statute["id"]: statute for statute in candidates}
    statutes = []
    for choice in choices:
        statute = by_id.pop(choice["id"], None)  # pop: a repeated id is used once
        if statute is None:
            logger.info("Research: dropped id %s, which was not offered or was repeated", choice["id"])
            continue
        statutes.append(
            {
                "act": statute["act"],
                "section": statute["section"],
                "title": statute["title"],
                "text": statute["text"],
                "relevance": choice["relevance"],
            }
        )
    return statutes[:MAX_STATUTES]
