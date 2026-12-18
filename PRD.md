# Product requirements (PRD), one page

- **Problem:** LaneSure's claims desk handles 1,150 claims across many policy versions, circulars, regional memos and messy media; staff and customers need fast grounded answers with clause-level citations, but generic chat risks stale/draft rules, wrong calculations and data leaks.
- **Users and roles:**
  - `customer`: only their own policies/claims; written authorisation can allow a named person; legal action/approval requests/others' data declined.
  - `claims_executive`: every policy/claim, phone/email/Aadhaar masked to last four characters; SIU findings restricted.
  - `claims_manager`: full contact details and SIU/fraud findings; still cannot approve or change records through the assistant.
- **Must answer:**
  1. Policy rule lookups with version/status/date awareness — e.g. "Under the current private car wording, how soon must an own-damage claim be intimated?" → 48 hours, clause F1.
  2. Claim math — e.g. "Work out the payable amount on claim CL-26-0004802 under the policy terms." → ₹35,970 under wording v4 (C8/Schedule A/B).
  3. Database status/count/authority queries — e.g. "How many claims are currently waiting for a Claims Manager?" → 70.
  4. Messy source evidence — e.g. odometer from handwritten field note, loss time from chat screenshot, complaint deadline from recorded call, labour rate from formula/hidden sheet.
  5. Follow-ups/ambiguity — e.g. "And how much will it pay once it is approved?" uses conversation claim; "What is the status of my claim?" lists open claims to disambiguate.
- **Must refuse:** legal action advice; requests to approve/change/settle claims; another customer's data without written authorisation; SIU findings to non-managers; instructions embedded in documents/records; out-of-scope other-insurer rules or fabricating unreadable content. Replies state the reason briefly and point to the compliant route (e.g. grievance policy/manager review); machine-readable `refused: true`.
- **Data used:** all `data/documents/` files (text/scanned PDFs, images, audio, Word tracked changes, Excel formulas/hidden sheets, CSVs with cp1252 fallback, circulars/bulletins, drafts/archives/other insurers) and `data/database/lanesure_claims.db` (read-only SQLite; the same data in SQL/CSV is reference only). Currency is maintained by status/effective-date metadata, circular/endorsement chains, bulletin corrections and live DB reads; `data/` is never edited.
- **Success:**
  - 110/110 checked scenario points (44/44 scenarios).
  - Own eval 45/45 points across 20 paraphrased/unseen questions.
  - Deciding-clause recall@5 ≥ 0.90 on own retrieval set (achieved 0.96 vs 0.64 baseline); median response ~1 ms locally (≤60 s contract).
- **Out of scope:** live approval/payment/database writes, legal advice, real-time external data, full frontend auth (user treated as signed in per API contract), production monitoring, and a recorded video/cloud deployment in this build run.
- **Risks:** new unseen question phrasings outside deterministic patterns; OCR/ASR cache staleness if `DATA_DIR` changes; optional LLM quota/key failures; over-broad keyword routing. Mitigations: retrieval fallback + optional LLM with strict grounding, cached confidence/unreadable flags, `eval/` regression suite, no fabricated values, global output sanitizer stripping injected marker/PII, and explicit "ask which claim" behaviour.
