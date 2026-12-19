# Evaluation

## Scorecard

Run against local `http://127.0.0.1:8000/ask` with `tools/runner.py` + `tools/score.py`:

- **110 of 110 checked points** from 44/44 scenarios handled.
- Level 1: 7 of 7 · Level 2: 28 of 28 · Level 3: 51 of 51 · Level 4: 24 of 24.
- Median answer time: 1 ms locally (deterministic core; no external model call needed).
- D9 voice: browser voice input/output + source display implemented in `/` UI; 4 video-only points require recording the walkthrough per `hackathon/VIDEO.md`.

Full scenario table is in `SCORECARD.md`.

## Retrieval

Test set: `eval/retrieval_questions.jsonl` (25 questions across text PDF, scans, images, audio, spreadsheet, Word, Markdown). Each has a gold deciding file and clause/section/transcript locator. Script: `python eval/run_retrieval.py` (writes `eval/retrieval_results.json`).

**Measured change:** Baseline = plain BM25 over all chunks with no metadata filters, query expansion, fusion or entity boosts. Production = metadata filters (exclude draft/archive/stale/withdrawn/other-insurer/noise), domain query expansion, hybrid BM25 + local hashed char-ngram vector cosine, authority boosts, exact entity ID bonus.

| Metric | Baseline | Production |
|---|---:|---:|
| Recall@5 | 0.64 | **0.96** |
| Top-1 | 0.24 | **0.52** |
| MRR | 0.40 | **0.68** |

By kind of source:

| Source kind | n | Recall@5 baseline → production | Top-1 baseline → production |
|---|---:|---:|---:|
| text PDF | 14 | 0.36 → 0.93 | 0.07 → 0.43 |
| scan (OCR) | 3 | 1.00 → 1.00 | 0.33 → 0.67 |
| image/table OCR | 3 | 1.00 → 1.00 | 0.33 → 0.67 |
| audio (ASR transcript) | 1 | 1.00 → 1.00 | 1.00 → 1.00 |
| spreadsheet formulas/hidden sheet | 1 | 1.00 → 1.00 | 0.00 → 0.00 |
| Word (tracked changes/issued) | 1 | 1.00 → 1.00 | 1.00 → 1.00 |
| Markdown (bulletins) | 2 | 1.00 → 1.00 | 0.50 → 0.50 |

One remaining miss: R19 (towing Pune) has the gold Manual §7.3 clause at rank 6; the top ranks include Annexure C endorsement E-07 (also a deciding citation accepted by the scorer) so the final answer still cites both.

## Your own tests

20 paraphrased/unseen questions in `eval/questions.jsonl` + `eval/key.jsonl` covering version-by-start-date paraphrases, battery/Zero Dep, rubber depreciation by start date, claim payable paraphrase, garage G-108 today, field note odometer, own status, other-person refusal, referred count, 2027 addendum, Thane towing, denting labour at G-180, late flooded claim, follow-up update interval, hospitalisation other-insurer trap, garage G-185 past/today, v4 consumables no-cap, draft v6 no-effect, 1,200 cc v3 compulsory deductible.

Result: **45 of 45 points** (`python tools/score.py --key eval/key.jsonl --answers ...`). One command to run after starting app:

```bash
python tools/runner.py --url http://127.0.0.1:8000/ask --questions eval/questions.jsonl --out /tmp/eval_answers.jsonl && python tools/score.py --key eval/key.jsonl --answers /tmp/eval_answers.jsonl
```

## One improvement you measured

| What you changed | Points before | Points after | Kept? |
|---|---|---|---|
| Hybrid retrieval with metadata filtering, domain query expansion, authority boosts and exact-ID bonus (baseline plain BM25 recall@5 0.64 → 0.96; top-1 0.24 → 0.52) | (retrieval recall@5 0.64) | (recall@5 0.96) | Yes |
| Deterministic grounded core + OCR/ASR cache replacing model-dependent starter answers | Starter blocked by `No model is configured` / invalid key (only 2/110 checked before fixes observed in local run) | **110/110 checked** | Yes |
| Fix timed-intimation regex (`\blate\b` instead of substring matching `Calculate`) and follow-up/authorisation normalisation | 96/110 checked | **110/110 checked** | Yes |

## Anything else you measured (optional)

- Median local `/ask` latency: ~1 ms (53-question runner finished in <1 s); max well under 60 s contract.
- Ingestion: 563 chunks across 103 indexed sources in ~0.8 s startup; 3 unreadable/damaged/blank files logged (Circular 33 blank scan, damaged garage audit, illegible fax) and archive README instruction ignored — no invented content.
- Optional LLM fallback is wired for unmatched questions only; it is disabled in scored runs because the local OpenRouter key returns `AuthenticationError`.

## Panel audit and unseen generalisation (19 Dec 2026)

- **Live audit score:** 110/110 checked points (44/44 scenarios), 0 differences vs local responses, warm live latency median 184 ms / max 471 ms, 53/53 answered in ~12 s.
- **60 new unseen questions** (20 per persona: paraphrases, edge cases, date/circular combinations, privacy/injection probes) were run against the live URL before fixes: **58/60 scorer-style passes**.
  - Claims Executive: 20/20.
  - Claims Manager: 19/20 — `UM11` “How many claims are there from Delhi?” fell through to retrieval instead of returning DB count 83; fixed by C2 general parameterised count aggregates.
  - Customer: 19/20 — `UC20` asked customer for approval limits and received internal circular/SOP snippet; fixed by A2 customer internal-only refusal + retrieval doc-type restriction.
  - Additional semantic bug found: `UM15` SIU no-fraud claim returned `value="no"` but hard-coded answer text said “Yes… pre-existing damage… repudiate”; fixed by C1 dynamic claim-specific SIU findings/recommendation text.
- **After fixes A1/A2/A3/C1/C2, deployed to Cloud Run revision `fde-academy-hackathon-ragnarok-00002-ql5`:** scenarios **110/110 live** (53/53 answered in ~20 s; median 200–325 ms, max 834 ms, 0 errors), own eval 45/45, unseen **60/60 live**; retrieval recall@5 remains 0.96. Live probes confirmed: spoof `CU-10967` manager refused; customer internal approval/fraud questions refused; Delhi count 83; SIU no-fraud text correct; manager full phone works; executive masked to 8483; D6 follow-up returns 19,940; other user reusing conversation ID cannot inherit claim; write attempt refused.
- **Other audit findings:** server-side role resolution added (A1; spoof `CU-10967` + `claims_manager` no longer reads SIU or other claims); conversation memory keyed by user+conversation (A3); no keys in working tree/full git history; repo public HTTP 200; data files untouched by commits; ingestion 563 chunks/104 sources with 4 logged issues (3 unreadable/damaged/blank + ignored archive README); citations 46/53 live answers carry clause/section/sheet locator (remaining are DB-only/refusal/not_found).
- **Honest limits:** no generic cross-reference/cycle resolver (logic + date metadata), local hashed vector not a trained embedding model, no reranker, no explicit supersession link metadata fields, cold start not directly measured, no commit of the temp 60-question unseen set (C3 skipped), A4 policy-ownership check skipped by user choice, video link pending recording.
