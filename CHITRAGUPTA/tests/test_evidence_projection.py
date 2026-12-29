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
