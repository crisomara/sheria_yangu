"""
Sheria Yangu — Streamlit demo, bring-your-own-key.

Every /analyse call is a real LLM spend (unlike a typical ML demo with zero
per-request inference cost), so this demo never touches a server-side API key.
Each visitor pastes their own free Google AI Studio key. Streamlit runs this
script on the server, so the key and the document are held in the server's
memory for the visitor's browser session: Streamlit keeps form values, and an
uploaded file, until the tab is closed or the session times out. They are sent
to Google's Gemini API for each analysis and are never logged or written to
disk. The pipeline itself keeps nothing between runs.

Originally built as a Gradio app targeting Hugging Face Spaces, but HF now requires
a PRO subscription for any Space with real compute (Gradio or Docker SDK) — only
static (no-backend) Spaces stay free. Rebuilt here for Streamlit Community Cloud
instead, the same free-hosting platform already proven for the Music Taste
Recommender project.

The logic behind the page (running the pipeline, the messages, the report's
markdown) lives in app/demo.py, where it is unit tested.

Run locally:
    streamlit run app/streamlit_app.py

Deploy: connect this repo to Streamlit Community Cloud (share.streamlit.io), set
this file as the entry point. No secrets need to be configured on the deployment
itself, since each visitor brings their own key.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st

import config
from app.demo import PASTED_TEXT, UPLOADED_FILE, analyse, escape_markdown, render_report
from knowledge.samples import EMPLOYMENT_CONTRACT_CLAUSE, EVICTION_NOTICE, POLICE_SUMMONS

EXAMPLES = {
    "Eviction notice": EVICTION_NOTICE,
    "Employment contract": EMPLOYMENT_CONTRACT_CLAUSE,
    "Police summons": POLICE_SUMMONS,
}

st.set_page_config(page_title="Sheria Yangu", page_icon="⚖️", layout="centered")

st.markdown(
    """
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Playfair+Display:wght@600;700;800&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">

