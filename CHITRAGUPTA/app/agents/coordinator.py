"""
Case Coordinator (Orchestrator) — drives the full analysis pipeline for a case.

Pipeline stages:
  1. extracting           → run Extraction Agent for each evidence file
  2. building_claims      → run Claims Builder on all extractions
  3. checking_contradictions → run Contradiction Investigator
  4. skeptic_review       → run Skeptic Agent on all flags
  5. generating_report    → run Report Agent
  6. completed / partial / failed

State is persisted in the analysis_runs and extractions tables.
"""

from __future__ import annotations

import asyncio
import json
import hashlib
import logging
import uuid
import os
import threading
from contextlib import closing
from . import checkpoints
from typing import Any

from ..audit import write_audit
from ..custody import FileTamperedError
from ..db import get_connection, transaction
from ..timeutil import utc_now_iso
from .extractor import run_extraction
from .claims_builder import run_claims_builder
from .contradiction import run_contradiction_check
from .skeptic import run_skeptic_review
from .report import run_report_generation

logger = logging.getLogger(__name__)

# Pipeline statuses (must match schema CHECK constraint)
STATUS_PENDING = "pending"
STATUS_EXTRACTING = "extracting"
STATUS_BUILDING_CLAIMS = "building_claims"
STATUS_CHECKING = "checking_contradictions"
STATUS_SKEPTIC = "skeptic_review"
STATUS_REPORTING = "generating_report"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_PARTIAL = "partial"

PIPELINE = {
    STATUS_PENDING: "Case Coordinator",
    STATUS_EXTRACTING: "Extractor",
    STATUS_BUILDING_CLAIMS: "Claims Builder",
    STATUS_CHECKING: "Contradiction Detector",
    STATUS_SKEPTIC: "Skeptic",
    STATUS_REPORTING: "Report Agent",
}


def _deadline():
    return max(.1, float(os.getenv("ANALYSIS_TIMEOUT_SECONDS", "900")))


def _expire_interrupted(conn, case_id):
    # Also retire orphaned runs after a server crash.
    conn.execute("""UPDATE analysis_runs SET status='failed', completed_at=?, progress_detail=NULL,
                    error_detail='Investigation deadline exceeded. Resume to retry unfinished work.'
                    WHERE case_id=? AND status NOT IN ('completed','partial','failed')
                    AND (julianday('now')-julianday(started_at))*86400 > ?""",
                 (utc_now_iso(), case_id, _deadline()+5))


def _create_run(conn, case_id: str, user_id: str, *, unique=False) -> str | None:
    """Insert a new analysis_runs row and return the run_id."""
    run_id = str(uuid.uuid4())
    with transaction(conn):
        if unique:
            _expire_interrupted(conn, case_id)
            if conn.execute("""SELECT 1 FROM analysis_runs WHERE case_id=?
                               AND status NOT IN ('completed','partial','failed')""", (case_id,)).fetchone():
                return None
        conn.execute(
            """
            INSERT INTO analysis_runs
              (run_id, case_id, status, started_at, started_by)
            VALUES (?, ?, ?, ?, ?)
            """,
            (run_id, case_id, STATUS_PENDING, utc_now_iso(), user_id),
        )
    return run_id


def _update_status(conn, run_id: str, status: str, error: str | None = None) -> None:
    """Update the status (and optionally error) of a run."""
    with transaction(conn):
        if status in (STATUS_COMPLETED, STATUS_PARTIAL, STATUS_FAILED):
            conn.execute(
                """
                UPDATE analysis_runs
                SET status = ?, progress_detail = NULL, completed_at = ?, error_detail = ?
                WHERE run_id = ? AND completed_at IS NULL
                """,
                (status, utc_now_iso(), error, run_id),
            )
        else:
            updated = conn.execute(
                "UPDATE analysis_runs SET status = ?, progress_detail = NULL WHERE run_id = ? AND completed_at IS NULL",
                (status, run_id),
            )
            if not updated.rowcount:
                raise RuntimeError("Investigation expired")


