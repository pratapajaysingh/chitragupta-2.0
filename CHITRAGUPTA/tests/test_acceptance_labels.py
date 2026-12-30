"""Exercise independently authored labels with controlled structured responses."""
import asyncio
import io
import json
from pathlib import Path

import pytest
from openpyxl import Workbook
from pypdf import PdfReader

from app.agents import contradiction, extractor, media_review
from app.agents.findings import investigation_leads, rank_leads
from app.agents.timeline import ambiguous_time_window, approximate, expand_events, source_time, source_time_range
from app.claim_semantics import extraction_context
from scripts.acceptance_fixtures import artifact, synthetic_pdf

LABELS = json.loads(Path("evaluation/acceptance_additional.json").read_text(encoding="utf-8"))
ORIGINAL = json.loads(Path("evaluation/acceptance_labels.json").read_text(encoding="utf-8"))
CONTINUATION = json.loads(Path("evaluation/20261230-open-acceptance/labels.json").read_text(encoding="utf-8"))
FOLLOWUP = json.loads(Path("evaluation/20261230-acceptance-followup/independent-labels.json")
                      .read_text(encoding="utf-8"))
HELD_OUT = json.loads(Path("evaluation/20261230-held-out/labels.json").read_text(encoding="utf-8"))
CONTEXT_CASES = LABELS["context_cases"] + CONTINUATION["context_cases"] + FOLLOWUP["context_cases"]
PAIRS = ORIGINAL["pair_cases"] + LABELS["pair_cases"] + CONTINUATION["pair_cases"] + HELD_OUT["pair_cases"]
INVESTIGATIONS = LABELS["investigation_cases"]
NEW_INVESTIGATIONS = json.loads(Path("evaluation/20261230-open-acceptance/investigations.json")
                                .read_text(encoding="utf-8")) + FOLLOWUP["investigation_cases"] + HELD_OUT["investigation_cases"]


# Controlled semantic annotations exercise source grounding, not provider accuracy.
ANNOTATIONS = {
    "add-en-pdf-attributed": dict(category="incident_assertion", subject="shutter", predicate="was locked"),
    "add-es-csv-qualified": dict(category="incident_assertion", subject="el acceso", predicate="estuvo cerrado"),
    "add-fr-pdf-firsthand": dict(category="incident_assertion", subject="J’ai", predicate="vu",
                                object="le fourgon"),
    "add-hi-pdf-attributed-observation": dict(
        category="incident_assertion", subject="सीमा", predicate="देखी", object="गाड़ी"),
    "add-en-csv-negative-event": dict(category="incident_assertion", subject="The package",
                                      predicate="was not delivered"),
    "add-en-xlsx-ambiguous-source": dict(category="source_qualification",
                                       underlying_source="camera log", claimant="driver",
                                       qualifiers=["perhaps the driver entered at 07:45"]),
    "add-fr-xlsx-ambiguous": dict(category="source_qualification", underlying_source="le registre"),
}


@pytest.mark.parametrize("case", CONTEXT_CASES, ids=lambda c: c["id"])
def test_labelled_extraction_context(case):
    content, statement = artifact(case)
    [row] = asyncio.run(extractor.extract_file("EV-0001", case["format"], content))
    when = source_time(row.text)
    context = extraction_context(row.text, row.source_ref, row.file_id, when, row.source_excerpt,
                                 ANNOTATIONS.get(case["id"]))
    assert context["source_excerpt"] == statement
    assert context["claimant"] is None
    assert context["identity_certainty"] == "unknown"
    assert context["epistemic_status"] == "unverified_assertion"

    if case["format"] == "pdf":
        location = context["source_location"]
        assert PdfReader(io.BytesIO(content)).pages[0].extract_text()[location["start"]:location["end"]] == statement
    elif case["format"] == "csv":
        assert row.source_ref == "row 2" and context["recording_time"] == "17:00"
    else:
        assert row.source_ref == "sheet 'Witness entries' row 1"

    expected = case["expected"]
    assert {key: context[key] for key in expected if key != "time_range"} == {
        key: value for key, value in expected.items() if key != "time_range"
    }
    if "time_range" in expected:
        window = source_time_range(row.text)
        events = expand_events(dict(text=row.text, when=when, source_ref=row.source_ref))
        if expected["time_range"] is None:
            assert window is None and when is None and not events
            assert not expand_events(dict(text=row.text, when="08:00", source_ref=row.source_ref,
                                          context=context))
        else:
            assert [event["time_range_boundary"] for event in events] == ["start", "end"]
            actual = dict(window, **{f"{event['time_range_boundary']}_approximate": approximate(event)
                                     for event in events})
            assert actual == expected["time_range"]
            assert window["expression"] in statement


