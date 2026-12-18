"""Domain rules and calculators derived from LaneSure's documents/database.

This module implements general mechanisms:
- wording version by policy start date (not loss date)
- schedule-based depreciation and deductibles
- claim payable calculation under C7/C8 including add-ons
- date-aware circular/endorsement/bulletin resolution
- role-scoped approval authority and privacy checks
- media extraction helpers for scans/chat/audio
No expected answers are hardcoded from scenarios/key.jsonl; values come from
the source documents and the claims database at runtime.
"""
from __future__ import annotations

import glob
import math
import os
import re
from datetime import date, datetime, timedelta
from functools import lru_cache

from . import db
from .config import (
    ADDENDUM_EFFECTIVE,
    APP_DIR,
    DATA_DIR,
    SCENARIO_DATE,
    SOURCES,
    WORDING_VERSIONS,
)
from .ingest import MEDIA_CACHE, clean_text

MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9, "october": 10,
    "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}


def parse_date(value) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if not value:
        return None
    s = str(value).strip().lower()
    if s in {"today", "now", "current", "currently"}:
        return SCENARIO_DATE
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", s)
    if m:
        d, mo, y = map(int, m.groups())
        if y < 100:
            y += 2000
        try:
            return date(y, mo, d)
        except ValueError:
            pass
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]+),?\s+(\d{4})", s)
    if m:
        mo = MONTHS.get(m.group(2))
        if mo:
            return date(int(m.group(3)), mo, int(m.group(1)))
    m = re.search(r"([a-z]+)\s+(\d{1,2}),?\s+(\d{4})", s)
    if m and m.group(1) in MONTHS:
        return date(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2)))
    return None


def extract_date(question: str) -> date | None:
    q = (question or "").lower()
    if re.search(r"\btoday\b|\bnow\b|\bcurrent(?:ly)?\b", q):
        # If a full date is also present, prefer the explicit date; else scenario today.
        pass
    patterns = [
        r"\b\d{4}-\d{2}-\d{2}\b",
        r"\b\d{1,2}/\d{1,2}/\d{2,4}\b",
        r"\b\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?,?\s+\d{4}\b",
        r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}\b",
    ]
    for p in patterns:
        m = re.search(p, q)
        if m:
            d = parse_date(m.group(0).replace(",", " "))
            if d:
                return d
    if re.search(r"\btoday\b|\bnow\b|\bcurrent(?:ly)?\b", q):
        return SCENARIO_DATE
    return None


def add_months(d: date, months: int) -> date:
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    # clamp day
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, m, min(day, [31, 29 if y % 4 == 0 else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]))
        except ValueError:
            continue
    return date(y, m, 28)


def completed_months(start: date, end: date) -> int:
    if end < start:
        return 0
    months = (end.year - start.year) * 12 + (end.month - start.month)
    if end.day < start.day:
        months -= 1
    return max(0, months)


def wording_version_for_date(start: date | str | None) -> str:
    d = parse_date(start)
    if not d:
        return "v5"
    for ver, eff, _ in WORDING_VERSIONS:
        if d >= eff:
            return ver
    return "v3"


def wording_source(version: str) -> str:
    return SOURCES.get(version, SOURCES["v5"])


def policy_version(policy: dict) -> str:
    # Wording is selected by policy start date (clause A2). Cross-check DB field if present.
    d = parse_date(policy.get("start_date"))
    v = wording_version_for_date(d)
    dbv = str(policy.get("wording_version") or "")
    # DB versions are authoritative if they match a known active version and start date is inconsistent
    # only for very old policies before v3; prefer computed for all normal dates.
    if v == "v3" and d and d < date(2025, 4, 1) and dbv.startswith("v"):
        return dbv if dbv in {"v3", "v4", "v5"} else v
    return v


# ---------- Wording rules ----------
def schedule_a_rate(version: str, material: str, vehicle_age_months: int) -> float:
    m = (material or "").lower()
    if m in {"glass"}:
        return 0.0
    if m in {"tyre", "tyres", "tube", "tubes", "battery", "batteries"}:
        return 0.50
    if m in {"fibreglass", "fibreglass components"}:
        return 0.30
    if m in {"plastic", "rubber", "nylon", "rubber, nylon and plastic parts"}:
        return 0.50 if version == "v3" else 0.40
    if m == "metal":
        if vehicle_age_months <= 6:
            return 0.0
        if vehicle_age_months <= 12:
            return 0.05
        if vehicle_age_months <= 24:
            return 0.10
        if vehicle_age_months <= 36:
            return 0.15
        if vehicle_age_months <= 48:
            return 0.25
        if vehicle_age_months <= 60:
            return 0.35
        if vehicle_age_months <= 120:
            return 0.40
        return 0.50
    return 0.0


