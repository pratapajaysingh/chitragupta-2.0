"""Read one published analysis at a time. Keep old vault notes for provenance."""
import json
import logging
from contextlib import closing

from ..db import get_connection
from ..vault.notes import parse_note
from ..vault.writer import VaultWriter

logger = logging.getLogger(__name__)


def notes(case_id, kind, state):
    """Ignore archived runs before parsing their notes, including large media histories."""
    folder = {"claim": "claims", "flag": "flags", "entity": "entities", "evidence": "evidence"}[kind]
    path = VaultWriter.get_writer().root / case_id / folder
    selected = state.get(kind + "_ids")
    ids = set(selected) if selected is not None else None
    for file in sorted(path.glob("*/*.md" if kind == "entity" else "*.md")):
        if file.name.startswith(".") or (ids is not None and file.stem not in ids):
            continue
        try:
            data, _ = parse_note(file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("Cannot read %s: %s", file.name, exc)
            continue
        if data.get("type") == kind and data.get("case_id", case_id) == case_id:
            yield data


def published_state(case_id):
    with closing(get_connection()) as conn:
        row = conn.execute("""
            SELECT run_id, result_json FROM analysis_runs
            WHERE case_id=? AND status IN ('completed', 'partial') AND result_json IS NOT NULL
            ORDER BY started_at DESC, rowid DESC LIMIT 1
        """, (case_id,)).fetchone()
        if not row:
            # Only vault-only cases may fall back to scanning every note. A failed
            # or running first analysis has no published evidence projection yet.
            if conn.execute("SELECT 1 FROM analysis_runs WHERE case_id=? LIMIT 1", (case_id,)).fetchone():
                return {"claim_ids": [], "flag_ids": [], "entity_ids": []}
            return {}
    report = json.loads(row["result_json"])
    state = report.get("global_case_state") or {}
    if report.get("case_id") != case_id or state.get("case_id", case_id) != case_id \
            or state.get("run_id", row["run_id"]) != row["run_id"]:
        raise ValueError("Report does not belong to the selected case and run")
    return state


def current_claims(claims, state):
    selected = set(state["claim_ids"]) if "claim_ids" in state else None
    return [c for c in claims if c.get("status") != "stale"
            and (selected is None or c["claim_id"] in selected)]


def conflict_key(flag):
    return (*sorted((flag["claim_a"], flag["claim_b"])), flag["conflict_type"])


def current_flags(flags, claims, state):
    ids = {c["claim_id"] for c in claims}
    selected = set(state["flag_ids"]) if "flag_ids" in state else None
    unique = {}
    for flag in flags:
        if selected is not None and flag["flag_id"] not in selected:
            continue
        if {flag.get("claim_a"), flag.get("claim_b")} <= ids and flag.get("status") != "stale":
            key = conflict_key(flag)
            if key not in unique or flag.get("reviewer_decision"):
                unique[key] = flag
    return list(unique.values())


def load_snapshot(case_id, state=None):
    state = published_state(case_id) if state is None else state
    claims = current_claims(notes(case_id, "claim", state), state)
    flags = current_flags(notes(case_id, "flag", state), claims, state)
    return claims, flags
