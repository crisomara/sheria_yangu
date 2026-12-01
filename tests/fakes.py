"""A fake model provider for offline tests. Nothing here reaches a real provider.

FakeProvider stands in for the OpenAI client of every agent. It works out which
agent is calling from the system prompt and answers with a canned reply, so the
real agents, schemas and statute lookup all run as they do in production.
"""

import copy
import json
import threading
from types import SimpleNamespace

import httpx
from openai import APIStatusError

from knowledge.uganda_statutes import STATUTE_DB

AGENTS = ("Intake", "Research", "Analysis", "Synthesis")


def status_error(code: int) -> APIStatusError:
    """The error the OpenAI SDK raises when the provider answers with `code`."""
    request = httpx.Request("POST", "https://example.invalid/v1/chat/completions")
    return APIStatusError("error", response=httpx.Response(code, request=request), body=None)


def kb_entry(act_part: str, section: str) -> tuple[int, dict]:
    """The knowledge-base position and entry for one section."""
    for position, statute in enumerate(STATUTE_DB):
        if act_part in statute["act"] and statute["section"] == section:
            return position, statute
    raise KeyError(f"{act_part} {section} is not in the knowledge base")


S38_ID, S38 = kb_entry("Landlord and Tenant Act", "Section 38")

EVICTION_NOTICE = "NOTICE TO VACATE. You are required to vacate the premises within THREE (3) DAYS. Signed, Landlord."

REPLIES = {
    "Intake": {
        "document_type": "Eviction Notice",
        "entities": {
            "parties": ["Landlord", "Tenant"],
            "dates": [],
            "amounts": [],
            "obligations": ["Vacate the premises within 3 days"],
            "jurisdiction": "Uganda",
        },
    },
    "Research": {
        "statutes": [
            {
                "id": S38_ID,
                "act": S38["act"],
                "section": S38["section"],
                "title": S38["title"],
                "relevance": "Sets the notice a landlord must give.",
            }
        ]
    },
    "Analysis": {
        "risks": [
            {
                "clause": "Vacate within 3 days",
                "severity": "high",
                "what_document_says": "Three days to vacate.",
                "what_law_says": "Thirty days for a monthly tenancy.",
                "legal_basis": "The Landlord and Tenant Act, 2022, Section 38",
                "plain_explanation": "The notice is shorter than the law allows.",
            }
        ],
        "deadlines": [{"description": "Date to vacate", "date_mentioned": None, "urgency": "immediate"}],
        "rights_gaps": None,
    },
    "Synthesis": {
        "summary": "This is a notice asking you to leave your home.",
        "your_rights": ["You are entitled to the notice period set by law."],
        "next_steps": ["You may ask the landlord for the notice in writing."],
    },
}


class FakeProvider:
    """Answers each agent with `replies[agent]`.

    A reply can be a dict (sent as JSON), a string (sent as is), None (an empty
    message), or a function of the user prompt that returns one of those.
    `errors[agent]` makes that agent's call raise instead. Setting `hold` to a
    threading.Event makes every call wait for it, like a slow provider; the
    `in_flight` event is set as soon as a call starts. `client_settings` holds
    the settings of every client the pipeline built, and `closed` counts the
    times one was closed.
    """

    def __init__(self, replies: dict | None = None):
        self.replies = copy.deepcopy(REPLIES if replies is None else replies)
        self.errors: dict[str, Exception] = {}
        self.calls: list[str] = []
        self.prompts: dict[str, str] = {}
        self.system_prompts: dict[str, str] = {}
        self.hold: threading.Event | None = None
        self.in_flight = threading.Event()
        self.client_settings: list[dict] = []
        self.closed = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def close(self):
        self.closed += 1

    def _create(self, model, messages):
        system_prompt = messages[0]["content"]
        agent = next(name for name in AGENTS if f"{name} Agent" in system_prompt)
        self.calls.append(agent)
        self.system_prompts[agent] = system_prompt
        self.prompts[agent] = messages[1]["content"]
        self.in_flight.set()
        if self.hold is not None:
            self.hold.wait(timeout=20)
        if agent in self.errors:
            raise self.errors[agent]
        reply = self.replies[agent]
        if callable(reply):
            reply = reply(messages[1]["content"])
        content = reply if reply is None or isinstance(reply, str) else json.dumps(reply)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])
