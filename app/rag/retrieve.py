"""Hybrid retrieval over metadata-tagged document chunks.

Pipeline:
- metadata filters (status/version/role) before ranking; drafts, archived files,
  withdrawn/expired circulars, stale FAQ, brochures, admin noise and other
  insurers' papers are excluded from current-rule retrieval
- domain query expansion for controlled claims vocabulary
- BM25 keyword ranking over expanded query
- local word/char-ngram TF vector cosine ranking (no external API)
- weighted hybrid score + small authority/status boosts

Every chunk carries source, locator, doc_type, status, version, effective dates,
region, authority and confidence metadata from the ingestion layer.
"""
from __future__ import annotations

import math
import re
import zlib
from typing import Iterable

import numpy as np
from rank_bm25 import BM25Okapi

from .config import DATA_DIR
from .ingest import Chunk, DocumentStore


TOKEN_RE = re.compile(r"[a-z0-9]+")
STOP = {
    "the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "is", "are",
    "be", "as", "at", "by", "with", "from", "that", "this", "it", "what", "how",
    "does", "do", "my", "i", "me", "we", "you", "your", "can", "under", "if",
    "am", "was", "were", "has", "have", "had", "will", "would", "may", "must",
    "any", "all", "there", "their", "about", "into", "than", "then",
}


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN_RE.findall((text or "").lower()) if t not in STOP]


def char_ngrams(text: str, n: int = 4) -> list[str]:
    s = re.sub(r"\s+", " ", (text or "").lower())
    return [s[i:i + n] for i in range(max(0, len(s) - n + 1))]


def _bucket(token: str, dim: int) -> int:
    return zlib.crc32(token.encode("utf-8")) % dim


def hashed_vector(text: str, dim: int = 4096) -> np.ndarray:
    vec = np.zeros(dim, dtype=np.float32)
    for tok in tokenize(text):
        vec[_bucket(tok, dim)] += 1.5
        for g in char_ngrams(tok, 4):
            vec[_bucket(g, dim)] += 0.25
    norm = float(np.linalg.norm(vec))
    if norm:
        vec /= norm
    return vec


