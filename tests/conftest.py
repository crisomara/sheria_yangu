"""Fixtures shared by the API and pipeline tests. None of them reach a model provider."""

import pytest
from fastapi.testclient import TestClient

import config
import main
import utils.llm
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

    def open_client(**settings):
        # Every client the pipeline builds goes through utils.llm.make_client.
        fake.client_settings.append(settings)
        return fake

    monkeypatch.setattr(utils.llm, "OpenAI", open_client)
    monkeypatch.setattr(config, "USE_GOOGLE_API", True)
    monkeypatch.setattr(config, "GOOGLE_API_KEY", "test-key-not-used")
    return fake
