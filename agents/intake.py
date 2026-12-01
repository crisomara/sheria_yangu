"""
Intake Agent - Sheria Yangu
Classifies document type and extracts key entities.

The model is not asked to copy the document back. The text the agent read (the
pasted text, or the text layer of the PDF) is returned as it was, so the later
stages work on the document itself, not on a model's retyped copy of it.
"""

import asyncio
import io
from typing import Optional

from openai import OpenAI
from pypdf import PdfReader

import config
from config import get_fallback_model, get_standard_model
from utils.errors import DocumentTooLongError, UnreadableDocumentError
from utils.llm import create_with_fallback, make_client, parse_agent_json
from utils.prompts import DOCUMENT_RULE, wrap_document
from utils.schemas import DOCUMENT_TYPES, IntakeOutput

NO_TEXT_MESSAGE = (
    "No readable text was found in this document. If it is a scan or a photo, paste the text of the document instead."
)
BAD_PDF_MESSAGE = "This PDF could not be opened. Check the file, or paste the text of the document instead."


def too_long_message() -> str:
    """The message for a document over config.MAX_TEXT_LENGTH, written for the user."""
    return (
        f"This document is longer than the {config.MAX_TEXT_LENGTH:,} characters that can be analysed at once. "
        "Paste the part that matters most instead."
    )


INTAKE_SYSTEM_PROMPT = (
    """You are the Intake Agent for Sheria Yangu, a legal document
understanding system for Ugandan citizens.

Your job is to read a legal document and extract structured information from it.
You do NOT interpret the law or give any legal opinion.
Your only job is classification and entity extraction.

"""
    + DOCUMENT_RULE
    + """

Always respond with valid JSON only. No preamble, no markdown fences.

Output this exact schema:
{
  "document_type": "<one of: """
    + ", ".join(DOCUMENT_TYPES)
    + """>",
  "entities": {
    "parties": ["<party 1>", "<party 2>"],
    "dates": ["<date string as written in document>"],
    "amounts": ["<monetary or numerical amounts as written>"],
    "obligations": ["<explicit obligation stated in the document>"],
    "jurisdiction": "<country or region mentioned, default Uganda if not stated>"
  }
}

If any entity category is empty, return an empty list [].
"""
)


class IntakeAgent:
    """Reads the document, names its type and lists the parties, dates, amounts and obligations in it."""

    def __init__(self, api_key: str, client: Optional[OpenAI] = None):
        self.client = client if client is not None else make_client(api_key)
        self.model = get_standard_model()
        self.fallback = get_fallback_model()

    async def run(
        self,
        document_text: Optional[str] = None,
        raw_bytes: Optional[bytes] = None,
        mime_type: Optional[str] = None,
    ) -> dict:
        """
        Takes pasted text, or the bytes of an upload with its media type
        ("application/pdf" or "text/plain"), and returns the document type,
        the entities and the text as it was read (document_text).

        Raises UnreadableDocumentError when there is no text to read and
        DocumentTooLongError when there is more than config.MAX_TEXT_LENGTH,
        both before any model call, and ModelOutputError when the reply has
        the wrong shape.
        """
        if document_text:
            text = document_text
        elif raw_bytes is not None and mime_type == "application/pdf":
            # pypdf is synchronous and a large PDF can take a while, so it runs
            # in a worker thread and the API keeps answering in the meantime.
            text = await asyncio.to_thread(self._extract_pdf_text, raw_bytes)
        elif raw_bytes is not None and mime_type == "text/plain":
            text = raw_bytes.decode("utf-8", errors="replace")
        elif document_text is not None:
            text = document_text
        else:
            raise ValueError("IntakeAgent requires document_text or raw_bytes.")

        # A scan with no text layer, an empty upload or whitespace has nothing to
        # analyse. Stop here, before any model call is paid for.
        if not text.strip():
            raise UnreadableDocumentError(NO_TEXT_MESSAGE)
        # One length rule for every input (pasted text, a .txt or the text
        # layer of a PDF), so no upload sends more text to the models than
        # /analyse/text accepts.
        if len(text) > config.MAX_TEXT_LENGTH:
            raise DocumentTooLongError(too_long_message())

        response = await create_with_fallback(
            self.client,
            self.model,
            self.fallback,
            messages=[
                {"role": "system", "content": INTAKE_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": f"Classify and extract entities from this document:\n\n{wrap_document(text)}",
                },
            ],
            agent_label="Intake",
        )

        result = parse_agent_json(response, IntakeOutput, agent_label="Intake")
        # Set by code, never by the model: the text exactly as it was read.
        result["document_text"] = text
        return result

    def _extract_pdf_text(self, raw_bytes: bytes) -> str:
        """
        Returns the text layer of a PDF. Raises UnreadableDocumentError if the file cannot be parsed.

        Reading stops once the text is over config.MAX_TEXT_LENGTH: run() then
        refuses the document, so the remaining pages need not be parsed.
        """
        try:
            reader = PdfReader(io.BytesIO(raw_bytes))
            pages = []
            length = 0
            for page in reader.pages:
                page_text = page.extract_text() or ""
                pages.append(page_text)
                # Each page's text is kept whole in the joined result, so this
                # never counts more than the result holds.
                length += len(page_text.strip())
                if length > config.MAX_TEXT_LENGTH:
                    break
        except Exception as e:  # noqa: BLE001 - pypdf raises many error types for a damaged file
            raise UnreadableDocumentError(BAD_PDF_MESSAGE) from e
        return "\n\n".join(pages).strip()