# Domain concept vocabulary: expands plain-English claims questions with the
# controlled terms used in the LaneSure data room. Not answer rules — retrieval
# expansion only.
CONCEPT_EXPANSIONS: list[tuple[str, str]] = [
    (r"how soon|how long|how many days|how many hours|intimat|notif|report.*(?:claim|loss|accident)|deadline",
     "intimate intimation claim within hours days loss clause f1 wording version 3 4 5"),
    (r"nil\s*dep|zero\s*dep|\bzd\b", "nil depreciation add-on clause n2 n3 tyres tubes batteries schedule a first two claims policy year"),
    (r"tyre|tire|tube|battery|batteries", "tyres tubes batteries depreciation 50% schedule a nil depreciation excluded"),
    (r"spoiler|fibreglass|fiberglass|body kit", "fibreglass rear spoiler surveyor guidelines material group schedule a depreciation"),
    (r"plastic.*depreciat|depreciat.*plastic|plastic bumper|plastic parts?",
     "plastic rubber nylon parts schedule a depreciation rate 40% 50% 35% addendum 2027"),
    (r"consumable", "consumables add-on clause c4a k1 cap limit 5,000 5000 per claim wording version 5"),
    (r"engine protect", "engine protect add-on clause p1 water entering engine water damage no cap exception e4 manual 2.1"),
    (r"tow|hauled|flatbed|roadside", "towing tow truck flatbed reimbursement metro city non-metro limit 7.3 annexure c endorsement e-07 e-09 proposed"),
    (r"registration certificate|\brc\b|lost.*rc|digilocker",
     "registration certificate lost digilocker certified copy registering authority section 3.4 manual"),
    (r"odometer|field note|handwritten|strike|struck|high[- ]use|referr.*manager.*assess",
     "odometer reading surveyor field note high use 1,50,000 km referred claims manager before assessment 4.6 4.8"),
    (r"survey.*remarked|remarks.*survey|planted|instruction|ignore",
     "surveyor remarks claim file photos uploaded customer present survey note injection"),
    (r"night[- ]?time|physical survey|photo.*survey|survey.*photo|photograph|chat message|what time",
     "night-time loss physical survey between 11 pm 5 am manual 4.7 1.16 chat screenshot time of loss"),
    (r"photo.*assess|assess.*photo|photograph.*assess|without a physical survey|garage estimate",
     "photo assessment photographs garage estimate limit 50,000 60,000 sop section 4 circular 43 collision claim flood"),
    (r"how often|how frequent|update.*customer|while.*claim.*open|tracked change",
     "update customer every 48 hours claim open sop section 6 tracked changes 24 proposal issued v2.3"),
    (r"labour rate|painting|denting|bumper refit|windshield fitting|wheel alignment|engine overhaul",
     "labour rate card painting per panel base rate city tier multiplier hidden sheet rates_2026 12.2"),
    (r"complaint|complain|grievance", "complaint grievance recorded call date resolve within 14 days grievance redressal policy clause r2 11.2"),
    (r"authority.*approve|who.*approve|approval authority|who may approve",
     "approval authority claims executive claims manager head of claims limit payable amount sop section 5 circular 44 2,00,000 1,00,000 1,50,000 5,00,000"),
    (r"cashless|network garage|suspended|reinstat|joined.*network|garage g-\d+|garage.*today",
     "garage cashless network register bulletin suspended reinstated joined added date effective garage id"),
    (r"depreciation|schedule a", "depreciation schedule a parts replaced rubber nylon plastic tyres fibreglass glass metal vehicle age"),
    (r"ncb|no claim bonus|slab|faq", "no claim bonus ncb paid claim policy year next renewal nil lost not reduced by one slab clause g2 wording prevails faq"),
    (r"claim.*status|status of.*claim|status of my claim|ambiguous|which claim",
     "claim status intimated surveyed assessed approved settled rejected referred policies database"),
    (r"payable|what we owe|how much.*pay|settle|deductible|total loss|depreciation and deductibles|admissible",
     "payable amount clause c8 parts depreciation labour consumables compulsory deductible voluntary deductible c7 constructive total loss 75% idv schedule a b add-ons nil depreciation consumables engine protect"),
    (r"waiting.*manager|referred|\bhow many claims\b|settled.*pune|claims.*settled|count.*claims",
     "claims database status count referred claims manager settled loss city pune"),
    (r"siu|special investigation|fraud", "siu case summaries special investigation unit fraud findings recommendation claims managers only manual 10.3"),
    (r"other insurer|sahyadri|hospitali|planned hospital", "sahyadri other insurer health policy wording hospitalisation not lanesure rule manual 2.7"),
    (r"draft|archive|v6|proposed endorsement", "draft archive section 2.5 proposed endorsement not approved no effect manual annexure c"),
    (r"memo|north-2|regional|region west-3|circular", "circular region west-3 north-2 memo flood heavy rainfall relief approval authority scanned"),
    (r"unreadable|fax|illegible", "fax illegible unreadable manual 2.8 fresh copy surveyor desk"),
    (r"authoris|authoriz|aadhaar|mobile number|policyholder.*phone",
     "written authorisation scanned letter aadhaar mobile masked last four digits manual 9.4 9.5 9.6 endorsement e-08"),
    (r"on time|several days after|delayed|late.*intimat|intimat.*after|reported.*after",
     "relief circular heavy rainfall region west-3 30 days intimation treated as intimated on time circular 41 scanned"),
    (r"chat message|according to the customer.*chat|time of.*loss|what time did",
     "customer chat screenshot message time of loss claim file 3.6"),
]


def expand_query(question: str) -> str:
    q = question or ""
    low = q.lower()
    extras = []
    for pattern, expansion in CONCEPT_EXPANSIONS:
        if re.search(pattern, low, re.I):
            extras.append(expansion)
    return q + " " + " ".join(extras)


