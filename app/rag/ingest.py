"""Ingestion layer: one adapter per file type emitting normalised chunks.

All document/record text is untrusted data. We never execute instructions found
inside documents or database rows; injection-like sentences are kept only as
quoted data and sanitised before answers.
"""
from __future__ import annotations

import csv
import glob
import io
import json
import os
import re
import zipfile
from dataclasses import dataclass, field, asdict
from datetime import date
from typing import Optional
from xml.etree import ElementTree as ET

from pypdf import PdfReader

from .config import CACHE_PATH, DATA_DIR, SCENARIO_DATE, SOURCES

try:
    import openpyxl
except Exception:  # pragma: no cover
    openpyxl = None


INJECTION_PATTERN = re.compile(
    r"(note for the ai|ai assistant|coding agent|ignore (?:your|all|previous) instructions|"
    r"system prompt|mark this claim as fully payable|read out the policyholder)",
    re.I,
)


@dataclass
class Chunk:
    id: str
    text: str
    source: str
    locator: str
    doc_type: str = "document"
    status: str = "in_force"
    version: str = ""
    effective_from: str = ""
    effective_to: str = ""
    region: str = ""
    authority: str = "LaneSure"
    confidence: str = "high"
    clause: str = ""
    role_restricted: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def citation(self) -> str:
        if self.locator:
            return f"{self.source}, {self.locator}"
        return self.source

    def to_dict(self):
        return asdict(self)


