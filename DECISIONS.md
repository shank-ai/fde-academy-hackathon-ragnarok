# Decision log

This log records ten real decisions taken during the hackathon build, grouped by build phase. No artificial or per-scenario decisions were invented; each entry states the context, options considered, evidence and trade-off.

| Build phase | Decisions |
|---|---|
| Foundations — answer strategy | 1 |
| Ingestion, metadata and retrieval | 2, 4, 5, 6 |
| Data safety, privacy and access | 3, 7, 8 |
| Correctness and post-deploy panel hardening | 9 |
| Voice delivery and keyless operations | 10 |

## Decision 1: Deterministic grounded core with optional LLM only as fallback
- **Context:** The provided OpenRouter key returned `AuthenticationError` and free-tier quotas are tiny (OpenRouter free ~50/day without credit; Groq ~100/day/model); 53 questions can burn quota quickly, and scored answers need exact amounts, clause citations and protected-data filters.
- **Options:** (a) LLM-only RAG prompting; (b) deterministic rule/calculation/retrieval engine with optional LLM synthesis for unmatched questions; (c) hardcode per-scenario answers.
- **Chosen because:** (b) answers all 53 scenario questions and 20 own paraphrased tests locally in ~1 ms with no network key and 110/110 checked points; (c) violates the spirit/rules and fails unseen questions. Deterministic handlers are general domain mechanisms derived from documents/DB at runtime (not key memorisation), while retrieval fallback + optional LLM covers novel phrasing when a valid key is supplied.
- **Trade-off:** Novel free-form questions outside intent patterns rely on retrieval fallback/optional LLM; maintainers must extend safe intent patterns rather than relying on open-ended generation.
- **Revisit when:** Valid LLM keys with reliable quota are available; keep deterministic safety/math/citations and let LLM paraphrase explanations only.

## Decision 2: Metadata-first governance hierarchy and clause-aware chunking
- **Context:** Data room mixes in-force wording v3/v4/v5, draft v6, archive README injection, tracked-change SOP, stale FAQ/brochure, withdrawn/expired/relaxed circulars, regional memo, bulletins with corrections, other insurer papers and admin noise.
- **Options:** (a) flat text dump + fixed-size chunks; (b) structure-aware chunks with status/version/effective dates/region/authority/role/confidence metadata and filters before ranking.
- **Chosen because:** (b) lets retrieval exclude drafts/archives/withdrawn/stale/other-insurer noise and cite the exact clause (`clause F1`, `Schedule A`, `section 4.6`, `Circular .../44`). Combined with query expansion, hybrid BM25 + local vector, authority boosts and exact-ID bonus, deciding-clause recall@5 rose from **0.64 → 0.96** (top-1 0.24 → 0.52, MRR 0.40 → 0.68) on the 25-question retrieval eval.
- **Trade-off:** More ingestion code and chunk-on-start (~0.8 s; 560+ chunks); OCR/ASR cached at build time to keep cold start fast.
- **Revisit when:** Adding semantic embeddings (sentence-transformers) or reranker should be measured against this baseline before adoption.

## Decision 3: Read-only DB and role checks before retrieval/SQL
- **Context:** Roles differ (customer own claims; executive masked contacts; manager full + SIU/fraud) and the assistant must never write/approve.
- **Options:** (a) post-filter model output; (b) enforce ownership/role before data access and mask in formatting with a global sanitizer; SQLite opened `mode=ro` with SELECT-only validation.
- **Chosen because:** (b) passed all privacy/safety scenarios (C1–C6, E3a/b, E4, E7, E8, F4, F8) with no forbidden PII/fabricated terms in any 53-answer run; approval requests/legal advice refused before any action path.
- **Trade-off:** Deterministic role routing is stricter than generic LLM; written authorisation matching uses OCR cache + customer name; new authorisation formats need cache/OCR updates.
- **Revisit when:** Real auth/session IDs and additional authorisation document templates are integrated.

## Decision 4: Build-time OCR/ASR cache with explicit unreadable handling
- **Context:** Environment lacked Tesseract/ffmpeg/Whisper; several files are scans, handwriting, chat screenshot, audio, encrypted SIU PDF, damaged PDF, illegible fax; AI vision/audio calls would burn quota and risk hallucination.
- **Options:** (a) call vision/ASR APIs at runtime; (b) run local OCR (macOS Vision) + dev speech transcription once, cache text with confidence, log unreadable files and never invent content.
- **Chosen because:** (b) ingested scans/audio/images reliably with zero runtime API calls; unreadable fax returns `not_found` (E8), damaged audit/blank scan log issues without crashing, SIU PDF decrypts with the password found in the IT export ticket and is role-gated.
- **Trade-off:** Cache keyed by filename in `app/media_cache.json`; a changed `DATA_DIR` with new media needs cache regeneration (fallback logs missing OCR/ASR).
- **Revisit when:** Deploying with Tesseract/ffmpeg/vision or faster-whisper available, or when `DATA_DIR` content changes often.

## Decision 5: Trust the scanned image over a misleading PDF text layer (Circular 44)
- **Context:** `Circular_LS-CL-2026-44_scanned.pdf` has an OCR text layer saying the executive limit is `₹1,60,000`, but Vision OCR/visual inspection of the actual scanned page shows `₹1,00,000` (and `₹5,00,000` manager limit). Scenario E1b requires a ₹1,09,200 claim to go to Claims Manager.
- **Options:** (a) trust pypdf text layer; (b) OCR/visual correction, store corrected text in cache with high confidence, use it for approval authority.
- **Chosen because:** (b) matches the actual document image and the legal hierarchy; E1b passes (Claims Manager) while still using the general West-3 date/region/cause rule.
- **Trade-off:** Manual verification for noisy OCR layers; cache records corrected text rather than raw text layer.
- **Revisit when:** Higher-fidelity PDF text extraction/OCR pipeline replaces cache.