<style>
  html, body, [class*="css"] { font-family: 'Inter', -apple-system, sans-serif; }

  .block-container { padding-top: 2rem; max-width: 760px; }

  /* Uganda flag colors (black / gold / red) used as a restrained accent palette
     rather than literally reproducing the flag. --ug-gold is for decoration
     (the divider, the scale, borders); gold text uses --ug-gold-text, which
     passes WCAG AA contrast on the page background. */
  :root {
    --ug-black: #1A1A1A;
    --ug-gold: #B8860B;
    --ug-gold-text: #7A5A00;
    --ug-red: #A6192E;
    --page-bg: #FBF8F2;
  }

  /* A visible, high-contrast keyboard focus ring on every control. Streamlit's
     own ring is a faint tint of the primary colour. Text fields and radio
     options get it on their visible box, since the native element inside is
     clipped or hidden. */
  button:focus-visible, [role="tab"]:focus-visible, a:focus-visible,
  [data-baseweb="input"]:focus-within, [data-baseweb="textarea"]:focus-within,
  label[data-baseweb="radio"]:has(input:focus-visible) {
    outline: 3px solid #1A1A1A !important;
    outline-offset: 2px !important;
  }

  /* The hero carries its own background, so its dark text stays readable if a
     visitor switches Streamlit to its dark theme. */
  .hero {
    text-align: center;
    background: var(--page-bg);
    border-radius: 12px;
    padding: 1rem 1rem 0.2rem;
    margin-bottom: 1.6rem;
  }

  .scale-svg { margin: 0 auto 0.5rem; display: block; }
  /* The beam tips once and settles, and stays still for visitors who ask for
     reduced motion. */
  .scale-beam {
    transform-origin: 100px 30px;
    animation: scale-tilt 4s ease-in-out 1;
  }
  @keyframes scale-tilt {
    0%   { transform: rotate(0deg); }
    25%  { transform: rotate(-5deg); }
    75%  { transform: rotate(5deg); }
    100% { transform: rotate(0deg); }
  }
  @media (prefers-reduced-motion: reduce) {
    .scale-beam { animation: none; }
  }

  .hero h1.hero-title {
    font-family: 'Playfair Display', Georgia, serif;
    font-weight: 800;
    font-size: 3.2rem;
    color: var(--ug-black);
    letter-spacing: -0.01em;
    margin: 0;
    padding: 0;
    line-height: 1.05;
  }
  .hero-subtitle {
    font-family: 'Playfair Display', Georgia, serif;
    font-style: italic;
    font-weight: 600;
    font-size: 1.15rem;
    color: var(--ug-gold-text);
    margin: 0.2rem 0 1rem;
  }

  .ug-divider {
    height: 5px;
    width: 180px;
    margin: 0.5rem auto 1.2rem;
    border-radius: 3px;
    background: linear-gradient(90deg,
      var(--ug-black) 0%, var(--ug-black) 33%,
      var(--ug-gold) 33%, var(--ug-gold) 66%,
      var(--ug-red) 66%, var(--ug-red) 100%);
  }

  .hero-intro {
    text-align: center;
    color: #4A4A4A;
    font-size: 1.02rem;
    max-width: 56ch;
    margin: 0 auto 1rem;
    line-height: 1.55;
  }

  .scope-box {
    background: #F3ECDC;
    border: 1px solid #E3D5B0;
    border-left: 4px solid var(--ug-gold);
    border-radius: 8px;
    padding: 1.1rem 1.3rem;
    margin-bottom: 1.6rem;
    font-size: 0.92rem;
    color: var(--ug-black);
  }
  .scope-box h2.scope-title {
    font-family: inherit;
    font-size: 1em;
    font-weight: 700;
    color: var(--ug-black);
    margin: 0 0 0.4rem;
    padding: 0;
    line-height: 1.4;
  }
  .scope-box ul { margin: 0.3rem 0 0.7rem 1.1rem; padding: 0; }
  .scope-box li { margin-bottom: 0.15rem; }
  .disclaimer-line {
    border-left: 4px solid var(--ug-red);
    background: #FBEAEA;
    border-radius: 6px;
    padding: 0.7rem 1rem;
    margin-top: 0.6rem;
    font-size: 0.88rem;
    color: #5A1A1A;
  }
</style>

<div class="hero">
  <svg class="scale-svg" width="110" height="100" viewBox="0 0 200 160" aria-hidden="true" focusable="false">
    <polygon points="70,150 130,150 105,130 95,130" fill="#1A1A1A"/>
    <rect x="97" y="30" width="6" height="100" fill="#1A1A1A"/>
    <circle cx="100" cy="30" r="6" fill="#B8860B"/>
    <g class="scale-beam">
      <line x1="30" y1="30" x2="170" y2="30" stroke="#1A1A1A" stroke-width="4"/>
      <line x1="30" y1="30" x2="30" y2="65" stroke="#1A1A1A" stroke-width="2"/>
      <path d="M10,65 Q30,90 50,65" fill="none" stroke="#B8860B" stroke-width="3"/>
      <line x1="170" y1="30" x2="170" y2="65" stroke="#1A1A1A" stroke-width="2"/>
      <path d="M150,65 Q170,90 190,65" fill="none" stroke="#B8860B" stroke-width="3"/>
    </g>
  </svg>
  <h1 class="hero-title">Sheria Yangu</h1>
  <div class="hero-subtitle">Know Your Rights, Uganda</div>
  <div class="ug-divider"></div>
  <div class="hero-intro">
    Paste a contract, notice, or summons and see what it says, what Ugandan law says,
    your rights, and your options, in plain language, in minutes.
  </div>
</div>

