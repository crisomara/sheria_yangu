"""Fixtures shared by the API and pipeline tests. None of them reach a model provider."""

import pytest
from fastapi.testclient import TestClient

import agents.analysis
import agents.intake
import agents.research
import agents.synthesis
import config
import main
from tests.fakes import FakeProvider


@pytest.fixture
def client(monkeypatch):
    # Rate limiting is covered by slowapi itself; disable it so test order can't trip it.
    monkeypatch.setattr(main.limiter, "enabled", False)
    return TestClient(main.app)


@pytest.fixture
def provider(monkeypatch):
    """Puts a FakeProvider behind every agent and configures a dummy key."""
    fake = FakeProvider()
    for module in (agents.intake, agents.research, agents.analysis, agents.synthesis):
        monkeypatch.setattr(module, "OpenAI", lambda **kwargs: fake)
    monkeypatch.setattr(config, "USE_GOOGLE_API", True)
    monkeypatch.setattr(config, "GOOGLE_API_KEY", "test-key-not-used")
    return fake