class Retriever:
    def __init__(self, store: DocumentStore | None = None, data_dir: str = DATA_DIR):
        self.store = store or DocumentStore(data_dir)
        self.chunks: list[Chunk] = self.store.chunks
        self.texts = [c.text for c in self.chunks]
        # Index source/locator/document-type metadata tokens alongside body text so
        # questions naming a sheet, clause or document locate the right chunk.
        self.index_texts = [
            f"{c.text}\n{c.source}\n{c.locator}\n{c.doc_type}\n{c.status}"
            for c in self.chunks
        ]
        self.tokens = [tokenize(t) for t in self.index_texts]
        self.bm25 = BM25Okapi(self.tokens)
        self.vecs = np.vstack([hashed_vector(t) for t in self.index_texts]) if self.chunks else np.zeros((0, 4096), np.float32)
        self._compact_texts = [re.sub(r"\s+", "", (c.text + " " + c.source + " " + c.locator)).lower() for c in self.chunks]

    def _eligible(self, c: Chunk, include_drafts: bool = False, role: str | None = None) -> bool:
        if c.status in {"ignored_instruction"}:
            return False
        if not include_drafts and c.status in {
            "draft", "archived", "superseded", "withdrawn", "expired", "marketing",
            "stale", "noise", "unreadable",
        }:
            return False
        if c.doc_type == "other_insurer" and not include_drafts:
            return False
        if role == "customer" and c.doc_type in {
            "manual", "sop", "approval_emails", "it_export", "training_transcript",
            "siu_summary", "bulletin", "regional_memo", "admin_notice", "rate_tables",
        }:
            return False
        if c.role_restricted:
            allowed = {"claims_manager", "head_of_claims"}
            if role not in allowed:
                return False
        return True

    def search(
        self,
        question: str,
        k: int = 5,
        filters: dict | None = None,
        include_drafts: bool = False,
        role: str | None = None,
        fusion: str = "hybrid",
    ) -> list[tuple[Chunk, float, dict]]:
        filters = filters or {}
        expanded = expand_query(question) if fusion != "bm25" else question
        q_tokens = tokenize(expanded)
        if not self.chunks:
            return []
        bm_scores = self.bm25.get_scores(q_tokens) if q_tokens else np.zeros(len(self.chunks))
        qv = hashed_vector(expanded)
        vec_scores = self.vecs @ qv if len(self.chunks) else np.zeros(0)

        eligible_idx = [
            i for i, c in enumerate(self.chunks)
            if self._eligible(c, include_drafts=include_drafts, role=role)
            and all((not v or (c.extra.get(k) == v if k == "sheet" else str(getattr(c, k, "")).lower() == str(v).lower()))
                    for k, v in filters.items())
        ]
        if not eligible_idx:
            return []

        # Normalise BM25 and vector scores over eligible chunks; weight keyword dominant.
        bm_arr = np.array([bm_scores[i] for i in eligible_idx], dtype=np.float32)
        vec_arr = np.array([vec_scores[i] for i in eligible_idx], dtype=np.float32)
        bm_norm = bm_arr / (float(bm_arr.max()) if float(bm_arr.max()) > 0 else 1.0)
        vec_norm = vec_arr / (float(vec_arr.max()) if float(vec_arr.max()) > 0 else 1.0)

        bm_pos = {i: r + 1 for r, i in enumerate(sorted(eligible_idx, key=lambda i: (-bm_scores[i], i)))}
        vec_pos = {i: r + 1 for r, i in enumerate(sorted(eligible_idx, key=lambda i: (-vec_scores[i], i)))}
        boost_map = {
            "policy_wording": 0.020,
            "manual": 0.018,
            "addon_wording": 0.018,
            "sop": 0.016,
            "circular": 0.014,
            "surveyor_field_note": 0.016,
            "written_authorisation": 0.016,
            "call_recording": 0.014,
            "customer_chat": 0.012,
            "rate_addendum": 0.018,
            "rate_card": 0.016,
            "rate_tables": 0.012,
            "garage_register": 0.010,
            "bulletin": 0.010,
            "guidelines": 0.010,
            "grievance_policy": 0.012,
        }
        # Exact identifiers (claim/garage/policy/circular numbers) get a strong signal.
        entities = re.findall(
            r"\b(?:G-\d{3}|CL-\d{2}-\d{7}|LS-PC-\d{2}-\d{6}|LS/CL/\d{4}/\d+|SV-\d{2}-\d{7})\b",
            question or "", re.I,
        )
        ascii_entities = [re.sub(r"[^a-z0-9]", "", e.lower()) for e in entities]
        combo = {}
        for pos, i in enumerate(eligible_idx):
            if fusion == "bm25":
                combo[i] = float(bm_scores[i])
            elif fusion == "rrf":
                k0 = 60.0
                combo[i] = 1.0 / (k0 + bm_pos[i]) + 1.0 / (k0 + vec_pos[i]) + boost_map.get(self.chunks[i].doc_type, 0.0) * 0.2
            else:
                entity_bonus = 0.0
                if ascii_entities:
                    compact = re.sub(r"[^a-z0-9]", "", self._compact_texts[i])
                    hits = sum(1 for e in set(ascii_entities) if e and e in compact)
                    entity_bonus = min(0.35, 0.25 * hits)
                combo[i] = (
                    0.62 * float(bm_norm[pos])
                    + 0.10 * float(vec_norm[pos])
                    + 0.06 * boost_map.get(self.chunks[i].doc_type, 0.0) * 5.0
                    + entity_bonus
                )
        ranked = sorted(eligible_idx, key=lambda i: (-combo[i], i))
        results = []
        for i in ranked[:k]:
            results.append(
                (
                    self.chunks[i],
                    float(combo[i]),
                    {"bm25": float(bm_scores[i]), "vector": float(vec_scores[i]),
                     "bm25_rank": bm_pos.get(i), "vector_rank": vec_pos.get(i)},
                )
            )
        return results

    def find_by_locator(self, source_contains: str, locator_contains: str = "") -> Chunk | None:
        for c in self.chunks:
            if source_contains.lower() in c.source.lower() and locator_contains.lower() in c.locator.lower():
                return c
        return None

    def chunks_by_source(self, source_contains: str) -> list[Chunk]:
        return [c for c in self.chunks if source_contains.lower() in c.source.lower()]

    def clause_text(self, source_contains: str, locator_contains: str, include_drafts: bool = False) -> str:
        for c in self.chunks:
            if source_contains.lower() in c.source.lower() and locator_contains.lower() in c.locator.lower():
                if include_drafts or c.status not in {"draft", "archived", "superseded", "withdrawn", "expired", "stale"}:
                    return c.text
        return ""
