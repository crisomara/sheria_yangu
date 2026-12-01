"""
Sheria Yangu — Central Configuration

API SETUP (default provider is Google):
  Default:   Set GOOGLE_API_KEY in .env (a free Google AI Studio key works for
             the standard tier; the reasoning tier needs a billed Google
             Cloud project and otherwise falls back automatically).
  Alternate: Set USE_GOOGLE_API = False below, then set OPENAI_API_KEY or
             OPENROUTER_API_KEY in .env (provider priority: OpenAI, then
             OpenRouter).
"""

import os

from dotenv import load_dotenv

from utils.errors import ConfigurationError

load_dotenv()

# ── API provider switch ───────────────────────────────────────────────────────
# Default provider is Google. Set to False to use OpenAI/OpenRouter instead.
USE_GOOGLE_API = True

# ── API keys ──────────────────────────────────────────────────────────────────
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
GOOGLE_API_KEY = os.environ.get("GOOGLE_API_KEY", "")


# ── Active key (used by all agents) ──────────────────────────────────────────
def get_api_key() -> str:
    """The key for the configured provider. Raises ConfigurationError when it is not set."""
    if USE_GOOGLE_API:
        if not GOOGLE_API_KEY:
            raise ConfigurationError("USE_GOOGLE_API is True but GOOGLE_API_KEY is not set.")
        return GOOGLE_API_KEY
    elif OPENAI_API_KEY:
        return OPENAI_API_KEY
    elif OPENROUTER_API_KEY:
        return OPENROUTER_API_KEY
    else:
        raise ConfigurationError("No API key set. Add OPENAI_API_KEY or OPENROUTER_API_KEY to your .env file.")


# ── Model configuration ───────────────────────────────────────────────────────
# OpenRouter models
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_STANDARD_MODEL = "google/gemini-2.5-flash"  # for intake, research, synthesis
OPENROUTER_REASONING_MODEL = "google/gemini-2.5-flash"  # for analysis (swap when credits available)
OPENROUTER_FALLBACK_MODEL = "meta-llama/llama-3.3-70b-instruct:free"

# Direct OpenAI models
OPENAI_BASE_URL = "https://api.openai.com/v1"
OPENAI_STANDARD_MODEL = "gpt-4o-mini"  # for intake, research, synthesis
OPENAI_REASONING_MODEL = "gpt-4o"  # for analysis
OPENAI_FALLBACK_MODEL = "gpt-4o-mini"

# Google API models (production — swap USE_GOOGLE_API to True)
GOOGLE_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GOOGLE_STANDARD_MODEL = "gemini-3.6-flash"  # intake, research, synthesis
GOOGLE_REASONING_MODEL = "gemini-3.1-pro-preview"  # analysis — deep legal reasoning
# Deliberately a different model from GOOGLE_STANDARD_MODEL: free-tier quota is
# per-project-per-model, so falling back to the same model on a 429 just fails
# again. gemini-3.1-flash-lite sits in its own quota bucket.
GOOGLE_FALLBACK_MODEL = "gemini-3.1-flash-lite"


# ── Active model selection ────────────────────────────────────────────────────
def get_base_url() -> str:
    """The OpenAI-compatible endpoint of the configured provider."""
    if USE_GOOGLE_API:
        return GOOGLE_BASE_URL
    return OPENAI_BASE_URL if OPENAI_API_KEY else OPENROUTER_BASE_URL


def get_standard_model() -> str:
    """The model for the Intake, Research and Synthesis agents."""
    if USE_GOOGLE_API:
        return GOOGLE_STANDARD_MODEL
    return OPENAI_STANDARD_MODEL if OPENAI_API_KEY else OPENROUTER_STANDARD_MODEL


def get_reasoning_model() -> str:
    """
    Returns the reasoning model for the Analysis Agent.
    Default:   gemini-3.1-pro-preview (Gemini's reasoning tier). Requires a billed
               Google Cloud project; on a 402 or 429 the call falls back to
               GOOGLE_FALLBACK_MODEL (gemini-3.1-flash-lite).
    Alternate: gpt-4o (direct OpenAI) or gemini-2.5-flash (OpenRouter), whichever key is set
    """
    if USE_GOOGLE_API:
        return GOOGLE_REASONING_MODEL
    return OPENAI_REASONING_MODEL if OPENAI_API_KEY else OPENROUTER_REASONING_MODEL


def get_fallback_model() -> str:
    """The model every agent falls back to when its own model answers 402 or 429."""
    if USE_GOOGLE_API:
        return GOOGLE_FALLBACK_MODEL
    return OPENAI_FALLBACK_MODEL if OPENAI_API_KEY else OPENROUTER_FALLBACK_MODEL


# ── API security settings ─────────────────────────────────────────────────────
# Comma-separated list of allowed browser origins for CORS, e.g.
#   ALLOWED_ORIGINS=https://sheria-yangu.example.com,http://localhost:3000
# Deliberately empty (deny all cross-origin browser requests) until a real
# frontend origin is configured. This does NOT block server-to-server calls
# (curl, the Kaggle notebook, requests/httpx) — CORS only restricts browsers.
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]

# Requests per minute, per client IP, applied to the LLM-backed /analyse/*
# endpoints. Keeps a single client from burning through the (often small,
# free-tier) LLM quota shared by everyone using this deployment.
RATE_LIMIT_PER_MINUTE = int(os.environ.get("RATE_LIMIT_PER_MINUTE", "10"))

# The most text one analysis sends to a model, in characters. It applies to
# every input: /analyse/text bodies, the text read from an upload (checked in
# the Intake Agent before any model call) and the demo. A real notice,
# contract or summons is well under this; anything bigger is more likely abuse
# than a legitimate document.
MAX_TEXT_LENGTH = int(os.environ.get("MAX_TEXT_LENGTH", "20000"))

# Reject /analyse/file uploads larger than this (bytes). A request whose
# Content-Length is over this (plus a small allowance for the multipart
# wrapping) is refused before its body is read, and a body sent without a
# length is counted as it arrives and cut off once it passes the limit (see
# main.py). This bounds memory, bandwidth and the temporary file Starlette
# spools an upload to. A limit at the reverse proxy in front of the API is
# still worth setting, so an oversized body never reaches the app at all.
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))  # 10 MB
