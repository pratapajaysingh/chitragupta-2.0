from app.agents import network
from app.agents.evidence_graph import dispute_overlay
from app.agents.findings import findings
from app.agents.timeline import approximate, expand_events, event_label


def test_unidentified_observers_are_scoped_to_their_claim():
    rows = [dict(claim_id=cid, source_file_id="F", source_ref="page 5, statement, speaker Lex Yu",
                 text="Lex Yu states: I saw a person in a blue coat carrying a parcel toward a white van near the loading bay.",
                 entities=["PERSON-lex-yu"]) for cid in ("X", "Y")]
    entities = [dict(key="PERSON-lex-yu", name="Lex Yu", entity_type="person")]
    network._restore_mentions(rows, entities)
    nodes, edges, _ = network._build_graph(rows, entities)
    assert sum(node["type"] == "unknown_person" for node in nodes.values()) == 2
    assert {"reported_carrying", "reported_moving_toward", "near", "wearing", "observed"} <= {e["relation"] for e in edges}
    assert all(e["source"] != "PERSON-lex-yu" for e in edges if e["relation"] == "reported_carrying")
    assert all(len(e["claims"]) == 1 for e in edges if e["source"].startswith("UNIDENTIFIED-"))


def test_conflicts_only_join_active_claims():
    events = [dict(id=cid, text="test", entities=[]) for cid in ("P", "Q", "R")]
    flags = [dict(claim_a="P", claim_b="Q", skeptic_verdict="survived"),
             dict(claim_a="Q", claim_b="R"), dict(claim_a="P", claim_b="missing"),
             dict(claim_a="P", claim_b="R", reviewer_decision="Dismissed")]
    overlay = dispute_overlay(events, flags, {})
    assert [e["conflict"] for e in overlay["edges"]] == [True, False]
    assert len(overlay["nodes"]) == 3


def test_context_and_approximation():
    claim = dict(claim_id="Z", text="I could not identify the driver.", source_file_id="F", source_ref="page 7")
    summary = findings({"all_claims": [claim]})
    assert summary["limitations"] == ["[Z | F | page 7] I could not identify the driver."]
    assert approximate(dict(when="18:00", text="Around 18:00, a van passed."))
    first, second = expand_events(dict(when="06:55", text="A manifest issued at 06:55 scheduled package BX-33 for delivery at 08:10."))
    assert "BX-33" in event_label(first) and "08:10" not in event_label(first)
    assert second["event_status"] == "scheduled"


def test_negation_does_not_create_positive_motion():
    entities = []
    rows = [dict(claim_id="A", text="The log does not show badge Z-81 opening the loading room.", entities=[])]
    network._restore_mentions(rows, entities)
    nodes, edges, _ = network._build_graph(rows, entities)
    assert len(nodes) == 2
    assert edges and all(e["evidence_level"] == "co_occurrence" for e in edges)


def test_reviewed_alias_preserves_object_limit():
    rows = [dict(claim_id="X", text="The blue travel box labeled XY-90 was listed.", entities=[]),
            dict(claim_id="Y", text="No record identifies the blue box seen by Lin as XY-90.", entities=[])]
    entities = []
    network._restore_mentions(rows, entities)
    decision = dict(entity_a="DEVICE-blue-travel-box", entity_b="DEVICE-blue-box",
                    canonical_entity="DEVICE-blue-travel-box", decision="same")
    nodes, edges, aliases = network._build_graph(rows, entities, [decision])
    assert aliases["DEVICE-blue-box"] == "DEVICE-blue-travel-box"
    assert len(nodes) == 2
    assert len(edges) == 1 and edges[0]["relation"] == "identity_unconfirmed"
    assert set(edges[0]["claims"]) == {"X", "Y"}

def test_action_scope_and_direction():
    meta = {"p": {"type": "person", "label": "Río"},
            "o": {"type": "device", "label": "satchel"},
            "l": {"type": "place", "label": "dock"}}
    def relation(text, target="o"):
        return network._infer_relation(text, "p", target, meta)
    assert relation("The satchel was carried by Río.") == "carried"
    assert relation("Río handed the satchel to Jo.") == "transferred"
    assert relation("Río left the dock carrying no satchel.", "l") == "movement"
    assert relation("Río left the dock carrying no satchel.") == "mentioned_together"
    assert relation("No entry was logged, but Río held a satchel.") == "carried"
    assert relation("Río never held a satchel.") == "mentioned_together"
    assert relation("Río noticed the satchel.") == "observed"
    assert relation("Río left. Jo carried a satchel.") == "mentioned_together"
    assert relation("Río might have carried the satchel.") == "mentioned_together"

def test_longest_location_excludes_prefix_but_keeps_separate_mention():
    entities = [dict(key="PLACE-west", name="West", entity_type="place"),
                dict(key="PLACE-west-hall", name="West Hall", entity_type="place")]
    rows = [dict(claim_id="A", text="She entered West Hall.", entities=[]),
            dict(claim_id="B", text="She left West Hall and arrived at West.", entities=[]),
            dict(claim_id="C", text="A badge opened the archive-room door.", entities=[])]
    network._restore_mentions(rows, entities)
    assert "PLACE-west" not in rows[0]["entities"]
    assert "PLACE-west-hall" in rows[0]["entities"]
    assert "PLACE-west" in rows[1]["entities"]
    assert "PLACE-archive" not in rows[2]["entities"]


