"""
Agent output schemas - Sheria Yangu

Each agent asks its model for JSON in a fixed shape. A model can still reply
with a missing key, a null, or the wrong type, and the next stage would then
fail with a bare server error. These models check every reply before it is
used. They accept harmless variations (a null list, a number where text is
expected) and reject anything that would change the meaning of the report.

Every piece of text a model writes also has its links removed. The document
being analysed was written by another party and may carry a link meant for the
reader (a fake legal aid site, a payment page). The report's only links are the
legal aid referrals the code adds, so no model text needs one.

What is removed: markdown links of every kind (inline, reference-style and
their [ref]: definitions, images), <...> autolinks, web addresses that start
with http://, https://, www. or //, a host name followed by a path
(example.org/pay), and email addresses. A bare host name with no scheme or
path (example.org) is left as plain text; markdown does not make it a link.
"""

import logging
import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, field_validator

logger = logging.getLogger(__name__)

LINK_REMOVED = "[link removed]"

# The labels the Intake Agent may give a document. Its prompt lists them, the
# schema below maps every reply onto one of them, and mcp_tools/server.py has a
# statute profile for each label except "Other" (tests/test_statutes.py checks
# that the two lists agree).
DOCUMENT_TYPES = (
    "Employment Contract",
    "Eviction Notice",
    "Police Summons",
    "Land Agreement",
    "Court Order",
    "Tenancy Agreement",
    "Loan Agreement",
    "Government Notice",
    "Other",
)

# Model text can repeat the user's document, so each pattern is bounded and
# cannot cross a bracket, parenthesis or space it is looking for. A long run of
# "[" or "<http:" with nothing closing it is then read in linear time.
# [text](url), ![alt](url), [text][ref] and [text][]
_MARKDOWN_LINK = re.compile(r"!?\[([^\[\]\n]{0,500})\](?:\([^()\s]{0,2000}\)|\[[^\[\]\n]{0,500}\])")
_LINK_DEFINITION = re.compile(r"^[ \t]{0,3}\[[^\[\]\n]{1,500}\]:[ \t]*\S*", re.MULTILINE)  # [ref]: url
_ANGLE_LINK = re.compile(r"<(?:[a-z][a-z0-9+.-]{1,31}:|www\.)[^<>\s]*>", re.IGNORECASE)  # <https://...>
_BARE_LINK = re.compile(r"(?:\bhttps?://|\bwww\.|//(?=[^\s/]))\S+", re.IGNORECASE)  # also //host/path
_EMAIL = re.compile(r"[\w.+-]{1,64}@(?:[a-z0-9-]{1,63}\.){1,10}[a-z]{2,24}\b", re.IGNORECASE)
_HOST_AND_PATH = re.compile(r"\b(?:[a-z0-9-]{1,63}\.){1,10}[a-z]{2,24}/\S*", re.IGNORECASE)  # example.org/pay
# Whatever the patterns above miss (a link inside a link's text, an escaped
# bracket, a definition inside a list item) still needs "](", "][" or "]:"
# with nothing between, so a space there means no markdown link can remain.
_LINK_JOIN = re.compile(r"\](?=[(\[:])")


def strip_links(value: str) -> str:
    """Keeps a markdown link's text, drops its target, and replaces web and email addresses."""
    value = _MARKDOWN_LINK.sub(lambda match: match.group(1), value)
    value = _LINK_DEFINITION.sub(LINK_REMOVED, value)
    for pattern in (_ANGLE_LINK, _BARE_LINK, _EMAIL, _HOST_AND_PATH):
        value = pattern.sub(LINK_REMOVED, value)
    return _LINK_JOIN.sub("] ", value)


def _not_blank(value: str) -> str:
    """A required text must still say something once its links are removed."""
    if not value.strip():
        raise ValueError("is empty once links are removed")
    return value


def _text(value):
    """Null becomes an empty string and a bare number becomes text."""
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return value


