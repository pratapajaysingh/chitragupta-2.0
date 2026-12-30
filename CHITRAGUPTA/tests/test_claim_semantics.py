from copy import deepcopy
import asyncio

import pytest

from app.claim_semantics import claim_context, extraction_context
from app.agents.network import _build_events
from app.agents.report import _render_report_dict
from app.vault.writer import ClaimInput, VaultWriter
from app.agents import report as report_agent
from app.agents.report_integrity import digest


def test_legacy_context_is_conservative_and_detached():
    claim = dict(source_file_id="EV-0001", text="The witness claims the door opened.",
                 confidence=1, when="09:00")
    context = claim_context(claim)
    assert context["epistemic_status"] == "unverified_assertion"
    assert context["identity_certainty"] == "unknown"
    assert context["category"] == "unclassified"
    assert context["underlying_source"] is None
    assert "legacy" in context["extraction_text_basis"]
    claim["context"] = context
    projected = claim_context(claim)
    projected["qualifiers"].append("changed")
    assert context["qualifiers"] == []


def test_extraction_context_preserves_offsets_and_transformation_warning():
    text = "Badge ZZ-93 is assigned to employee Mira Soto."
    context = extraction_context(text, "page 3, chars 125-260, badge assignment", "EV-0002", None)
    assert context["extraction_text"] == text
    assert "not a verbatim" in context["extraction_text_basis"]
    assert context["source_location"]["start"] == 125
    assert context["source_location"]["end"] == 260
    assert "pypdf" in context["source_location"]["offset_basis"]
    assert context["recording_time"] is None
    assert context["claimant"] is None


def test_context_survives_vault_report_and_graph(tmp_path):
    writer = VaultWriter(tmp_path)
    writer.sync_evidence_note(dict(case_id="CASE-001", file_id="EV-0001", status="verified",
                                  original_filename="statement.pdf", file_type="pdf", ledger_entry_no=1,
                                  sha256="a" * 64))
    ref = "page 2, chars 10-60, statement, speaker Mira Soto"
    context = extraction_context("I cannot identify the visitor.", ref, "EV-0001", "09:00")
    context.update(qualifiers=["identity uncertain"], underlying_source="witness statement described in PDF")
    path = writer.write_claim("CASE-001", ClaimInput("CL-0001", "EV-0001", ref, "statement",
                              "I cannot identify the visitor.", when="09:00", context=context))
    claim = writer.read(path)
    original = deepcopy(claim)
    data = dict(claims=[claim], evidence=[], entities=[], flags_survived=[], flags_explained=[], flags_pending=[])
    report = _render_report_dict("CASE-001", {}, data, {}, "2026-12-30")
    event = _build_events([claim], {}, {})[0]
    assert report["all_claims"][0]["context"] == event["context"] == context
    assert report["timeline"][0]["context"] == dict(context, scope="event")
    assert report["case_summary"]["claim_categories"] == {"unclassified": 1}
    assert claim == original


def test_artifact_link_cannot_be_overridden_by_context():
    assert claim_context(dict(source_file_id="EV-0001", context={"supplied_artifact_id": "EV-9999"}))["supplied_artifact_id"] == "EV-0001"


def test_report_refresh_refuses_changed_provenance(monkeypatch):
    claim = dict(claim_id="CL-0001", source_file_id="EV-0001", text="A record describes a payment.",
                 context={"underlying_source": "summary of ledger"})
    saved = dict(case_id="CASE-001", all_claims=[claim], evidence_inventory=[])
    saved["report_hash_sha256"] = digest(saved)
    fresh = deepcopy(saved)
    fresh["all_claims"][0]["context"]["underlying_source"] = "original ledger"

    async def generate(*args):
        return fresh

    monkeypatch.setattr(report_agent, "run_report_generation", generate)
    assert asyncio.run(report_agent.current_report("CASE-001", saved)) == saved


def test_candidate_counts_do_not_include_dismissed_as_contradictions():
    flag = dict(flag_id="FLAG-0001", claim_a="CL-0001", claim_b="CL-0002", description="Review")
    data = dict(claims=[], evidence=[], entities=[], flags_survived=[flag],
                flags_explained=[dict(flag, flag_id="FLAG-0002")],
                flags_pending=[dict(flag, flag_id="FLAG-0003")])
    summary = _render_report_dict("CASE-001", {}, data, {}, "2026-12-30")["case_summary"]
    assert summary["candidate_flags"] == 3
    assert summary["total_contradictions_found"] == summary["contradictions_survived"] == 1


