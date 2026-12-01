"""
Sheria Yangu - evaluation harness.

Runs the whole pipeline on the sample documents and scores it on the law it
cites. Each document lists the issues an analysis must raise, and the Act and
section that govern each one. An issue counts as raised only when a risk cites
that Act and that section together, in its legal basis or in what it says the
law says. A lawful control document must get no HIGH risk. A document passes
when all of its checks pass, and the script exits with status 1 if any fails.

The checks themselves are tested with a negative control: a pipeline that
echoes the document back as its finding must fail every document. Run it with
--echo-control (offline, no key needed); tests/test_evaluation.py runs it too,
along with the real pipeline against a fake provider.

These checks are a regression signal, not a legal review: the knowledge base
and the expected sections have not been reviewed by a licensed advocate.

Usage:
    python -m scripts.evaluate_pipeline                  # calls the configured model provider
    python -m scripts.evaluate_pipeline --echo-control   # offline, must report failures

Writes the scores and each report's risks to scripts/eval_results.json (or the
path given with --output) and prints a summary.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from knowledge.samples import EMPLOYMENT_CONTRACT_CLAUSE, EVICTION_NOTICE, LAWFUL_TENANCY_NOTICE, POLICE_SUMMONS
from mcp_tools.server import section_ids

Pipeline = Callable[[str], Awaitable[dict]]

DEFAULT_OUTPUT = Path(__file__).parent / "eval_results.json"


@dataclass(frozen=True)
class Citation:
    """One Act and the section numbers in it that count, e.g. the Landlord and Tenant Act s38."""

    label: str
    act_names: tuple[str, ...]  # lower case; any one of them must appear
    sections: tuple[str, ...]  # lower case section or article numbers; any one counts


@dataclass(frozen=True)
class Issue:
    """Something the analysis must raise, and the citations that raise it."""

    name: str
    citations: tuple[Citation, ...]


@dataclass(frozen=True)
class Case:
    """One sample document and what its analysis must, or must not, contain."""

    name: str
    document: str
    issues: tuple[Issue, ...] = ()
    no_high_risk: bool = False  # the control: a lawful document must not be flagged HIGH


LANDLORD_AND_TENANT = ("landlord and tenant act", "landlord & tenant act")
EMPLOYMENT = ("employment act",)
CONSTITUTION = ("constitution",)
POLICE = ("police act", "police (amendment) act", "police amendment act")

CASES = (
    Case(
        name="Eviction notice",
        document=EVICTION_NOTICE,
        issues=(
            Issue(
                "Three days' notice is shorter than the law requires",
                (Citation("Landlord and Tenant Act s38", LANDLORD_AND_TENANT, ("38",)),),
            ),
            Issue(
                "Removing belongings and changing the locks is an unlawful eviction",
                (Citation("Landlord and Tenant Act s45", LANDLORD_AND_TENANT, ("45",)),),
            ),
        ),
    ),
    Case(
        name="Employment contract clause",
        document=EMPLOYMENT_CONTRACT_CLAUSE,
        issues=(
            Issue(
                "Five days' notice is below the statutory notice period",
                (Citation("Employment Act s58", EMPLOYMENT, ("58",)),),
            ),
            Issue(
                "Ten working days of annual leave is below the statutory leave",
                (Citation("Employment Act s54", EMPLOYMENT, ("54",)),),
            ),
        ),
    ),
    Case(
        name="Police summons",
        document=POLICE_SUMMONS,
        issues=(
            Issue(
                "The summons says no lawyer is needed",
                (
                    Citation("Constitution Article 23", CONSTITUTION, ("23",)),
                    Citation("Constitution Article 28", CONSTITUTION, ("28",)),
                ),
            ),
            Issue(
                "The power to summon a witness and the offence of not attending",
                (Citation("Police (Amendment) Act s18, inserting s27A", POLICE, ("18", "27a")),),
            ),
        ),
    ),
    Case(name="Lawful tenancy notice (control)", document=LAWFUL_TENANCY_NOTICE, no_high_risk=True),
)


# A word that names an Act. "Act" keeps its capital, so "an unlawful act" in
# prose is not read as one.
_ACT_WORD = re.compile(r"\bAct\b|\b[Cc]onstitution\b")
# An Act's name, whose own "and" must not split it: capitalised words joined by
# spaces, "and", "&" or "of", ending in "Act" ("Landlord and Tenant Act").
_ACT_NAME = re.compile(r"(?:(?!Act\b)(?:[A-Z][\w'’]*|\([A-Z]\w*\))\s+(?:(?:and|&|of)\s+)?){1,8}Act\b")
_CLAUSE_BREAK = re.compile(r",|\band\b")


def _clauses(part: str) -> list[str]:
    """Splits a citation at commas and "and" so that each clause names one Act.

    A piece that names no Act joins the clause before it, or the first clause
    when it comes before any Act. "Landlord and Tenant Act, sections 38, 45 and
    46" and "Section 38, Landlord and Tenant Act" each stay whole, while
    "Employment Act s.38, Landlord and Tenant Act s.3" becomes two clauses.
    """
    names = [match.span() for match in _ACT_NAME.finditer(part)]
    cuts = [
        match.start()
        for match in _CLAUSE_BREAK.finditer(part)
        if not any(start < match.start() < end for start, end in names)
    ]
    clauses: list[str] = []
    leading = ""  # the text before the first Act
    for start, end in zip([0, *cuts], [*cuts, len(part)], strict=True):
        piece = part[start:end]
        if _ACT_WORD.search(piece):
            clauses.append(leading + piece)
            leading = ""
        elif clauses:
            clauses[-1] += piece
        else:
            leading += piece
    return clauses or [leading]


def cites(text: str, citation: Citation) -> bool:
    """True when one clause of `text` names both the Act and one of the sections.

    A section number counts only with the Act named in its own clause. Clauses
    end at semicolons, and at a comma or "and" between two Acts, so neither
    "Section 38; Employment Act" nor "Employment Act s.38, Landlord and Tenant
    Act s.3" pairs section 38 with the Landlord and Tenant Act.
    """
    for part in str(text).split(";"):
        for clause in _clauses(part):
            names_the_act = any(name in clause.lower() for name in citation.act_names)
            if names_the_act and set(section_ids(clause)) & set(citation.sections):
                return True
    return False


def _citation_texts(report: dict) -> list[str]:
    risks = report.get("risks") or []
    return [str(risk.get(field, "")) for risk in risks for field in ("legal_basis", "what_law_says")]


def score_case(case: Case, report: dict | None, error: str | None = None) -> dict:
    """Scores one report against one case."""
    row: dict = {"document": case.name, "error": error, "passed": False, "issues": [], "high_risks": None}
    if report is None:
        row["issues"] = [{"issue": issue.name, "raised": False} for issue in case.issues]
        return row

    texts = _citation_texts(report)
    for issue in case.issues:
        raised = any(cites(text, citation) for text in texts for citation in issue.citations)
        row["issues"].append({"issue": issue.name, "expected": [c.label for c in issue.citations], "raised": raised})

    high_risks = sum(1 for risk in report.get("risks") or [] if risk.get("severity") == "HIGH")
    row["high_risks"] = high_risks
    checks = [item["raised"] for item in row["issues"]]
    if case.no_high_risk:
        checks.append(high_risks == 0)
    row["passed"] = error is None and all(checks)
    row["risks"] = [
        {"severity": risk.get("severity"), "legal_basis": risk.get("legal_basis"), "clause": risk.get("clause")}
        for risk in report.get("risks") or []
    ]
    return row


async def evaluate(pipeline: Pipeline, cases: tuple[Case, ...] = CASES) -> dict:
    """Runs `pipeline` on every case and returns the scores and a summary."""
    rows = []
    for case in cases:
        start = time.perf_counter()
        report, error = None, None
        try:
            report = await pipeline(case.document)
        except Exception as e:  # noqa: BLE001 - one failing document is a result, not a crash
            error = type(e).__name__
        row = score_case(case, report, error)
        row["latency_seconds"] = round(time.perf_counter() - start, 2)
        rows.append(row)

    issues = [item for row in rows for item in row["issues"]]
    summary = {
        "documents": len(rows),
        "documents_passed": sum(row["passed"] for row in rows),
        "issues": len(issues),
        "issues_raised_with_the_expected_citation": sum(item["raised"] for item in issues),
        "errors": sum(row["error"] is not None for row in rows),
        "average_latency_seconds": round(sum(row["latency_seconds"] for row in rows) / len(rows), 2) if rows else 0,
    }
    summary["all_passed"] = summary["documents_passed"] == summary["documents"]
    return {"summary": summary, "documents": rows}


async def echo_pipeline(document: str) -> dict:
    """The negative control: reports the document itself as a HIGH risk and a deadline."""
    finding = {
        "clause": document,
        "severity": "HIGH",
        "what_document_says": document,
        "what_law_says": document,
        "legal_basis": document,
        "plain_explanation": document,
    }
    return {
        "document_type": "Other",
        "summary": document,
        "your_rights": [document],
        "risks": [finding],
        "deadlines": [{"description": document, "date_mentioned": document, "urgency": "IMMEDIATE"}],
        "next_steps": [document],
    }


def orchestrator_pipeline(api_key: str) -> Pipeline:
    """The real four-agent pipeline, calling the configured model provider."""
    from agents.orchestrator import OrchestratorAgent

    async def run(document: str) -> dict:
        """One document through the four agents."""
        return await OrchestratorAgent(api_key=api_key).run(document_text=document)

    return run


def main(argv: list[str] | None = None) -> int:
    """Scores the pipeline (or the echo control) and returns 0 if every document passed, 1 if not, 2 with no key."""
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[1], formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--echo-control", action="store_true", help="score the echo pipeline instead (offline)")
    parser.add_argument("--output", type=Path, help=f"where to write the results (default {DEFAULT_OUTPUT.name})")
    args = parser.parse_args(argv)

    if args.echo_control:
        pipeline, label = echo_pipeline, "echo control (every document should fail)"
    else:
        from config import get_api_key
        from utils.errors import ConfigurationError

        try:
            api_key = get_api_key()
        except ConfigurationError as e:
            print(f"No API key: {e}")
            return 2
        pipeline, label = orchestrator_pipeline(api_key), "pipeline"

    print(f"Evaluating the {label} on {len(CASES)} documents...")
    results = asyncio.run(evaluate(pipeline))
    for row in results["documents"]:
        status = "PASS" if row["passed"] else "FAIL"
        detail = f" ({row['error']})" if row["error"] else ""
        print(f"  {status}  {row['document']}{detail}")
        for item in row["issues"]:
            print(f"        {'raised ' if item['raised'] else 'MISSING'}  {item['issue']}")
        if row["high_risks"]:
            print(f"        HIGH risks: {row['high_risks']}")

    summary = results["summary"]
    print(
        f"\n{summary['documents_passed']} of {summary['documents']} documents passed; "
        f"{summary['issues_raised_with_the_expected_citation']} of {summary['issues']} issues raised "
        "with the expected citation."
    )

    output = args.output or (None if args.echo_control else DEFAULT_OUTPUT)
    if output is not None:
        output.write_text(json.dumps({"run": label, **results}, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {output}")
    return 0 if summary["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
