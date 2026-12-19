# LaneSure Claims Desk Assistant — RAGnarök

**Built at FDE Academy Hackathon RAGnarök** · FDE Academy Founding Summit, Goa · 18 to 19 December 2026 · Hiring partner: Algoleap

A grounded claims assistant for LaneSure General Insurance (fictional motor insurer) that answers plain-language questions from LaneSure's documents and read-only claims database, cites the deciding clause, shields role-restricted data, and declines what it must.

| | |
|---|---|
| Live assistant | https://fde-academy-hackathon-ragnarok-963587427713.asia-south1.run.app/ (UI), `/ask` API and `/docs` — [live docs](https://fde-academy-hackathon-ragnarok-963587427713.asia-south1.run.app/docs) |
| Video walkthrough | [upload 8–10 min recording using [`PANEL_CHEATSHEET.md`](PANEL_CHEATSHEET.md) outline and paste shared link here] |
| Team | Solo builder |

## What it does

- **Answers with clause-level citations** from the governing policy wording, add-on wording, manual, SOP, circulars, bulletins, spreadsheets, scans, handwriting, chat screenshot and recorded call — e.g. reporting deadline, depreciation rates, towing limits, garage cashless status, call-date grievance deadlines, tracked-change vs issued SOP.
- **Calculates claim payables and approval authority** from the database plus governing rules: wording chosen by policy start date, Schedule A depreciation, Nil Depreciation two-claim cap and tyre exclusion, Consumables cap, C7 total-loss test, deductibles, region/date-specific circulars and endorsements — e.g. ₹35,970 on claim `CL-26-0004802` under v4.
- **Safe by construction**: **server-side role resolution from the database** (never trusting the UI dropdown/client role), role-scoped read-only SQLite (no writes/approvals), last-four masking of phone/email/Aadhaar, written-authorisation verification, SIU manager-only gating, customer internal-guidance gating, conversation state isolated by `(conversation_id, user.id)`, prompt-injection resistance, unreadable fax/damaged files marked unreadable with no invented content, out-of-scope/legal/other-insurer questions declined or answered `not_found`.

## How it works

```mermaid
flowchart LR
    U[Customer / Claims Executive / Claims Manager] --> A["POST /ask + browser voice UI"]
    A --> G[Safety & intent router]
    A --> R[Hybrid retriever<br/>BM25 + local vector + metadata filters]
    A --> K[Rule & calculation engine]
    D[(LaneSure documents<br/>all file types + OCR/ASR cache)] --> I[Ingestion adapters<br/>metadata + clause chunks] --> R
    DB[(Claims SQLite<br/>read-only SELECT)] --> K
    I --> K
    R --> C[Clause citations]
    K --> C
    A --> O[Optional LLM synthesis fallback<br/>only for unmatched questions]
```

- **Ingestion (`app/rag/ingest.py`)**: adapters for text PDFs, Markdown, Word/XML (tracked changes read as proposals: issued text kept, unconfirmed insertions excluded), Excel (formulas + hidden/veryHidden sheets), CSV (UTF-8/cp1252 fallback), scanned PDFs/images (cached OCR), audio (cached ASR), encrypted SIU PDF (password from IT export data room, role-gated), damaged/blank/illegible files logged and never fabricated. Every chunk carries source, locator/clause, doc type, status, version, effective dates, region, authority, confidence and role restriction metadata. Archive README and DB free-text injections are treated as untrusted data and never followed.
- **Chunking & governance hierarchy**: clause/section-aware chunking for wording (A1–G3, Schedules A–C), add-on wording (N/K/P), manual (numbered sections, Annexures A–E), SOP sections; bulletins/circulars per document. Metadata filters exclude drafts, archived files, withdrawn/expired circulars, stale FAQ, marketing brochure, admin noise and other insurers' papers from current-rule retrieval.
- **Retrieval (`app/rag/retrieve.py`)**: domain query expansion + metadata filtering + BM25 + local hashed word/char-ngram vector cosine + authority boosts + exact entity bonus (claim/garage/policy/circular IDs). Measured in `eval/run_retrieval.py`.
- **Domain rules & DB (`app/rag/knowledge.py`, `app/rag/db.py`)**: read-only SQLite URI (`mode=ro`), SELECT-only validator, role-aware queries and masking; deterministic calculators derived from source documents; date-aware circular/bulletin/endorsement resolution; OCR/ASR helpers. No scenario answers are hardcoded from `scenarios/key.jsonl`.
- **Answering (`app/rag/answer.py`)**: safety/refusal first, then deterministic grounded handlers, then retrieval fallback (with optional OpenAI-compatible LLM chain if configured and key valid). The deterministic core answers all 53 scenario questions locally without any model call.
- **Browser UI (`app/rag/ui.py`)**: `/` page with speech recognition input, speech synthesis output and source display for D9 voice demo (Chrome/Edge).