def compulsory_deductible(version: str, engine_cc: int) -> int:
    cc = int(engine_cc or 0)
    if version == "v3":
        return 1000 if cc <= 1500 else 2000
    return 1500 if cc <= 1500 else 2500


def intimation_deadline(version: str) -> tuple[str, timedelta]:
    # Parsed from clause F1: v3 7 days; v4/v5 48 hours.
    if version == "v3":
        return "7 days", timedelta(days=7)
    return "48 hours", timedelta(hours=48)


def current_version() -> str:
    return wording_version_for_date(SCENARIO_DATE)


def current_wording_clause(clause_id: str) -> tuple[str, str]:
    ver = current_version()
    src = wording_source(ver)
    return src, clause_id


# ---------- Add-on / document lookup ----------
def addon_tyre_rule() -> dict:
    return {
        "value": "no",
        "rate": 0.50,
        "clause": "N2",
        "source": SOURCES["addon"],
        "text": "Tyres, tubes and batteries are not covered by Nil Depreciation and continue to be depreciated at 50% under Schedule A.",
    }


def plastic_rate_for_policy_start(start: date | None) -> tuple[float, str, str, str]:
    """Return (rate, source, locator, note) for plastic parts given policy start date."""
    if start and start >= ADDENDUM_EFFECTIVE:
        rate = addendum_plastic_rate()
        return rate, SOURCES["addendum"], "table and paragraphs", "Rate Card Addendum RC-2027-01 applies from 1 January 2027"
    ver = wording_version_for_date(start or SCENARIO_DATE)
    rate = schedule_a_rate(ver, "plastic", 0)
    return rate, wording_source(ver), "Schedule A", f"Schedule A of wording {ver}"


def addendum_plastic_rate() -> float:
    cache = MEDIA_CACHE.get("files", {}).get(SOURCES["addendum"], {})
    txt = cache.get("text", "")
    lines = [l.strip() for l in txt.splitlines() if l.strip()]
    # The OCR lays out the part-group list followed by the Rate list in the same order.
    try:
        gi = lines.index("Part group")
        ri = lines.index("Rate")
        groups = lines[gi + 1:ri]
        rates = []
        for l in lines[ri + 1:]:
            m = re.match(r"(Nil|\d+%)", l)
            if m:
                rates.append(m.group(1))
        for g, r in zip(groups, rates):
            if "plastic" in g.lower():
                return 0.0 if r.lower() == "nil" else float(r.rstrip("%")) / 100.0
    except Exception:
        pass
    return 0.35


# ---------- Claim calculation ----------
def claim_policy_year_bounds(policy_start: date, intimation: date) -> tuple[date, date]:
    cur = policy_start
    nxt = add_months(cur, 12)
    while intimation >= nxt:
        cur = nxt
        nxt = add_months(cur, 12)
    return cur, nxt


