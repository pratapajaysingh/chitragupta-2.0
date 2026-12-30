"""
Report Agent — generates a structured court-ready report for a case.

Collects all evidence, claims, flags, and network data, then renders a
comprehensive report as a dict (JSON-serializable) and optionally a PDF.
"""

from __future__ import annotations

from .snapshot import active_state, notes
from .report_integrity import digest as _digest, verify

import logging
import json
from collections import Counter
import re
from datetime import datetime, timezone
from pathlib import Path

from ..db import get_connection
from ..flag_reviews import identity as flag_identity
from ..case_metadata import display_name
from ..claim_semantics import claim_context, event_context
from .network import run_network_analysis
from .pair_assessments import PAIR_CLASSIFICATIONS
from .timeline import approximate, expand_events
from .findings import effective_verdict, findings

logger = logging.getLogger(__name__)


def _load_all_vault_data(case_id: str, case_state: dict | None = None) -> dict:
    """Load all notes for a case and categorize them."""
    state = active_state(case_id) if case_state is None else case_state
    claims = notes(case_id, "claim", state)
    result = {
        "evidence": notes(case_id, "evidence", state),
        "claims": sorted(claims, key=lambda c: c.get("when") or ""),
        "flags_survived": [],
        "flags_explained": [],
        "flags_pending": [],
        "entities": {e["key"]: e for e in notes(case_id, "entity", state)},
    }
    groups = {"survived": "flags_survived", "explained_away": "flags_explained"}
    for flag in notes(case_id, "flag", state):
        result[groups.get(effective_verdict(flag), "flags_pending")].append(flag)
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
    source_reference = re.compile(r"\b(?:source|external)(?: case)? reference:\s*([\w]+(?:[-/][\w]+)+)", re.I)
    document_case_ids = sorted({match.group(0).upper().replace(" ", "-") for claim in claims
        for match in re.finditer(r"\bCASE[- ]\d+\b", source_reference.sub("", str(claim.get("text") or "")), re.I)
        if match.group(0).replace(" ", "-").upper() != case_id.upper()})

    external_citations = {}
    for claim in claims:
        for ref in dict.fromkeys(source_reference.findall(str(claim.get("text") or ""))):
            external_citations.setdefault(ref, []).append({
                key: claim.get(key) for key in ("claim_id", "source_file_id", "source_ref")
            })
    categories = Counter(claim_context(c)["category"] for c in claims)

    report = {
        "report_type": "forensic_analysis_report",
        "case_id": case_id,
        "case_name": display_name(case_meta.get("name")),
        "created_by": case_meta.get("created_by", "unknown"),
        "case_created_at": case_meta.get("created_at", ""),
        "generated_at": generated_at,
        "external_source_references": sorted(external_citations),
        "external_source_citations": external_citations,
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
            "claim_categories": dict(categories),
            "material_incident_claims": categories["incident_assertion"],
            "unclassified_claims": categories["unclassified"],
            "integrity_scope": "File integrity checks do not establish source authenticity or factual accuracy.",
            "candidate_flags": len(flags_survived) + len(flags_explained) + len(flags_pending),
            "total_contradictions_found": len(flags_survived),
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
                "context": event_context(c, dict(event, approximate=approximate(event))),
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
                "context": claim_context(c),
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
                "assessment": f.get("assessment"),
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
                "assessment": f.get("assessment"),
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
                "assessment": f.get("assessment"),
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
    state = active_state(case_id) if case_state is None else case_state
    vault_data = _load_all_vault_data(case_id, state)
    network_data = await run_network_analysis(case_id, state)

    report = _render_report_dict(case_id, case_meta, vault_data, network_data, generated_at)

    # Compute tamper-evident hash of the report body
    if case_state is not None:
        report["global_case_state"] = case_state
        if "pair_assessments" in case_state:
            assessments = case_state["pair_assessments"]
            semantic = [item for item in assessments
                        if item.get("method", "written_model") == "written_model"
                        and item.get("basis") != "legacy_response"]
            report["case_summary"]["semantic_pairs_evaluated"] = len(semantic)
            report["case_summary"]["semantic_classifications"] = dict(
                Counter(item["classification"] for item in semantic))
            if "comparison_coverage" in case_state:
                classifications = Counter(item["classification"] for item in assessments
                                          if item["basis"] != "legacy_response")
                report["case_summary"]["comparison_coverage"] = case_state["comparison_coverage"]
                report["case_summary"]["comparison_classifications"] = {
                    name: classifications[name] for name in sorted(PAIR_CLASSIFICATIONS)}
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


async def current_report(case_id, saved):
    """Project current identity decisions only onto the same published evidence."""
    if saved is None:
        return await run_report_generation(case_id)
    verify(saved, case_id)
    digest = saved["report_hash_sha256"]
    if not saved.get("all_claims"):
        return saved
    state = saved.get("global_case_state")
    fresh = await run_report_generation(case_id, state)

    def sources(report):
        return ({(c["claim_id"], c["source_file_id"], c.get("source_ref"), c["text"], c.get("when"),
                  json.dumps(claim_context(c), sort_keys=True, ensure_ascii=False))
                 for c in report["all_claims"]},
                {(e["file_id"], e.get("sha256")) for e in report["evidence_inventory"]},
                {json.dumps(flag_identity(f), sort_keys=True, ensure_ascii=False)
                 for group in ("survived", "pending", "dismissed")
                 for f in report.get("contradictions_" + group, [])})

    if sources(fresh) != sources(saved):
        return saved
    if "generated_at" in saved:
        fresh["generated_at"] = saved["generated_at"]
    if saved.get("analysis_status") == "partial":
        fresh.update(analysis_status="partial", unverified=saved.get("unverified", []))
    fresh.pop("report_hash_sha256")
    fresh["original_report_hash"] = digest
    fresh["report_hash_sha256"] = _digest(fresh)
    return fresh