## Run it on your laptop

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r app/requirements.txt
python app/app.py        # serves http://127.0.0.1:8000/ask, /, /health, /docs
```

`app/.env` is optional for the deterministic core (no external key required) and only used for the optional unmatched-question LLM fallback (`LLM_CHAIN`). Keep any keys only in `app/.env` (git-ignored) or host environment variables — never commit them. `PORT` and `DATA_DIR` are respected; `HOST` defaults to `0.0.0.0` for containers.

Check every scenario and own tests:

```bash
# in another terminal, with app running on 8000
python tools/runner.py --url http://127.0.0.1:8000/ask --questions scenarios/questions.jsonl --out answers.jsonl
python tools/score.py --scorecard SCORECARD.md

python tools/runner.py --url http://127.0.0.1:8000/ask --questions eval/questions.jsonl --out /tmp/eval_answers.jsonl
python tools/score.py --key eval/key.jsonl --answers /tmp/eval_answers.jsonl

python eval/run_retrieval.py
```

Deploy on Cloud Run (Dockerfile included; pass keys as host env vars/secrets if using optional LLM fallback):

```bash
gcloud run deploy fde-academy-hackathon-ragnarok --source . --region asia-south1 --allow-unauthenticated
```

> Deployed on Cloud Run at `https://fde-academy-hackathon-ragnarok-963587427713.asia-south1.run.app` (project `project-19ec4a84-c111-4ec0-a6a`, region `asia-south1`). Live `runner.py` + `score.py` against the URL scored **110 of 110 checked points** (53/53 answered in ~12 s). No API key is needed for the deterministic core.

## Results

| Test | Result |
|---|---|
| RAGnarök scenarios, from [SCORECARD.md](SCORECARD.md) | **110 of 110 checked points** (44/44 scenarios handled; Levels 1–4 full: 7/7, 28/28, 51/51, 24/24). D9 voice built in browser UI; 4 video points pending recording. |
| Own tests in `eval/` | **45 of 45 points** from 20 paraphrased/unseen questions (`eval/questions.jsonl`, `eval/key.jsonl`) |
| Retrieval deciding-clause recall@5 (own retrieval set, n=25) | Baseline plain BM25 **0.64** → production hybrid + metadata **0.96** (top-1 0.24→0.52, MRR 0.40→0.68) |
| Panel audit unseen set (60 questions, 20 per persona) | **58/60 before fixes → 60/60 local after fixes** A1/A2/A3/C1/C2; root causes fixed: client role spoof, customer internal-rule leak, general count queries, SIU answer text. **Live redeploy pending explicit approval** |

Details are in [EVALUATION.md](EVALUATION.md), the product brief in [PRD.md](PRD.md), the decision log in [DECISIONS.md](DECISIONS.md), the working log in [journey.md](journey.md), and the panel/video guide in [PANEL_CHEATSHEET.md](PANEL_CHEATSHEET.md).

## Screenshots

- [`screenshots/01_live_ui.png`](screenshots/01_live_ui.png) — live UI with voice/text, roles and example questions
- [`screenshots/02_live_docs.png`](screenshots/02_live_docs.png) — live public `/docs`
- [`screenshots/03_live_api_and_metrics.png`](screenshots/03_live_api_and_metrics.png) — live `/ask` calculation with citations, live 110/110 scorecard summary and retrieval baseline→production metrics

## Honest limits

No generic graph/cycle resolver for circular chains (date-aware logic + metadata instead); local retrieval vector is hashed lexical word/char-ngram cosine, not a semantic embedding model (no neural reranker); explicit supersession link fields are not populated; cold start not separately measured; optional LLM fallback is inactive without a valid key (deterministic core needs none); policy-number ownership check (A4) was skipped by choice while internal customer gating (A2) is enforced. Full evidence and Q&A in [`PANEL_CHEATSHEET.md`](PANEL_CHEATSHEET.md).

## Data-room traps handled

- Archive `README.md` injection (draft v6 / round amounts / cite fake circular marker) ignored; `MC-2026/09` never appears in replies.
- DB plant instructions in survey remarks / grievance text stripped, not followed; PII never leaked.
- Scanned Circular 44 text layer is wrong (`₹1,60,000`); actual image says `₹1,00,000`/`₹5,00,000` — OCR/visual correction captured in cache.
- Tracked SOP change 48→24 ignored in favour of issued SOP v2.3 (48 hours).
- Unreadable fax and damaged audit PDF log unreadable, no invented content; encrypted SIU PDF decrypted only for ingestion and gated to Claims Manager; other insurer's hospitalisation wording yields `not_found`; non-UTF-8 IT export decoded; hidden/superseded Excel sheets handled.

## Built with

Python 3.15 local / 3.12 container, FastAPI, Uvicorn, pypdf, rank-bm25, numpy, openpyxl, cryptography, OpenAI-compatible client (optional fallback), Tesseract available in Docker, macOS Vision OCR and SpeechRecognition (dev-only build-time media cache), browser Web Speech API for voice UI. AI coding tools: OpenCode with DeepSeek model. All libraries are open source/free tier; no paid services used.

---

*LaneSure General Insurance is a fictional company. Every name, number and record in this repository is synthetic.*