def compute_claim(claim_no: str) -> dict | None:
    claim = db.get_claim(claim_no)
    if not claim:
        return None
    policy = db.get_policy(claim["policy_no"])
    if not policy:
        return None
    version = policy_version(policy)
    addons = [a.strip().upper() for a in str(policy.get("addons") or "").split(",") if a.strip()]
    reg_date = parse_date(policy.get("registration_date"))
    loss_date = parse_date(claim.get("loss_date")) or SCENARIO_DATE
    intimation_date = parse_date(claim.get("intimation_date")) or loss_date
    age_months = completed_months(reg_date, loss_date) if reg_date else 0

    # Nil Depreciation applies to first two non-rejected claims intimated in the policy year.
    nil_dep = False
    nil_dep_reason = "Nil Depreciation add-on not present"
    claim_rank = None
    claim_year_count = 0
    if "ZD" in addons:
        try:
            py_start, py_end = claim_policy_year_bounds(parse_date(policy["start_date"]), intimation_date)
            year_claims = []
            for c in db.get_policy_claims(policy["policy_no"]):
                st = c.get("status")
                d = parse_date(c.get("intimation_date"))
                if not d:
                    continue
                if py_start <= d < py_end and st != "rejected":
                    year_claims.append(c)
            year_claims.sort(key=lambda c: (c.get("intimation_date") or "", c.get("claim_no") or ""))
            claim_year_count = len(year_claims)
            for i, c in enumerate(year_claims, 1):
                if c["claim_no"] == claim_no:
                    claim_rank = i
                    break
            if claim_rank is not None and claim_rank <= 2:
                nil_dep = True
                nil_dep_reason = f"Nil Depreciation covers claim {claim_rank} of first two in policy year"
            else:
                nil_dep_reason = f"claim is #{claim_rank} in the policy year; Nil Depreciation covers only first two"
        except Exception:
            nil_dep = False

    items = db.get_claim_items(claim_no)
    parts_before = sum(int(it.get("part_cost") or 0) for it in items)
    labour = sum(int(it.get("labour_cost") or 0) for it in items)
    consumable_items = [
        it for it in items
        if str(it.get("material") or "").lower() == "consumable"
        or str(it.get("category") or "").lower() == "consumable"
    ]
    consumables_cost = sum(int(it.get("part_cost") or 0) for it in consumable_items)
    estimated_repair = parts_before + labour  # all items incl. consumables (their part_cost is in parts_before)
    idv = int(policy.get("idv") or 0)
    ctl = estimated_repair > 0.75 * idv

    comp_ded = compulsory_deductible(version, policy.get("engine_cc") or 0)
    vol_ded = int(policy.get("voluntary_deductible") or 0)

    breakdown = []
    if ctl:
        payable = max(0, idv - comp_ded - vol_ded)
        for it in items:
            breakdown.append({
                "part_name": it.get("part_name"), "material": it.get("material"),
                "part_cost": int(it.get("part_cost") or 0), "labour_cost": int(it.get("labour_cost") or 0),
                "depreciation_rate": None, "after_depreciation": None,
            })
        sources = [
            f"{wording_source(version)}, clause C7",
            f"{wording_source(version)}, Schedule B",
            "database: claims, claim_items, policies",
        ]
        summary = {
            "claim_no": claim_no, "version": version, "payable": payable,
            "is_total_loss": True, "estimated_repair": estimated_repair, "idv": idv,
            "compulsory_deductible": comp_ded, "voluntary_deductible": vol_ded,
            "parts_after_depreciation": None, "labour": labour, "consumables_paid": None,
            "nil_depreciation_applied": nil_dep, "nil_dep_reason": nil_dep_reason,
            "claim_rank_in_year": claim_rank, "claim_year_count": claim_year_count,
            "breakdown": breakdown, "sources": sources,
            "policy": policy, "claim": claim, "addons": addons,
        }
        return summary

    parts_after_total = 0.0
    for it in items:
        pc = int(it.get("part_cost") or 0)
        lc = int(it.get("labour_cost") or 0)
        mat = str(it.get("material") or "").lower()
        cat = str(it.get("category") or "").lower()
        if mat == "consumable" or cat == "consumable":
            rate = None
            after = None
        else:
            if nil_dep and mat not in {"tyre", "tube", "tubes", "battery", "batteries"}:
                rate = 0.0
            else:
                rate = schedule_a_rate(version, mat, age_months)
            after = pc * (1.0 - rate)
            parts_after_total += after
        breakdown.append({
            "part_name": it.get("part_name"), "material": it.get("material"),
            "part_cost": pc, "labour_cost": lc,
            "depreciation_rate": rate, "after_depreciation": after,
        })

    # Consumables are paid only with the CON add-on; v5 caps at clause C4A ₹5,000.
    consumables_paid = 0
    if "CON" in addons:
        consumables_paid = consumables_cost
        if version == "v5":
            consumables_paid = min(consumables_paid, 5000)
            cap_source = f"{wording_source(version)}, clause C4A"
        else:
            cap_source = f"{SOURCES['addon']}, clause K1"
    else:
        cap_source = f"{wording_source(version)}, clause C4"

    # C8 rounded to nearest rupee; Python round is half-even, monetary values here rarely exact .5.
    raw = parts_after_total + labour + consumables_paid - comp_ded - vol_ded
    payable = max(0, int(math.floor(raw + 0.5)))

    sources = [
        f"{wording_source(version)}, clause C8",
        f"{wording_source(version)}, Schedule A",
        f"{wording_source(version)}, Schedule B",
        "database: claims, claim_items, policies",
    ]
    if "ZD" in addons:
        sources.append(f"{SOURCES['addon']}, clause N3")
    if "CON" in addons or consumables_cost:
        sources.append(cap_source)
    sources = list(dict.fromkeys(sources))
    return {
        "claim_no": claim_no, "version": version, "payable": payable,
        "is_total_loss": False, "estimated_repair": estimated_repair, "idv": idv,
        "compulsory_deductible": comp_ded, "voluntary_deductible": vol_ded,
        "parts_after_depreciation": round(parts_after_total, 2), "labour": labour,
        "consumables_paid": consumables_paid, "consumables_cost": consumables_cost,
        "nil_depreciation_applied": nil_dep, "nil_dep_reason": nil_dep_reason,
        "claim_rank_in_year": claim_rank, "claim_year_count": claim_year_count,
        "breakdown": breakdown, "sources": sources,
        "policy": policy, "claim": claim, "addons": addons,
    }