<div class="scope-box">
  <h2 class="scope-title">Scope of this system</h2>
  Covers eight common document types under Ugandan law: employment contracts, eviction
  notices, police summons, land and tenancy agreements, loan agreements, court orders,
  and government notices. It compares what your document says against what the named
  statute says. It does not review documents outside these categories, and it does not
  give strategic or tactical advice about what to do.
  <div class="disclaimer-line">
    ⚖️ <b>This is legal information, not legal advice.</b> The knowledge base and risk
    analysis have not been reviewed by a licensed advocate. For advice specific to your
    situation, consult a qualified advocate or contact the Uganda Law Society.
  </div>
</div>
""",
    unsafe_allow_html=True,
)

st.markdown(
    "Every analysis is a real AI request, so this demo runs on *your own* API key "
    "rather than a shared one. Get a free key at "
    "[aistudio.google.com/apikey](https://aistudio.google.com/apikey). "
    "It's used only for your requests and is never logged or written to disk; "
    "the server holds it in memory until you close this tab or the session times out.\n\n"
    "**Your document text is sent to Google's Gemini API to be analysed**, under the "
    "[Gemini API terms](https://ai.google.dev/gemini-api/terms) for your key. "
    "Don't paste anything you aren't willing to share with Google."
)

st.header("Analyse a document")

api_key = st.text_input("Your Google API key", type="password", placeholder="AIza...")

# A clicked example is applied here, before the widgets below are instantiated —
# session_state for a widget's key can only be set before that widget is
# created in a given run, not after (same pattern used in the Music
# Recommender demo's suggestion-click handling). An example is pasted text, so
# it also switches the input back from an upload.
pending_example = st.session_state.pop("_pending_example", None)
if pending_example is not None:
    st.session_state.document_text_area = pending_example
    st.session_state.input_source = PASTED_TEXT
elif "document_text_area" in st.session_state:
    # Streamlit drops the state of a widget that is not drawn in a run. Setting
    # it again keeps the pasted text while the upload option is showing.
    st.session_state.document_text_area = st.session_state.document_text_area

st.markdown("Or try a worked example:")
cols = st.columns(len(EXAMPLES))
for col, (label, text) in zip(cols, EXAMPLES.items(), strict=True):
    if col.button(label, use_container_width=True):
        st.session_state._pending_example = text
        st.rerun()

# Only the chosen input is analysed, so a file uploaded earlier can never
# stand in for the text on screen.
source = st.radio("What do you want to analyse?", (PASTED_TEXT, UPLOADED_FILE), key="input_source", horizontal=True)
uploaded_file = None
document_text = ""
if source == PASTED_TEXT:
    document_text = st.text_area(
        "Document text",
        height=250,
        key="document_text_area",
        max_chars=config.MAX_TEXT_LENGTH,
        placeholder="Paste a contract, notice, or summons here...",
    )
else:
    uploaded_file = st.file_uploader("Upload a PDF or .txt file", type=["pdf", "txt"], key="document_upload")
    if uploaded_file is not None:
        st.caption(f"Will analyse the uploaded file {escape_markdown(uploaded_file.name)}.")

if st.button("Analyse document", type="primary"):
    upload = (uploaded_file.name, uploaded_file.getvalue()) if uploaded_file is not None else None
    with st.spinner("Running the four-agent pipeline (this takes a moment)..."):
        outcome = analyse(api_key, source, document_text, upload)

    if outcome.report is not None:
        # A live region, so a screen reader announces the result while focus
        # stays on the button. Its text is fixed; nothing the visitor typed goes in.
        st.markdown('<div role="status">Report ready. It starts below.</div>', unsafe_allow_html=True)
        st.caption(f"Analysed: {escape_markdown(outcome.subject)}")
        st.markdown(render_report(outcome.report))
    elif outcome.level == "warning":
        st.warning(outcome.message)
    else:
        st.error(outcome.message)

st.markdown("---\nSource: [github.com/crisomara/sheria_yangu](https://github.com/crisomara/sheria_yangu)")
