"""Persist flag decisions and their audit together, then refresh the vault copy."""

from contextlib import closing
import json
import logging

from .audit import write_audit
from .db import get_connection, transaction
from .vault.notes import ReviewUnavailable
from .vault.writer import VaultWriter

logger = logging.getLogger(__name__)


def load(case_id, conn=None):
    if conn is None:
        with closing(get_connection()) as db:
            return load(case_id, db)
    return {row["flag_id"]: json.loads(row["review_json"]) for row in conn.execute(
        "SELECT flag_id, review_json FROM flag_review_state WHERE case_id=?", (case_id,)
    )}


def identity(flag):
    fields = [flag.get(key) for key in ("flag_id", "claim_a", "claim_b", "conflict_type", "description")]
    if flag.get("assessment") is not None:
        fields.append(flag["assessment"])
    return fields


def fields_for(flag, saved):
    if saved["identity"] != identity(flag):
        raise ReviewUnavailable("Flag no longer matches the audited review")
    # Missing fields in an audited record mean no decision by that actor.
    # Never let a stale value from the vault fill that absence.
    return {key: saved["fields"].get(key) for key in (
        "reviewer_decision", "reviewer_comment", "skeptic_verdict", "skeptic_reasoning"
    )}


def save(conn, case_id, flag, fields, *, user_id, action, result, detail):
    flag_id = flag["flag_id"]
    with transaction(conn):
        previous = conn.execute(
            "SELECT review_json FROM flag_review_state WHERE case_id=? AND flag_id=?",
            (case_id, flag_id),
        ).fetchone()
        current = fields_for(flag, json.loads(previous["review_json"])) if previous else {}
        current.update(fields)
        record = {"identity": identity(flag), "fields": current}
        conn.execute(
            """INSERT INTO flag_review_state(case_id, flag_id, review_json) VALUES (?, ?, ?)
               ON CONFLICT(case_id, flag_id) DO UPDATE SET review_json=excluded.review_json""",
            (case_id, flag_id, json.dumps(record, ensure_ascii=False)),
        )
        write_audit(conn, user_id, action, result, case_id=case_id, detail=detail, strict=True)

    sync(case_id, flag_id)


def sync(case_id, flag_id):
    try:
        # On retry, read the newest decision under the vault writer's lock.
        VaultWriter.get_writer().sync_flag_review(case_id, flag_id, lambda flag: fields_for(flag, load(case_id)[flag_id]))
    except (OSError, ReviewUnavailable):
        logger.warning("Audited flag review saved, but vault copy could not be refreshed: %s/%s", case_id, flag_id)