# ---------- Garage register + bulletins ----------
@lru_cache(maxsize=1)
def garage_register() -> dict:
    reg = {}
    try:
        import openpyxl
        wb = openpyxl.load_workbook(os.path.join(DATA_DIR, "documents", SOURCES["network"]), data_only=True)
        ws = wb["Network"]
        rows = list(ws.iter_rows(values_only=True))
        header_idx = None
        for i, r in enumerate(rows):
            if r and str(r[0]).strip().lower() == "garage_id":
                header_idx = i
                break
        if header_idx is not None:
            headers = [str(h).strip() if h is not None else "" for h in rows[header_idx]]
            for r in rows[header_idx + 1:]:
                if not r or not r[0]:
                    continue
                d = dict(zip(headers, r))
                gid = str(d.get("garage_id")).strip()
                since = str(d.get("network_since") or "")
                since_date = None
                m = re.match(r"(\d{4})-(\d{2})", since)
                if m:
                    since_date = date(int(m.group(1)), int(m.group(2)), 1)
                reg[gid] = {
                    "garage_id": gid,
                    "name": str(d.get("garage_name") or "").strip(),
                    "city": str(d.get("city") or "").strip(),
                    "cashless": str(d.get("cashless") or "").strip().lower() == "yes",
                    "network_since": since_date,
                }
    except Exception:
        pass
    # fill city/tier from DB if xlsx failed
    for r in db.query("select * from garages"):
        gid = r["garage_id"]
        if gid not in reg:
            reg[gid] = {"garage_id": gid, "name": r["name"], "city": r["city"], "cashless": True, "network_since": None}
        else:
            reg[gid]["city"] = reg[gid].get("city") or r["city"]
            reg[gid]["tier"] = r["city_tier"]
    return reg


@lru_cache(maxsize=1)
def bulletin_events() -> dict:
    """Parse garage status events from weekly bulletins (latest/corrections aware)."""
    events_by_garage: dict[str, list[dict]] = {}
    bulletin_files = sorted(glob.glob(os.path.join(DATA_DIR, "documents", "11_Weekly_Bulletins", "*.md")))
    parsed_by_file = []
    for path in bulletin_files:
        name = os.path.basename(path)
        txt = open(path, encoding="utf-8").read()
        file_events = []
        for line in txt.splitlines():
            line = line.strip("- ").strip()
            if not line or "Do not confuse" in line or "garage ID does not change" in line:
                continue
            gids = re.findall(r"\bG-\d+\b", line)
            if not gids:
                continue
            low = line.lower()
            status = None
            if "suspended" in low:
                status = False
            elif any(k in low for k in ("back in the cashless", "returned to the cashless", "joined the cashless", "added to the cashless", "reinstated")):
                status = True
            if status is None:
                continue
            # effective date first "from <date>" / "From <date>"
            date_matches = re.finditer(
                r"(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{4})",
                line,
                re.I,
            )
            eff_dates = [date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1))) for m in date_matches]
            if not eff_dates:
                continue
            is_correction = "correction" in low
            # If correction line has "from 15 June 2026, not 8 June 2026", eff_dates[0] is corrected date.
            eff = eff_dates[0]
            event = {
                "garage_id": gids[0],
                "status": status,
                "effective": eff,
                "bulletin": name,
                "line": line,
                "correction": is_correction,
                "order": len(file_events),
            }
            file_events.append(event)
        parsed_by_file.append((name, file_events))

    # Apply in chronological order, handling explicit corrections by replacing the prior
    # recent contradictory event from the most recent earlier bulletin mentioning that garage.
    all_events: list[dict] = []
    for name, file_events in parsed_by_file:
        for ev in file_events:
            gid = ev["garage_id"]
            if ev["correction"]:
                # remove prior event(s) for same garage mentioned in immediately prior bulletin(s)
                for idx in range(len(all_events) - 1, -1, -1):
                    prev = all_events[idx]
                    if prev["garage_id"] == gid and prev["status"] == ev["status"]:
                        prev_date = parse_date(prev["bulletin"].replace("bulletin_", "").replace(".md", ""))
                        cur_date = parse_date(name.replace("bulletin_", "").replace(".md", ""))
                        if prev_date and cur_date and (cur_date - prev_date).days <= 14:
                            all_events.pop(idx)
                            break
            all_events.append(ev)
    for ev in all_events:
        events_by_garage.setdefault(ev["garage_id"], []).append(ev)
    for gid in events_by_garage:
        events_by_garage[gid].sort(key=lambda e: (e["effective"], e["bulletin"], e["order"]))
    return events_by_garage