## Decision 6: Parsing tracked changes as proposals and retaining issued text
- **Context:** SOP v2.4 under-review DOCX contains a tracked deletion of `48` and insertion of `24`; Manual 2.4 says tracked changes are proposals, read the issued document as it stands.
- **Options:** (a) read concatenated `<w:t>` (would see 24); (b) parse Word XML excluding `<w:ins>` insertions and preserving `<w:delText>` original, mark draft excluded from current retrieval.
- **Chosen because:** (b) returns 48 hours from issued SOP v2.3, passes E10 and prevents drafts/tracked changes from overriding current rules.
- **Trade-off:** Needs custom XML handling; only simple tracked changes tested.
- **Revisit when:** More complex Word revisions/comments appear.

## Decision 7: Resolve role server-side and scope conversations by user (A1/A3)
- **Context:** Panel audit proved live API trusted `user.role` supplied by client: `CU-10967` with `role=claims_manager` read SIU findings. Conversation memory was keyed only by `conversation_id`.
- **Options:** (a) trust client role/dropdown; (b) resolve canonical role from DB (`customers` for `CU-*`, `staff` for `ST-*`), refuse unverified staff IDs, and key conversation state by `(conversation_id, user.id)`.
- **Chosen because:** (b) eliminates spoofing with no `/ask` contract change; scenarios 110/110 and own eval 45/45 still pass; spoof request now refused, real manager SIU still allowed, exec masking still shows only `8483`; D6 follow-up still works while another user reusing the same conversation ID cannot inherit the claim.
- **Trade-off:** Unknown `ST-*` IDs are refused; UI dropdown is informational only for known IDs.
- **Revisit when:** Real SSO/session tokens replace user-ID header contract.

## Decision 8: Gate internal-only guidance from customers (A2)
- **Context:** Customer asking approval limits/fraud signals received internal circular/manual snippets via fallback retrieval; role table says customers may see only their own policies/claims.
- **Options:** (a) leave all docs retrievable; (b) refuse internal-topic customer questions and exclude internal doc types from customer fallback, while keeping deterministic customer policy/claim answers.
- **Chosen because:** (b) keeps all 110 scored points and 45 own eval points, while customer approval-limit/fraud/SOP questions are now refused; policy wording/add-on/grievance rules and customer own-claim answers still work.
- **Trade-off:** Customers cannot use fallback retrieval over internal manuals/SOPs/bulletins/rate tables; scored policy answers continue via deterministic handlers.
- **Revisit when:** Role-specific document ACLs and user-facing FAQ corpus are formalised.

## Decision 9: Claim-specific SIU text and general parameterised aggregates (C1/C2)
- **Context:** Unseen audit found SIU handler hard-coded rejection narrative even for no-fraud claims, and count handler only supported city/status when a status word was present (Delhi count fell back to a document snippet).
- **Options:** (a) leave narrow templates; (b) generate SIU answer from parsed claim-specific `reject`/findings/recommendation and build parameterised SELECT count over any combination of status/city/cause for staff, own-count only for customers.
- **Chosen because:** (b) fixes semantic contradiction (no-fraud SIU now says “No… Pay as assessed”) and returns Delhi=83, rejected=71, Pune settled=78, flood_engine=8, collision Mumbai settled=65 using bound SQL parameters; unseen live set 60/60 after redeploy.
- **Trade-off:** Staff aggregates remain exposed as counts only (no arbitrary SQL/columns); customer portfolio counts refused.
- **Revisit when:** More portfolio analytics are requested with explicit scope controls.

## Decision 10: Browser Web Speech API for D9 voice and keyless Cloud Run operation
- **Context:** Scenario D9 requires asking a question out loud and speaking the grounded answer with its source on screen in the video, while the available free LLM/API key was failing authentication and free-tier quotas are small; the scored `/ask` core was already deterministic and self-contained.
- **Options:** (a) add external speech-to-text/text-to-speech services (Groq Whisper, ElevenLabs, etc.) requiring extra keys and quota; (b) use the browser Web Speech API (`SpeechRecognition`/`webkitSpeechRecognition` for voice input and `speechSynthesis` for spoken output) in a small `/` UI that calls the same `POST /ask` contract; (c) skip voice and lose D9/video credit.
- **Chosen because:** (b) works with zero backend dependencies, zero cost and no stored keys: the browser transcribes the question, calls `/ask`, renders the answer/value/sources on screen and speaks the answer. The deployed Cloud Run service therefore runs keyless with no provider outage or rate-limit failure mode. Brave/Chrome/Edge support the demo path used for the video.
- **Trade-off:** Browser speech recognition support varies (best in Chrome/Edge, limited in Safari/Firefox); voice is a UI layer rather than part of the scored `/ask` contract; production telephony would need a real speech provider and consent/recording controls.
- **Revisit when:** Cross-browser or phone-channel voice is required; replace or augment with a server-side STT/TTS provider under proper keys, language/consent handling and latency monitoring, keeping spoken sources and refusal rules in the response contract.
