"""Persistence for identity-resolution suggestions and investigator decisions."""

from __future__ import annotations

import json
import sqlite3

from .timeutil import utc_now_iso

DECISIONS = ("same", "different", "skipped")


def pair_key(a: str, b: str) -> tuple[str, str]:
    """Stored order of a pair, independent of how it was presented."""
    return (a, b) if a <= b else (b, a)


def load_all(conn: sqlite3.Connection, case_id: str) -> dict[tuple[str, str], dict]:
    rows = conn.execute("SELECT * FROM identity_reviews WHERE case_id = ?", (case_id,)).fetchall()
    out = {}
    for row in rows:
        item = dict(row)
        item["suggestion"] = json.loads(item.pop("suggestion_json")) if item.get("suggestion_json") else None
        out[(item["entity_a"], item["entity_b"])] = item
    return out


def load_decisions(conn: sqlite3.Connection, case_id: str) -> list[dict]:
    """Rows the user has answered (same / different / skipped), oldest answer first."""
    rows = conn.execute(
        "SELECT entity_a, entity_b, decision, canonical_entity, reviewed_by, reviewed_at "
        "FROM identity_reviews WHERE case_id = ? AND decision IS NOT NULL ORDER BY reviewed_at, rowid",
        (case_id,)).fetchall()
    return [dict(r) for r in rows]


def save_suggestion(conn: sqlite3.Connection, case_id: str, a: str, b: str,
                    suggestion: dict, context_hash: str) -> None:
    """Cache the agent's suggestion. Never touches an existing decision."""
    a, b = pair_key(a, b)
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO identity_reviews (case_id, entity_a, entity_b, context_hash, suggestion_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(case_id, entity_a, entity_b) DO UPDATE SET
          context_hash = excluded.context_hash,
          suggestion_json = excluded.suggestion_json,
          updated_at = excluded.updated_at
        """,
        (case_id, a, b, context_hash, json.dumps(suggestion, ensure_ascii=False), now, now))


def save_decision(conn: sqlite3.Connection, case_id: str, a: str, b: str, decision: str,
                  canonical_entity: str | None, reviewed_by: str) -> dict:
    if decision not in DECISIONS:
        raise ValueError(f"unknown decision {decision!r}")
    if decision == "same" and canonical_entity not in (a, b):
        raise ValueError("canonical_entity must be one of the two entities")
    shown_a, shown_b = a, b  # the record echoes the order the question was shown in
    a, b = pair_key(a, b)
    now = utc_now_iso()
    canonical = canonical_entity if decision == "same" else None
    conn.execute(
        """
        INSERT INTO identity_reviews
          (case_id, entity_a, entity_b, decision, canonical_entity, reviewed_by, reviewed_at, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(case_id, entity_a, entity_b) DO UPDATE SET
          decision = excluded.decision,
          canonical_entity = excluded.canonical_entity,
          reviewed_by = excluded.reviewed_by,
          reviewed_at = excluded.reviewed_at,
          updated_at = excluded.updated_at
        """,
        (case_id, a, b, decision, canonical, reviewed_by, now, now, now))
    return decision_record(shown_a, shown_b, decision, canonical, reviewed_by)


def decision_record(a: str, b: str, decision: str, canonical: str | None, reviewed_by: str) -> dict:
    """The JSON shape stored with the case."""
    return {"entity_a": a, "entity_b": b, "decision": decision,
            "canonical_entity": canonical, "reviewed_by": reviewed_by}
