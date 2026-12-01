"""
Sheria Yangu — Know Your Rights Uganda
FastAPI entry point. Exposes the pipeline as an HTTP API
so the Kaggle notebook can call it during the demo.
"""

import logging
import os
from typing import Optional

import uvicorn
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from openai import APIError
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

import config
from agents.orchestrator import OrchestratorAgent
from utils.errors import ConfigurationError, DocumentTooLongError, ModelOutputError, UnreadableDocumentError
from utils.schemas import DOCUMENT_TYPES, Deadline, Risk

# uvicorn configures only its own loggers, so give the app's a handler. Log
# lines carry stage names, counts, ids and error types, never document text
# or the API key.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("sheria_yangu.api")

app = FastAPI(
    title="Sheria Yangu",
    description="AI-powered legal document understanding for Ugandan citizens.",
    version="0.1.0",
)

# ── Rate limiting ──────────────────────────────────────────────────────────────
# Keyed by client IP. Protects the LLM-backed endpoints from a single client
# burning through the (often small, free-tier) LLM quota shared by everyone
# using this deployment. Configurable via RATE_LIMIT_PER_MINUTE in .env.
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}

MALFORMED_REPLY_DETAIL = "The AI model returned a malformed response. Please retry."
NOT_CONFIGURED_DETAIL = "The server is not configured for analysis."
UNSUPPORTED_TYPE_DETAIL = "Only PDF and plain text files are supported."

PDF = "application/pdf"
PLAIN_TEXT = "text/plain"
SUPPORTED_TYPES = (PDF, PLAIN_TEXT)
# Other names clients give these types.
MEDIA_TYPE_ALIASES = {"application/x-pdf": PDF}
# Types that say nothing about the file, so its first bytes or its name decide.
UNKNOWN_TYPES = ("", "application/octet-stream")

# Room for the multipart wrapping around an upload (boundaries and part headers).
MULTIPART_ALLOWANCE = 64 * 1024


def _too_large_detail() -> str:
    return f"File exceeds the {config.MAX_UPLOAD_BYTES // (1024 * 1024)} MB upload limit."


