"""The evaluation must be able to fail. None of these tests calls a real model.

The old script passed a pipeline that only echoed the document back. These
tests run the new scoring against that echo pipeline, against the real
pipeline with a fake provider that cites the right law, and against one that
cites the wrong law.
"""

import asyncio
import json

import pytest

import config
from scripts import evaluate_pipeline as ev

CORRECT_CITATIONS = {
    "NOTICE TO VACATE": [
        ("HIGH", "The Landlord and Tenant Act, 2022, Section 38"),
        ("HIGH", "Landlord and Tenant Act s.45(1)"),
    ],
    "Grace Atim": [
        ("HIGH", "Employment Act 2006, s.58(3)"),
        ("MEDIUM", "Employment Act 2006, Section 54"),
    ],
    "SUMMONS TO ATTEND": [
        ("MEDIUM", "Constitution of Uganda 1995, Article 23"),
        ("LOW", "Police (Amendment) Act, 2006, Section 18 (Inserting Section 27A)"),
    ],
    "NOTICE OF TERMINATION OF TENANCY": [
        ("LOW", "The Landlord and Tenant Act, 2022, Section 38"),
    ],
}


def _analysis_reply(citations_by_marker: dict):
    """An Analysis reply that cites the law listed for whichever sample is in the prompt."""

    def reply(prompt: str) -> dict:
        marker = next(marker for marker in citations_by_marker if marker in prompt)
        risks = [
            {"clause": "a clause", "severity": severity, "legal_basis": basis, "plain_explanation": "x"}
            for severity, basis in citations_by_marker[marker]
        ]
        return {"risks": risks, "deadlines": [], "rights_gaps": []}

    return reply


def _run(pipeline) -> dict:
    return asyncio.run(ev.evaluate(pipeline))


def test_the_echo_control_fails_every_document():
    results = _run(ev.echo_pipeline)
    assert results["summary"]["documents_passed"] == 0
    assert results["summary"]["issues_raised_with_the_expected_citation"] == 0
    assert results["summary"]["all_passed"] is False


def test_the_pipeline_passes_when_it_cites_the_expected_law(provider):
    provider.replies["Analysis"] = _analysis_reply(CORRECT_CITATIONS)
    results = _run(ev.orchestrator_pipeline("test-key-not-used"))
    assert [row["passed"] for row in results["documents"]] == [True, True, True, True]
    assert results["summary"]["all_passed"] is True
    assert len(provider.calls) == 4 * len(ev.CASES)  # four agents per document, all through the real pipeline


def test_the_pipeline_fails_when_it_cites_the_wrong_section(provider):
    wrong = {marker: [("HIGH", "Employment Act 2006, Section 5")] for marker in CORRECT_CITATIONS}
    provider.replies["Analysis"] = _analysis_reply(wrong)
    results = _run(ev.orchestrator_pipeline("test-key-not-used"))
    # The employment clause cites the right Act but the wrong section; the
    # control is flagged HIGH. Nothing passes.
    assert results["summary"]["documents_passed"] == 0


def test_the_control_fails_when_a_lawful_notice_is_flagged_high():
    control = next(case for case in ev.CASES if case.no_high_risk)
    lawful = {"risks": [{"severity": "LOW", "legal_basis": "Landlord and Tenant Act, s.38"}]}
    flagged = {"risks": [{"severity": "HIGH", "legal_basis": "Landlord and Tenant Act, s.38"}]}
    assert ev.score_case(control, lawful)["passed"] is True
    assert ev.score_case(control, flagged)["passed"] is False


def test_a_pipeline_error_fails_the_document():
    async def broken(document):
        raise RuntimeError("provider down")

    results = _run(broken)
    assert results["summary"]["errors"] == len(ev.CASES)
    assert results["summary"]["documents_passed"] == 0
    assert results["documents"][0]["error"] == "RuntimeError"


S38 = ev.Citation("Landlord and Tenant Act s38", ev.LANDLORD_AND_TENANT, ("38",))
S27A = ev.Citation("Police s27A", ev.POLICE, ("18", "27a"))
ART28 = ev.Citation("Constitution Article 28", ev.CONSTITUTION, ("28",))
CONSTITUTION_1995 = ev.Citation("a year read as an article", ev.CONSTITUTION, ("1995",))


@pytest.mark.parametrize(
    "text, citation, expected",
    [
        ("The Landlord and Tenant Act, 2022, Section 38", S38, True),
        ("Landlord and Tenant Act s.38(2)(b)", S38, True),
        ("Landlord & Tenant Act, sections 38 and 45", S38, True),
        ("Landlord and Tenant Act, Section 3", S38, False),  # 3 is not 38
        ("Landlord and Tenant Act, Section 380", S38, False),
        ("Employment Act 2006, Section 38", S38, False),  # right number, wrong Act
        ("The Landlord and Tenant Act 2022", S38, False),  # no section at all
        ("Section 38; Employment Act 2006", S38, False),  # the section belongs to no Landlord Act part
        ("Police (Amendment) Act 2006, s.27A", S27A, True),
        ("Police (Amendment) Act 2006, Section 27", S27A, False),
        # A section counts only with the Act named in its own clause.
        ("Employment Act s.38, Landlord and Tenant Act s.3", S38, False),
        ("Contracts Act section 38 and the Landlord and Tenant Act", S38, False),
        ("Section 58 of the Landlord and Tenant Act and Section 38 of the Employment Act", S38, False),
        ("Section 58 of the Employment Act and Section 38 of the Landlord and Tenant Act", S38, True),
        ("Employment Act s.58, Landlord and Tenant Act s.38", S38, True),
        ("Section 38, Landlord and Tenant Act", S38, True),
        ("Landlord and Tenant Act, sections 45, 46, and 38", S38, True),  # the last of a ", and" list
        # The "s" of a possessive is not a section abbreviation.
        ("Uganda's 1995 Constitution, Art. 28", ART28, True),
        ("Uganda's 1995 Constitution", CONSTITUTION_1995, False),
        ("The tenant's 38 days under the Landlord and Tenant Act", S38, False),
    ],
)
def test_citation_matching(text, citation, expected):
    assert ev.cites(text, citation) is expected


def test_main_exits_with_1_on_the_echo_control(tmp_path, capsys):
    output = tmp_path / "echo.json"
    assert ev.main(["--echo-control", "--output", str(output)]) == 1
    written = json.loads(output.read_text(encoding="utf-8"))
    assert written["summary"]["documents_passed"] == 0
    assert "0 of 4 documents passed" in capsys.readouterr().out


def test_main_without_a_key_stops_before_any_model_call(monkeypatch, provider, tmp_path):
    monkeypatch.setattr(config, "USE_GOOGLE_API", True)
    monkeypatch.setattr(config, "GOOGLE_API_KEY", "")
    assert ev.main(["--output", str(tmp_path / "out.json")]) == 2
    assert provider.calls == []
    assert not (tmp_path / "out.json").exists()