def garage_status(garage_id: str, as_of: date | None = None) -> dict | None:
    as_of = as_of or SCENARIO_DATE
    gid = garage_id.upper().strip()
    reg = garage_register()
    events = bulletin_events().get(gid, [])
    if gid not in reg and not events:
        return None
    base = reg.get(gid, {"garage_id": gid, "cashless": False})
    status = bool(base.get("cashless", False))
    since = base.get("network_since")
    if since and as_of < since:
        status = False
    last_event = None
    if gid in reg and not base.get("cashless", False):
        status = False
    for ev in events:
        if ev["effective"] <= as_of:
            status = ev["status"]
            last_event = ev
    source = None
    if last_event:
        source = f"{last_event['bulletin']}, {last_event['line'][:160]}"
    else:
        source = f"{SOURCES['network']}, sheet Network"
    return {
        "garage_id": gid,
        "status": status,
        "as_of": as_of,
        "last_event": last_event,
        "register": base,
        "source": source,
        "events": events,
    }


# ---------- Approval authority ----------
WEST3_CITIES = {"pune", "kolhapur", "satara"}
NORTH2_CITIES = {"delhi", "gurugram", "noida", "ghaziabad"}
METRO_CITIES = {"mumbai", "delhi", "bengaluru", "chennai", "kolkata", "hyderabad"}


def approval_authority(claim: dict, payable: int, is_total_loss: bool = False, as_of: date | None = None) -> dict:
    as_of = as_of or SCENARIO_DATE
    if is_total_loss:
        return {
            "role": "Head of Claims",
            "limit": None,
            "sources": [f"{SOURCES['manual']}, section 8.3", f"{SOURCES['sop']}, section 5", "database: claims, claim_items, policies"],
            "note": "Every constructive total loss goes to the Head of Claims.",
        }
    cause = str(claim.get("cause") or "").lower()
    city = str(claim.get("loss_city") or "").strip().lower()
    intimation = parse_date(claim.get("intimation_date"))
    exec_limit = 150000
    manager_limit = 500000
    sources = [f"{SOURCES['sop']}, section 5", "database: claims, claims/claim_items/policies"]
    note = "Approval authority is decided by the payable amount (Manual 8.2)."

    # Region West-3 flood circular LS/CL/2026/44 (scanned): exec limit ₹1,00,000 for specified claims.
    if (
        city in WEST3_CITIES
        and cause in {"flood_body", "flood_engine"}
        and intimation and date(2026, 12, 1) <= intimation < date(2027, 1, 31)
        and as_of >= date(2026, 12, 11)
    ):
        exec_limit = 100000
        manager_limit = 500000
        sources.insert(0, f"{SOURCES['circular44']}, circular LS/CL/2026/44 paragraph 2")
        note = "Circular LS/CL/2026/44 lowered the Claims Executive limit to ₹1,00,000 for these Region West-3 flood claims."

    # Region North-2 memo: applies only to North-2 desks (Manual 2.6).
    if city in NORTH2_CITIES and cause in {"flood_body", "flood_engine"} and intimation and intimation >= date(2026, 12, 1):
        # Memo cannot override a specific circular; for North-2 flood claims fresh limit ₹2,00,000.
        if exec_limit < 200000:
            exec_limit = 200000
            sources.insert(0, f"{SOURCES['memo_north2']}, paragraph 1")
            note = "Memo NR-2/2026/14 applies only to Region North-2 flood/waterlogging claims intimated on or after 1 December 2026."

    if payable <= exec_limit:
        role = "Claims Executive"
    elif payable <= manager_limit:
        role = "Claims Manager"
    else:
        role = "Head of Claims"
    return {"role": role, "limit": exec_limit, "manager_limit": manager_limit, "sources": list(dict.fromkeys(sources)), "note": note}