@pytest.mark.parametrize("statement", [
    "The tank was isolated from 06:10 UTC+05:30 to 07:00.",
    "The tank was isolated from 06:10 to 07:00 +05:30.",
    "The tank was isolated from 06:10 -05:30 to 07:00.",
    "The tank was isolated from 06:10 to 07:00 -05:30.",
    "The tank was isolated between 06:10 Europe/Paris and 07:00.",
    "The tank was isolated from 06:10 on 3-4-26 to 07:00.",
    "The tank was isolated between 6:10 p. m. and 7:00.",
    "At 05:55 the latch moved. The tank was isolated from 06:10 to 07:00 GMT.",
])
def test_clock_window_scope_blocks_inferred_event_times(statement):
    assert ambiguous_time_window(statement)
    assert source_time(statement) is None
    assert source_time_range(statement) is None
    assert expand_events(dict(text=statement, when="06:10", source_ref="page 1")) == []


@pytest.mark.parametrize(("statement", "when"), [
    ("The valve moved at 07:15.", "07:15"),
    ("The valve moved at 7:15 p.m.", "7:15"),
    ("The valve moved on 2026-10-04 at 07:15.", "2026-10-04T07:15"),
    ("The valve moved at 2026-10-04T07:15+02:30.", "2026-10-04T07:15+02:30"),
    ("recorded_at: 17:00 | statement: The valve moved at 07:15 UTC.", "07:15"),
])
def test_single_timestamp_source_time_is_preserved(statement, when):
    assert not ambiguous_time_window(statement)
    assert source_time(statement) == when


def test_spaced_dash_clock_window_keeps_two_endpoints():
    statement = "The gate was closed from 08:00 -09:00."
    window = source_time_range(statement)
    assert window == dict(start="08:00", end="09:00", expression="from 08:00 -09:00")
    events = expand_events(dict(text=statement, when="08:00", source_ref="page 1"))
    assert [(event["when"], event["time_range_boundary"]) for event in events] == [
        ("08:00", "start"), ("09:00", "end"),
    ]


@pytest.mark.parametrize("statement", [
    "The gate was shut between 11:40 p.m. and 12:15.",
    "The gate stayed shut between 5:10 p.m. and around 6:25.",
    "The gate stayed shut between 6:10 p.m. and on 04/05/2026 at 7:00.",
    "The gate was shut from 5:20 to 6:40 a. m.",
])
def test_pdf_meridiem_in_window_keeps_both_endpoints_in_excerpt(statement):
    [row, next_row] = asyncio.run(extractor.extract_file(
        "EV-0001", "pdf", synthetic_pdf(statement + " The guard filed a note.")))
    assert row.source_excerpt == statement
    assert source_time(row.text) is None
    assert expand_events(dict(text=row.text, when="06:10", source_ref=row.source_ref)) == []
    assert next_row.source_excerpt == "The guard filed a note."


