"""
Shared LLM call helpers - Sheria Yangu

make_client builds the one OpenAI-compatible client a pipeline run shares
across its four agents, with an explicit timeout and retry count instead of
the SDK defaults.

create_with_fallback wraps client.chat.completions.create with automatic
fallback to a secondary model on payment-required (402) or rate-limit/quota
(429) errors, so a quota hit on any agent degrades to the fallback model
instead of crashing that pipeline run.

parse_agent_json turns a model reply into a checked dict. Every agent uses it,
so an empty reply, broken JSON or a reply in the wrong shape is reported the
same way (ModelOutputError) instead of surfacing later as a server error.
"""

import asyncio
import json
import logging

import httpx
from openai import APIStatusError, OpenAI
from pydantic import BaseModel, ValidationError

import config
from utils.errors import ModelOutputError

logger = logging.getLogger(__name__)

# Explicit limits for every model call. The SDK defaults are a 10 minute read
# timeout and two hidden retries per call, so a stalled provider could hold one
# run for most of an hour across the four agents, and a 429 was retried twice
# before the fallback model was tried. One retry is kept for a dropped
# connection, and the read timeout leaves room for the reasoning model.
MODEL_TIMEOUT = httpx.Timeout(120.0, connect=5.0)
MODEL_MAX_RETRIES = 1


def make_client(api_key: str) -> OpenAI:
    """A client for the configured provider with the limits above. The caller closes it."""
    return OpenAI(
        base_url=config.get_base_url(),
        api_key=api_key,
        timeout=MODEL_TIMEOUT,
        max_retries=MODEL_MAX_RETRIES,
    )


async def create_with_fallback(client, primary_model: str, fallback_model: str, messages: list[dict], agent_label: str):
    """
    Calls the model and returns its completion.

    The OpenAI client is synchronous and a call can take many seconds, so it
    runs in a worker thread. The event loop stays free in the meantime, and the
    API keeps answering other requests, /health included.
    """
    try:
        return await asyncio.to_thread(client.chat.completions.create, model=primary_model, messages=messages)
    except APIStatusError as e:
        if e.status_code in (402, 429):
            logger.warning(
                "%s: %s unavailable (status %s), falling back to %s",
                agent_label,
                primary_model,
                e.status_code,
                fallback_model,
            )
            return await asyncio.to_thread(client.chat.completions.create, model=fallback_model, messages=messages)
        raise


def parse_agent_json(response, schema: type[BaseModel], agent_label: str) -> dict:
    """
    Reads the JSON in a chat completion and checks it against `schema`.

    Returns the validated data as a plain dict. Raises ModelOutputError when
    the reply is missing, is not JSON, or does not match the schema. The error
    message names the fields at fault and never quotes the reply itself, so
    no document content can leak through it.
    """
    try:
        raw = response.choices[0].message.content
    except (AttributeError, IndexError, TypeError) as e:
        raise ModelOutputError(f"{agent_label}: the model returned no message.") from e
    if not isinstance(raw, str) or not raw.strip():
        raise ModelOutputError(f"{agent_label}: the model returned an empty reply.")

    try:
        data = _load_json(raw)
    except json.JSONDecodeError as e:
        raise ModelOutputError(f"{agent_label}: the model reply was not valid JSON.") from e

    try:
        return schema.model_validate(data).model_dump()
    except ValidationError as e:
        fields = ", ".join(sorted({".".join(str(part) for part in error["loc"]) or "reply" for error in e.errors()}))
        raise ModelOutputError(f"{agent_label}: the model reply did not have the expected shape ({fields}).") from e


def _load_json(raw: str):
    """
    The JSON in a model reply.

    The prompts ask for bare JSON, but a model can still wrap it in a fence of
    any spelling (```json, ```JSON, a bare ```) or put a sentence before it.
    When the reply is not JSON as it stands, the text from its first "{" to its
    last "}" is read instead. Raises json.JSONDecodeError when neither parses.
    """
    text = raw.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end < start:
            raise
        return json.loads(text[start : end + 1])
