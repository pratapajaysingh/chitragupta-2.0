"""Identity check endpoints: the agent asks, the investigator answers."""

from __future__ import annotations

import sqlite3
import asyncio
import logging
from contextlib import closing

from fastapi import APIRouter, Body, Depends, HTTPException, Path as FPath

from .. import identity_store as store
from ..agents.identity import build_questions
from ..agents.network import identity_inputs
from ..audit import write_audit
from ..auth import get_current_user, require_roles
from ..db import get_db, transaction, get_connection

router = APIRouter(tags=["identity"])

_CASE = FPath(..., pattern=r"^CASE-\d{3,}$")
_ANSWERS = {"same": "same", "same_entity": "same", "different": "different", "different_entity": "different",
            "skip": "skipped", "skipped": "skipped"}


def _require_case(conn: sqlite3.Connection, case_id: str) -> None:
    if not conn.execute("SELECT 1 FROM cases WHERE case_id = ?", (case_id,)).fetchone():
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found")


_reviews = {}


async def _review(case_id, meta, claims, dropped):
    try:
        with closing(get_connection()) as db:
            await build_questions(case_id, db, meta, claims, dropped)
    except Exception:
        logging.getLogger(__name__).exception("Background identity review failed")
    finally:
        _reviews.pop(case_id, None)


@router.get("/cases/{case_id}/identity/questions")
async def identity_questions(
    case_id: str = _CASE,
    user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """Identity checks still waiting for an answer (pending first, then skipped)."""
    _require_case(conn, case_id)
    meta, claims, dropped = await asyncio.to_thread(identity_inputs, case_id)
    task = _reviews.get(case_id)
    if task is None:
        task = asyncio.create_task(_review(case_id, meta, claims, dropped))
        _reviews[case_id] = task
    # Fast local results can be shown immediately. Slow work keeps its own connection.
    await asyncio.wait([task], timeout=.1)
    questions = await build_questions(case_id, conn, meta, claims, dropped, max_agent_calls=0)
    return {"case_id": case_id, "review_pending": not task.done(),
            "pending": sum(q["status"] == "pending" for q in questions),
            "skipped": sum(q["status"] == "skipped" for q in questions),
            "questions": questions}


@router.get("/cases/{case_id}/identity/decisions")
def identity_decisions(
    case_id: str = _CASE,
    user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """Every answer saved for this case."""
    _require_case(conn, case_id)
    return {"case_id": case_id, "decisions": store.load_decisions(conn, case_id)}


@router.post("/cases/{case_id}/identity/decisions")
def save_identity_decision(
    case_id: str = _CASE,
    body: dict = Body(...),
    user: dict = Depends(require_roles("police", "forensic", "prosecutor", "admin")),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """Save the investigator's answer.

    Body: {"entity_a", "entity_b", "decision": "same"|"different"|"skip", "canonical_entity"?}
    """
    _require_case(conn, case_id)
    a, b = str(body.get("entity_a") or ""), str(body.get("entity_b") or "")
    decision = _ANSWERS.get(str(body.get("decision") or "").lower())
    if not decision:
        raise HTTPException(status_code=422, detail="decision must be same, different or skip")
    meta, claims, _dropped = identity_inputs(case_id)
    if a == b or a not in meta or b not in meta:
        raise HTTPException(status_code=422, detail="entity_a and entity_b must be two different entities of this case")

    canonical = body.get("canonical_entity")
    if decision == "same":
        # Default to the fuller name, as the question presented it.
        canonical = canonical or max((a, b), key=lambda k: (len(str(meta[k].get("label", ""))), k))
        if canonical not in (a, b):
            raise HTTPException(status_code=422, detail="canonical_entity must be entity_a or entity_b")

    if decision in ("same", "different"):
        from ..agents.identity import resolve_identities, identity_limit
        limit = identity_limit(a, b, meta, claims)
        if decision == "same" and limit:
            raise HTTPException(status_code=409, detail=limit)
        decisions = [d for d in store.load_decisions(conn, case_id)
                     if {d["entity_a"], d["entity_b"]} != {a, b}]
        decisions.append(dict(entity_a=a, entity_b=b, decision=decision, canonical_entity=canonical))
        aliases = resolve_identities(meta, claims, {}, _dropped, decisions).aliases
        for d in decisions:
            x, y = d["entity_a"], d["entity_b"]
            if d["decision"] == "same" and aliases.get(x, x) != aliases.get(y, y) and (
                    {x, y} == {a, b} or (not identity_limit(x, y, meta, claims) and x in meta and y in meta)):
                raise HTTPException(status_code=409, detail="This would conflict with another identity decision.")
            if d["decision"] == "different" and aliases.get(x, x) == aliases.get(y, y):
                raise HTTPException(status_code=409, detail="Conflicting identity decisions. Check prior merges.")
    row = conn.execute("SELECT username FROM users WHERE user_id = ?", (user["user_id"],)).fetchone()
    reviewer = row["username"] if row else user["user_id"]
    with transaction(conn):
        record = store.save_decision(conn, case_id, a, b, decision, canonical, reviewer)
        write_audit(strict=True, conn=conn, user_id=user["user_id"], action="identity_review", result=decision,
                case_id=case_id, detail=f"{a} <-> {b}; canonical={canonical}")
    return record
