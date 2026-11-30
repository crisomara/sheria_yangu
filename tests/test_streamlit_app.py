"""Smoke tests for the Streamlit demo. No real model is called."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

from knowledge.samples import EVICTION_NOTICE

APP = Path(__file__).resolve().parent.parent / "app" / "streamlit_app.py"


def test_streamlit_app_renders():
    # No key is entered, so the page never builds an orchestrator or calls a model.
    at = AppTest.from_file(str(APP), default_timeout=60)
    at.run()
    assert not at.exception


def test_a_worked_example_runs_through_the_pipeline(provider):
    # The `provider` fixture puts a fake model behind every agent.
    at = AppTest.from_file(str(APP), default_timeout=60)
    at.run()
    next(button for button in at.button if button.label == "Eviction notice").click().run()
    assert at.text_area[0].value == EVICTION_NOTICE

    at.text_input[0].set_value("test-key-not-used")
    next(button for button in at.button if button.label == "Analyse document").click().run()

    assert not at.exception
    assert provider.calls == ["Intake", "Research", "Analysis", "Synthesis"]
    report = "\n".join(block.value for block in at.markdown)
    assert "## Eviction Notice" in report
    assert "### Legal referrals" in report
