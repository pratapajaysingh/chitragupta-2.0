"""Agent router — exposes AI pipeline endpoints for case analysis."""

from __future__ import annotations

import json
from datetime import datetime, timezone
import sqlite3
import urllib.request
import urllib.error
from typing import Literal, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Path as FPath
from fastapi.responses import PlainTextResponse

from ..claim_semantics import claim_context, event_context
from ..auth import get_current_user, require_roles
from .. import flag_reviews
from ..config import get_settings
from ..case_metadata import display_name
import re
from ..agents.snapshot import notes, published
from ..agents.report_integrity import InvalidReport, digest
from ..agents.findings import effective_verdict
from ..agents.timeline import approximate, event_label, expand_events
from ..agents.findings import OBJECTIVE_LABELS, citation, cited_text, findings, rank_leads, source_attribution
from ..db import get_db
from ..vault.notes import ReviewUnavailable
from ..llm import model_health
from ..agents.coordinator import (
    PIPELINE,
    run_analysis,
    get_analysis_status,
    get_analysis_result,
)
from ..agents.network import run_network_analysis
from .identity_router import save_identity_decision
from ..agents.report import current_report

router = APIRouter(tags=["agents"])


@router.post("/cases/{case_id}/identity-review")
def review_identity(
    case_id: str = FPath(..., pattern=r"^CASE-\d{3,}$"),
    payload: dict = Body(...),
    user: dict = Depends(require_roles("admin", "police", "forensic")),
    conn: sqlite3.Connection = Depends(get_db),
):
    if not conn.execute("SELECT 1 FROM cases WHERE case_id = ?", (case_id,)).fetchone():
        raise HTTPException(status_code=404, detail="Case not found")
    try:
        save_identity_decision(case_id, dict(entity_a=payload["left"], entity_b=payload["right"], decision=payload["decision"]), user, conn)
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid identity decision") from exc
    return {"saved": True}


# ---------------------------------------------------------------------------
# LLM / Model health endpoint
# ---------------------------------------------------------------------------

_llm_cache = {"online": None, "checked_at": 0.0, "models": []}


def check_llm_online(timeout: float = 4.0, pipeline_running: bool = False) -> tuple[bool, list[str]]:
    """
    Check whether the Ollama server at LLM_BASE_URL is reachable.

    Protects against marking the model offline during heavy inference:
    - If a pipeline run is active or if the model was already verified online,
      temporary timeouts mean Ollama is busy generating tokens, NOT offline.
    - Only true connection errors (refusal, unreachable host) mark it offline.
    """
    import time
    now = time.time()

    # If pipeline is actively running, LLM is actively in use
    if pipeline_running:
        _llm_cache["online"] = True
        return True, _llm_cache["models"] or ["qwen3:4b"]

    # Use cache if fresh (within 15 seconds)
    if _llm_cache["online"] is not None and (now - _llm_cache["checked_at"]) < 15.0:
        return _llm_cache["online"], _llm_cache["models"]

    cfg = get_settings()
    ollama_base = cfg.llm_base_url.rstrip("/")
    if ollama_base.endswith("/v1"):
        ollama_base = ollama_base[:-3]
    tags_url = f"{ollama_base}/v1/models"

    try:
        req = urllib.request.Request(tags_url, method="GET")
        req.add_header("Accept", "application/json")
        req.add_header("User-Agent", "chitragupta")
        req.add_header("Authorization", f"Bearer {cfg.llm_api_key or 'none'}")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode())
        raw_models = body.get("data", [])
        models_avail = [
            m["id"] if isinstance(m, dict) else str(m)
            for m in raw_models
        ]
        _llm_cache["online"] = True
        _llm_cache["checked_at"] = now
        _llm_cache["models"] = models_avail
        return True, models_avail
    except (TimeoutError, urllib.error.URLError) as exc:
        err_str = str(exc).lower()
        # If it was previously online and timed out, Ollama is just busy with model inference
        if _llm_cache["online"] is True and ("timed out" in err_str or "timeout" in err_str):
            _llm_cache["checked_at"] = now
            return True, _llm_cache["models"] or [cfg.llm_model or "qwen3:4b"]

        # If connection refused or host unreachable, it is genuinely offline
        _llm_cache["online"] = False
        _llm_cache["checked_at"] = now
        _llm_cache["models"] = []
        return False, []
    except Exception:
        if _llm_cache["online"] is True:
            return True, _llm_cache["models"]
        _llm_cache["online"] = False
        _llm_cache["checked_at"] = now
        _llm_cache["models"] = []
        return False, []


