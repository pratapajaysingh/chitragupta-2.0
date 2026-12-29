"""
Report Agent — generates a structured court-ready report for a case.

Collects all evidence, claims, flags, and network data, then renders a
comprehensive report as a dict (JSON-serializable) and optionally a PDF.
"""

from __future__ import annotations

from .checkpoints import note_files

import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

from ..vault.writer import VaultWriter
from ..vault.notes import parse_note
from ..db import get_connection
from ..case_metadata import display_name
from .network import run_network_analysis
from .timeline import approximate, expand_events
from .findings import effective_verdict, findings

logger = logging.getLogger(__name__)


def _load_all_vault_data(case_id: str, case_state: dict | None = None) -> dict:
    """Load all notes for a case and categorize them."""
    writer = VaultWriter.get_writer()
    case_path = writer.root / case_id

    result = {
        "evidence": [],
        "claims": [],
        "flags_survived": [],
        "flags_explained": [],
        "flags_pending": [],
        "entities": {},
    }

    # Evidence
    run_evidence_ids = (set(case_state["evidence_file_ids"])
                        if case_state is not None and "evidence_file_ids" in case_state else None)
    evidence_dir = case_path / "evidence"
    if evidence_dir.exists():
        for md_file in sorted(evidence_dir.glob("*.md")):
            if md_file.name.startswith("."):
                continue
            try:
                text = md_file.read_text(encoding="utf-8")
                fm, _ = parse_note(text)
                if (fm.get("type") == "evidence" and
                        (run_evidence_ids is None or fm.get("id") in run_evidence_ids)):
                    result["evidence"].append(fm)
            except Exception:
                pass

    # Claims
    claims_dir = case_path / "claims"
    if claims_dir.exists():
        for md_file in note_files(claims_dir, case_id, "claim"):
            if md_file.name.startswith("."):
                continue
            try:
                text = md_file.read_text(encoding="utf-8")
                fm, _ = parse_note(text)
                if fm.get("type") == "claim" and fm.get("status") != "stale":
                    result["claims"].append(fm)
            except Exception:
                pass

    # Sort claims by timestamp
    result["claims"].sort(key=lambda c: c.get("when") or "", reverse=False)

    # Flags — categorize by verdict
    flags_dir = case_path / "flags"
    if flags_dir.exists():
        for md_file in note_files(flags_dir, case_id, "flag"):
            if md_file.name.startswith("."):
                continue
            try:
                text = md_file.read_text(encoding="utf-8")
                fm, _ = parse_note(text)
                if fm.get("type") == "flag":
                    if fm.get("status") == "stale":
                        continue
                    verdict = effective_verdict(fm)
                    if verdict == "survived":
                        result["flags_survived"].append(fm)
                    elif verdict == "explained_away":
                        result["flags_explained"].append(fm)
                    else:
                        result["flags_pending"].append(fm)
            except Exception:
                pass

    # Entities
    entities_dir = case_path / "entities"
    if entities_dir.exists():
        for subdir in entities_dir.iterdir():
            if not subdir.is_dir():
                continue
            for md_file in sorted(subdir.glob("*.md")):
                if md_file.name.startswith("."):
                    continue
                try:
                    text = md_file.read_text(encoding="utf-8")
                    fm, _ = parse_note(text)
                    if fm.get("type") == "entity":
                        result["entities"][fm.get("key", md_file.stem)] = fm
                except Exception:
                    pass

    return result


