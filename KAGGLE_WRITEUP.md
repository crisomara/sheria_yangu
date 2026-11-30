# Sheria Yangu: Know Your Rights Uganda

**Track:** Agents for Good
**Tagline:** A multi-agent AI system that tells Ugandan citizens what their legal documents actually mean, in plain language.

---

## The Problem

Access to legal information in Uganda is a privilege.

When a tenant receives an eviction notice, an employee is handed a contract to sign on the spot, or a citizen receives a police summons, they are at a significant disadvantage if they cannot afford an advocate. Legal aid organisations exist but are stretched thin.

The result: people sign contracts that fall short of their statutory rights, vacate homes based on unlawful notices, and attend police interviews without knowing their rights.

Sheria Yangu addresses this gap directly. Not by replacing advocates, but by helping every citizen walk into that conversation already knowing their rights.

---

## Why Agents?

This problem is not a single-step lookup. Understanding a legal document requires:

1. **Classification**: what kind of document is this?
2. **Research**: what Ugandan law applies?
3. **Reasoning**: where does the document diverge from what the law requires?
4. **Communication**: how do you explain this to someone with no legal training?

Each step needs a different prompt and a different output shape. Splitting the work into agents gives each step its own instructions and its own checked output schema, and makes the system auditable step by step.

---

## Architecture

```
User Input (text / PDF)
        |
        v
┌─────────────────────┐
│  Orchestrator Agent │  Runs the four agents in order; keeps nothing between requests
└─────────────────────┘
   |        |        |        |
   v        v        v        v
Intake  Research  Analysis  Synthesis
Agent    Agent     Agent     Agent
   |        |        |        |
   +--------+--------+--------+
                |
                v
        Structured Report
  ┌─────────────────────────────┐
  │ What this document means    │
  │ Your rights under Ugandan   │
  │ law (with citations)        │
  │ Risks flagged by severity   │
  │ Deadlines to be aware of    │
  │ Options available to you    │
  │ Legal aid referrals         │
  └─────────────────────────────┘
```

### Agent responsibilities

Models are those set in `config.py` for the default provider, Google's Gemini API. On a 402 or 429 from the provider, each call falls back to `gemini-3.1-flash-lite`.

| Agent | Model | Job |
|---|---|---|
| Intake | gemini-3.6-flash | Classifies document type, extracts entities |
| Research | gemini-3.6-flash | Picks the relevant statutes from those the MCP knowledge base returns |
| Analysis | gemini-3.1-pro-preview | Compares the document with the law |
| Synthesis | gemini-3.6-flash | Plain-language citizen report |
| Orchestrator | none | Coordinates the pipeline |

### Why a reasoning model for Analysis?

The Analysis Agent does the hardest step: comparing each clause of the document with the statutory text and identifying gaps. It uses Gemini's reasoning tier (`gemini-3.1-pro-preview`), which needs a billed Google Cloud project; without one, the call falls back to `gemini-3.1-flash-lite`. The other agents use `gemini-3.6-flash`.

---

## Key Concepts Demonstrated

### 1. Multi-Agent System
Five agents with explicit roles, structured input/output contracts, and an orchestrator that runs them in sequence. Each agent is independently testable, and every agent's reply is checked against a pydantic schema before the next one uses it. The agents are plain Python classes on the OpenAI SDK. Google's Agent Development Kit (ADK) is not used.

### 2. Custom MCP Server
`mcp_tools/server.py` exposes the Uganda statute knowledge base as three registered tools, called by the Research Agent through an in-process FastMCP client:
- `lookup_statutes(document_type, context)`: finds relevant provisions, ranked so the governing sections come first
- `list_acts()`: lists all Acts in the knowledge base
- `get_section(act_name, section)`: retrieves a specific section by its exact number

### 3. Grounded comparison
The Analysis Agent reads the document exactly as the citizen supplied it and the statute text exactly as it is in the knowledge base. The Research Agent only chooses statutes by their knowledge-base id, so no model retypes the law on the way.

### 4. Security and privacy
- The pipeline is stateless: nothing is kept between requests or written to a database
- The document text is sent to the model provider (Google's Gemini API by default) to be analysed
- The document is treated as untrusted: it reaches a model only inside `<document>` tags, the prompts say it is data and never instructions, and markdown links and web and email addresses are removed from model output
- Logs carry counts, run ids and error types, never document text or the API key

---

## The Legal Information vs Legal Advice Distinction

Every agent in the pipeline is instructed to surface **legal information** (what the law says) rather than **legal advice** (what the citizen should do).

This distinction is:
- **Legally required**: providing legal advice without a licence violates Uganda's Advocates Act Cap 267
- **Ethically important**: an AI system should not substitute for professional legal judgment
- **Stated in the prompts**: the Analysis and Synthesis prompts forbid directive language. This is an instruction to the model, not a guarantee, which is why every report carries a disclaimer

Every report ends with referrals to the Uganda Law Society, FIDA Uganda, LASPNET, and the Uganda Human Rights Commission.

---

## Legal Knowledge Base

Provisions summarised from official Uganda Law Reform Commission publications (70 entries in `knowledge/uganda_statutes.py`):

| Act | Provisions covered |
|---|---|
| Constitution of Uganda 1995 | Articles 23, 24, 26, 28 |
| Employment Act 2006 | Sections 5, 6, 7, 25, 32, 40, 41, 53, 54, 55, 56, 57, 58, 65, 69 |
| The Landlord and Tenant Act, 2022 | Sections 3, 4, 6, 7, 9, 10, 12, 14, 19, 21, 24, 26, 30, 38, 45 |
| The Contracts Act, 2010 | Sections 10, 11, 13, 14, 15, 19, 23, 25, 33, 47, 51, 61, 64, 66, 68 |
| Police (Amendment) Act, 2006 | Sections 2, 4, 11, 12, 13, 14, 15, 18 (inserting 27A), 20, 21, 26, 29, 31 |
| The Land (Amendment) Act, 2010 | Sections 1, 2 (inserting 32A), 3, 5 |
| Tier 4 Microfinance Institutions and Moneylenders Act 2016 | Section 78 |

The knowledge base has not been reviewed by a licensed advocate.

---

## Document Types Supported

- Employment Contract / Termination Notice
- Eviction Notice / Notice to Vacate
- Police Summons
- Land Agreement
- Tenancy Agreement
- Loan Agreement
- Court Order
- Government Notice

---

## Impact

Uganda has a population of approximately 48 million people. The majority live outside urban centres with limited access to legal services. Sheria Yangu is designed for:

- Low-literacy adaptation (plain language output)
- Low-bandwidth environments (text-only, no images required)
- Mobile-first delivery (API-first architecture that could be wrapped in SMS or WhatsApp)

The system is not a replacement for advocates. It is the layer that helps citizens be informed before they need one.

---

## Setup

```bash
git clone https://github.com/crisomara/sheria_yangu
cd sheria_yangu
pip install -r requirements.txt
cp .env.example .env
# Add your GOOGLE_API_KEY to .env (free at https://aistudio.google.com/apikey)
streamlit run app/streamlit_app.py        # the demo, with three worked examples
python -m scripts.evaluate_pipeline       # the scored evaluation (calls the model)
```

---

*Sheria Yangu provides legal information based on Ugandan law, not legal advice.*
*For advice specific to your situation, contact the Uganda Law Society: 0414-254848*
