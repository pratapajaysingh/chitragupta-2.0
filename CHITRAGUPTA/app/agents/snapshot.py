"""Read one published analysis at a time. Keep old vault notes for provenance."""
from . import checkpoints, report_integrity
from contextlib import closing

from ..db import get_connection
from .. import flag_reviews
from ..vault.notes import ReviewUnavailable, read_review_note
from ..vault.writer import VaultWriter


def active_state(case_id):
    journal = checkpoints.current.get()
    if journal and journal.case == case_id:
        return journal.state
    return published_state(case_id)


def notes(case_id, kind, state=None):
    """Read a complete selection or fail. Archived files are never parsed."""
    if state is None:
        state = active_state(case_id)
    folder, key, selection = {
        "claim": ("claims", "claim_id", "claim_ids"),
        "flag": ("flags", "flag_id", "flag_ids"),
        "entity": ("entities", "key", "entity_ids"),
        "evidence": ("evidence", "id", "evidence_file_ids"),
    }[kind]
    path = VaultWriter.get_writer().root / case_id / folder
    selected = state.get(selection)
    expected = set(selected) if selected is not None else None
    loaded = {}
    for file in sorted(path.glob("*/*.md" if kind == "entity" else "*.md")):
        if file.name.startswith(".") or (expected is not None and file.stem not in expected):
            continue
        data = read_review_note(file)
        if (data.get("type") != kind or data.get("case_id", case_id) != case_id
                or data.get("status") == "stale"):
            continue
        if expected is not None and (data.get(key) != file.stem or file.stem in loaded):
            raise ReviewUnavailable
        loaded[file.stem] = data
    if expected is not None and expected != loaded.keys():
        raise ReviewUnavailable
    if kind == "flag" and loaded:
        reviews = flag_reviews.load(case_id)
        for flag_id, flag in loaded.items():
            saved = reviews.get(flag_id)
            review = flag_reviews.fields_for(flag, saved) if saved else {}
            if any(flag.get(key) != value for key, value in review.items()):
                flag_reviews.sync(case_id, flag_id)
                flag.update(review)
    return list(loaded.values())


def published(case_id, run_id=None):
    """Capture the verified report and note selection for one published run."""
    with closing(get_connection()) as conn:
        query = """
            SELECT run_id, status, error_detail, result_json FROM analysis_runs
            WHERE case_id=? AND status IN ('completed', 'partial') AND result_json IS NOT NULL
        """
        if run_id is None:
            row = conn.execute(query + " ORDER BY started_at DESC, rowid DESC LIMIT 1", (case_id,)).fetchone()
        else:
            row = conn.execute(query + " AND run_id=?", (case_id, run_id)).fetchone()
        if not row:
            # A first run must not expose the incomplete projection in the vault.
            if conn.execute("SELECT 1 FROM analysis_runs WHERE case_id=? LIMIT 1", (case_id,)).fetchone():
                return None, {"claim_ids": [], "flag_ids": [], "entity_ids": [], "evidence_file_ids": []}
            return None, {}
    report = report_integrity.decode(row["result_json"], case_id, row["run_id"])
    if row["status"] == "partial" and "analysis_status" not in report:
        report["analysis_status"] = "partial"
        report["unverified"] = [row["error_detail"]]
        report["original_report_hash"] = report.pop("report_hash_sha256")
        report["report_hash_sha256"] = report_integrity.digest(report)
    return report, dict(report.get("global_case_state", {}), run_id=row["run_id"])


def published_state(case_id):
    return published(case_id)[1]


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