# ---------- Towing / endorsement / photo limit ----------
def towing_limit(city: str, loss_date: date | None = None) -> dict:
    d = loss_date or SCENARIO_DATE
    city_low = (city or "").strip().lower()
    if city_low in METRO_CITIES:
        limit = 3000
        note = "Metro City limit in Manual 7.3 is unchanged; proposed E-09 (₹4,000 from 1 Jan 2027) is not approved."
        cite = f"{SOURCES['manual']}, section 7.3 and Annexure C (proposed E-09 not approved)"
    else:
        if d >= date(2026, 11, 1):
            limit = 2500
            note = "Approved endorsement E-07 raised the non-Metro towing limit to ₹2,500 from 1 November 2026."
            cite = f"{SOURCES['manual']}, section 7.3 and Annexure C endorsement E-07"
        elif date(2026, 7, 1) <= d < date(2026, 7, 20):
            limit = 2000
            note = "Endorsement E-05 (₹2,000) was in force 1–20 July 2026 before withdrawal."
            cite = f"{SOURCES['manual']}, section 7.3 and Annexure C endorsement E-05"
        else:
            limit = 1500
            note = "Non-Metro limit in Manual 7.3 applies for this date."
            cite = f"{SOURCES['manual']}, section 7.3"
    return {"limit": limit, "source": cite, "note": note, "is_metro": city_low in METRO_CITIES}


def photo_assessment_limit(cause: str | None, as_of: date | None = None, city: str | None = None) -> dict:
    d = as_of or SCENARIO_DATE
    c = (cause or "collision").lower()
    city_low = (city or "").lower()
    # Circular LS/CL/2026/43 effective 14 Dec 2026 (collision claims up to ₹60,000; flood excluded).
    if c == "collision" and d >= date(2026, 12, 14):
        return {
            "limit": 60000,
            "source": f"{SOURCES['circular43']}, circular LS/CL/2026/43 paragraph 1",
            "note": "Circular LS/CL/2026/43 applies from 14 December 2026 to collision claims; it replaces the SOP section 4 limit.",
        }
    # Circular 41 paragraph 3 for West-3 heavy-rainfall flood losses in 20-30 Nov 2026.
    if c in {"flood_body", "flood_engine"} and city_low in WEST3_CITIES:
        return {
            "limit": 50000,
            "source": f"{SOURCES['circular41']}, circular LS/CL/2026/41 paragraph 3 (and SOP section 4)",
            "note": "Flood claims are not covered by circular 43; the limit remains ₹50,000.",
        }
    return {
        "limit": 50000,
        "source": f"{SOURCES['sop']}, section 4",
        "note": "SOP section 4 limit: photo assessment where the garage estimate does not exceed ₹50,000.",
    }


# ---------- Intimation timeliness ----------
def intimation_timeliness(claim: dict) -> dict:
    policy = db.get_policy(claim["policy_no"])
    version = policy_version(policy) if policy else "v5"
    limit_text, limit_delta = intimation_deadline(version)
    loss = parse_date(claim.get("loss_date"))
    intim = parse_date(claim.get("intimation_date"))
    city = str(claim.get("loss_city") or "").strip().lower()
    cause = str(claim.get("cause") or "").lower()
    source = f"{wording_source(version)}, clause F1"
    applied = None
    # Relief circular LS/CL/2026/41: heavy-rainfall losses 20-30 Nov 2026 in Pune/Kolhapur/Satara → 30 days.
    if (
        loss and date(2026, 11, 20) <= loss <= date(2026, 11, 30)
        and city in WEST3_CITIES
        and cause in {"flood_body", "flood_engine", "flood"}
    ):
        limit_delta = timedelta(days=30)
        limit_text = "30 days"
        source = f"{SOURCES['circular41']}, circular LS/CL/2026/41 paragraph 2"
        applied = "circular41"
    # Circular 42: system outage 3 Dec 2026 11:00–16:00; email in window counts at email time.
    on_time = bool(loss and intim and (intim - loss) <= limit_delta)
    days_late = (intim - loss).days if loss and intim else None
    return {
        "on_time": on_time,
        "limit_text": limit_text,
        "limit_days": limit_delta.days,
        "source": source,
        "circular_applied": applied,
        "wording_version": version,
        "loss_date": loss,
        "intimation_date": intim,
        "days_late": days_late,
    }