@pytest.mark.parametrize("case", HELD_OUT["media_pair_cases"], ids=lambda c: c["id"])
def test_held_out_media_class_survives_validation(case, monkeypatch):
    document, observation = case["a"], case["b"]

    async def labelled_response(messages, **kwargs):
        [media] = json.loads(messages[-1]["content"])["observations"]
        return {"assessments": [{
            "media_id": media["media_id"], "classification": case["classification"],
            "written_quote": document["text"], "media_quote": observation["text"],
            "anchor_quote": document["text"], "explanation": case["rubric"],
            "conditions": "", "resolution": "",
        }]}

    monkeypatch.setattr(media_review.llm, "chat_json", labelled_response)
    assessments, unavailable = [], []
    flags = asyncio.run(media_review.compare_written_claim(
        document, [observation], unavailable, assessments=assessments))
    assert unavailable == []
    [assessment] = assessments
    assert assessment["claim_b"] == observation["claim_id"]
    assert assessment["classification"] == case["classification"]
    assert bool(flags) == (case["classification"] in {"open_verification_question", "apparent_conflict"})


def test_all_six_labelled_classes_survive_comparison_batch_validation(monkeypatch):
    def key(a, b):
        return tuple((claim["text"], claim.get("when"), claim.get("source_ref")) for claim in (a, b))

    cases = {key(case["a"], case["b"]): case for case in PAIRS}

    async def labelled_responses(messages, **kwargs):
        output = {}
        for ref, (a, b) in json.loads(messages[-1]["content"]).items():
            case = cases[key(a, b)]
            output[ref] = dict(classification=case["classification"], description=case["rubric"],
                               conditions="", resolution="", quote_a=a["text"], quote_b=b["text"])
        return output

    monkeypatch.setattr(contradiction.llm_client, "chat_json", labelled_responses)
    assessments = []
    state = {}
    flags = asyncio.run(contradiction._compare_batches(
        [(case["a"], case["b"]) for case in PAIRS], state, assessments))
    actual = {(row["claim_a"], row["claim_b"]): row["classification"] for row in assessments}
    assert not state
    for case in PAIRS:
        assert actual[(case["a"]["claim_id"], case["b"]["claim_id"])] == case["classification"], case["id"]
    assert sum(flag["conflict_type"] == "semantic" for flag in flags) == sum(
        case["classification"] == "direct_contradiction" for case in PAIRS)


def test_wide_worksheet_preserves_exact_statement_cell_and_scope():
    book = Workbook()
    book.active.title = "Intake log"
    book.active.append(["Recording clock", "Statement", "Reviewer"])
    statement = "Según el registro de entrada, el acceso estuvo cerrado desde 08:10 hasta 08:45."
    book.active.append(["17:00", statement, "María"])
    output = io.BytesIO()
    book.save(output)
    book.close()
    _, row = asyncio.run(extractor.extract_file("EV-0001", "xlsx", output.getvalue()))
    assert row.source_ref == "sheet 'Intake log' row 2, statement cell B2"
    context = extraction_context(row.text, row.source_ref, row.file_id, "08:10", row.source_excerpt)
    assert context["source_excerpt"] == statement
    assert context["source_excerpt_basis"] == "Exact text value of worksheet cell B2"
    assert context["underlying_source"] == "el registro de entrada"
    events = expand_events(dict(text=row.text, source_ref=row.source_ref, when="08:10", context=context))
    assert [event["when"] for event in events] == ["08:10", "08:45"]


@pytest.mark.parametrize("case_id, expected", [
    ("add-pair-direct", "direct_contradiction"),
    ("add-pair-direct-date-variant", "compatible"),
    ("add-pair-open-transition", "open_verification_question"),
    ("add-pair-repeated-clocks", "open_verification_question"),
    ("add-pair-source-local-descriptor", "insufficient_information"),
    ("add-pair-source-local-date-variant", "insufficient_information"),
])
def test_comparison_guard_against_overconfident_direct_model_labels(case_id, expected):
    case = next(case for case in PAIRS if case["id"] == case_id)
    a, b = case["a"], case["b"]
    assessment = contradiction._assess_pair(a, b, dict(
        classification="direct_contradiction", description="Competing accounts.", conditions="",
        resolution="", quote_a=a["text"], quote_b=b["text"]))
    assert assessment["assessment"]["classification"] == expected
    if expected != "direct_contradiction":
        assert assessment["flag"] is None or assessment["flag"]["conflict_type"] == "needs_verification"