def _text_list(value):
    """Null becomes an empty list, one string becomes a one-item list."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [_text(item) for item in value]
    return value


def _document_type(value: str) -> str:
    """
    One of DOCUMENT_TYPES. Case and spacing are ignored, a label inside a
    longer reply ("Eviction Notice (residential)") counts as that label, and
    anything else becomes "Other". The type picks the statutes and heads the
    report, so a near miss must not pass through as free text.
    """
    spoken = " ".join(value.split()).casefold()
    for label in DOCUMENT_TYPES:
        if spoken == label.casefold():
            return label
    # The reply is model text, so the log line names only the label used.
    for label in DOCUMENT_TYPES[:-1]:
        if label.casefold() in spoken:
            logger.info("Intake: the document type was not given as a bare label; read it as %s", label)
            return label
    logger.info("Intake: the document type was not one of the labels; using Other")
    return "Other"


def _upper_token(value):
    """'high' and 'Short term' become 'HIGH' and 'SHORT_TERM'."""
    if isinstance(value, str):
        return value.strip().upper().replace(" ", "_").replace("-", "_")
    return value


PlainText = Annotated[str, AfterValidator(strip_links)]
# Checked after the links are removed: a summary that was only a link is empty.
RequiredText = Annotated[str, AfterValidator(strip_links), AfterValidator(_not_blank)]
Text = Annotated[str, BeforeValidator(_text), AfterValidator(strip_links)]
TextList = Annotated[list[PlainText], BeforeValidator(_text_list)]
DocumentType = Annotated[str, AfterValidator(strip_links), AfterValidator(_not_blank), AfterValidator(_document_type)]


class _AgentModel(BaseModel):
    # Keys the prompt did not ask for are dropped, so nothing unexpected is passed on.
    model_config = ConfigDict(extra="ignore")


class Entities(_AgentModel):
    """What the Intake Agent found in the document, each as written there."""

    parties: TextList = []
    dates: TextList = []
    amounts: TextList = []
    obligations: TextList = []
    jurisdiction: Text = "Uganda"


class IntakeOutput(_AgentModel):
    """The Intake Agent's reply: the document type and its entities."""

    # No copy of the document is asked for: the agent keeps the original text.
    document_type: DocumentType
    entities: Entities = Field(default_factory=Entities)

    @field_validator("entities", mode="before")
    @classmethod
    def _missing_entities(cls, value):
        return {} if value is None else value


class StatuteChoice(_AgentModel):
    """One statute the Research Agent picked, and why it applies."""

    # The id of a statute the Research Agent was offered. The agent looks the
    # statute up by id, so its wording always comes from the knowledge base.
    id: int
    relevance: Text = ""


class ResearchOutput(_AgentModel):
    """The Research Agent's reply: the statutes it picked."""

    statutes: list[StatuteChoice] = []

    @field_validator("statutes", mode="before")
    @classmethod
    def _missing_statutes(cls, value):
        return [] if value is None else value


class Risk(_AgentModel):
    """A clause set against the law, with how serious the gap is (HIGH, MEDIUM or LOW)."""

    clause: Text = ""
    severity: Annotated[Literal["HIGH", "MEDIUM", "LOW"], BeforeValidator(_upper_token)]
    what_document_says: Text = ""
    what_law_says: Text = ""
    legal_basis: Text = ""
    plain_explanation: Text = ""


class Deadline(_AgentModel):
    """A date or time limit in the document, with its urgency (IMMEDIATE, SHORT_TERM or GENERAL)."""

    description: Text = ""
    date_mentioned: Text = ""
    urgency: Annotated[Literal["IMMEDIATE", "SHORT_TERM", "GENERAL"], BeforeValidator(_upper_token)] = "GENERAL"


class RightsGap(_AgentModel):
    """A right the law gives that the document leaves out or limits."""

    right: Text = ""
    legal_basis: Text = ""
    status_in_document: Text = ""


class AnalysisOutput(_AgentModel):
    """The Analysis Agent's reply: risks, deadlines and rights gaps."""

    risks: list[Risk] = []
    deadlines: list[Deadline] = []
    rights_gaps: list[RightsGap] = []

    @field_validator("risks", "deadlines", "rights_gaps", mode="before")
    @classmethod
    def _missing_list(cls, value):
        return [] if value is None else value


class SynthesisOutput(_AgentModel):
    """The Synthesis Agent's reply: the plain-language summary, rights and options."""

    summary: RequiredText
    your_rights: TextList = []
    next_steps: TextList = []
