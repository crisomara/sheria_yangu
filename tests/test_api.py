"""FastAPI tests for main.py. None of these reach an LLM provider.

The first group covers the health check, security headers, input validation and
the no-key error path. The second group runs the whole pipeline against a fake
provider that answers each agent with a canned reply.
"""

import io
import logging
import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

import agents.intake
import config
import main
from tests.fakes import EVICTION_NOTICE, REPLIES, status_error

# The `client` and `provider` fixtures live in tests/conftest.py.


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "sheria_yangu"}


def test_security_headers(client):
    response = client.get("/health")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"


def test_empty_text_is_rejected(client):
    assert client.post("/analyse/text", json={"text": ""}).status_code == 422


def test_overlong_text_is_rejected(client):
    body = {"text": "a" * (config.MAX_TEXT_LENGTH + 1)}
    assert client.post("/analyse/text", json=body).status_code == 422


def test_unsupported_file_type_is_rejected(client):
    files = {"file": ("x.png", b"\x89PNG", "image/png")}
    assert client.post("/analyse/file", files=files).status_code == 415


def test_oversized_upload_is_rejected(client, monkeypatch):
    monkeypatch.setattr(config, "MAX_UPLOAD_BYTES", 16)
    files = {"file": ("big.txt", b"x" * 64, "text/plain")}
    assert client.post("/analyse/file", files=files).status_code == 413


def test_each_report_carries_its_own_run_id(client, provider):
    first = client.post("/analyse/text", json={"text": EVICTION_NOTICE}).json()["session_id"]
    second = client.post("/analyse/text", json={"text": EVICTION_NOTICE}).json()["session_id"]
    assert uuid.UUID(first) and uuid.UUID(second)
    assert first != second


def test_missing_api_key_returns_clear_error(client, monkeypatch):
    monkeypatch.setattr(config, "USE_GOOGLE_API", True)
    monkeypatch.setattr(config, "GOOGLE_API_KEY", "")
    response = client.post("/analyse/text", json={"text": "Notice to vacate in 3 days."})
    assert response.status_code == 500
    assert "GOOGLE_API_KEY" in response.json()["detail"]


# ── The whole pipeline against a fake provider ────────────────────────────────


def _blank_pdf() -> bytes:
    """A valid one-page PDF with no text layer, like a scan or a photo."""
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_pipeline_returns_a_checked_report(client, provider):
    response = client.post("/analyse/text", json={"text": EVICTION_NOTICE})
    assert response.status_code == 200
    assert provider.calls == ["Intake", "Research", "Analysis", "Synthesis"]

    report = response.json()
    assert report["document_type"] == "Eviction Notice"
    assert report["summary"] == REPLIES["Synthesis"]["summary"]
    # Values are normalised on the way through: "high" and a null date.
    assert report["risks"][0]["severity"] == "HIGH"
    assert report["deadlines"] == [{"description": "Date to vacate", "date_mentioned": "", "urgency": "IMMEDIATE"}]
    assert len(report["legal_referrals"]) == 4


def test_research_agent_is_given_the_governing_sections(client, provider):
    client.post("/analyse/text", json={"text": EVICTION_NOTICE})
    offered = provider.prompts["Research"]
    assert "Unlawful eviction of tenant" in offered  # Landlord and Tenant Act s.45
    assert "Termination after notice" in offered  # Landlord and Tenant Act s.38
    assert "Employment Act" not in offered


@pytest.mark.parametrize(
    "upload",
    [
        ("broken.pdf", b"this is not a pdf", "application/pdf"),
        ("scan.pdf", _blank_pdf(), "application/pdf"),
        ("empty.pdf", b"", "application/pdf"),
        ("empty.txt", b"", "text/plain"),
        ("spaces.txt", b" \n\t ", "text/plain"),
    ],
)
def test_unreadable_upload_is_refused_before_any_model_call(client, provider, upload):
    response = client.post("/analyse/file", files={"file": upload})
    assert response.status_code == 422
    assert "paste the text" in response.json()["detail"]
    assert provider.calls == []


def test_whitespace_only_text_is_refused_before_any_model_call(client, provider):
    response = client.post("/analyse/text", json={"text": "   \n  "})
    assert response.status_code == 422
    assert provider.calls == []


def test_readable_pdf_text_reaches_the_intake_agent(client, provider, monkeypatch):
    monkeypatch.setattr(agents.intake.IntakeAgent, "_extract_pdf_text", lambda self, raw: EVICTION_NOTICE)
    response = client.post("/analyse/file", files={"file": ("notice.pdf", b"%PDF-1.4", "application/pdf")})
    assert response.status_code == 200
    assert "THREE (3) DAYS" in provider.prompts["Intake"]


