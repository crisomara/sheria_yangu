"""The Analysis Agent must compare the document itself with the law itself.

It used to read the Intake model's retyped copy of the document and the
Research model's retyped copy of each statute, so a model that changed a word
on the way changed the legal comparison.
"""

import json

from tests.fakes import EVICTION_NOTICE, S38, S38_ID

STATUTES_HEADING = "RELEVANT UGANDAN STATUTES (text from the knowledge base):\n"


def _statutes_given_to_analysis(prompt: str) -> list[dict]:
    start = prompt.index(STATUTES_HEADING) + len(STATUTES_HEADING)
    return json.loads(prompt[start : prompt.index("\n\nCompare what the document says")])


def test_analysis_reads_the_original_document_and_the_knowledge_base_text(client, provider):
    # Both models change the wording on the way through.
    provider.replies["Intake"]["extracted_text"] = EVICTION_NOTICE.replace("THREE (3) DAYS", "THIRTY (30) DAYS")
    provider.replies["Research"]["statutes"][0]["text"] = "A landlord may end any tenancy on seven days' notice."

    response = client.post("/analyse/text", json={"text": EVICTION_NOTICE})
    assert response.status_code == 200

    prompt = provider.prompts["Analysis"]
    assert "THREE (3) DAYS" in prompt
    assert "THIRTY (30) DAYS" not in prompt
    assert json.dumps(S38["text"]) in prompt
    assert "seven days' notice" not in prompt


def test_research_passes_on_only_statutes_it_was_offered(client, provider):
    provider.replies["Research"] = {
        "statutes": [
            {"id": 9999, "relevance": "Not in the knowledge base."},
            {"id": S38_ID, "relevance": "Sets the notice a landlord must give."},
            {"id": S38_ID, "relevance": "The same statute again."},
        ]
    }

    response = client.post("/analyse/text", json={"text": EVICTION_NOTICE})
    assert response.status_code == 200

    assert _statutes_given_to_analysis(provider.prompts["Analysis"]) == [
        {
            "act": S38["act"],
            "section": S38["section"],
            "title": S38["title"],
            "text": S38["text"],
            "relevance": "Sets the notice a landlord must give.",
        }
    ]


def test_research_offers_each_statute_with_its_knowledge_base_id(client, provider):
    client.post("/analyse/text", json={"text": EVICTION_NOTICE})
    offered = provider.prompts["Research"]
    assert f'"id": {S38_ID},' in offered