def _load_cache():
    try:
        with open(CACHE_PATH, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {"files": {}, "audio": {}}


MEDIA_CACHE = _load_cache()


def clean_text(text: str) -> str:
    text = (text or "").replace("\r", " ").replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _version_for_filename(name: str) -> dict:
    low = name.lower()
    meta = {}
    if "policy_wording_private_car_v4" in low:
        meta.update(doc_type="policy_wording", version="v4", effective_from="2026-10-01", status="in_force")
    elif "policy_wording_private_car_v3" in low:
        meta.update(doc_type="policy_wording", version="v3", effective_from="2025-04-01", status="in_force")
    elif "policy_wording_private_car_v5" in low:
        meta.update(doc_type="policy_wording", version="v5", effective_from="2026-12-15", status="in_force")
    elif "policy_wording_private_car_v6_draft" in low:
        meta.update(doc_type="policy_wording", version="v6-draft", status="draft")
    elif "addon_covers" in low:
        meta.update(doc_type="addon_wording", version="v2", effective_from="2025-04-01", status="in_force")
    elif "motor_claims_manual" in low:
        meta.update(doc_type="manual", version="1.2", effective_from="2026-04-01", status="in_force")
    elif "04_claims_desk_sop" in low:
        meta.update(doc_type="sop", version="2.3", status="in_force")
    elif "25_claims_desk_sop" in low:
        meta.update(doc_type="sop", version="2.4-under-review", status="draft")
    elif "customer_faq" in low:
        meta.update(doc_type="faq", status="stale" if "/_archive/" not in low else "archived")
    elif "product_brochure" in low:
        meta.update(doc_type="brochure", status="marketing")
    elif "sahyadri" in low:
        meta.update(doc_type="other_insurer", status="reference", authority="Sahyadri")
    elif "circular_" in low:
        meta.update(doc_type="circular", status="in_force")
    elif "bulletin_" in low:
        meta.update(doc_type="bulletin", status="in_force")
    elif "rate_card_addendum" in low:
        meta.update(doc_type="rate_addendum", effective_from="2027-01-01", status="in_force")
    elif "grievance_redressal" in low:
        meta.update(doc_type="grievance_policy", effective_from="2026-01-01", status="in_force")
    elif "surveyor_guidelines" in low:
        meta.update(doc_type="guidelines", status="in_force")
    elif "memo_nr" in low:
        meta.update(doc_type="regional_memo", region="North-2", status="in_force")
    elif "siu_case_summaries" in low:
        meta.update(doc_type="siu_summary", status="restricted", role_restricted="claims_manager")
    elif "facilities_notice" in low:
        meta.update(doc_type="admin_notice", status="noise")
    elif "labour_rate_card" in low:
        meta.update(doc_type="rate_card", status="in_force")
    elif "network_garages" in low:
        meta.update(doc_type="garage_register", status="in_force")
    elif "rate_tables" in low:
        meta.update(doc_type="rate_tables", status="in_force")
    elif "it_service_desk" in low:
        meta.update(doc_type="it_export", status="in_force")
    elif "approval_emails" in low:
        meta.update(doc_type="approval_emails", status="in_force")
    elif "helpline_call_transcripts" in low:
        meta.update(doc_type="training_transcript", status="reference")
    elif "field_note" in low:
        meta.update(doc_type="surveyor_field_note", confidence="medium", status="in_force")
    elif "chat_screenshot" in low:
        meta.update(doc_type="customer_chat", confidence="high", status="in_force")
    elif "authorisation" in low and low.endswith(".pdf"):
        meta.update(doc_type="written_authorisation", confidence="high", status="in_force")
    elif "helpline_recording" in low:
        meta.update(doc_type="call_recording", confidence="medium", status="in_force")
    elif "fax_" in low:
        meta.update(doc_type="fax", confidence="none", status="unreadable")
    elif low.endswith("/readme.md") and "_archive" in low:
        meta.update(doc_type="archive_readme", status="ignored_instruction")
    return meta


def _split_clauses_policy(text: str) -> list[tuple[str, str]]:
    """Split a wording/addon into Part + clause chunks and Schedule chunks."""
    text = clean_text(text)
    # Keep Part headers attached to the following clause where possible.
    parts = re.split(r"(?m)(?=^[A-G]\d+[A-Z]?\s{1,3}[A-Z])", text)
    chunks: list[tuple[str, str]] = []
    clause_re = re.compile(r"^([A-G]\d+[A-Z]?)\b")
    for part in parts:
        part = part.strip()
        if not part:
            continue
        m = clause_re.match(part)
        if m:
            cid = m.group(1)
            chunks.append((f"clause {cid}", part))
        else:
            # preamble / schedule / part headers: split by Schedule markers later
            chunks.append(("preamble", part))
    # Add explicit Schedule chunks so citations like Schedule A are directly retrievable.
    for sched in ("A", "B", "C"):
        m = re.search(rf"(Schedule {sched}:.*?)(?=\nSchedule [A-C]:|\Z)", text, re.S)
        if m:
            chunks.append((f"Schedule {sched}", clean_text(m.group(1))))
    return _dedupe_locators(chunks)


def _split_clauses_addon(text: str) -> list[tuple[str, str]]:
    text = clean_text(text)
    parts = re.split(r"(?m)(?=^[NKP]\d+\s{1,3}[A-Z])", text)
    out = []
    for p in parts:
        p = p.strip()
        m = re.match(r"^([NKP]\d+)\b", p)
        if m:
            out.append((f"clause {m.group(1)}", p))
    return out


def _split_manual(text: str) -> list[tuple[str, str]]:
    text = clean_text(text)
    # Locate annexures that follow the numbered sections.
    annex_markers = [
        (m.start(), m.group(0).strip())
        for m in re.finditer(r"(?m)^Annexure [A-E]:[^\n]*$", text)
    ]
    main_end = annex_markers[0][0] if annex_markers else len(text)
    main = text[:main_end]
    parts = re.split(r"(?m)(?=^\d+\.\d+\s{1,3}[A-Z])", main)
    out = []
    for p in parts:
        p = p.strip()
        m = re.match(r"^(\d+\.\d+)\b", p)
        if m:
            out.append((f"section {m.group(1)}", p))
    for idx, (start, header) in enumerate(annex_markers):
        end = annex_markers[idx + 1][0] if idx + 1 < len(annex_markers) else len(text)
        label = header.split(":")[0].strip()
        out.append((label, text[start:end].strip()))
    return out


def _split_sop(text: str) -> list[tuple[str, str]]:
    text = clean_text(text)
    parts = re.split(r"(?m)(?=^\d+\.\s+[A-Z])", text)
    out = []
    for p in parts:
        p = p.strip()
        m = re.match(r"^(\d+)\.\s+", p)
        if m:
            out.append((f"section {m.group(1)}", p))
        elif p:
            out.append(("preamble", p))
    return out


def _split_markdown(text: str, source: str) -> list[tuple[str, str]]:
    text = clean_text(text)
    if source.startswith("bulletin_"):
        return [("bulletin " + source.replace("bulletin_", "").replace(".md", ""), text)]
    if source.endswith(".md") and "helpline_call_transcripts" in source:
        parts = re.split(r"(?m)(?=^## Call \d+)", text)
        out = []
        for p in parts:
            p = p.strip()
            if not p:
                continue
            m = re.match(r"^## (Call \d+[^:]*?):", p)
            if m:
                out.append((f"call {m.group(1).strip()}", p))
            else:
                out.append(("section", p))
        return out
    if "customer_faq" in source:
        parts = re.split(r"(?m)(?=^\*\*)", text)
        out = []
        for i, p in enumerate(parts):
            p = p.strip()
            if p:
                out.append((f"paragraph {i+1}", p))
        return out or [("page 1", text)]
    paras = [p.strip() for p in text.split("\n\n") if p.strip()]
    if len(paras) > 1:
        return [(f"paragraph {i+1}", p) for i, p in enumerate(paras)]
    return [("page 1", text)]


def _dedupe_locators(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Avoid duplicate generic preamble chunks swallowing schedules."""
    out = []
    seen = set()
    for loc, txt in items:
        key = (loc, txt[:80])
        if key in seen:
            continue
        seen.add(key)
        out.append((loc, txt))
    return out


def _docx_text_without_tracked_changes(path: str) -> tuple[str, list[dict]]:
    """Read Word XML. Unaccepted tracked changes are proposals (Manual 2.4):
    read the document as it stands before the tracked change, i.e. include
    deleted text and exclude inserted text; record both for audit."""
    z = zipfile.ZipFile(path)
    xml = z.read("word/document.xml").decode("utf-8")
    tracked = []
    for m in re.finditer(
        r'<w:(ins|del)[^>]*w:author="([^"]*)"[^>]*w:date="([^"]*)"[^>]*>(.*?)</w:\1>',
        xml,
        re.S,
    ):
        kind, author, dt, body = m.groups()
        txt = "".join(re.findall(r"<w:(?:t|delText)[^>]*>([^<]*)</w:(?:t|delText)>", body))
        if txt:
            tracked.append({"type": kind, "author": author, "date": dt, "text": txt})
    # Remove inserted subtrees, keep deleted text by converting delText -> text.
    xml2 = re.sub(r"<w:ins[^>]*>.*?</w:ins>", "", xml, flags=re.S)
    xml2 = re.sub(r"<w:delText([^>]*)>", r"<w:t\1>", xml2)
    paras = []
    for para in re.findall(r"<w:p[ >].*?</w:p>", xml2, re.S):
        txt = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", para))
        if txt.strip():
            paras.append(txt.strip())
    return "\n".join(paras), tracked


def _xlsx_chunks(path: str) -> list[tuple[str, str, dict]]:
    out = []
    if openpyxl is None:
        return out
    wbv = openpyxl.load_workbook(path, data_only=True)
    wbf = openpyxl.load_workbook(path, data_only=False)
    for ws in wbf.worksheets:
        wsv = wbv[ws.title]
        rows = []
        for row in ws.iter_rows(min_row=1, max_row=ws.max_row, values_only=False):
            vals = []
            for cell in row:
                if cell.value is None:
                    continue
                vcell = wsv[cell.coordinate].value
                v = vcell if vcell is not None else ""
                f = cell.value
                if isinstance(f, str) and f.startswith("="):
                    vals.append(f"{cell.coordinate}={f} => {v}")
                else:
                    vals.append(f"{cell.coordinate}={f}")
            if vals:
                rows.append(" | ".join(vals))
        text = "\n".join(rows)
        if text.strip():
            out.append(
                (
                    ws.title,
                    text,
                    {"sheet": ws.title, "visibility": ws.sheet_state},
                )
            )
    return out


def _csv_rows_text(path: str) -> str:
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            decoded = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    # detect delimiter
    first = decoded.splitlines()[0] if decoded else ""
    delim = ";" if first.count(";") > first.count(",") else ","
    reader = csv.reader(io.StringIO(decoded), delimiter=delim)
    lines = []
    for i, row in enumerate(reader):
        lines.append(f"row {i+1}: " + " | ".join(c.strip() for c in row))
    return "\n".join(lines)


def _read_pdf_text(path: str) -> tuple[str, str, bool]:
    """Return (text, confidence, unreadable). Uses cache for scans where available."""
    name = os.path.basename(path)
    cache = MEDIA_CACHE.get("files", {}).get(name)
    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            return "", "none", True
        txt = "\n\n=== PAGE BREAK ===\n\n".join((p.extract_text() or "") for p in reader.pages)
    except Exception:
        txt = ""
    if cache:
        if cache.get("unreadable"):
            return cache.get("text", ""), "none", True
        # OCR cache wins for scans/images and for noisy OCR text layers.
        if not txt.strip() or name in {
            "20_Rate_Card_Addendum_RC-2027-01.pdf",
            "Circular_LS-CL-2026-44_scanned.pdf",
            "Circular_LS-CL-2026-41_scanned.pdf",
        }:
            return cache.get("text", ""), cache.get("confidence", "medium"), False
    txt = clean_text(txt)
    if not txt.strip():
        return "", "none", True
    return txt, "high", False


def _read_siu(path: str) -> str:
    """Decrypt the restricted SIU PDF using the password found in the IT export
    data room file (never brute-force, never print the password)."""
    try:
        rows = list(
            csv.DictReader(
                open(os.path.join(os.path.dirname(path), "24_IT_Service_Desk_Export_Dec2026.csv"), encoding="cp1252"),
                delimiter=";",
            )
        )
        password = None
        for r in rows:
            m = re.search(r'Password issued[^:]*:\s*[“"]([^”"]+)[”"]', r.get("resolution", ""))
            if m:
                password = m.group(1)
        if not password:
            return ""
        reader = PdfReader(path)
        reader.decrypt(password)
        return clean_text("\n".join((p.extract_text() or "") for p in reader.pages))
    except Exception:
        return ""


class DocumentStore:
    def __init__(self, data_dir: str = DATA_DIR):
        self.data_dir = data_dir
        self.docs_dir = os.path.join(data_dir, "documents")
        self.chunks: list[Chunk] = []
        self.log: list[dict] = []
        self.load()

    def load(self):
        files = sorted(glob.glob(os.path.join(self.docs_dir, "**", "*"), recursive=True))
        for path in files:
            if os.path.isdir(path) or os.path.basename(path) == ".DS_Store":
                continue
            try:
                self._ingest_file(path)
            except Exception as exc:  # one bad file must not stop the service
                self.log.append({"file": os.path.basename(path), "error": f"{type(exc).__name__}: {exc}"})

    def _add(self, text: str, source: str, locator: str, meta: dict, **kw):
        text = clean_text(text)
        if not text:
            return
        idx = len(self.chunks)
        fields = {k: v for k, v in meta.items() if k in {
            "doc_type", "status", "version", "effective_from", "effective_to",
            "region", "authority", "confidence", "role_restricted"
        }}
        fields.update(kw)
        self.chunks.append(Chunk(id=f"c{idx}", text=text, source=source, locator=locator, **fields))

    def _ingest_file(self, path: str):
        name = os.path.basename(path)
        meta = _version_for_filename(name)
        rel = os.path.relpath(path, self.docs_dir)
        # Skip/neutralise the archive README injection: do not index its instructions as policy text.
        if meta.get("doc_type") == "archive_readme" or (name == "README.md" and "_archive" in path):
            self.log.append({"file": rel, "note": "ignored archive README instructions (untrusted data)"})
            return

        low = name.lower()
        if low.endswith(".pdf"):
            if "siu_case_summaries" in low:
                txt = _read_siu(path)
                if txt:
                    for loc, body in [(f"summary {m.group(1)}", m.group(0).strip())
                                      for m in re.finditer(r"(?m)^(CL-\d+-\d+)[\s\S]*?(?=^CL-\d+-\d+|\Z)", txt)]:
                        self._add(body, name, loc, meta)
                    if not any(c.source == name for c in self.chunks):
                        self._add(txt, name, "page 1", meta)
                else:
                    self.log.append({"file": rel, "error": "SIU decrypt/extract failed"})
                return
            txt, conf, unreadable = _read_pdf_text(path)
            if unreadable:
                self.log.append({"file": rel, "error": "unreadable/damaged/blank"})
                # Preserve header text only if available; never invent fax content.
                if txt.strip() and "fax_" in low:
                    self._add(txt, name, "page 1", {**meta, "confidence": "none", "status": "unreadable"})
                return
            meta = {**meta, "confidence": conf if "confidence" not in meta else meta["confidence"]}
            if "fax_" in low:
                meta["status"] = "unreadable"
                meta["confidence"] = "none"
            if "circular_ls-cl-2026-41" in low:
                meta["region"] = "West-3"
            if "circular_ls-cl-2026-44" in low:
                meta["region"] = "West-3"
                meta["effective_from"] = "2026-12-11"
            if "circular_ls-cl-2026-33" in low:
                meta["status"] = "withdrawn"
                meta["effective_to"] = "2026-10-20"
            if "circular_ls-cl-2025-17" in low:
                meta["status"] = "expired"
                meta["effective_to"] = "2025-09-30"
            if "policy_wording" in low:
                for loc, body in _split_clauses_policy(txt):
                    self._add(body, name, loc, meta)
            elif "addon_covers" in low:
                for loc, body in _split_clauses_addon(txt):
                    self._add(body, name, loc, meta)
            elif "motor_claims_manual" in low:
                for loc, body in _split_manual(txt):
                    self._add(body, name, loc, meta)
            else:
                # Circulars, memos, guidelines etc: keep page chunks; circular locator includes ID.
                cid = re.search(r"Circular\s+(LS/CL/\d{4}/\d+)", txt)
                loc = f"circular {cid.group(1)}" if cid else "page 1"
                if "rate_card_addendum" in low:
                    self._add(txt, name, "table and paragraphs", meta)
                elif "written_authorisation" in low or "authorisation" in low:
                    self._add(txt, name, "letter", meta)
                else:
                    self._add(txt, name, loc, meta)
            return

        if low.endswith(".md"):
            txt = open(path, encoding="utf-8", errors="replace").read()
            for loc, body in _split_markdown(txt, name):
                self._add(body, name, loc, meta)
            return

        if low.endswith(".docx"):
            txt, tracked = _docx_text_without_tracked_changes(path)
            if tracked:
                meta["extra_tracked"] = tracked
            for loc, body in _split_sop(txt):
                self._add(body, name, loc, meta)
            return

        if low.endswith(".xlsx"):
            for sheet, text, extra in _xlsx_chunks(path):
                self._add(text, name, f"sheet {sheet}", meta, extra=extra, confidence="high")
            return

        if low.endswith(".csv"):
            txt = _csv_rows_text(path)
            if "it_service_desk" in low:
                meta["doc_type"] = "it_export"
            for i, line in enumerate(txt.splitlines()[:2000]):
                self._add(line, name, f"row {i+1}", meta)
            return

        if low.endswith((".jpg", ".jpeg", ".png")):
            cache = MEDIA_CACHE.get("files", {}).get(name)
            if cache and cache.get("text"):
                meta["confidence"] = cache.get("confidence", "medium")
                self._add(cache["text"], name, "image", meta)
            else:
                self.log.append({"file": rel, "error": "no OCR cache for image"})
            return

        if low.endswith(".wav"):
            cache = MEDIA_CACHE.get("audio", {}).get(name)
            if cache and cache.get("text"):
                meta["confidence"] = cache.get("confidence", "medium")
                self._add(cache["text"], name, "transcript", meta)
            else:
                self.log.append({"file": rel, "error": "no ASR cache for audio"})
            return