def _save_extractions(conn, extractions: list[dict]) -> list[dict]:
    """Retain one copy of each exact extraction within a run and trace duplicates."""
    duplicates = []
    with transaction(conn):
        seen = {}
        for run in {row["run_id"] for row in extractions}:
            for saved in conn.execute("SELECT * FROM extractions WHERE run_id=?", (run,)):
                seen[run, saved["file_id"], saved["source_ref"], saved["extracted_text"]] = saved["extraction_id"]
        for row in extractions:
            key = row["run_id"], row["file_id"], row["source_ref"], row["extracted_text"]
            if key in seen:
                duplicates.append(dict(file_id=row["file_id"], source_ref=row["source_ref"],
                                       retained_claim_id=f"CL-{seen[key]:04d}"))
                continue
            seen[key] = conn.execute(
                """INSERT INTO extractions
                   (run_id, file_id, source_ref, extracted_text, entities_json, timestamps_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (*key, row.get("entities_json", "[]"), row.get("timestamps_json", "[]"), utc_now_iso())
            ).lastrowid
    return duplicates


def _save_result(conn, run_id: str, result: dict) -> None:
    """Persist the final result JSON in analysis_runs."""
    with transaction(conn):
        conn.execute(
            "UPDATE analysis_runs SET result_json = ? WHERE run_id = ? AND completed_at IS NULL",
            (json.dumps(result, ensure_ascii=False), run_id),
        )


def _get_evidence_files(conn, case_id: str) -> list[dict]:
    """Return all verified evidence files for a case."""
    rows = conn.execute(
        """
        SELECT file_id, file_type, status
        FROM evidence_files
        WHERE case_id = ? AND status = 'verified'
        ORDER BY seq
        """,
        (case_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def _get_case_evidence_ids(conn, case_id: str) -> list[str]:
    """Capture the case's complete evidence inventory for this run's report."""
    return [row[0] for row in conn.execute(
        "SELECT file_id FROM evidence_files WHERE case_id = ? ORDER BY seq", (case_id,)
    ).fetchall()]


# ---------------------------------------------------------------------------
# Pipeline runner (async)
# ---------------------------------------------------------------------------

async def _run_pipeline(case_id: str, run_id: str, user_id: str) -> None:
    """
    Execute all pipeline stages for a case.
    Updates DB status at each stage; catches and records failures.
    """
    conn = get_connection()
    token = checkpoints.current.set(checkpoints.Checkpoints(conn, case_id, run_id))
    try:
        # --- Stage 1: Extraction ---
        _update_status(conn, run_id, STATUS_EXTRACTING)
        logger.info("[run=%s] Stage: extracting", run_id)

        evidence_files = _get_evidence_files(conn, case_id)
        evidence_file_ids = _get_case_evidence_ids(conn, case_id)
        if not evidence_files:
            _update_status(conn, run_id, STATUS_FAILED, "No verified evidence files found")
            return

        all_extractions: list[dict] = []
        for ef in evidence_files:
            try:
                rows = await run_extraction(case_id, ef["file_id"], user_id, run_id)
                all_extractions.extend(rows)
            except FileTamperedError as exc:
                detail = (f"Evidence {ef['file_id']} failed its SHA-256 integrity check. "
                          "The file was marked tampered. Preserve it for review and upload the original again.")
                logger.error("[run=%s] %s", run_id, detail)
                _update_status(conn, run_id, STATUS_FAILED, detail)
                return
            except Exception as exc:
                logger.warning(
                    "[run=%s] Extraction failed for %s: %s", run_id, ef["file_id"], exc
                )
                # Add an error placeholder so the claim builder can skip it gracefully
                all_extractions.append({
                    "run_id": run_id,
                    "file_id": ef["file_id"],
                    "source_ref": "error",
                    "extracted_text": f"[Extraction failed: {exc}]",
                    "entities_json": "[]",
                    "timestamps_json": "[]",
                })

        duplicates = _save_extractions(conn, all_extractions)
        logger.info(
            "[run=%s] Extracted %d rows from %d files",
            run_id, len(all_extractions), len(evidence_files),
        )

        # --- Stage 2: Claims ---
        _update_status(conn, run_id, STATUS_BUILDING_CLAIMS)
        logger.info("[run=%s] Stage: building_claims", run_id)

        try:
            case_state = {"duplicate_extractions": duplicates,
                          "evidence_file_ids": evidence_file_ids}
            checkpoints.current.get().state = case_state
            claim_ids = await run_claims_builder(case_id, run_id, user_id, case_state)
            if not claim_ids:
                raise ValueError("Analysis incomplete: no usable claims were produced.")
            case_state["extraction_warnings"] = [
                {"file_id":r["file_id"], "source_ref":r["source_ref"], "message":r["extracted_text"]}
                for r in all_extractions if r["extracted_text"].startswith("[") and r["extracted_text"].endswith("]")
            ]
            logger.info("[run=%s] Built %d claims", run_id, len(claim_ids))
        except Exception as exc:
            logger.warning("[run=%s] Claims builder error: %s", run_id, exc)
            raise

        # --- Stage 3: Contradiction check ---
        _update_status(conn, run_id, STATUS_CHECKING)
        logger.info("[run=%s] Stage: checking_contradictions", run_id)

        try:
            case_state["claim_ids"] = claim_ids
            with transaction(conn):
                for file in evidence_files:
                    write_audit(conn, user_id, "analysis.extraction", "processed", file["file_id"], case_id,
                                f"Run {run_id} · {file['file_id']}", strict=True)
                write_audit(conn, user_id, "analysis.claims", "saved", case_id=case_id,
                            detail=f"Run {run_id} · {', '.join(claim_ids)}", strict=True)
            flag_ids = await run_contradiction_check(case_id, run_id, case_state)
            case_state["flag_ids"] = flag_ids
            logger.info("[run=%s] Found %d contradictions", run_id, len(flag_ids))
        except Exception as exc:
            logger.warning("[run=%s] Contradiction check error: %s", run_id, exc)
            raise

        # --- Stage 4: Skeptic review ---
        _update_status(conn, run_id, STATUS_SKEPTIC)
        logger.info("[run=%s] Stage: skeptic_review", run_id)

        try:
            skeptic_results = await run_skeptic_review(case_id, case_state)
            case_state["skeptic_reviews"] = skeptic_results
            logger.info(
                "[run=%s] Reviewed %d flags; survived=%d",
                run_id,
                len(skeptic_results),
                sum(1 for v in skeptic_results.values() if v == "survived"),
            )
        except Exception as exc:
            logger.warning("[run=%s] Skeptic review error: %s", run_id, exc)
            skeptic_results = {}
            case_state.setdefault("analysis_errors", []).append("Skeptic unavailable")

        errors = list(case_state.get("analysis_errors", []))
        if case_state.get("extraction_warnings") or case_state.get("unreviewed_documents"):
            errors.append("Some evidence could not be processed")
        if any(skeptic_results.get(key) in (None, "pending", "error") for key in flag_ids):
            errors.append("Incomplete Skeptic review")
        if errors:
            case_state["analysis_errors"] = list(dict.fromkeys(errors))

        # --- Stage 5: Report ---
        _update_status(conn, run_id, STATUS_REPORTING)
        logger.info("[run=%s] Stage: generating_report", run_id)

        try:
            report = await run_report_generation(case_id, case_state)
        except Exception as exc:
            logger.warning("[run=%s] Report generation error: %s", run_id, exc)
            report = {"error": str(exc), "case_id": case_id, "global_case_state": case_state}

        # --- Done ---
        if report.get("error"):
            _update_status(conn, run_id, STATUS_FAILED, "Report generation failed. Resume investigation.")
            return
        _save_result(conn, run_id, report)
        if errors:
            _update_status(conn, run_id, STATUS_PARTIAL, "Partial analysis: " + ", ".join(dict.fromkeys(errors)))
            return
        _update_status(conn, run_id, STATUS_COMPLETED)
        logger.info("[run=%s] Pipeline completed for case %s", run_id, case_id)

    except Exception as exc:
        logger.error("[run=%s] Unhandled pipeline error: %s", run_id, exc, exc_info=True)
        try:
            _update_status(conn, run_id, STATUS_FAILED, str(exc)[:1000])
        except Exception:
            pass
    finally:
        checkpoints.current.reset(token)
        conn.close()


async def _bounded_pipeline(case_id, run_id, user_id):
    try:
        await asyncio.wait_for(_run_pipeline(case_id, run_id, user_id), _deadline())
    except (TimeoutError, asyncio.CancelledError):
        with closing(get_connection()) as conn:
            _update_status(conn, run_id, STATUS_FAILED,
                           "Investigation deadline reached or interrupted. Resume to retry unfinished work.")
    except Exception:
        logger.exception("Investigation worker failed for %s", run_id)
        with closing(get_connection()) as conn:
            _update_status(conn, run_id, STATUS_FAILED, "Worker failed. Resume investigation.")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run_analysis(case_id: str, user_id: str) -> str:
    """
    Kick off the analysis pipeline for a case.

    Creates an analysis_runs row, launches the async pipeline in the background,
    and returns the run_id immediately.

    Args:
        case_id: The case to analyze.
        user_id: The user starting the analysis (for audit).

    Returns:
        run_id (UUID string).
    """
    conn = get_connection()
    try:
        # Check case exists
        row = conn.execute("SELECT case_id FROM cases WHERE case_id = ?", (case_id,)).fetchone()
        if not row:
            raise ValueError(f"Case {case_id} not found")

        run_id = _create_run(conn, case_id, user_id, unique=True)
        if run_id is None:
            return conn.execute("""SELECT run_id FROM analysis_runs WHERE case_id=?
                                   ORDER BY started_at DESC, rowid DESC LIMIT 1""", (case_id,)).fetchone()[0]
        def worker():
            asyncio.run(_bounded_pipeline(case_id, run_id, user_id))
        try:
            threading.Thread(target=worker, daemon=True).start()
        except RuntimeError:
            _update_status(conn, run_id, STATUS_FAILED, "Worker could not start")
            raise
    finally:
        conn.close()

    return run_id


def get_analysis_status(case_id: str, run_id: str | None = None) -> dict | None:
    """
    Return the status of an analysis run.

    If run_id is None, returns the most recent run for the case.
    Returns None if no runs exist.
    """
    conn = get_connection()
    try:
        _expire_interrupted(conn, case_id)
        if run_id:
            row = conn.execute(
                """
                SELECT run_id, case_id, status, started_at, completed_at,
                       started_by, error_detail, progress_detail
                FROM analysis_runs
                WHERE run_id = ? AND case_id = ?
                """,
                (run_id, case_id),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT run_id, case_id, status, started_at, completed_at,
                       started_by, error_detail, progress_detail
                FROM analysis_runs
                WHERE case_id = ?
                ORDER BY started_at DESC
                LIMIT 1
                """,
                (case_id,),
            ).fetchone()

        if not row:
            return None

        return {
            "run_id": row["run_id"],
            "case_id": row["case_id"],
            "status": row["status"],
            "progress_detail": row["progress_detail"],
            "started_at": row["started_at"],
            "completed_at": row["completed_at"],
            "started_by": row["started_by"],
            "error_detail": row["error_detail"],
        }
    finally:
        conn.close()


def get_analysis_result(case_id: str, run_id: str | None = None) -> dict | None:
    """
    Return the result JSON of a completed or partial run.

    Returns None if the run doesn't exist or hasn't completed.
    """
    conn = get_connection()
    try:
        if run_id:
            row = conn.execute(
                "SELECT status, error_detail, result_json FROM analysis_runs WHERE run_id = ? AND case_id = ?",
                (run_id, case_id),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT status, error_detail, result_json FROM analysis_runs
                WHERE case_id = ? AND result_json IS NOT NULL AND status IN ('completed','partial')
                ORDER BY started_at DESC LIMIT 1
                """,
                (case_id,),
            ).fetchone()

        if not row or not row["result_json"]:
            return None

        report = json.loads(row["result_json"])
        if row["status"] == "partial" and "analysis_status" not in report:
            # Legacy partial reports predate the explicit warning in the hashed payload.
            report["analysis_status"] = "partial"
            report["unverified"] = [row["error_detail"]]
            report["original_report_hash"] = report.pop("report_hash_sha256", None)
            body = json.dumps(report, sort_keys=True, ensure_ascii=False)
            report["report_hash_sha256"] = hashlib.sha256(body.encode()).hexdigest()
        return report
    finally:
        conn.close()