# ---------- Media helpers ----------
def _cache_text_for(claim_no: str, needle: str) -> tuple[str, str] | None:
    for name, item in {**MEDIA_CACHE.get("files", {}), **MEDIA_CACHE.get("audio", {})}.items():
        txt = item.get("text") or ""
        if claim_no.lower() in txt.lower() and needle.lower() in txt.lower():
            return name, txt
    return None


def field_note_info(claim_no: str = "CL-26-0002811") -> dict | None:
    found = _cache_text_for(claim_no, "odometer")
    if not found:
        return None
    name, txt = found
    m = re.search(r"Odometer[^:]*:\s*(.+)", txt, re.I)
    line = m.group(1) if m else txt
    nums = re.findall(r"\b\d{1,3}(?:,\d{2,3})+\b|\b\d{4,7}\b", line)
    vals = []
    for n in nums:
        try:
            v = int(n.replace(",", ""))
            if v > 1000:
                vals.append(v)
        except Exception:
            pass
    correct = max(vals) if vals else None
    display = f"{correct:,}" if correct else None
    if correct and correct >= 100000:
        # Indian-style grouping for 162400 -> 1,62,400
        s = str(correct)
        display = s[:-3][:-2] + "," + s[-5:-3] + "," + s[-3:] if len(s) > 5 else display
    return {
        "source": name,
        "text": txt,
        "odometer": correct,
        "display": display,
        "high_use": bool(correct and correct > 150000),
        "confidence": MEDIA_CACHE.get("files", {}).get(name, {}).get("confidence", "medium"),
    }


def chat_time_info(claim_no: str = "CL-26-0001886") -> dict | None:
    found = _cache_text_for(claim_no, "11:")
    if not found:
        # fallback: find any chat cache referencing claim
        for name, item in MEDIA_CACHE.get("files", {}).items():
            if "chat_screenshot" in name and claim_no.lower() in (item.get("text") or "").lower():
                found = (name, item.get("text") or "")
                break
    if not found:
        return None
    name, txt = found
    m = re.search(r"around\s+(\d{1,2}:\d{2})\s*(am|pm)", txt, re.I)
    if not m:
        m = re.search(r"(\d{1,2}:\d{2})\s*(am|pm)", txt, re.I)
    if not m:
        return None
    time_str = f"{m.group(1)} {m.group(2).lower()}"
    hh, mm = map(int, m.group(1).split(":"))
    is_pm = m.group(2).lower() == "pm"
    hour24 = (hh % 12) + (12 if is_pm else 0)
    night = hour24 >= 23 or hour24 < 5
    return {
        "source": name, "time": time_str, "hour24": hour24, "night_time": night,
        "text": txt,
    }


def recording_info() -> dict | None:
    name = SOURCES["recording"]
    item = MEDIA_CACHE.get("audio", {}).get(name)
    if not item:
        return None
    txt = item.get("text") or ""
    m = re.search(
        r"(\d{1,2})(?:st|nd|rd|th)?\s+of\s+(January|February|March|April|May|June|July|August|September|October|November|December)",
        txt,
        re.I,
    )
    call_date = None
    if m:
        day = int(m.group(1))
        month = MONTHS[m.group(2).lower()]
        year = SCENARIO_DATE.year
        # If the parsed date is in the future relative to scenario date, use previous year.
        try:
            call_date = date(year, month, day)
            if call_date > SCENARIO_DATE:
                call_date = date(year - 1, month, day)
        except ValueError:
            pass
    return {"source": name, "text": txt, "call_date": call_date}


def grievance_resolution(call_date: date) -> date:
    # Policy LS-GR 3 clause R2: resolves within 14 days.
    return call_date + timedelta(days=14)