@pytest.mark.parametrize("text", [
    "I could not see who opened the door.",
    "No pude ver quién abrió la puerta.",
    "Je n’ai pas pu voir qui a ouvert la porte.",
    "मैंने नहीं देखा कि किसने दरवाज़ा खोला।",
])
def test_non_observation_is_compatible_with_event_occurrence(text):
    a = dict(claim_id="CL-0001", source_ref="page 1", text=text, entities=["DEVICE-door"])
    b = dict(claim_id="CL-0002", text="The door was opened.", entities=["DEVICE-door"])
    result = contradiction._assess_pair(a, b, dict(
        classification="direct_contradiction", description="The claims disagree.", conditions="",
        resolution="", quote_a=a["text"], quote_b=b["text"]))
    assert result["assessment"]["classification"] == "compatible"
    assert result["flag"] is None


@pytest.mark.parametrize("text", [
    "Mira was outside the loading bay at 09:00.",
    "On 2026-05-06 at around 09:00, Mira was outside the loading bay.",
    "On 2026-05-06 at 09:00 UTC, Mira was outside the loading bay.",
])
def test_exact_location_disagreement_with_uncertain_clock_scope(text):
    case = next(case for case in PAIRS if case["id"] == "add-pair-direct")
    a, b = case["a"], dict(case["b"], text=text, when=source_time(text))
    result = contradiction._assess_pair(a, b, dict(
        classification="direct_contradiction", description="Competing accounts.", conditions="",
        resolution="", quote_a=a["text"], quote_b=b["text"]))
    assert result["assessment"]["classification"] == "open_verification_question"
    assert result["flag"]["conflict_type"] == "needs_verification"


def test_negation_inside_reported_observation_does_not_negate_the_observation():
    text = "Rina saw that the gate was not open."
    annotation = dict(observation=dict(type="reported_observation", polarity="negative", quote=text))
    context = extraction_context(text, "page 1", "EV-0001", None, semantics=annotation)
    assert context["observation_type"] == context["polarity"] == "unknown"


@pytest.mark.parametrize("case", INVESTIGATIONS, ids=lambda c: c["id"])
def test_labelled_investigation_leads(case):
    leads = investigation_leads(case["claims"], [])
    for group in case["expected_lead_groups"]:
        assert any(all(lead[key] == value for key, value in group.items()) for lead in leads)
    ranked = rank_leads(leads, case["objective"])
    if "expected_unavailable_record_claim_id" in case:
        record = next(lead for lead in ranked if case["expected_unavailable_record_claim_id"] in lead["claim_ids"])
        assert record["feasibility"] == case["expected_feasibility_for_unavailable_record"]
        assert "separate contemporaneous record" in record["evidence_request"]
    else:
        assert ranked[0]["entity_label"] == "Unknown transition"
        assert "last known observation and discovery" in ranked[0]["questions"][0]