def test_multi_clock_context_uses_each_event_time():
    claim = dict(claim_id="CL-0001", source_file_id="EV-0001", source_ref="page 1, chars 0-90",
                 text="The record was created at 09:00 and departure scheduled at 10:00.", when="09:00")
    data = dict(claims=[claim], evidence=[], entities=[], flags_survived=[], flags_explained=[], flags_pending=[])
    report = _render_report_dict("CASE-001", {}, data, {}, "2026-12-30")
    assert [(e["when"], e["context"]["event_time"]) for e in report["timeline"]] == [("09:00", "09:00"), ("10:00", "10:00")]
    assert report["timeline"][1]["event_status"] == "scheduled"
    assert report["all_claims"][0]["context"]["scope"] == "claim"


def test_pdf_split_claims_share_exact_page_excerpt(monkeypatch):
    from app.agents.extractor import _extract_pdf
    import pypdf
    from types import SimpleNamespace

    page = "Access log: Badge ZZ-93, assigned to employee Mira Soto, opened the\n east door at 09:00."
    monkeypatch.setattr(pypdf, "PdfReader", lambda _: SimpleNamespace(
        pages=[SimpleNamespace(extract_text=lambda: page)]))
    rows = asyncio.run(_extract_pdf(b"synthetic", "EV-0001"))
    assert len(rows) == 2
    for row in rows:
        context = extraction_context(row.text, row.source_ref, row.file_id, None, row.source_excerpt)
        loc = context["source_location"]
        assert context["source_excerpt"] == page[loc["start"]:loc["end"]] == page
        assert row.text != context["source_excerpt"]


def test_document_metadata_stays_distinct_from_unclassified_statements():
    metadata = extraction_context("Document version: final.", "page 1", "EV-0001", None)
    claim = extraction_context("The shipment was not released.", "page 1", "EV-0001", None)
    assert metadata["category"] == "document_metadata"
    assert claim["category"] == "unclassified"
    assert claim["epistemic_status"] == "unverified_assertion"


def test_recording_clock_is_not_reported_as_incident_time():
    from app.agents.timeline import expand_events, source_time

    text = "recorded_at: 12:30 | The shutter moved around 10:15."
    ref = "page 1, chars 0-52"
    when = source_time(text)
    context = extraction_context(text, ref, "EV-0001", when)
    assert when == "10:15" and context["recording_time"] == "12:30"
    assert [event["when"] for event in expand_events(dict(text=text, source_ref=ref, when=when))] == ["10:15"]


def test_report_distinguishes_time_window_boundaries_from_separate_events():
    from app.agents.timeline import event_label, source_time_range

    text = "recorded_at: 12:30 | The shutdown was scheduled from 08:15 to around 09:00."
    claim = dict(claim_id="CL-0001", source_file_id="EV-0001", source_ref="page 1",
                 text=text, when="08:15")
    data = dict(claims=[claim], evidence=[], entities=[], flags_survived=[], flags_explained=[], flags_pending=[])
    report = _render_report_dict("CASE-001", {}, data, {}, "2026-12-30")
    start, end = report["timeline"]
    assert start["when"] == "08:15" and end["when"] == "09:00"
    assert start["event_status"] == end["event_status"] == "scheduled"
    assert start["context"]["time_range"] == end["context"]["time_range"] == {
        "start": "08:15", "end": "09:00", "expression": "from 08:15 to around 09:00",
    }
    assert start["context"]["time_range_boundary"] == "start"
    assert end["context"]["time_range_boundary"] == "end"
    assert end["context"]["time_precision"] == "approximate"
    label = event_label(end)
    assert "SCHEDULED" in label and "window end" in label
    assert "The shutdown was scheduled" in label
    assert source_time_range("Between 08:15 and 09:00, nobody was at the gate.")
    assert source_time_range("The shutter moved at 08:15 and again at 09:00.") is None
    assert source_time_range("The shutter was locked from 08:15 to 09:00 PM.") is None


@pytest.mark.parametrize("statement", [
    "La porte était fermée entre 08:15 et 09:00.",
    "La puerta estaba cerrada desde 08:15 hasta 09:00.",
    "दरवाजा 08:15 बजे से 09:00 बजे तक बंद था।",
])
def test_multilingual_clock_boundaries_in_structured_rows(statement):
    from app.agents.timeline import expand_events, source_time

    text = "recorded_at: 12:23 | statement: " + statement
    parts = expand_events(dict(text=text, source_ref="row 2", when=source_time(text)))
    assert [(p["when"], p["time_range_boundary"]) for p in parts] == [
        ("08:15", "start"), ("09:00", "end")]


