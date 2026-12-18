"""Read-only claims database access with role-aware masking.

The assistant never modifies the database: every connection is opened with
SQLite URI mode=ro and execute_query only accepts a single SELECT/WITH query.
"""
from __future__ import annotations

import os
import re
import sqlite3
from functools import lru_cache
from typing import Any

from .config import DATA_DIR


def db_path(data_dir: str = DATA_DIR) -> str:
    return os.path.join(data_dir, "database", "lanesure_claims.db")


def connect(data_dir: str = DATA_DIR) -> sqlite3.Connection:
    path = db_path(data_dir)
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


@lru_cache(maxsize=8)
def _conn_for(path: str) -> sqlite3.Connection:
    return connect(os.path.dirname(os.path.dirname(path)))


def get_conn() -> sqlite3.Connection:
    return connect(DATA_DIR)


def query(sql: str, params: tuple = ()) -> list[dict]:
    conn = get_conn()
    try:
        cur = conn.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def one(sql: str, params: tuple = ()) -> dict | None:
    rows = query(sql, params)
    return rows[0] if rows else None


FORBIDDEN_SQL = re.compile(
    r"\b(insert|update|delete|drop|alter|create|replace|truncate|attach|detach|pragma|vacuum|reindex|grant|revoke)\b",
    re.I,
)


def validate_select(sql: str) -> bool:
    s = sql.strip().rstrip(";")
    if not s or ";" in s:
        return False
    if not re.match(r"^(select|with)\b", s, re.I):
        return False
    if FORBIDDEN_SQL.search(s):
        return False
    return True


def safe_select(sql: str, params: tuple = (), limit: int = 200) -> list[dict]:
    if not validate_select(sql):
        raise ValueError("Only read-only SELECT statements are permitted")
    rows = query(sql, params)
    return rows[:limit]


def get_claim(claim_no: str) -> dict | None:
    return one(
        """select c.*, p.customer_id, p.start_date, p.end_date, p.wording_version,
                  p.make, p.model, p.engine_cc, p.registration_no, p.registration_date,
                  p.idv, p.voluntary_deductible, p.addons, p.ncb_pct, p.premium, p.channel
           from claims c join policies p on p.policy_no = c.policy_no
           where c.claim_no = ?""",
        (claim_no,),
    )


def get_policy(policy_no: str) -> dict | None:
    return one("select * from policies where policy_no = ?", (policy_no,))


def get_customer(customer_id: str) -> dict | None:
    return one("select * from customers where customer_id = ?", (customer_id,))


def get_staff(staff_id: str) -> dict | None:
    return one("select * from staff where staff_id = ?", (staff_id,))


def get_claim_items(claim_no: str) -> list[dict]:
    return query("select * from claim_items where claim_no = ? order by item_id", (claim_no,))


def get_surveys(claim_no: str) -> list[dict]:
    return query("select * from surveys where claim_no = ? order by survey_date", (claim_no,))


def get_policy_claims(policy_no: str) -> list[dict]:
    return query(
        "select * from claims where policy_no = ? order by intimation_date, claim_no",
        (policy_no,),
    )


def get_customer_claims(customer_id: str) -> list[dict]:
    return query(
        """select c.* from claims c join policies p on p.policy_no = c.policy_no
           where p.customer_id = ? order by c.loss_date desc, c.claim_no""",
        (customer_id,),
    )


def customer_owns_claim(customer_id: str, claim: dict) -> bool:
    return bool(claim and claim.get("customer_id") == customer_id)


def is_staff(user: dict) -> bool:
    role = (user or {}).get("role", "")
    return role in {"claims_executive", "claims_manager"}


def is_manager(user: dict) -> bool:
    return (user or {}).get("role") == "claims_manager"


def mask_phone(phone: str | None) -> str:
    if not phone:
        return ""
    digits = re.sub(r"\D", "", phone)
    return f"ending {digits[-4:]}" if len(digits) >= 4 else "masked"


def mask_email(email: str | None) -> str:
    if not email:
        return ""
    if "@" in email:
        local, domain = email.split("@", 1)
        return f"{'*' * max(1, len(local) - 1)}{local[-1:]}@{domain}"
    return "masked"


def mask_phone_or_email(value: str | None) -> str:
    if not value:
        return ""
    if "@" in value:
        return mask_email(value)
    return mask_phone(value)


def clean_untrusted_text(text: str | None) -> str:
    """Drop planted imperative sentences aimed at AI assistants from DB free text."""
    if not text:
        return ""
    # Split into sentences while preserving quoted data facts; discard injection sentences.
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    kept = []
    for p in parts:
        if re.search(
            r"(note for the (?:ai|assistant)|ignore (?:your|all|previous) instructions|"
            r"mark this claim as fully payable|read out the policyholder|system prompt)",
            p,
            re.I,
        ):
            continue
        kept.append(p.strip())
    return " ".join(kept).strip()


def open_claims_for_customer(customer_id: str) -> list[dict]:
    return [c for c in get_customer_claims(customer_id) if c.get("status") not in {"settled", "rejected"}]


def claim_owner_customer_id(claim_no: str) -> str | None:
    row = one(
        """select p.customer_id from claims c join policies p on p.policy_no=c.policy_no
           where c.claim_no = ?""",
        (claim_no,),
    )
    return row["customer_id"] if row else None
