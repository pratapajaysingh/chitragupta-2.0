"""Synthetic projection and rule checks across domains, with no provider calls."""
import pytest

from app.agents.contradiction import _detect_conflicts
from app.agents.network import _build_events, _build_graph
from app.agents.report import _render_report_dict
from app.agents.timeline import source_time
from app.claim_semantics import extraction_context


SCENARIOS = [
    ("finance", "account", "Account 772",
     ["TXN-882 sent 1700 INR to Account 772.", "TXN-883 sent 1900 INR to Account 772."], "transaction"),
    ("cyber reconstruction", "device", "gateway G-12",
     ["Gateway G-12 was offline at 12:00.", "Gateway G-12 was online at 12:25."], "document_text"),
    ("operations", "device", "Pump E-15",
     ["Pump E-15 was scheduled for servicing at 08:00.", "Pump E-15 was running at 08:00."], "document_text"),
    ("workplace", "person", "Sam Ortiz",
     ["I did not see Sam Ortiz enter at 11:10.", "I saw Sam Ortiz enter at 11:10."], "statement"),
    ("multilingual", "person", "नीरा",
     ["नीरा लगभग 07:20 बजे पहुँची।", "Neera's arrival was not independently confirmed."], "statement"),
    ("repeated sightings", "place", "East depot",
     ["I saw a person near East depot at 09:15.", "I saw a person near East depot at 09:30."], "statement"),
    ("unknown date", "device", "Probe R-17",
     ["Probe R-17 was in service around 06:15.", "The record does not identify the date."], "document_text"),
    ("compatible locations", "person", "Jo Silva",
     ["Jo Silva headed toward the north office at 08:00.", "I saw Jo Silva in the north office at 08:05."], "statement"),
]


@pytest.mark.parametrize("domain,kind,label,texts,claim_type", SCENARIOS, ids=[row[0] for row in SCENARIOS])
def test_generalized_views_preserve_constraints(domain, kind, label, texts, claim_type):
    prefix = "ACC" if kind == "account" else kind.upper()
    key = prefix + "-" + label.casefold().replace(" ", "-")
    claims = []
    for index, text in enumerate(texts, start=1):
        ref = f"page 1, chars 0-{len(text)}"
        file = f"EV-{index:04d}"
        when = source_time(text)
        claims.append(dict(claim_id=f"CL-{index:04d}", text=text, claim_type=claim_type, when=when,
                           source_file_id=file, source_ref=ref, entities=[key] if label.casefold() in text.casefold() else [],
                           context=extraction_context(text, ref, file, when, text)))
    nodes, edges, aliases = _build_graph(claims, [dict(key=key, name=label, entity_type=kind)])
    graph_events = _build_events(claims, nodes, aliases)
    data = dict(claims=claims, evidence=[], entities=nodes, flags_survived=[], flags_pending=[], flags_explained=[])
    output = _render_report_dict("CASE-001", {}, data, {"events": graph_events}, "2026-12-30")
    ids = {claim["claim_id"] for claim in claims}
    assert not _detect_conflicts(claims, 15)
    for edge in edges:
        assert edge["source"] in nodes and edge["target"] in nodes
        assert set(edge["claims"]) <= ids
    for raw, projected in zip(claims, output["all_claims"], strict=True):
        assert projected["context"]["source_excerpt"] == raw["text"]
        assert projected["context"]["supplied_artifact_id"] == raw["source_file_id"]
    if domain == "operations":
        assert [row["event_status"] for row in output["timeline"]] == ["scheduled", "recorded"]
    if domain == "unknown date":
        assert output["timeline"][0]["when"] == "06:15" and output["timeline"][0]["approximate"]


@pytest.mark.parametrize("name,place,clock,reverse", [
    ("Elena Reyes", "north gate", "08:35", False),
    ("Hugo Barreto", "south dock", "17:04", True),
    ("Mira Han", "east lobby", "12:12", False),
])
def test_named_departure_conflict_survives_scope_preserving_changes(name, place, clock, reverse):
    person = "PERSON-" + name.lower().replace(" ", "-")
    location = "PLACE-" + place.replace(" ", "-")
    base = dict(when=clock, entities=[person, location], claim_type="statement")
    a = dict(base, claim_id="A", text=f"{name} left the {place} at {clock}.")
    b = dict(base, claim_id="B", text=f"{name} did not leave the {place} at {clock}.")
    ordered = [b, a] if reverse else [a, b]
    assert [row["conflict_type"] for row in _detect_conflicts(ordered, 15)] == ["departure"]
    changed = dict(b, text=f"{name} left the {place} at {clock}.")
    assert _detect_conflicts([a, changed], 15) == []
