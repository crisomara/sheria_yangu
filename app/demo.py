"""
The logic behind the Streamlit demo - Sheria Yangu

Kept apart from the page (app/streamlit_app.py) so it can be tested without a
browser: analyse() runs the pipeline on the input the visitor chose and turns
every failure into a message for them, and render_report() writes the report
as markdown. Nothing here imports Streamlit.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass

from openai import APIError

from agents.orchestrator import OrchestratorAgent
from utils.errors import DocumentTooLongError, ModelOutputError, UnreadableDocumentError

logger = logging.getLogger("sheria_yangu.demo")

# The two inputs the visitor chooses between. Only the chosen one is analysed.
PASTED_TEXT = "Pasted text"
UPLOADED_FILE = "Uploaded file"

MISSING_KEY_MESSAGE = (
    "Paste a free Google API key above first. Get one at [aistudio.google.com/apikey](https://aistudio.google.com/apikey)."
)
NO_TEXT_MESSAGE = "Paste some document text first, or pick an example above."
NO_FILE_MESSAGE = "Upload a PDF or .txt file first, or choose pasted text."
PROVIDER_MESSAGE = "The AI provider rejected that request. Double-check the API key is valid and has quota remaining."
MODEL_OUTPUT_MESSAGE = "The AI model returned a reply that could not be read. Please try again."
UNEXPECTED_MESSAGE = "Something went wrong processing that document ({kind}). Please try again."

SEVERITY_ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
SEVERITY_EMOJI = {"HIGH": "🔴", "MEDIUM": "🟠", "LOW": "🟡"}
URGENCY_ORDER = {"IMMEDIATE": 0, "SHORT_TERM": 1, "GENERAL": 2}
URGENCY_EMOJI = {"IMMEDIATE": "⏰", "SHORT_TERM": "🗓️", "GENERAL": "📌"}
# The urgency in words, so it does not rest on an icon a screen reader names
# as "alarm clock" or "pushpin".
URGENCY_LABEL = {"IMMEDIATE": "Urgent", "SHORT_TERM": "Soon", "GENERAL": "General"}

_MARKDOWN_SPECIAL = re.compile(r"([\\`*_{}\[\]()<>#+\-.!|~])")


@dataclass(frozen=True)
class Outcome:
    """What the page shows after Analyse: a report, or a message at the given level."""

    report: dict | None = None
    subject: str = ""  # what was analysed, in words
    message: str = ""
    level: str = "error"  # "warning" or "error"; used when there is no report


def analyse(api_key: str, source: str, text: str, upload: tuple[str, bytes] | None) -> Outcome:
    """
    Runs the pipeline on the input the visitor chose, and only that one.

    source is PASTED_TEXT or UPLOADED_FILE, and upload is the chosen file's
    (name, bytes), if any. A missing key or input is answered before any
    model call, and every failure becomes a plain message.
    """
    api_key = api_key.strip()
    if not api_key:
        return Outcome(message=MISSING_KEY_MESSAGE, level="warning")
    if source == UPLOADED_FILE:
        if upload is None:
            return Outcome(message=NO_FILE_MESSAGE, level="warning")
        name, raw_bytes = upload
        mime_type = "application/pdf" if name.lower().endswith(".pdf") else "text/plain"
        inputs = {"raw_bytes": raw_bytes, "mime_type": mime_type}
        subject = f"the uploaded file {name}"
    else:
        if not text.strip():
            return Outcome(message=NO_TEXT_MESSAGE, level="warning")
        inputs = {"document_text": text}
        subject = "the pasted text"

    try:
        report = asyncio.run(OrchestratorAgent(api_key=api_key).run(**inputs))
    except APIError:
        return Outcome(message=PROVIDER_MESSAGE)
    except (UnreadableDocumentError, DocumentTooLongError) as e:
        return Outcome(message=str(e), level="warning")
    except ModelOutputError:
        return Outcome(message=MODEL_OUTPUT_MESSAGE)
    except Exception as e:  # noqa: BLE001 - demo UI: a fixed message for the visitor, the detail to the log
        logger.exception("The demo could not analyse a document")
        return Outcome(message=UNEXPECTED_MESSAGE.format(kind=type(e).__name__))
    return Outcome(report=report, subject=subject)


def escape_markdown(text: str) -> str:
    """Text shown as written, for a value the visitor supplied such as a file name."""
    return _MARKDOWN_SPECIAL.sub(r"\\\1", text)


def render_report(result: dict) -> str:
    """The report as one markdown text, most serious risks and most urgent deadlines first."""
    parts = [f"## Report: {result['document_type']}", result["summary"]]
    if result["your_rights"]:
        parts.append("### Your rights")
        parts += [f"- {r}" for r in result["your_rights"]]
    parts += _risk_lines(result["risks"])
    parts += _deadline_lines(result["deadlines"])
    if result["next_steps"]:
        parts.append("### Next steps")
        parts += [f"- {s}" for s in result["next_steps"]]
    parts += _referral_lines(result["legal_referrals"])
    parts.append(f"\n---\n*{result['disclaimer']}*")
    return "\n\n".join(parts)


def _risk_lines(risks: list[dict]) -> list[str]:
    if not risks:
        return []
    lines = ["### Risks"]
    for r in sorted(risks, key=lambda r: SEVERITY_ORDER.get(r.get("severity", "LOW"), 3)):
        emoji = SEVERITY_EMOJI.get(r.get("severity", ""), "⚪")
        lines.append(f"**{emoji} {r.get('severity', '')}: {r.get('plain_explanation', '')}**")
        if r.get("what_document_says"):
            lines.append(f"- Document says: {r['what_document_says']}")
        if r.get("what_law_says"):
            lines.append(f"- Law says: {r['what_law_says']}")
        if r.get("legal_basis"):
            lines.append(f"- Legal basis: {r['legal_basis']}")
    return lines


def _deadline_lines(deadlines: list[dict]) -> list[str]:
    if not deadlines:
        return []
    lines = ["### Deadlines"]
    for d in sorted(deadlines, key=lambda d: URGENCY_ORDER.get(d.get("urgency", "GENERAL"), 3)):
        urgency = d.get("urgency", "")
        emoji = URGENCY_EMOJI.get(urgency, "•")
        label = URGENCY_LABEL.get(urgency, "General")
        date = f" ({d['date_mentioned']})" if d.get("date_mentioned") else ""
        lines.append(f"- {emoji} **{label}:** {d.get('description', '')}{date}")
    return lines


def _referral_lines(referrals: list[dict]) -> list[str]:
    if not referrals:
        return []
    lines = ["### Legal referrals"]
    for ref in referrals:
        # The organisation's name gives the link its purpose, so the link text
        # is a word, not an address a screen reader would spell out.
        line = f"- **{ref.get('name', '')}**:"
        if ref.get("notes"):
            line += f" {ref['notes']}"
        if ref.get("phone"):
            line += f" Phone {ref['phone']}."
        if ref.get("url"):
            line += f" [Website]({ref['url']})"
        lines.append(line)
    return lines