def test_optional_semantic_fields_require_source_spans_and_never_establish_fact():
    text = "According to the desk log, Inspector Neri may have received package DZ-17 after lunch."
    fields = dict(subject="Inspector Neri", predicate="may have received", object="package DZ-17",
                  category="incident_assertion", underlying_source="desk log", location="invented city",
                  temporal_expression="after lunch", qualifiers=["may have", "confirmed"],
                  epistemic_status="verified")
    context = extraction_context(text, "page 2", "EV-0001", None, semantics=fields)
    assert context["category"] == "incident_assertion"
    assert context["underlying_source"] == "desk log" and context["location"] is None
    assert context["qualifiers"] == ["may have"]
    assert context["event_time"] is None and context["temporal_expression"] == "after lunch"
    assert context["epistemic_status"] == "unverified_assertion"
    assert extraction_context(text, "page 2", "EV-0001", None, semantics=dict(
        fields, object="invented object"))["category"] == "unclassified"


@pytest.mark.parametrize(("text", "excerpt", "expected"), [
    ("According to the dispatch log, the truck arrived.",
     "According to the\n dispatch log, the truck arrived.", "dispatch log"),
    ("Selon le registre, le camion est arrivé.", None, "le registre"),
    ("Según el registro de guardia, el camión llegó.", None, "el registro de guardia"),
    ("प्रवेश रजिस्टर के अनुसार, ट्रक पहुँचा।", None, "प्रवेश रजिस्टर"),
    ("D’après le registre d’accès, la porte était ouverte.", None, "le registre d’accès"),
    ("The witness saw the dispatch log on the desk.", None, None),
    ("According to Mira, according to the log, the truck arrived.", None, None),
    ("According to the dispatch log, the truck arrived.", "The truck arrived.", None),
])
def test_described_source_requires_explicit_attribution(text, excerpt, expected):
    context = extraction_context(text, "page 1", "EV-0001", None, excerpt,
                                 semantics={"underlying_source": "dispatch log"})
    assert context["underlying_source"] == expected
    assert context["supplied_artifact_id"] == "EV-0001"


def test_automated_video_description_cannot_supply_document_metadata():
    from app.agents.case_state import MediaClaim

    frame = MediaClaim(case_id="CASE-001", claim_id="CL-0001", source_file_id="EV-0001",
                       source={"modality": "video", "frame_index": 2, "start_ms": 80},
                       event_type="visual_observation", text="Document version: final.",
                       confidence=None, model_id="fixture")
    context = frame.to_vault_input().context
    assert context["category"] == "unclassified"
    assert context["epistemic_status"] == "unverified_assertion"
    assert context["source_location"]["media_segment"]["frame_index"] == 2


def test_transformed_pdf_semantic_fields_require_support_in_retained_excerpt():
    context = extraction_context("Badge KB-82 is assigned to Rosa.", "page 1", "EV-0001", None,
                                 "Badge KB-82, assigned to Rosa, logged entry.",
                                 dict(subject="Rosa", predicate="is assigned", object="Badge KB-82",
                                      category="incident_assertion"))
    assert context["predicate"] is None and context["category"] == "unclassified"


def test_observation_annotation_keeps_clause_and_authorship_limits():
    quote = "रेखा ने लाल बैग देखा"
    text = "प्रवेश रजिस्टर के अनुसार, " + quote + "।"
    semantics = dict(observation=dict(type="firsthand_account", polarity="affirmative", quote=quote))
    context = extraction_context(text, "page 1", "EV-0001", None, text, semantics)
    assert context["observation_type"] == "reported_observation"
    assert context["observation_cue"] == quote and context["polarity_scope"] == "observation"
    semantics["observation"]["quote"] = "लाल बैग"
    ambiguous = text.removesuffix("।") + "; समय स्पष्ट नहीं है।"
    assert extraction_context(ambiguous, "page 1", "EV-0001", None, ambiguous, semantics)["polarity"] == "unknown"


def test_review_identity_includes_assessment_conditions():
    from app.flag_reviews import fields_for, identity
    from app.vault.notes import ReviewUnavailable
    import pytest

    legacy = dict(flag_id="FLAG-0001", claim_a="A", claim_b="B", conflict_type="needs_verification",
                  description="Check event scope.")
    assert len(identity(legacy)) == 5
    flag = dict(legacy, assessment={"conditions": "Check the first source date."})
    saved = dict(identity=identity(flag), fields={"reviewer_decision": "confirmed"})
    changed = dict(flag, assessment={"conditions": "Check whether both devices are the same."})
    with pytest.raises(ReviewUnavailable):
        fields_for(changed, saved)