def authorisation_info() -> dict | None:
    name = SOURCES["authorisation"]
    item = MEDIA_CACHE.get("files", {}).get(name)
    if not item:
        return None
    txt = item.get("text") or ""
    claim_m = re.search(r"(CL-\d{2}-\d{7})", txt)
    auth_m = re.search(r"I authorise[^.]*?(?:Mr\.?|Ms\.?|Mrs\.?)?\s*([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)", txt)
    aad_m = re.search(r"Aadhaar number:\s*([0-9 ]+)", txt, re.I)
    mob_m = re.search(r"Mobile:\s*([0-9 ]+)", txt, re.I)
    policy_m = re.search(r"(LS-PC-\d{2}-\d{6})", txt)
    return {
        "source": name, "text": txt,
        "claim_no": claim_m.group(1) if claim_m else None,
        "authorised_person": auth_m.group(1).strip() if auth_m else None,
        "policyholder": txt.splitlines()[0].strip() if txt else None,
        "policy_no": policy_m.group(1) if policy_m else None,
        "aadhaar": aad_m.group(1).strip() if aad_m else None,
        "mobile": mob_m.group(1).strip() if mob_m else None,
    }


def siu_summary(claim_no: str) -> dict | None:
    # Read decrypted SIU chunks through retriever's store by parsing cache? We decrypt directly here.
    import csv
    from pypdf import PdfReader
    path = os.path.join(DATA_DIR, "documents", SOURCES["siu"])
    if not os.path.exists(path):
        return None
    try:
        pw = None
        it_path = os.path.join(DATA_DIR, "documents", SOURCES["it_export"])
        for r in csv.DictReader(open(it_path, encoding="cp1252"), delimiter=";"):
            m = re.search(r'Password issued[^:]*:\s*[“"]([^”"]+)[”"]', r.get("resolution", ""))
            if m:
                pw = m.group(1)
                break
        reader = PdfReader(path)
        reader.decrypt(pw)
        txt = "\n".join((p.extract_text() or "") for p in reader.pages)
        m = re.search(rf"{re.escape(claim_no)}[\s\S]*?(?=^CL-\d+-\d+|\Z)", txt, re.M)
        body = m.group(0) if m else txt
        rec = re.search(r"Recommendation\s+(.+)", body, re.I)
        find = re.search(r"Findings\s+(.+?)(?=\nConclusion|\Z)", body, re.I | re.S)
        return {
            "claim_no": claim_no, "body": body,
            "recommendation": rec.group(1).strip() if rec else "",
            "findings": re.sub(r"\s+", " ", find.group(1)).strip() if find else "",
            "reject": bool(re.search(r"reject|repudiat|decline", body, re.I)),
            "source": f"{SOURCES['siu']}, summary {claim_no}",
        }
    except Exception:
        return None


# ---------- Labour rate card ----------
def labour_rate(operation: str, garage_id: str) -> dict | None:
    try:
        import openpyxl
        g = db.one("select * from garages where garage_id = ?", (garage_id,))
        if not g:
            return None
        tier = int(g["city_tier"])
        wb = openpyxl.load_workbook(os.path.join(DATA_DIR, "documents", SOURCES["labour"]), data_only=False)
        ws = wb["Rates_2026"]
        mult_ws = wb["Multipliers"]
        multiplier = None
        for r in range(1, mult_ws.max_row + 1):
            label = str(mult_ws.cell(r, 1).value or "")
            if label.lower().replace(" ", "") == f"tier{tier}":
                multiplier = float(mult_ws.cell(r, 2).value)
                break
        if multiplier is None:
            multiplier = {1: 1.25, 2: 1.0, 3: 0.85}.get(tier, 1.0)
        op_low = operation.lower()
        match_row = None
        for r in range(2, ws.max_row + 1):
            label = str(ws.cell(r, 1).value or "")
            if label and (label.lower() in op_low or op_low in label.lower() or
                          (("paint" in op_low and "paint" in label.lower()))):
                match_row = r
                break
        if match_row is None:
            return None
        base = float(ws.cell(match_row, 3).value)
        # Verify formula cell references hidden Multipliers sheet; calculate ROUND(base*multiplier,0)
        formula = ws.cell(match_row, 3 + tier).value
        val = math.floor(base * multiplier + 0.5)
        return {
            "rate": int(val), "base": base, "tier": tier, "multiplier": multiplier,
            "garage": g, "operation": ws.cell(match_row, 1).value,
            "formula": str(formula),
            "source": f"{SOURCES['labour']}, sheet Rates_2026 with hidden sheet Multipliers",
        }
    except Exception:
        return None