@pytest.mark.parametrize("case", INVESTIGATIONS + NEW_INVESTIGATIONS, ids=lambda c: c["id"])
def test_labelled_investigation_report_api_and_exports(case, client, test_db, admin_headers):
    from app.agents.report_integrity import digest
    from app.vault.consumer import run_vault_sync
    from app.vault.writer import ClaimInput, EntityRef, VaultWriter

    response = client.post("/cases", json={"name": case["id"]}, headers=admin_headers)
    assert response.status_code == 201
    case_id = response.json()["case_id"]
    base = "/cases/" + case_id
    rows = list(case["claims"])
    if "expected_leads" not in case:
        rows.extend([
            dict(claim_id="CL-9301", when="2026-05-11T07:00", text="Routine maintenance was logged at 07:00."),
            dict(claim_id="CL-9302", when="2026-05-11T11:00", text="A receiving inspection was scheduled at 11:00."),
            dict(claim_id="CL-9303", text="External case reference: CASE-999."),
            dict(claim_id="CL-9304", text="Workspace docket: CASE-801."),
            dict(claim_id="CL-9305", when="2026-05-11T11:30",
                 text="A separate inventory was planned and completed at 11:30."),
            dict(claim_id="CL-9306", when="2026-05-11T10:05",
                 text="According to the signed inventory ledger, parcel ZZ-41 was missing at 10:05."),
        ])
    sources = {}
    for row in rows:
        upload = client.post(base + "/evidence", files={"upload": (row["claim_id"] + ".csv", row["text"])},
                             headers=admin_headers)
        assert upload.status_code == 201
        sources[row["claim_id"]] = upload.json()["file_id"]
    run_vault_sync()
    writer = VaultWriter.get_writer()
    for row in rows:
        cid = row["claim_id"]
        device = case.get("device_label", "QX-4")
        entities = (EntityRef("device", device),) if row.get("entities") else ()
        writer.write_claim(case_id, ClaimInput(
            cid, sources[cid], "row 2", "statement", row["text"], entities=entities, when=row.get("when"),
            context=extraction_context(row["text"], "row 2", sources[cid], row.get("when"))))

    snapshot = client.get(base + "/report", headers=admin_headers)
    assert snapshot.status_code == 200
    published = dict(snapshot.json(), generated_at="2026-05-12T13:00:00Z")
    published.pop("report_hash_sha256")
    published["report_hash_sha256"] = digest(published)
    run_id = "acceptance-report"
    test_db.execute(
        """INSERT INTO analysis_runs(run_id, case_id, status, started_at, completed_at, started_by, result_json)
           VALUES (?, ?, 'completed', '2026-05-12', '2026-05-12', 'acceptance', ?)""",
        (run_id, case_id, json.dumps(published)),
    )
    test_db.commit()
    query = {"objective": case["objective"], "run_id": run_id}
    response = client.get(base + "/report", params=query, headers=admin_headers)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["generated_at"] == published["generated_at"]
    exported = client.get(base + "/report/download", params=dict(query, format="json"),
                          headers=admin_headers)
    text_response = client.get(base + "/report/download", params=query, headers=admin_headers)
    assert exported.status_code == text_response.status_code == 200
    assert exported.json() == report
    assert report["report_hash_sha256"] == digest({key: value for key, value in report.items()
                                                   if key != "report_hash_sha256"})
    assert report["investigation_objective"] == case["objective"]
    if "expected_leads" in case:
        leads = report["investigation_leads"]
        assert [[lead["entity_label"], lead["claim_ids"], lead["priority"], lead["feasibility"]]
                for lead in leads] == case["expected_leads"]
        expected_citations = {
            ref: [dict(claim_id=cid, source_file_id=sources[cid], source_ref="row 2") for cid in claims]
            for ref, claims in case["expected_external"].items()
        }
        assert report["external_source_references"] == sorted(expected_citations)
        assert report["external_source_citations"] == expected_citations
        assert len(report["case_reference_warnings"]) == 1
        assert case["expected_workspace"] in report["case_reference_warnings"][0]
        by_id = {row["claim_id"]: row for row in rows}
        expected_findings = [
            f"[{cid} | {sources[cid]} | row 2] {by_id[cid]['text']}" for cid in case["expected_findings_order"]
        ]
        assert report["findings"]["observations"] == expected_findings
        body = text_response.text
        offsets = [body.index(finding) for finding in expected_findings]
        assert offsets == sorted(offsets)
        for ref, citations in expected_citations.items():
            refs = "".join(f" [{cite['claim_id']} | {cite['source_file_id']} | row 2]" for cite in citations)
            assert f"  Source reference: {ref}{refs}" in body.splitlines()
        return
    assert report["external_source_references"] == ["CASE-999"]
    assert report["external_source_citations"] == {"CASE-999": [
        dict(claim_id="CL-9303", source_file_id=sources["CL-9303"], source_ref="row 2")
    ]}
    assert len(report["case_reference_warnings"]) == 1 and "CASE-801" in report["case_reference_warnings"][0]
    leads = report["investigation_leads"]
    completion = [lead for lead in leads if lead["entity_label"] == "Event completion"]
    assert [lead["claim_ids"] for lead in completion] == [["CL-9302"]]
    if case["objective"] == "chronology":
        first_group = next(lead for lead in leads if lead["claim_ids"] == ["CL-9202", "CL-9203"])
        assert first_group["priority"] == completion[0]["priority"] == "high"
    else:
        record = next(lead for lead in leads if lead["entity_label"] == "Record unavailable")
        assert record["claim_ids"] == ["CL-9211"] and record["feasibility"] == "limited"
        assert leads.index(record) < leads.index(completion[0])

    body = text_response.text
    assert f"Source reference: CASE-999 [CL-9303 | {sources['CL-9303']} | row 2]" in body
    assert "Source described in artifact: signed inventory ledger" in body
    assert body.index("parcel ZZ-41 was missing") < body.index("Routine maintenance was logged")
    for row in rows:
        assert f"{row['claim_id']} | {sources[row['claim_id']]} | row 2" in body


