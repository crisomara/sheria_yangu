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
"""

import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, field_validator

LINK_REMOVED = "[link removed]"

# Model text can repeat the user's document, so each pattern is bounded and
# cannot cross a bracket, parenthesis or space it is looking for. A long run of
# "[" or "<http:" with nothing closing it is then read in linear time.
_MARKDOWN_LINK = re.compile(r"!?\[([^\[\]\n]{0,500})\]\([^()\s]{0,2000}\)")  # [text](url) and ![alt](url)
_ANGLE_LINK = re.compile(r"<(?:https?:|mailto:|www\.)[^<>\s]*>", re.IGNORECASE)  # <https://...>
_BARE_LINK = re.compile(r"(?:\bhttps?://|\bwww\.)\S+", re.IGNORECASE)


def strip_links(value: str) -> str:
    """Keeps a markdown link's text, drops its target, and replaces bare web addresses."""
    value = _MARKDOWN_LINK.sub(lambda match: match.group(1), value)
    value = _ANGLE_LINK.sub(LINK_REMOVED, value)
    return _BARE_LINK.sub(LINK_REMOVED, value)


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


def _upper_token(value):
    """'high' and 'Short term' become 'HIGH' and 'SHORT_TERM'."""
    if isinstance(value, str):
        return value.strip().upper().replace(" ", "_").replace("-", "_")
    return value


PlainText = Annotated[str, AfterValidator(strip_links)]
Text = Annotated[str, BeforeValidator(_text), AfterValidator(strip_links)]
TextList = Annotated[list[PlainText], BeforeValidator(_text_list)]


class _AgentModel(BaseModel):
    # Keys the prompt did not ask for are dropped, so nothing unexpected is passed on.
    model_config = ConfigDict(extra="ignore")


class Entities(_AgentModel):
    parties: TextList = []
    dates: TextList = []
    amounts: TextList = []
    obligations: TextList = []
    jurisdiction: Text = "Uganda"


class IntakeOutput(_AgentModel):
    # No copy of the document is asked for: the agent keeps the original text.
    document_type: PlainText = Field(min_length=1)
    entities: Entities = Field(default_factory=Entities)

    @field_validator("entities", mode="before")
    @classmethod
    def _missing_entities(cls, value):
        return {} if value is None else value


class StatuteChoice(_AgentModel):
    # The id of a statute the Research Agent was offered. The agent looks the
    # statute up by id, so its wording always comes from the knowledge base.
    id: int
    relevance: Text = ""


class ResearchOutput(_AgentModel):
    statutes: list[StatuteChoice] = []

    @field_validator("statutes", mode="before")
    @classmethod
    def _missing_statutes(cls, value):
        return [] if value is None else value


class Risk(_AgentModel):
    clause: Text = ""
    severity: Annotated[Literal["HIGH", "MEDIUM", "LOW"], BeforeValidator(_upper_token)]
    what_document_says: Text = ""
    what_law_says: Text = ""
    legal_basis: Text = ""
    plain_explanation: Text = ""


class Deadline(_AgentModel):
    description: Text = ""
    date_mentioned: Text = ""
    urgency: Annotated[Literal["IMMEDIATE", "SHORT_TERM", "GENERAL"], BeforeValidator(_upper_token)] = "GENERAL"


class RightsGap(_AgentModel):
    right: Text = ""
    legal_basis: Text = ""
    status_in_document: Text = ""


class AnalysisOutput(_AgentModel):
    risks: list[Risk] = []
    deadlines: list[Deadline] = []
    rights_gaps: list[RightsGap] = []

    @field_validator("risks", "deadlines", "rights_gaps", mode="before")
    @classmethod
    def _missing_list(cls, value):
        return [] if value is None else value


class SynthesisOutput(_AgentModel):
    summary: PlainText = Field(min_length=1)
    your_rights: TextList = []
    next_steps: TextList = []