def _get_case_meta(case_id: str) -> dict:
    """Load case metadata from the database."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT case_id, name, created_by, created_at FROM cases WHERE case_id = ?",
            (case_id,),
        ).fetchone()
        if row:
            return dict(row)
        return {"case_id": case_id, "name": "Unknown", "created_by": "unknown", "created_at": "unknown"}
    finally:
        conn.close()


def _render_report_dict(
    case_id: str,
    case_meta: dict,
    vault_data: dict,
    network_data: dict,
    generated_at: str,
) -> dict:
    """Assemble the complete report as a JSON-serializable dict."""
    canonical = {e["id"]: e["entities"] for e in network_data.get("events", [])}
    vault_data = dict(vault_data, claims=[dict(c, entities=canonical.get(c.get("claim_id"), c.get("entities", [])))
                                          for c in vault_data["claims"]])
    evidence = vault_data["evidence"]
    claims = vault_data["claims"]
    by_id = {c["claim_id"]: c for c in claims}
    flags_survived = vault_data["flags_survived"]
    flags_explained = vault_data["flags_explained"]
    flags_pending = vault_data["flags_pending"]
    entities = vault_data["entities"]
    document_case_ids = sorted({match.group(0).upper().replace(" ", "-") for claim in claims
        for match in re.finditer(r"\bCASE[- ]\d+\b", str(claim.get("text") or ""), re.I)
        if match.group(0).replace(" ", "-").upper() != case_id.upper()})

    report = {
        "report_type": "forensic_analysis_report",
        "case_id": case_id,
        "case_name": display_name(case_meta.get("name")),
        "created_by": case_meta.get("created_by", "unknown"),
        "case_created_at": case_meta.get("created_at", ""),
        "generated_at": generated_at,
        "case_reference_warnings": [
            f"Evidence text references {reference}, but this report is for workspace {case_id}. "
            "Confirm the case assignment before relying on the report."
            for reference in document_case_ids
        ],

        # Section 1: Case Summary
        "case_summary": {
            "total_evidence_files": len(evidence),
            "verified_files": sum(1 for e in evidence if e.get("status") == "verified"),
            "tampered_files": sum(1 for e in evidence if e.get("status") == "tampered"),
            "quarantined_files": sum(1 for e in evidence if e.get("status") == "quarantined"),
            "total_claims_extracted": len(claims),
            "total_contradictions_found": len(flags_survived) + len(flags_explained) + len(flags_pending),
            "contradictions_survived": len(flags_survived),
            "contradictions_explained": len(flags_explained),
            "contradictions_pending_review": len(flags_pending),
            "total_entities_identified": network_data.get("summary", {}).get("total_entities", 0),
        },

        # Section 2: Evidence Inventory
        "evidence_inventory": [
            {
                "file_id": e.get("id", ""),
                "filename": e.get("file", ""),
                "file_type": e.get("file_type", ""),
                "status": e.get("status", ""),
                "sha256": e.get("sha256", ""),
                "ledger_entry": e.get("ledger_entry"),
                "uploaded_by": e.get("uploaded_by", ""),
                "uploaded_at": e.get("uploaded_at", ""),
                "claims_count": sum(c.get("source_file_id") == e.get("id") for c in claims),
            }
            for e in evidence
        ],

        # Section 3: Timeline of Events (claims with timestamps)
        "timeline": sorted((
            {
                "claim_id": c.get("claim_id", ""),
                "when": event["when"],
                "speaker": event["speaker"],
                "event_status": event["event_status"],
                "part": event["part"],
                "approximate": approximate(event),
                "claim_type": c.get("claim_type", ""),
                "text": event["text"],
                "source_file_id": c.get("source_file_id", ""),
                "source_ref": c.get("source_ref", ""),
                "confidence": c.get("confidence"),
                "status": c.get("status", "active"),
            }
            for c in claims
            for event in expand_events(c)
        ), key=lambda e: e["when"]),

        # Section 4: All Claims (including those without timestamps)
        "all_claims": [
            {
                "claim_id": c.get("claim_id", ""),
                "claim_type": c.get("claim_type", ""),
                "text": c.get("text", ""),
                "when": c.get("when"),
                "source_file_id": c.get("source_file_id", ""),
                "source_ref": c.get("source_ref", ""),
                "confidence": c.get("confidence"),
                "entities": c.get("entities", []),
                "status": c.get("status", "active"),
            }
            for c in claims
        ],

        # Section 5: Contradictions Survived (high priority)
        "contradictions_survived": [
            {
                "flag_id": f.get("flag_id", ""),
                "conflict_type": f.get("conflict_type", ""),
                "claim_a": f.get("claim_a", ""),
                "claim_b": f.get("claim_b", ""),
                "description": f.get("description", ""),
                "entities": f.get("entities", []),
                "skeptic_verdict": f.get("skeptic_verdict", ""),
                "reviewer_decision": f.get("reviewer_decision"),
                "sources": [{field: by_id[cid].get(field) for field in ("claim_id", "source_file_id", "source_ref")}
                            for cid in (f.get("claim_a"), f.get("claim_b")) if cid in by_id],
            }
            for f in flags_survived
        ],

        # Section 6: Contradictions Dismissed
        "contradictions_dismissed": [
            {
                "flag_id": f.get("flag_id", ""),
                "conflict_type": f.get("conflict_type", ""),
                "claim_a": f.get("claim_a", ""),
                "claim_b": f.get("claim_b", ""),
                "description": f.get("description", ""),
                "skeptic_verdict": f.get("skeptic_verdict", ""),
            }
            for f in flags_explained
        ],

        # Section 7: Pending Contradictions (not yet reviewed)
        "contradictions_pending": [
            {
                "flag_id": f.get("flag_id", ""),
                "conflict_type": f.get("conflict_type", ""),
                "description": f.get("description", ""),
                "claim_a": f.get("claim_a"),
                "claim_b": f.get("claim_b"),
            }
            for f in flags_pending
        ],

        # Section 8: Entity Graph Summary
        "entity_graph_summary": {
            "total_entities": network_data.get("summary", {}).get("total_entities", 0),
            "total_connections": network_data.get("summary", {}).get("total_edges", 0),
            "total_clusters": network_data.get("summary", {}).get("total_clusters", 0),
            "top_entity": network_data.get("summary", {}).get("top_entity"),
        },

        # Section 9: Investigation Leads
        "investigation_leads": network_data.get("investigation_leads", []),

        # Section 10: Top Entities by Suspiciousness
        "top_entities": network_data.get("nodes", [])[:10],
    }

    report["findings"] = findings(report)
    return report


async def run_report_generation(case_id: str, case_state: dict | None = None) -> dict:
    """
    Generate a comprehensive forensic report for a case.

    1. Load all vault data (evidence, claims, flags, entities).
    2. Run network analysis.
    3. Assemble structured report dict.
    4. Compute tamper-evident hash of the report.
    5. Return the full report dict.
    """
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    case_meta = _get_case_meta(case_id)
    vault_data = _load_all_vault_data(case_id, case_state)
    network_data = await run_network_analysis(case_id)

    report = _render_report_dict(case_id, case_meta, vault_data, network_data, generated_at)

    # Compute tamper-evident hash of the report body
    if case_state is not None:
        report["global_case_state"] = case_state
        media = case_state.get("media_claims", [])
        if media:
            from .speech import aligned_frames
            report["media_alignment"] = aligned_frames(media)
            limits = report["findings"]["limitations"]
            if any(m["event_type"] == "speech_transcript" for m in media):
                limits.append("Automatic transcripts require listening to the original. Speaker identity is unverified.")
            if any(m["event_type"] == "keyframe" for m in media):
                limits.append("Local review selected frames only. No semantic vision or acoustic event classification was run.")
        if case_state.get("analysis_errors"):
            report["analysis_status"] = "partial"
            report["unverified"] = case_state["analysis_errors"]
    report_hash = _digest(report)
    report["report_hash_sha256"] = report_hash

    logger.info(
        "Report generated for case %s: %d claims, %d survived contradictions, hash=%s...",
        case_id,
        report["case_summary"]["total_claims_extracted"],
        report["case_summary"]["contradictions_survived"],
        report_hash[:16],
    )

    return report


def _digest(report):
    body = json.dumps(report, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


async def current_report(case_id, saved):
    """Project current identity decisions only onto the same published evidence."""
    if not saved:
        return await run_report_generation(case_id)
    if saved.get("case_id") != case_id or not saved.get("all_claims"):
        return saved
    original = dict(saved)
    digest = original.pop("report_hash_sha256", None)
    if not digest or _digest(original) != digest:
        raise ValueError("Stored report hash mismatch")
    state = saved.get("global_case_state")
    fresh = await run_report_generation(case_id, state)

    def sources(report):
        return ({(c["claim_id"], c["source_file_id"], c.get("source_ref"), c["text"], c.get("when"))
                 for c in report["all_claims"]},
                {(e["file_id"], e.get("sha256")) for e in report["evidence_inventory"]},
                {f["flag_id"] for group in ("survived", "pending", "dismissed")
                 for f in report.get("contradictions_" + group, [])})

    if sources(fresh) != sources(saved):
        return saved
    if saved.get("analysis_status") == "partial":
        fresh.update(analysis_status="partial", unverified=saved.get("unverified", []))
    fresh.pop("report_hash_sha256")
    fresh["original_report_hash"] = digest
    fresh["report_hash_sha256"] = _digest(fresh)
    return fresh