def test_leads_group_shared_inquiries_and_prioritize_unresolved_state():
    from app.agents.findings import investigation_leads

    claims = [
        dict(claim_id="A", text="The equipment was missing.", source_file_id="F",
             when="09:00", entities=["equipment"]),
        dict(claim_id="B", text="The equipment was unaccounted for.", source_file_id="F",
             when="09:00", entities=["equipment"]),
        dict(claim_id="C", text="Maintenance was scheduled.", source_file_id="G",
             entities=["equipment"]),
        dict(claim_id="D", text="The equipment is blue.", source_file_id="G",
             entities=["equipment"], claim_count=200),
    ]
    flags = [dict(claim_a="A", claim_b="D", reviewer_decision="dismissed"),
             dict(claim_a="C", claim_b="absent")]
    grouped, completion = investigation_leads(claims, flags)
    assert grouped["claim_ids"] == ["A", "B"] and grouped["priority"] == "high"
    assert completion["claim_ids"] == ["C"]
    assert all(lead["evidence_request"].startswith("If available") for lead in (grouped, completion))


def test_leads_keep_credential_task_and_omit_reported_completion():
    from app.agents.findings import investigation_leads

    leads = investigation_leads([
        dict(claim_id="A", text="Badge ZZ-93 was used at 09:00.", source_ref="row 2"),
        dict(claim_id="B", text="The package is missing."),
        dict(claim_id="C", text="The inspection was scheduled for 09:00 and completed at 09:05."),
    ], [])
    assert {lead["entity_label"]: lead["claim_ids"] for lead in leads} == {
        "Credential use": ["A"], "Unknown transition": ["B"]}


def test_objective_changes_priority_without_hiding_material_gaps():
    from app.agents.findings import investigation_leads, rank_leads

    leads = investigation_leads([
        dict(claim_id="A", text="Badge ZZ-93 was used at 09:00."),
        dict(claim_id="B", text="The package could not be located. Footage was overwritten."),
    ], [])
    assert leads[0]["entity_label"] == "Unknown transition"
    assert leads[0]["feasibility"] == "limited"
    ranked = rank_leads(leads, "identity")
    assert ranked[0]["entity_label"] == "Credential use" and ranked[0]["priority"] == "high"
    assert ranked[1]["claim_ids"] == ["B"]
    assert leads[1]["priority"] == "medium"


def test_report_prioritizes_material_observations_and_preserves_source_references():
    from app.agents.findings import source_attribution
    from app.agents.report import _render_report_dict
    from app.claim_semantics import extraction_context

    texts = {
        "CL-0001": "The routine maintenance check was logged at 08:00.",
        "CL-0002": "According to the inventory ledger, parcel ZR-75 was missing at 10:00.",
        "CL-0003": "External case reference: CASE-999.",
        "CL-0004": "Workspace docket: CASE-801.",
    }
    claims = [
        dict(claim_id=cid, text=body, source_file_id="EV-0001", source_ref=f"page {i}",
             context=extraction_context(body, f"page {i}", "EV-0001", None))
        for i, (cid, body) in enumerate(texts.items(), start=1)
    ]
    data = dict(claims=claims, evidence=[], entities=[], flags_survived=[], flags_explained=[], flags_pending=[])
    report = _render_report_dict("CASE-001", {}, data, {}, "2026-12-30")
    assert report["external_source_references"] == ["CASE-999"]
    assert len(report["case_reference_warnings"]) == 1 and "CASE-801" in report["case_reference_warnings"][0]
    assert report["findings"]["observations"][0].startswith("[CL-0002 | EV-0001 | page 2]")
    row = next(c for c in report["all_claims"] if c["claim_id"] == "CL-0002")
    assert source_attribution(row) == "Source described in artifact: inventory ledger"


def test_dispute_caveat_and_resolution_survive_projections():
    from app.agents.findings import investigation_leads

    assessment = dict(classification="apparent_conflict", conditions="Both accounts describe the same occurrence.",
                      resolution="Consult the original shift log.")
    flag = dict(flag_id="FLAG-0001", claim_a="A", claim_b="B", assessment=assessment,
                description="Different reports of the operating state.")
    events = [dict(id=cid, text="test", entities=[]) for cid in ("A", "B")]
    result = dispute_overlay(events, [flag], {})
    assert result["edges"][0]["assessment"] == assessment
    claims = [dict(claim_id=cid, text="test") for cid in ("A", "B")]
    lead, = investigation_leads(claims, [flag])
    assert assessment["conditions"] in lead["questions"][0]
    assert assessment["resolution"] in lead["evidence_request"]


def test_completion_status_agrees_between_structured_and_legacy_leads():
    from app.agents.findings import investigation_leads

    for separator in (" and ", "; "):
        claim = dict(claim_id="A", text=f"The inspection was scheduled for 09:00{separator}completed at 09:05.")
        assert not findings({"all_claims": [claim]})["verification_tasks"]
        assert not investigation_leads([claim], [])
    claim = dict(claim_id="B", text="The inspection was scheduled for 09:00 but was not completed.")
    assert findings({"all_claims": [claim]})["verification_tasks"]
    assert investigation_leads([claim], [])