@router.get("/health/llm")
def llm_health() -> dict:
    """
    Check whether the configured Ollama / LLM server is reachable.

    Returns a JSON payload with:
      - online: bool — True if the server responded successfully
      - base_url: str — the configured LLM_BASE_URL (OpenAI-compat endpoint)
      - model: str — the configured LLM_MODEL
      - models_available: list[str] — models listed by Ollama /api/tags
      - error: str | None — error message if offline
    """
    cfg = get_settings()
    online, models = check_llm_online(timeout=3.0)
    return {
        "online": online,
        "base_url": cfg.llm_base_url,
        "model": cfg.llm_model or "qwen3:4b",
        "models_available": models,
        "error": None if online else "Connection to Ollama server timed out or failed",
    }


# ---------------------------------------------------------------------------
# Analysis pipeline endpoints
# ---------------------------------------------------------------------------

@router.post("/cases/{case_id}/analyze", status_code=202)
def start_analysis(
    case_id: str = FPath(..., pattern=r"^CASE-\d{3,}$"),
    user: dict = Depends(require_roles("police", "forensic", "prosecutor", "admin")),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """
    Start the full AI analysis pipeline for a case.

    Kicks off extraction → claims → contradiction → skeptic → report stages.
    Returns immediately with run_id; poll /status to track progress.
    """
    # Check case exists
    row = conn.execute("SELECT case_id FROM cases WHERE case_id = ?", (case_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found")

    try:
        run_id = run_analysis(case_id, user["user_id"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "run_id": run_id,
        "case_id": case_id,
        "status": "pending",
        "message": "Analysis pipeline started. Poll /analysis/status for updates.",
    }


@router.get("/cases/{case_id}/analysis/status")
def analysis_status(
    case_id: str = FPath(..., pattern=r"^CASE-\d{3,}$"),
    run_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
) -> dict:
    """
    Get the status of the most recent (or specified) analysis run for a case.
    """
    status = get_analysis_status(case_id, run_id)
    if status is None:
        raise HTTPException(
            status_code=404,
            detail=f"No analysis runs found for case {case_id}",
        )
    return status


def _publication_for(case_id, run_id):
    if run_id == "unavailable":
        raise HTTPException(503, "Cannot verify the published analysis. Retrying.")
    if run_id == "unpublished":
        raise HTTPException(409, "Waiting for the first published analysis.")
    report, state = published(case_id, run_id)
    if run_id and report is None:
        raise HTTPException(409, "The selected published run is unavailable. Refresh the case.")
    return report, state


@router.get("/cases/{case_id}/analysis/publication")
def review_publication(
    case_id: str = FPath(..., pattern=r"^CASE-\d{3,}$"),
    user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    if not conn.execute("SELECT 1 FROM cases WHERE case_id=?", (case_id,)).fetchone():
        raise HTTPException(404, "Case not found")
    _, state = published(case_id)
    return {"case_id": case_id, "run_id": state.get("run_id")}


require_report_access = require_roles("prosecutor", "judge", "admin")


@router.get("/cases/{case_id}/analysis/result")
def analysis_result(
    case_id: str = FPath(..., pattern=r"^CASE-\d{3,}$"),
    run_id: Optional[str] = None,
    user: dict = Depends(require_report_access),
) -> dict:
    """
    Get the final result of a completed analysis run.
    Returns 404 if no completed run exists, 202 if still running.
    """
    # Check current status
    status = get_analysis_status(case_id, run_id)
    if status is None:
        raise HTTPException(status_code=404, detail=f"No analysis runs found for case {case_id}")

    current_status = status.get("status", "")
    if current_status in PIPELINE:
        raise HTTPException(
            status_code=202,
            detail=f"Analysis still running (stage: {current_status}). Check /analysis/status.",
        )

    if current_status == "failed":
        raise HTTPException(
            status_code=500,
            detail=f"Analysis failed: {status.get('error_detail', 'unknown error')}",
        )

    result = get_analysis_result(case_id, status["run_id"])
    if result is None:
        raise HTTPException(status_code=404, detail="Result not available yet")

    return result


# ---------------------------------------------------------------------------
# Per-file extraction endpoint
# ---------------------------------------------------------------------------

@router.post("/cases/{case_id}/extract/{file_id}", status_code=200)
async def extract_single_file(
    case_id: str = FPath(..., pattern=r"^CASE-\d{3,}$"),
    file_id: str = FPath(..., pattern=r"^EV-\d{4,}$"),
    user: dict = Depends(require_roles("police", "forensic", "admin")),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """
    Run extraction on a single evidence file (without starting the full pipeline).
    Returns the extracted rows directly for inspection.
    """
    # Verify the file belongs to this case
    row = conn.execute(
        "SELECT file_id, file_type, status FROM evidence_files WHERE file_id = ? AND case_id = ?",
        (file_id, case_id),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Evidence file {file_id} not found in case {case_id}")
    if row["status"] != "verified":
        raise HTTPException(status_code=400, detail=f"File {file_id} is not verified (status: {row['status']})")

    from ..agents.extractor import run_extraction
    import uuid
    ephemeral_run_id = f"ephemeral-{uuid.uuid4()}"

    try:
        extractions = await run_extraction(case_id, file_id, user["user_id"], ephemeral_run_id)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Extraction failed: {exc}")

    return {
        "file_id": file_id,
        "case_id": case_id,
        "extractions_count": len(extractions),
        "extractions": extractions,
    }


# ---------------------------------------------------------------------------
# Claims listing endpoint
# ---------------------------------------------------------------------------

@router.get("/cases/{case_id}/claims")
def list_claims(
    case_id: str = FPath(..., pattern=r"^CASE-\d{3,}$"),
    user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """
    List all claims extracted for a case from the vault.
    """
    # Verify case exists
    row = conn.execute("SELECT case_id FROM cases WHERE case_id = ?", (case_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found")

    claims = []
    for fm in notes(case_id, "claim"):
        claims.append({
            "claim_id": fm.get("claim_id"),
            "claim_type": fm.get("claim_type"),
            "text": fm.get("text", ""),
            "context": claim_context(fm),
            "when": fm.get("when"),
            "source_file_id": fm.get("source_file_id"),
            "source_ref": fm.get("source_ref"),
            "confidence": fm.get("confidence"),
            "entities": fm.get("entities", []),
            "status": fm.get("status", "active"),
        })

    return {"case_id": case_id, "count": len(claims), "claims": claims}


# ---------------------------------------------------------------------------
# Agent status endpoint
# ---------------------------------------------------------------------------

_AGENT_NAMES = [
    "Case Coordinator",
    "Custody",
    "Extractor",
    "Claims Builder",
    "Network Analyst",
    "Contradiction Detector",
    "Skeptic",
    "Report Agent",
    "Vault Sync",
]


AGENT_TO_STAGE = {agent: index for index, agent in enumerate(PIPELINE.values())}


@router.get("/cases/{case_id}/agents")
def get_agents(
    case_id: str = FPath(..., pattern=r"^CASE-\d{3,}$"),
    user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """
    Return the status of all 9 pipeline agents for a case.

    Each entry is [name, status, detail] where status is one of:
    'on' (active/ready/online), 'done' (completed), 'wait' (idle/pending), 'err' (error).
    """
    row = conn.execute("SELECT case_id FROM cases WHERE case_id = ?", (case_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found")

    progress_detail = None
    try:
        run_row = conn.execute(
            "SELECT status, error_detail, progress_detail FROM analysis_runs WHERE case_id = ? ORDER BY started_at DESC LIMIT 1",
            (case_id,),
        ).fetchone()
        if run_row:
            progress_detail = run_row["progress_detail"]
    except sqlite3.OperationalError:
        run_row = conn.execute(
            "SELECT status, error_detail FROM analysis_runs WHERE case_id = ? ORDER BY started_at DESC LIMIT 1",
            (case_id,),
        ).fetchone()

    run_status = run_row["status"] if run_row else "idle"
    cfg = get_settings()
    is_pipeline_active = (run_status in PIPELINE) or (run_status in ("running", "started"))
    llm_online, _ = check_llm_online(pipeline_running=is_pipeline_active)

    health = model_health(cfg.llm_base_url, cfg.llm_model)
    if health["cooldown_seconds"]:
        llm_online = False
    pipeline_running = False
    active_agent = None

    if run_status == "completed":
        agents = [[name, "done", "Completed"] for name in _AGENT_NAMES]
    elif is_pipeline_active:
        pipeline_running = True
        active_agent = PIPELINE.get(run_status, "Case Coordinator")
        cur_idx = AGENT_TO_STAGE[active_agent]

        agents = []
        for name in _AGENT_NAMES:
            if name == active_agent:
                agents.append([name, "on", "Active"])
            elif name in AGENT_TO_STAGE:
                stg_idx = AGENT_TO_STAGE[name]
                if stg_idx < cur_idx:
                    agents.append([name, "done", "Finished"])
                else:
                    agents.append([name, "wait", "Pending"])
            else:
                agents.append([name, "on", "Active"])
    elif run_status == "partial":
        agents = [[name, "wait", "Partial analysis · Unverified"] for name in _AGENT_NAMES]
    elif run_status == "failed":
        agents = [[name, "err" if name in ("Skeptic", "Extractor") else "wait", "Failed"] for name in _AGENT_NAMES]
    else:
        # Idle / standby: when Ollama/LLM is reachable, all models and agents are ONLINE ('on')
        status = "on" if llm_online else "wait"
        detail = "Online & Ready" if llm_online else "Standby"
        agents = [[name, status, detail] for name in _AGENT_NAMES]

    return {
        "case_id": case_id,
        "run_status": run_status,
        "pipeline_running": pipeline_running,
        "active_agent": active_agent,
        "progress_detail": progress_detail,
        "model": cfg.llm_model or "qwen3:4b",
        "model_online": llm_online,
        "model_health": health,
        "agents": agents,
    }


# ---------------------------------------------------------------------------
# Timeline endpoint
# ---------------------------------------------------------------------------

def _display_time(when: str) -> str:
    """Convert to UTC only when the value carries a timezone; never assume one."""
    try:
        parsed = datetime.fromisoformat(when.replace("Z", "+00:00"))
    except ValueError:
        parsed = None
    if parsed is None or parsed.tzinfo is None:
        return f"{when} (timezone unknown)"
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _format_lead(lead: dict) -> list[str]:
    if lead.get("claim_ids"):
        references = ", ".join(lead["claim_ids"])
        lines = [f"  • {lead['entity_label']} [{references}]", f"    {lead['suggestion']}"]
        if lead.get("feasibility") == "limited":
            lines.append("    A cited source reports that some records are unavailable.")
        return [*lines, ""]
    return [f"  • {lead.get('entity_label', 'Unknown')} ({lead.get('entity_type', 'entity')}) "
            f"— mentions: {lead.get('claim_count', 0)}, links: {lead.get('degree', 0)}",
            f"    {lead.get('suggestion', '')}", ""]


@router.get("/cases/{case_id}/timeline")
def get_timeline(
    case_id: str = FPath(..., pattern=r"^CASE-\d{3,}$"),
    run_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """
    Return a timeline of events for a case.

    Events are pulled from:
    1. Latest completed analysis run (result_json['timeline'])
    2. Vault claims (items with a 'when' timestamp)
    3. Audit log milestones (uploads, analysis completions, etc.)

    Each event is a 5-tuple:
    [utc_time, raw_time, text, source, has_conflict]
    """
    row = conn.execute("SELECT case_id FROM cases WHERE case_id = ?", (case_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found")

    events: list[list] = []
    seen_texts = set()
    context = {}
    from ..agents.contradiction import _load_claims
    report, state = _publication_for(case_id, run_id)
    report = report or {}
    claims = _load_claims(case_id, state=state)
    resolved = {c["claim_id"]: c.get("entities", []) for c in claims}
    source_claims = {c["claim_id"]: c for c in claims}
    event_details = {}

    def add_event(cid, part: dict, source: str) -> None:
        when, text = part.get("when"), (part.get("text") or "").strip()
        # Reports and vault notes may contain the same source under different claim IDs.
        key = (part.get("source_ref"), " ".join(text.casefold().split()), str(when), source, part.get("event_status"), part.get("speaker") or "")
        if when and text and key not in seen_texts:
            seen_texts.add(key)
            events.append([("~" if approximate(part) else "") + _display_time(when), when, event_label(part), source,
                           cid in conflict_claim_ids])
            event_details[id(events[-1])] = {"claim_id": cid, "source_ref": part.get("source_ref"),
                                             "text": text, "entities": resolved.get(cid, []),
                                             "context": part.get("context") or (
                                                 event_context(source_claims[cid], dict(part, approximate=approximate(part)))
                                                 if cid in source_claims else None)}

    flags = notes(case_id, "flag", state)
    conflict_claim_ids = {f.get(field) for f in flags if effective_verdict(f) == "survived"
                          for field in ("claim_a", "claim_b")}
    if not flags and "flag_ids" not in report.get("global_case_state", {}):
        conflict_claim_ids.update(f.get(field) for f in report.get("contradictions_survived", [])
                                  for field in ("claim_a", "claim_b"))
    for item in report.get("timeline", []):
        parts = [item] if "event_status" in item else expand_events(item)
        for part in parts:
            add_event(item.get("claim_id"), part, item.get("source_file_id") or "evidence")

    for fm in claims:
        if not fm.get("when") and re.search(
                r"\b(?:cannot|could not|did not see|no document|does not (?:identify|record))\b",
                str(fm.get("text") or ""), re.I):
            context[(fm.get("source_file_id"), fm.get("text"))] = {
                k: fm.get(k) for k in ("source_file_id", "source_ref", "text", "claim_id")}
        for part in expand_events(fm):
            add_event(fm.get("claim_id"), part, fm.get("source_file_id", "vault"))

    # Source 3: audit log entries (only key milestones, skipping spam like verify checks if claims exist)
    audit_rows = conn.execute(
        """SELECT timestamp as created_at, action, detail, result FROM audit_log
           WHERE case_id = ? ORDER BY timestamp ASC LIMIT 100""",
        (case_id,),
    ).fetchall()

    has_evidence_claims = len(events) > 0
    for r in audit_rows:
        action = r["action"]
        if has_evidence_claims and action in ("verify", "access_check", "view_audit"):
            continue
        label = f"{action} ({r['result']})"
        detail = r["detail"] or ""
        txt = f"{label}: {detail}"[:200]
        if txt not in seen_texts:
            seen_texts.add(txt)
            events.append([_display_time(r["created_at"]), r["created_at"], txt, "audit", False])

    # If no events at all, synthesize a stub
    if not events:
        from ..timeutil import utc_now_iso
        now = utc_now_iso()
        events.append([_display_time(now), now, f"Case {case_id} opened", "system", False])

    # Evidence events first; system audit times are a different clock from case times.
    events.sort(key=lambda e: (e[3] in ("audit", "system"), e[1] or ""))

    return {"case_id": case_id, "run_id": state.get("run_id"), "events": events, "event_sources": [event_details.get(id(e)) for e in events], "untimed_context": list(context.values())}


# ---------------------------------------------------------------------------
# Case audit trail endpoint
# ---------------------------------------------------------------------------

@router.get("/cases/{case_id}/audit")
def get_case_audit(
    case_id: str = FPath(..., pattern=r"^CASE-\d{3,}$"),
    user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """
    Return the audit trail for a specific case.

    Each log entry is a 3-tuple: [time, actor, details].
    """
    row = conn.execute("SELECT case_id FROM cases WHERE case_id = ?", (case_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found")

    # Pull audit entries related to this case
    audit_rows = conn.execute(
        """SELECT al.timestamp as created_at, CASE WHEN al.action LIKE 'analysis.%' THEN 'Analysis agent'
                  ELSE COALESCE(u.username, al.user_id, 'system') END as actor,
                  al.action || ' (' || al.result || ')' || COALESCE(': ' || al.detail, '') as details
           FROM audit_log al
           LEFT JOIN users u ON al.user_id = u.user_id
           WHERE al.case_id = ?
           ORDER BY al.timestamp ASC
           LIMIT 200""",
        (case_id,),
    ).fetchall()

    logs = [[r["created_at"], r["actor"], r["details"]] for r in audit_rows]

    # Always return at least one entry (case creation)
    if not logs:
        case_row = conn.execute(
            "SELECT c.created_at, COALESCE(u.username, c.created_by) as actor FROM cases c LEFT JOIN users u ON c.created_by = u.user_id WHERE c.case_id = ?",
            (case_id,),
        ).fetchone()
        if case_row:
            logs.append([case_row["created_at"], case_row["actor"], "case created (ok)"])

    return {"case_id": case_id, "count": len(logs), "logs": logs}


# ---------------------------------------------------------------------------
# Flag review endpoint
# ---------------------------------------------------------------------------

@router.post("/cases/{case_id}/flags/{flag_id}/review")
def review_flag(
    case_id: str = FPath(..., pattern=r"^CASE-\d{3,}$"),
    flag_id: str = FPath(...),
    body: dict = Body(...),
    user: dict = Depends(require_roles("police", "forensic", "prosecutor", "admin")),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """
    Submit an investigator review decision for a contradiction flag.

    Body: {"decision": str, "comment": str}
    Persists the decision and its audit entry in one transaction and refreshes the vault note.
    """
    row = conn.execute("SELECT case_id FROM cases WHERE case_id = ?", (case_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found")

    decision = body.get("decision", "")
    comment = body.get("comment", "")

    if not isinstance(decision, str) or decision.lower() not in ("confirmed", "dismissed") \
            or not isinstance(comment, str) or not comment.strip():
        raise HTTPException(422, "A confirmed or dismissed decision and a reason are required")

    flag = next((note for note in notes(case_id, "flag") if note.get("flag_id") == flag_id), None)
    if flag is None:
        raise HTTPException(404, "Flag not found in the current case review")
    try:
        flag_reviews.save(
            conn, case_id, flag, {"reviewer_decision": decision, "reviewer_comment": comment},
            user_id=user["user_id"], action="flag_review", result=decision,
            detail=f"flag {flag_id}: {comment[:200]}",
        )
    except sqlite3.Error as exc:
        raise HTTPException(503, "Could not persist audited review") from exc

    return {
        "flag_id": flag_id,
        "case_id": case_id,
        "reviewer_decision": decision,
        "comment": comment,
    }


# ---------------------------------------------------------------------------
# Flags listing endpoint
# ---------------------------------------------------------------------------

@router.get("/cases/{case_id}/flags")
def list_flags(
    case_id: str = FPath(..., pattern=r"^CASE-\d{3,}$"),
    run_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """
    List all contradiction flags for a case.
    """
    row = conn.execute("SELECT case_id FROM cases WHERE case_id = ?", (case_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found")

    flags = []
    from ..agents.contradiction import _load_claims as _case_claims
    aliases = {}
    _, state = _publication_for(case_id, run_id)
    sources = {c.get("claim_id"): {field: c.get(field) for field in
               ("claim_id", "text", "when", "source_file_id", "source_ref", "entities")}
               for c in _case_claims(case_id, aliases, state=state)}
    for fm in notes(case_id, "flag", state):
        flags.append({
            "flag_id": fm.get("flag_id"),
            "conflict_type": fm.get("conflict_type"),
            "claim_a": fm.get("claim_a"),
            "claim_b": fm.get("claim_b"),
            "description": fm.get("description", ""),
            "assessment": fm.get("assessment"),
            "quotes": [sources.get(fm.get(field), {}) for field in ("claim_a", "claim_b")],
            "entities": list(dict.fromkeys(aliases.get(k,k) for k in fm.get("entities") or [])),
            "skeptic_verdict": fm.get("skeptic_verdict"),
            "effective_verdict": effective_verdict(fm),
            "skeptic_reasoning": fm.get("skeptic_reasoning"),
            "reviewer_decision": fm.get("reviewer_decision"),
            "reviewer_comment": fm.get("reviewer_comment"),
        })


    survived = [f for f in flags if f["effective_verdict"] == "survived"]
    explained = [f for f in flags if f["effective_verdict"] == "explained_away"]
    pending = [f for f in flags if f["effective_verdict"] not in ("survived", "explained_away")]

    return {
        "case_id": case_id,
        "run_id": state.get("run_id"),
        "count": len(flags),
        "survived": len(survived),
        "explained_away": len(explained),
        "pending_review": len(pending),
        "flags": flags,
    }


# ---------------------------------------------------------------------------
# Entity graph endpoint
# ---------------------------------------------------------------------------

@router.get("/cases/{case_id}/graph")
async def get_graph(
    case_id: str = FPath(..., pattern=r"^CASE-\d{3,}$"),
    run_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """
    Get the entity relationship graph for a case.
    Returns nodes, edges, clusters, suspiciousness scores, and investigation leads.
    """
    row = conn.execute("SELECT case_id FROM cases WHERE case_id = ?", (case_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found")

    _, state = _publication_for(case_id, run_id)
    try:
        graph = await run_network_analysis(case_id, state)
    except (ReviewUnavailable, InvalidReport):
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Graph analysis failed: {exc}")

    return graph


# ---------------------------------------------------------------------------
# Report generation endpoint
# ---------------------------------------------------------------------------

async def _load_report(
    case_id: str = FPath(..., pattern=r"^CASE-\d{3,}$"),
    run_id: Optional[str] = None,
    objective: Literal["chronology", "identity", "evidence_recovery"] | None = None,
    user: dict = Depends(require_report_access),
    conn: sqlite3.Connection = Depends(get_db),
) -> tuple[str, dict]:
    row = conn.execute("SELECT name FROM cases WHERE case_id = ?", (case_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Case not found")
    saved, _ = _publication_for(case_id, run_id)
    if saved is None and get_analysis_status(case_id) is not None:
        raise HTTPException(409, "Analysis incomplete. No report has been published for this case.")
    try:
        report = await current_report(case_id, saved)
        if objective:
            original = report.get("original_report_hash", report["report_hash_sha256"])
            report = dict(report, investigation_objective=objective, original_report_hash=original,
                          investigation_leads=rank_leads(report["investigation_leads"], objective))
            report.pop("report_hash_sha256")
            report["report_hash_sha256"] = digest(report)
    except (ReviewUnavailable, InvalidReport):
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Report generation failed: {exc}") from exc
    return row["name"], report


@router.get("/cases/{case_id}/report")
async def get_report(data: tuple[str, dict] = Depends(_load_report)) -> dict:
    """Return the court report to prosecutors, judges and admins."""
    return data[1]


@router.get("/cases/{case_id}/report/download")
async def download_report(
    format: Optional[str] = None,
    data: tuple[str, dict] = Depends(_load_report),
):
    """Download the court report as text or JSON."""
    case_name, report = data
    case_id = report["case_id"]
    if format == "json":
        return report

    # ── Render plain-text report ────────────────────────────────────────────
    lines: list[str] = []
    sep = "=" * 72

    lines += [
        sep,
        "  CHITRAGUPTA AUTONOMOUS FORENSIC REPORT",
        sep,
        f"  Case ID   : {report['case_id']}",
        f"  Case Name : {display_name(case_name)}",
        f"  Created By: {report['created_by']}",
        f"  Generated : {report['generated_at']}",
        *[f"  Source reference: {ref}" + "".join(f" [{citation(row)}]" for row in
            report.get("external_source_citations", {}).get(ref, []))
          for ref in report.get("external_source_references", [])],
        sep,
        "",
    ]

    if report.get("analysis_status") == "partial":
        lines.extend(["PARTIAL ANALYSIS — UNVERIFIED", *report["unverified"], ""])

    # Section 1 — Summary
    s = report["case_summary"]
    lines += [
        "SECTION 1 — CASE SUMMARY",
        "-" * 40,
        f"  Evidence files      : {s['total_evidence_files']}",
        f"    Integrity verified: {s['verified_files']}",
        "  File integrity does not establish source authenticity or factual accuracy.",
        f"    Tampered          : {s['tampered_files']}",
        f"    Quarantined       : {s['quarantined_files']}",
        f"  Claims extracted    : {s['total_claims_extracted']}",
        f"    Incident assertions classified: {s.get('material_incident_claims', 0)}",
        f"    Unclassified      : {s.get('unclassified_claims', s['total_claims_extracted'])}",
        f"    Document metadata : {s.get('claim_categories', {}).get('document_metadata', 0)}",
        f"  Candidate flags     : {s.get('candidate_flags', s['total_contradictions_found'])}",
        f"    Survived review   : {s['contradictions_survived']}",
        f"    Explained away    : {s['contradictions_explained']}",
        f"    Pending review    : {s['contradictions_pending_review']}",
        f"  Entities identified : {s['total_entities_identified']}",
        "",
    ]

    if coverage := s.get("comparison_coverage"):
        lines += ["CLAIM COMPARISON COVERAGE", "-" * 40]
        for key, label in (("written", "Written pairs"), ("written_media", "Written-to-media pairs")):
            counts = coverage[key]
            lines.append(f"  {label}: {counts['evaluated']} assessed, {counts['screened']} screened out, "
                         f"{counts['unevaluated']} unevaluated ({counts['total']} total).")
        for outcome, count in s["comparison_classifications"].items():
            lines.append(f"    {outcome.replace('_', ' ').capitalize()}: {count}")
        lines.append("")

    if report.get("case_reference_warnings"):
        lines += ["CASE REFERENCE CHECK", "-" * 40]
        lines.extend(f"  Warning: {warning}" for warning in report["case_reference_warnings"])
        lines.append("")

    summary = report.get("findings") or findings(report)
    lines += ["FINDINGS AND LIMITATIONS", "-" * 40, *summary["observations"],
              "Source qualifications", *(summary["limitations"] or ["No explicit qualifications detected."]),
              "Disputed observations do not establish identity or responsibility.", ""]

    # Section 2 — Evidence Inventory
    lines += ["SECTION 2 — EVIDENCE INVENTORY", "-" * 40]
    for ev in report["evidence_inventory"]:
        lines += [
            f"  [{ev['file_id']}] {ev['filename']}",
            f"    Status    : {ev['status']}",
            f"    SHA-256   : {ev['sha256']}" if ev.get("sha256") else "    SHA-256   : (none)",
            f"    Uploaded  : {ev['uploaded_at']}  by {ev['uploaded_by']}",
            f"    Claims    : {ev['claims_count']}",
            "",
        ]


    claims = {c["claim_id"]: c for c in report.get("all_claims", [])}
    def claim_line(cid):
        return cited_text(claims[cid]) if cid in claims else str(cid or "Reference unavailable")

    # Section 3 — Timeline
    lines += ["SECTION 3 — TIMELINE OF EVENTS", "-" * 40]
    if report["timeline"]:
        for ev in report["timeline"]:
            lines += [
                f"  [{'~' if approximate(ev) else ''}{_display_time(ev['when'])}] ({ev['claim_type']}) {event_label(ev)}",
                f"    Source: {citation(ev)}" + (f"  Confidence: {ev['confidence']}" if ev.get("confidence") is not None else ""),
            ]
            if attribution := source_attribution(ev):
                lines.append(f"    {attribution}")
            lines.append("")
    else:
        lines += ["  (no timestamped events)", ""]

    # Section 4 — Contradictions Survived
    lines += ["SECTION 4 — CONTRADICTIONS SURVIVED", "-" * 40]
    if report["contradictions_survived"]:
        for f in report["contradictions_survived"]:
            lines += [
                f"  [{f['flag_id']}] {f['conflict_type']}",
                f"    Claim A : {claim_line(f['claim_a'])}",
                f"    Claim B : {claim_line(f['claim_b'])}",
                f"    Details : {f['description']}",
                f"    Verdict : {f.get('reviewer_decision') or f['skeptic_verdict']}",
                "",
            ]
    else:
        lines += ["  (none)", ""]

    lines += ["NEEDS VERIFICATION / PENDING REVIEW", "-" * 40]
    for f in report.get("contradictions_pending") or []:
        lines += [f"  [{f['flag_id']}] {f['conflict_type']}", f"    {f['description']}",
                  *[claim_line(f[k]) for k in ("claim_a", "claim_b") if f.get(k)], ""]
    if not report.get("contradictions_pending"):
        lines += ["  (none)", ""]

    # Section 5 — Contradictions Dismissed
    lines += ["SECTION 5 — CONTRADICTIONS DISMISSED", "-" * 40]
    if report["contradictions_dismissed"]:
        for f in report["contradictions_dismissed"]:
            lines += [
                f"  [{f['flag_id']}] {f['conflict_type']} — {f['description'][:120]}",
                "",
            ]
    else:
        lines += ["  (none)", ""]

    # Section 6 — Entity Graph Summary
    eg = report["entity_graph_summary"]
    lines += [
        "SECTION 6 — ENTITY GRAPH SUMMARY",
        "-" * 40,
        f"  Entities      : {eg['total_entities']}",
        f"  Connections   : {eg['total_connections']}",
        f"  Clusters      : {eg['total_clusters']}",
        f"  Top Entity    : {eg.get('top_entity') or '(none)'}",
        "",
    ]

    # Section 7 — Investigation Leads
    lines += ["SECTION 7 — INVESTIGATION LEADS", "-" * 40,
              "  Verification tasks address open questions. Activity counts do not establish guilt.", ""]
    if objective := report.get("investigation_objective"):
        lines.append(f"  Investigation objective: {OBJECTIVE_LABELS[objective]}")
    if not report["investigation_leads"] or not report["investigation_leads"][0].get("claim_ids"):
        lines += [*summary["verification_tasks"], ""]
    if report["investigation_leads"]:
        for lead in report["investigation_leads"]:
            lines += _format_lead(lead)
    else:
        lines += ["  (none)", ""]

    state = report.get("global_case_state", {})
    if state.get("media_claims") or state.get("extraction_warnings"):
        lines += ["SECTION 8 — MEDIA SOURCES (elapsed playback time)", "-" * 40]
        for claim in state.get("media_claims", []):
            src = claim["source"]
            ref = (f"audio {src['start_ms']}-{src['end_ms']} ms" if src["modality"] == "audio"
                   else f"video frame {src['frame_index']} at {src['start_ms']} ms")
            lines.append(f"  {claim['claim_id']} | {claim['source_file_id']} | {ref} | {claim['text']}")
        for link in report.get("media_alignment", []):
            lines.append(f"  Playback overlap only | {link['file_id']} | {link['audio']} | {', '.join(link['frames'])}")
        for warning in state.get("extraction_warnings", []):
            lines.append(f"  Warning: {warning['file_id']} {warning['source_ref']} {warning['message']}")
        lines.append("")
    lines += ["CLAIM INDEX", "-" * 40]
    for claim in claims.values():
        lines.append(cited_text(claim))
        if attribution := source_attribution(claim):
            lines.append(f"    {attribution}")
    lines.append("")
    if report.get("original_report_hash"):
        lines.append(f"Published analysis SHA-256: {report['original_report_hash']}")
    # Footer — tamper-evident hash
    lines += [
        sep,
        "  STRUCTURED REPORT HASH (SHA-256)",
        f"  {report['report_hash_sha256']}",
        sep,
        "",
    ]

    text_body = "\n".join(lines)

    return PlainTextResponse(
        content=text_body,
        media_type="text/plain",
        headers={
            "Content-Disposition": f'attachment; filename="court_report_{case_id}.txt"',
        },
    )
