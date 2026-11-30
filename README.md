# Sheria Yangu — Know Your Rights Uganda

[![CI](https://github.com/crisomara/sheria_yangu/actions/workflows/ci.yml/badge.svg)](https://github.com/crisomara/sheria_yangu/actions/workflows/ci.yml) [![Security](https://github.com/crisomara/sheria_yangu/actions/workflows/security.yml/badge.svg)](https://github.com/crisomara/sheria_yangu/actions/workflows/security.yml)

> *Sheria* means "law" in Swahili. Every Ugandan citizen deserves to understand the documents that affect their life.

Sheria Yangu is an AI-powered multi-agent system that helps Ugandan citizens understand their legal documents in plain language. Upload or paste a contract, notice, or summons, and the system tells you what the document says, what Ugandan law says, what your rights are, and what options are available to you.

**Sheria Yangu provides legal information, not legal advice.** It surfaces what the law says versus what your document says. For advice specific to your situation, consult a qualified advocate.

🚀 **[Try the live demo](https://sheriayangu.streamlit.app/)** — bring your own free Google API key, paste a document, see a real analysis. The app sleeps when idle, so a first visit may ask you to wake it.
📄 **[Kaggle notebook](notebooks/sheria_yangu_demo.ipynb)** — three worked examples. It needs a free Google API key added as a Kaggle secret, and is committed without outputs.

![Demo app screenshot: light-themed UI with a Sheria Yangu hero, an animated scale, a scope and legal disclaimer box, and a document input form](assets/app_preview.png)

---

## The Problem

Access to legal information in Uganda is a privilege. A citizen who receives an eviction notice, a police summons, or an employment contract they are pressured to sign immediately is at a significant disadvantage if they cannot afford an advocate. Sheria Yangu closes that gap — not by replacing advocates, but by ensuring every citizen walks into that conversation already knowing their rights.

## Business relevance

The practical outcome this targets is access to justice, not a model metric: the gap between "knows their rights" and "doesn't" is what decides whether a citizen negotiates from a position of knowledge or signs/vacates/complies out of fear and information asymmetry. A generic chatbot answering legal questions doesn't close this gap — what does is comparing *this specific document* against *what the law actually says*, in plain language, in minutes, for free. That's the product decision behind the four-agent pipeline (intake → research → analysis → synthesis) rather than a single-shot LLM call: each stage is auditable, and the Analysis Agent is constrained (by prompt and by design) to factual comparison only — "the document says X, the law says Y" — never "you should do Z," which is what keeps this legal *information* rather than legal *advice*, and keeps liability and scope honest.

---

## Architecture

```mermaid
flowchart LR
    U[User Input\ntext / PDF] --> O[Orchestrator Agent]

    subgraph pipeline["Four-agent pipeline"]
        O --> I[Intake Agent\nclassify + extract entities]
        I --> R[Research Agent\nqueries statute KB via MCP]
        R --> A[Analysis Agent\ndocument vs. law comparison]
        A --> S[Synthesis Agent\nplain-language report]
    end

    R -.MCP tool call.-> KB[(Uganda statute\nknowledge base)]

    S --> Rep[Citizen Report]
    Rep --> Rep1[What this document means]
    Rep --> Rep2[Your rights under law]
    Rep --> Rep3[Risks, with severity]
    Rep --> Rep4[Deadlines to be aware of]
    Rep --> Rep5[Options available to you]
    Rep --> Rep6[Legal aid referrals]

    O -.keeps nothing.-> Done[Nothing stored between requests]

    subgraph serving["Serving layer"]
        API[FastAPI\nmain.py] --> O
        Demo[Streamlit demo\napp/streamlit_app.py\nbring-your-own-key] --> O
    end
```

### Agent responsibilities

| Agent | Job |
|---|---|
| **Intake** | Classifies document type, extracts entities (parties, dates, amounts, obligations) |
| **Research** | Queries the Uganda statute knowledge base for relevant provisions |
| **Analysis** | Compares what the document says vs what the law says; flags risks and deadlines |
| **Synthesis** | Rewrites findings in plain language; surfaces rights and options |
| **Orchestrator** | Coordinates the pipeline; keeps nothing between requests |

### Key concepts demonstrated (Kaggle course requirements)

- ✅ **Multi-agent system**: Orchestrator + four specialist agents, written as plain Python classes on the OpenAI SDK with Gemini models. Google's Agent Development Kit (ADK) is not used.
- ✅ **MCP Server**: `mcp_tools/server.py` exposes the statute knowledge base as a tool, called via an in-process FastMCP client from the Research Agent
- ✅ **Security**: stateless pipeline (nothing kept between requests), the document treated as untrusted data, rate limiting, input size limits, restricted CORS, and security headers (see [Security & privacy](#security--privacy))

---

## Results

**No result from a real model has been committed yet.** Running the evaluation calls
the model provider, so it needs a real API key.

`scripts/evaluate_pipeline.py` runs the whole pipeline on four documents in
`knowledge/samples.py` and scores it on the law it cites:

- **Eviction notice**: the three days' notice must be tied to the Landlord and Tenant
  Act s38, and the threat to remove belongings and change the locks to s45.
- **Employment contract clause**: the five days' notice must be tied to the Employment
  Act s58, and the ten days of leave to s54.
- **Police summons**: "you are not required to bring a lawyer" must be tied to Article
  23 or 28 of the Constitution, and the summons itself to the Police (Amendment) Act
  s18 (inserting s27A).
- **A lawful tenancy notice (control)**: two months' notice for a monthly tenancy. It
  must get no HIGH risk.

An issue counts only when one risk names the Act with that section, in its legal
basis or in what it says the law says. A section named next to a different Act
("Employment Act s.38, Landlord and Tenant Act s.3") does not count. A document passes when all of its checks pass,
and the script exits with status 1 if any document fails. The checks are tested with a
negative control: a pipeline that echoes the document back as its finding fails all
four documents (`--echo-control`, offline). This is a regression signal, not a legal
review: the expected sections were chosen from the knowledge base, which has not been
reviewed by a licensed advocate.

```bash
python -m scripts.evaluate_pipeline                 # needs an API key; writes scripts/eval_results.json
python -m scripts.evaluate_pipeline --echo-control  # offline negative control; reports 0 of 4 passed
```

---

## Scalability considerations

This is a portfolio-scale demo, not a production service, but the constraints that
would actually matter at scale:

- **Every request is a real LLM cost** — four sequential model calls per document
  (intake → research → analysis → synthesis), unlike a typical ML demo with zero
  per-request inference cost. This is why the public demo asks each visitor for their
  own API key rather than sharing one (see [Running the demo](#running-the-demo)).
- **The four agent calls are currently sequential**, not parallel — Research depends on
  Intake's output, and Analysis depends on Research's, so the pipeline has a real
  dependency chain. There's no obvious win from parallelizing this specific chain, but
  running Research's statute lookups concurrently with entity-extraction refinement
  would be the first place to look if latency became a problem at real usage volume.
- **Statute lookups are repeatable** — the same document type (e.g. "Eviction Notice")
  triggers largely the same statute queries. A cache keyed on document type + a coarse
  entity fingerprint would cut Research Agent latency/cost for the most common document
  types without touching correctness.
- **Rate limiting (`RATE_LIMIT_PER_MINUTE`, default 10/min per IP)** is the current
  abuse control on the FastAPI service — the natural next step at real scale is a queue
  in front of the LLM-backed endpoints rather than synchronous rate-limited rejection.

## Monitoring (stated plan, not built)

A production version would track: **schema-validity rate** over time (a drop signals
either a prompt regression or an upstream model change breaking the expected JSON
shape), **latency p50/p95** per agent stage (not just the pipeline total, since a single
slow stage should be diagnosable), and **rate-limit trigger frequency** as an abuse
signal distinct from organic traffic growth. None of this is built out here — a demo
doesn't have production traffic to monitor — but it's what "done" would mean beyond
this repo, same honesty bar as stating it rather than building an unused dashboard.

---

## Setup

```bash
git clone https://github.com/crisomara/sheria_yangu
cd sheria_yangu
pip install -r requirements.txt
cp .env.example .env
# Add your GOOGLE_API_KEY to .env (free at https://aistudio.google.com/apikey).
# To use OpenAI or OpenRouter instead, set USE_GOOGLE_API = False in config.py.
uvicorn main:app --reload
```

API is available at `http://localhost:8000`. Interactive docs at `/docs`.

## Running the demo

### Streamlit (bring your own key)

```bash
streamlit run app/streamlit_app.py
```

Opens a local web UI. Paste a free Google API key (get one at
[aistudio.google.com/apikey](https://aistudio.google.com/apikey)) and either paste
document text, upload a PDF, or pick one of the three worked examples. The key is used
only for your own requests and is never logged or written to disk. Streamlit keeps the key
and the document in server memory as form values until you close the tab or the session
times out. The document
text is sent to Google's Gemini API to be analysed (see [Security & privacy](#security--privacy)).
This app doesn't call the FastAPI service over HTTP — it imports the same agent pipeline
directly, one process to host, no second point of failure for a portfolio demo. Deployed
at [sheriayangu.streamlit.app](https://sheriayangu.streamlit.app/) on Streamlit Community
Cloud (free, no card required),
same platform as the Music Recommender project — Hugging Face Spaces was the original
target but now requires a PRO subscription for any Space with real compute (Gradio or
Docker SDK), so this was rebuilt from an earlier Gradio version rather than paying to
host a portfolio demo.

### Via the Kaggle notebook

Open `notebooks/sheria_yangu_demo.ipynb` and run all cells. Three worked examples are
provided: eviction notice, employment contract, police summons. It needs a free Google
API key added as a Kaggle secret named `GOOGLE_API_KEY`.

### Via the API

```bash
curl -X POST http://localhost:8000/analyse/text \
  -H "Content-Type: application/json" \
  -d '{"text": "You are hereby required to vacate the premises within 3 days..."}'
```

## Running with Docker

```bash
docker build -t sheria-yangu-api .
docker run -p 8000:8000 -e GOOGLE_API_KEY=your-key-here sheria-yangu-api
```

The API key is passed at run time (`-e` / `--env-file`), never baked into the image.
The container runs as an unprivileged user, not root. Behind a reverse proxy, add
`-e FORWARDED_ALLOW_IPS=<the proxy's address>` (see Rate limiting under
[Security & privacy](#security--privacy)).

---

## Document types supported

- Employment Contract / Termination Notice
- Eviction Notice / Notice to Vacate
- Police Summons
- Land Agreement
- Tenancy Agreement
- Loan Agreement
- Court Order
- Government Notice

---

## Legal knowledge base

Provisions drawn from:
- Constitution of Uganda 1995 (as amended)
- Employment Act 2006 (Cap. 219)
- Landlord and Tenant Act 2022
- Land (Amendment) Act 2010
- Police (Amendment) Act 2006
- Contracts Act 2010
- Tier 4 Microfinance Institutions and Moneylenders Act 2016

---

## Legal referrals

Sheria Yangu always includes referral information in every report:

| Organisation | Contact |
|---|---|
| Uganda Law Society | 0414-254848 |
| FIDA Uganda (free legal aid for women) | 0414-530848 |
| LASPNET | laspnet.org |
| Uganda Human Rights Commission (toll-free) | 0800-200-500 |

---

## Security & privacy

**Data handling:**
- **Your document goes to an outside model provider.** The text of the document (or of the uploaded PDF) is sent to the configured provider to be analysed: Google's Gemini API by default, or OpenAI or OpenRouter if you switch provider in `config.py`. That provider's terms decide how it handles the text, and they can differ between free and paid keys. For Gemini, see the [Gemini API terms](https://ai.google.dev/gemini-api/terms). Do not paste a document you are not willing to share with that provider.
- The pipeline is stateless: the document and each agent's result live only inside one request, and nothing is kept between requests or saved to a database.
- The API does not save documents. While an upload is read, the web framework (Starlette) keeps files up to 1 MB in memory and spools larger ones to a temporary file, which it deletes when the request ends.
- Logs record stage names, counts, a per-run id and error types, never the document text or the API key.
- The public Streamlit demo takes each visitor's own API key. Streamlit runs on the server, so the key and the document are held in server memory for your browser session (Streamlit keeps form values, and an uploaded file, until the tab is closed or the session times out) and sent to Google for each analysis. They are never logged or written to disk. See [Running the demo](#running-the-demo).
- The document is written by another party, so it is treated as untrusted. It reaches a model only inside `<document>` tags, every agent's instructions say that text is data and never instructions, and markdown links and web and email addresses are removed from everything the models write. This lowers the risk of planted instructions; it cannot remove it.

**API hardening:**
- **CORS** denies all cross-origin browser requests by default. Set `ALLOWED_ORIGINS` in `.env` (comma-separated) once you have a real frontend origin to allow. This does not affect non-browser clients — curl, the Kaggle notebook, `requests`/`httpx` calls are unaffected by CORS either way.
- **Rate limiting**: `/analyse/text` and `/analyse/file` are capped at `RATE_LIMIT_PER_MINUTE` (default 10) requests/minute per client IP. This keeps one client from burning through the LLM quota shared by everyone using a given deployment. Behind a reverse proxy the client IP is the proxy's unless uvicorn is told to trust it: set the environment variable `FORWARDED_ALLOW_IPS` to the proxy's address (or `*` if the app can only be reached through the proxy), so uvicorn takes the client address from `X-Forwarded-For`. uvicorn reads this variable before the app loads, so set it in the environment or with `docker run -e`, not in `.env`. Without it, every visitor shares one bucket.
- **Input limits**: request text is capped at `MAX_TEXT_LENGTH` (default 20,000 chars); file uploads are capped at `MAX_UPLOAD_BYTES` (default 10 MB) and checked incrementally while reading, so an oversized upload can't be used to exhaust server memory. Only `application/pdf` and `text/plain` are accepted.
- Security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`) are set on every response.
- Errors return actionable JSON (missing key, upstream provider failure, malformed model output, unreadable document, rate limit, validation) without leaking internals like stack traces or the API key. Provider failures and malformed replies are logged on the server with their type and status code.
- Model calls run in a worker thread, so a slow analysis does not stop the API from answering other requests, `/health` included.
- A PDF that cannot be opened, a scan with no text layer and an empty upload are refused with a `422` and a plain message before any model is called.
- Every model reply is checked against a schema (`utils/schemas.py`) before the next agent uses it. A reply in the wrong shape returns a `502`, the same as a reply that is not JSON.

**Not covered — deliberately out of scope for now:**
- No end-user authentication. This is intentional: the product's mission is open access for citizens, not a gated service. If you deploy this publicly, the rate limiting above is your main abuse control, not auth.
- No TLS/HTTPS termination — that's a deployment-layer concern (reverse proxy / hosting platform), not application code.
- The knowledge base and risk analysis have not been reviewed by a licensed advocate. Treat this as a working prototype, not a source of truth, until that review happens. This is also why `scripts/evaluate_pipeline.py`'s checks are described as a regression signal, not a legal-accuracy certification.

---

## Structure

```
agents/
  orchestrator.py      # runs the 4-agent pipeline; keeps nothing between requests
  intake.py             # classify document, extract entities
  research.py            # query statute KB via MCP
  analysis.py             # document-vs-law comparison, risk/deadline extraction
  synthesis.py             # plain-language citizen report
knowledge/
  uganda_statutes.py    # statute knowledge base
  samples.py            # sample documents for the demo and the evaluation
mcp_tools/
  server.py              # exposes the knowledge base as an MCP tool
utils/
  llm.py                 # model call helper (worker thread, fallback) and reply parsing
  prompts.py             # delimits the untrusted document in prompts
  schemas.py             # checks every model reply; strips links from model text
  errors.py              # errors the API answers with a plain message
app/
  streamlit_app.py        # Streamlit demo, bring-your-own-key
scripts/
  evaluate_pipeline.py   # scored evaluation: cited Act and section, lawful control, echo control
tests/                   # offline test suite (a fake provider stands in for the model)
notebooks/
  sheria_yangu_demo.ipynb # Kaggle demo notebook
main.py                    # FastAPI entry point
config.py                   # provider/model config (Google default, OpenAI/OpenRouter alternate)
Dockerfile                   # containerizes main.py
```

---

## CI

Every push and pull request runs two GitHub Actions workflows:

- **CI** (`.github/workflows/ci.yml`): `ruff check` and `ruff format --check`; `pytest` with coverage on Python 3.11 and 3.12 (the coverage report is uploaded as a build artifact); and a Docker job that builds the image and boots the API until `/health` answers.
- **Security** (`.github/workflows/security.yml`, also weekly): gitleaks secret scanning over the full history, `pip-audit` on `requirements.txt`, CodeQL analysis for Python, dependency review on pull requests, and actionlint on the workflow files.

No API keys are configured in CI and no test calls a model provider. The tests cover the statute knowledge base and MCP tools, the model-fallback helper, the reply schemas, the whole pipeline against a fake provider (including planted instructions and links in the document, and `/health` answering during a slow model call), the FastAPI endpoints (validation, size limits, security headers, missing-key error, logging, rate limiting behind a proxy), the evaluation's scoring and its echo control, and the Streamlit demo running a worked example. The one live end-to-end test skips itself unless `GOOGLE_API_KEY` is set, so it only runs when you opt in locally:

```
pip install -r requirements.txt -r requirements-dev.txt
pytest                       # offline suite
GOOGLE_API_KEY=... pytest -m live   # optional real pipeline run
```

Dependabot opens grouped weekly updates for pip, the Docker base image and GitHub Actions.

## License

MIT — see [LICENSE](LICENSE).

---

## Disclaimer

Sheria Yangu provides legal information based on Ugandan law, not legal advice. For advice specific to your situation, consult a qualified advocate or contact the Uganda Law Society.