@pytest.mark.parametrize(
    "agent, reply, calls_made",
    [
        ("Intake", {}, ["Intake"]),
        ("Intake", None, ["Intake"]),
        ("Intake", "I could not read this document.", ["Intake"]),
        ("Research", {"statutes": [{"section": "Section 38"}]}, ["Intake", "Research"]),
        ("Analysis", {"risks": [{"clause": "x", "severity": "SEVERE"}]}, ["Intake", "Research", "Analysis"]),
        ("Synthesis", {"summary": None}, ["Intake", "Research", "Analysis", "Synthesis"]),
        (
            "Synthesis",
            {"summary": "ok", "your_rights": [{"right": "a right"}], "next_steps": []},
            ["Intake", "Research", "Analysis", "Synthesis"],
        ),
    ],
)
def test_model_reply_in_the_wrong_shape_returns_502(client, provider, agent, reply, calls_made):
    provider.replies[agent] = reply
    response = client.post("/analyse/text", json={"text": EVICTION_NOTICE})
    assert response.status_code == 502
    assert response.json() == {"detail": "The AI model returned a malformed response. Please retry."}
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    # The pipeline stops at the stage that failed.
    assert provider.calls == calls_made


def test_unexpected_error_still_answers_in_json_with_security_headers(provider, monkeypatch):
    async def explode(self, **kwargs):
        raise RuntimeError("details that must not reach the client")

    monkeypatch.setattr(main.limiter, "enabled", False)
    monkeypatch.setattr(main.OrchestratorAgent, "run", explode)
    client = TestClient(main.app, raise_server_exceptions=False)

    response = client.post("/analyse/text", json={"text": EVICTION_NOTICE})
    assert response.status_code == 500
    assert response.json() == {"detail": "Something went wrong on the server. Please retry."}
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"


# ── A slow model call must not freeze the API ─────────────────────────────────


def test_health_answers_while_an_analysis_is_in_flight(provider, monkeypatch):
    monkeypatch.setattr(main.limiter, "enabled", False)
    provider.hold = threading.Event()  # every model call waits here, like a slow provider
    results: dict = {}

    # Used as a context manager, TestClient sends every request to one event
    # loop, the way a single uvicorn worker does.
    with TestClient(main.app) as client:
        analysis = threading.Thread(
            target=lambda: results.update(analysis=client.post("/analyse/text", json={"text": EVICTION_NOTICE}))
        )
        health = threading.Thread(target=lambda: results.update(health=client.get("/health")))
        analysis.start()
        try:
            assert provider.in_flight.wait(timeout=10), "the analysis never reached the model"
            health.start()
            health.join(timeout=5)
            answered_while_in_flight = not health.is_alive()
        finally:
            provider.hold.set()
            analysis.join(timeout=30)
            if health.ident is not None:  # started
                health.join(timeout=30)

    assert answered_while_in_flight, "/health waited for the model call to finish"
    assert results["health"].status_code == 200
    assert results["analysis"].status_code == 200


# ── Operations ────────────────────────────────────────────────────────────────


def test_a_provider_error_is_logged_without_the_key_or_the_document(client, provider, caplog):
    provider.errors["Intake"] = status_error(401)
    with caplog.at_level(logging.WARNING):
        response = client.post("/analyse/text", json={"text": EVICTION_NOTICE})

    assert response.status_code == 502
    assert "Model provider request failed: APIStatusError, status 401" in caplog.text
    assert "test-key-not-used" not in caplog.text
    assert "THREE (3) DAYS" not in caplog.text


@pytest.mark.parametrize("proxy_is_trusted", [True, False])
def test_rate_limit_keys_on_the_client_only_when_the_proxy_is_trusted(provider, monkeypatch, proxy_is_trusted):
    """
    The limiter keys on the client address. Behind a reverse proxy, uvicorn
    takes that address from X-Forwarded-For only when the proxy is listed in
    FORWARDED_ALLOW_IPS (default: localhost). Otherwise every visitor shares
    the proxy's bucket. This wraps the app in the same uvicorn middleware.
    """
    monkeypatch.setattr(main.limiter, "enabled", True)
    main.limiter.reset()
    trusted = "testclient" if proxy_is_trusted else "127.0.0.1"
    behind_proxy = TestClient(ProxyHeadersMiddleware(main.app, trusted_hosts=trusted))

    def post_from(address: str) -> int:
        body = {"text": EVICTION_NOTICE}
        return behind_proxy.post("/analyse/text", json=body, headers={"X-Forwarded-For": address}).status_code

    try:
        for _ in range(config.RATE_LIMIT_PER_MINUTE):
            assert post_from("203.0.113.1") == 200
        assert post_from("203.0.113.1") == 429
        assert post_from("203.0.113.2") == (200 if proxy_is_trusted else 429)
    finally:
        main.limiter.reset()