class BodySizeLimitMiddleware:
    """
    Refuses a request body over the upload limit before it is read.

    FastAPI parses an upload before the route runs, and Starlette spools a file
    part to a temporary file with no size cap of its own, so a check inside the
    route comes after the whole body has arrived. This runs first: a declared
    Content-Length over the limit gets a 413 at once, and a body sent without
    one is counted as it arrives and stopped once it passes the limit.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = config.MAX_UPLOAD_BYTES + MULTIPART_ALLOWANCE
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            await JSONResponse(status_code=413, content={"detail": _too_large_detail()})(scope, receive, send)
            return

        received = 0

        async def receive_within_limit():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    # FastAPI passes an HTTPException raised while it reads the
                    # body straight on to its handler, which answers 413.
                    raise HTTPException(status_code=413, detail=_too_large_detail())
            return message

        await self.app(scope, receive_within_limit, send)


# Added before the middleware below, so it runs inside it: its 413 gets the
# security headers, and the HTTPException it raises while FastAPI reads the
# body reaches FastAPI as it is. (Outside BaseHTTPMiddleware, the error would
# arrive wrapped in an exception group, which FastAPI answers with a 400.)
app.add_middleware(BodySizeLimitMiddleware)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.update(SECURITY_HEADERS)
    return response


@app.exception_handler(ConfigurationError)
async def configuration_error_handler(request, exc: ConfigurationError):
    # Raised by config.get_api_key() when no key is configured. The message
    # names the provider settings, so it goes to the server log only.
    logger.error("Configuration error: %s", exc)
    return JSONResponse(status_code=500, content={"detail": NOT_CONFIGURED_DETAIL})


@app.exception_handler(APIError)
async def api_error_handler(request, exc: APIError):
    # Covers auth failures, rate limits, and connection errors from the LLM provider.
    # An exception answered by a handler is not logged by uvicorn, so log the
    # type and status here. The message is left out: it can repeat the
    # provider's reply. The client gets a fixed message.
    logger.warning(
        "Model provider request failed: %s, status %s",
        type(exc).__name__,
        getattr(exc, "status_code", "none"),
    )
    return JSONResponse(
        status_code=502,
        content={"detail": "The upstream AI provider request failed. Check server logs and your API key/quota."},
    )


@app.exception_handler(ModelOutputError)
async def model_output_error_handler(request, exc: ModelOutputError):
    # A model reply was empty, was not JSON, or was JSON in the wrong shape
    # (see utils/schemas.py). The client gets the same answer in each case.
    # The message names the fields at fault and never quotes the reply.
    logger.warning("%s", exc)
    return JSONResponse(status_code=502, content={"detail": MALFORMED_REPLY_DETAIL})


@app.exception_handler(UnreadableDocumentError)
async def unreadable_document_handler(request, exc: UnreadableDocumentError):
    # A damaged PDF, a scan with no text layer, or an empty upload. The message
    # is written for the user and is safe to return.
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(DocumentTooLongError)
async def document_too_long_handler(request, exc: DocumentTooLongError):
    # The text read from an upload is over MAX_TEXT_LENGTH, found before any
    # model call. The message is written for the user and is safe to return.
    return JSONResponse(status_code=413, content={"detail": str(exc)})


@app.exception_handler(Exception)
async def unexpected_error_handler(request, exc: Exception):
    # Last resort, so an unforeseen failure still answers in JSON and carries the
    # security headers. This response is sent from outside the middleware above,
    # so the headers are added here. The traceback is logged by the server.
    return JSONResponse(
        status_code=500,
        content={"detail": "Something went wrong on the server. Please retry."},
        headers=SECURITY_HEADERS,
    )


# CORS — deny all cross-origin browser requests until ALLOWED_ORIGINS is set
# in .env. Does not affect non-browser clients (curl, the Kaggle notebook,
# requests/httpx) since CORS is a browser-only mechanism.
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_methods=["POST", "GET"],
    allow_headers=["*"],
)


# ── Request / Response schemas ────────────────────────────────────────────────


class TextQueryRequest(BaseModel):
    """Pasted document text: a notice, a contract, a summons or one clause of one."""

    # max_length keeps a single request from burning excessive LLM tokens/quota;
    # a real notice/contract/summons is well under this.
    text: str = Field(..., min_length=1, max_length=config.MAX_TEXT_LENGTH)


class LegalReferral(BaseModel):
    """A legal aid organisation. The code adds these to every report; no model writes them."""

    name: str
    phone: Optional[str] = None
    url: str
    notes: str


class AnalysisResponse(BaseModel):
    """The citizen report. Every text a model wrote has had its links removed."""

    # The name is kept for existing clients.
    session_id: str = Field(
        description="An id made for this one run. It matches the server's log lines; nothing is stored under it."
    )
    document_type: str = Field(description=f"One of: {', '.join(DOCUMENT_TYPES)}.")
    summary: str
    your_rights: list[str]
    risks: list[Risk]
    deadlines: list[Deadline]
    next_steps: list[str]
    legal_referrals: list[LegalReferral]
    disclaimer: str


# ── Routes ────────────────────────────────────────────────────────────────────


@app.get("/health")
async def health():
    """Liveness check. Answers without calling a model, even while an analysis runs."""
    return {"status": "ok", "service": "sheria_yangu"}


@app.post("/analyse/text", response_model=AnalysisResponse)
@limiter.limit(f"{config.RATE_LIMIT_PER_MINUTE}/minute")
async def analyse_text(request: Request, body: TextQueryRequest):
    """
    Accepts raw pasted text — a contract clause, a notice, a query.
    No file upload needed; ideal for the Kaggle notebook demo.
    """
    orchestrator = OrchestratorAgent()
    result = await orchestrator.run(document_text=body.text)
    return result


@app.post("/analyse/file", response_model=AnalysisResponse)
@limiter.limit(f"{config.RATE_LIMIT_PER_MINUTE}/minute")
async def analyse_file(request: Request, file: UploadFile = File(...)):
    """
    Accepts a PDF or .txt upload.
    The API does not save the file. Starlette spools an upload over 1 MB to a
    temporary file while the request is read and deletes it afterwards.
    A part sent with no type, or as application/octet-stream, is read as a
    PDF when it starts like one and otherwise by its file name.
    """
    media_type = _declared_media_type(file.content_type)
    if media_type not in SUPPORTED_TYPES + UNKNOWN_TYPES:
        raise HTTPException(status_code=415, detail=UNSUPPORTED_TYPE_DETAIL)

    raw_bytes = await _read_upload_within_limit(file)
    if media_type in UNKNOWN_TYPES:
        media_type = _sniffed_media_type(file.filename, raw_bytes)
        if media_type is None:
            raise HTTPException(status_code=415, detail=UNSUPPORTED_TYPE_DETAIL)

    orchestrator = OrchestratorAgent()
    result = await orchestrator.run(raw_bytes=raw_bytes, mime_type=media_type)
    return result


def _declared_media_type(content_type: Optional[str]) -> str:
    """The part's media type, without parameters and in lower case: 'Text/Plain; charset=utf-8' gives 'text/plain'."""
    media_type = (content_type or "").split(";")[0].strip().lower()
    return MEDIA_TYPE_ALIASES.get(media_type, media_type)


def _sniffed_media_type(filename: Optional[str], raw_bytes: bytes) -> Optional[str]:
    """The type of an upload sent without a useful one: a PDF by its first bytes, otherwise by its name."""
    name = (filename or "").lower()
    if raw_bytes.startswith(b"%PDF-") or name.endswith(".pdf"):
        return PDF
    if name.endswith(".txt"):
        return PLAIN_TEXT
    return None


async def _read_upload_within_limit(file: UploadFile) -> bytes:
    """
    Reads an upload in chunks, aborting as soon as MAX_UPLOAD_BYTES is
    exceeded — never buffers an oversized file fully into memory first.
    """
    chunks = []
    total = 0
    chunk_size = 1024 * 1024  # 1 MB
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > config.MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail=_too_large_detail())
        chunks.append(chunk)
    return b"".join(chunks)


if __name__ == "__main__":
    # A local development server. It listens on this machine only, and reloads
    # on code changes when SHERIA_RELOAD=1. The Dockerfile starts uvicorn itself.
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=os.environ.get("SHERIA_RELOAD") == "1")