def test_structured_time_window_uses_literal_start_through_publication(client, admin_headers, monkeypatch):
    import time

    from app import llm

    async def classified(*args, **kwargs):
        return dict(claim_type="statement", when="2026-05-11T17:00", entities=[
            dict(type="person", value="Invented Person"), dict(type="person", value="visitor"),
        ])

    monkeypatch.setattr(llm, "chat_json", classified)
    response = client.post("/cases", json={"name": "Structured source windows"}, headers=admin_headers)
    assert response.status_code == 201
    base = "/cases/" + response.json()["case_id"]
    windows = [c for c in CONTEXT_CASES if c["format"] in {"csv", "xlsx"} and c["expected"].get("time_range")]
    for case in windows:
        content, _ = artifact(case)
        upload = client.post(base + "/evidence", files={"upload": ("source." + case["format"], content)},
                             headers=admin_headers)
        assert upload.status_code == 201
    for text in ("The visitor entered the annex.", "The visitor did not enter the annex."):
        upload = client.post(base + "/evidence", files={"upload": ("visitor.csv", f"statement\n{text}\n")},
                             headers=admin_headers)
        assert upload.status_code == 201

    launched = client.post(base + "/analyze", headers=admin_headers).json()
    for _ in range(100):
        state = client.get(base + "/analysis/status", params={"run_id": launched["run_id"]},
                           headers=admin_headers).json()
        if state["completed_at"]:
            break
        time.sleep(.03)

    assert state["status"] == "completed", state
    response = client.get(base + "/report/download", params={"format": "json"}, headers=admin_headers)
    assert response.status_code == 200, response.text
    report = response.json()
    assert len(report["all_claims"]) == len(windows) + 2
    assert not any(entity.startswith("PERSON-") for claim in report["all_claims"] for entity in claim["entities"])
    assert not report["contradictions_survived"]
    assert all(claim["when"] is None for claim in report["all_claims"] if "visitor" in claim["text"])
    for case in windows:
        window = case["expected"]["time_range"]
        claim = next(claim for claim in report["all_claims"] if case["text"] in claim["text"])
        assert claim["when"] == claim["context"]["event_time"] == window["start"]
        assert claim["context"]["source_excerpt"] == case["text"]
        assert "pypdf" not in claim["context"]["source_excerpt_basis"]
        events = [event for event in report["timeline"] if event["claim_id"] == claim["claim_id"]]
        assert [(e["when"], e["context"]["time_range_boundary"]) for e in events] == [
            (window["start"], "start"), (window["end"], "end")]
