from app.agents.network import _restore_mentions, _build_graph
from app.agents.timeline import expand_events, event_label
from app.agents.compat import compatible_reason


def test_unverified_object_cannot_silently_merge():
    claims = [
        dict(claim_id="A", text="A yellow canvas bag marked ZT-82 was logged.", entities=[]),
        dict(claim_id="B", text="No record identifies the yellow bag seen by Lin as ZT-82.", entities=[])]
    entities = []
    _restore_mentions(claims, entities)
    x, y = [e["key"] for e in entities]
    decision = dict(entity_a=x, entity_b=y, canonical_entity=x, decision="same")
    nodes, edges, aliases = _build_graph(claims, entities, [decision])
    assert set(nodes) == {x, y}
    assert not aliases
    assert all(e["source"] in nodes and e["target"] in nodes for e in edges)


def test_dispatch_has_two_distinct_labels():
    claim = dict(text="A manifest created at 06:30 schedules delivery at 08:00.", when="06:30")
    first, second = expand_events(claim)
    assert "08:00" not in event_label(first)
    assert "06:30" not in event_label(second)
    assert second["event_status"] == "scheduled"


def test_compatible_scope():
    for a, b in [
        ("I cannot confirm the label.", "I saw Ira without a bag at 16:11."),
        ("I stayed in the terminal until 18:00.", "I passed the lobby at 17:55."),
        ("We logged the bag at 10:10.", "It was missing at 10:20.")]:
        assert compatible_reason({"text": a}, {"text": b}, {})
    assert not compatible_reason({"text": "I stayed inside until 18:00."},
                                 {"text": "I exited the terminal at 17:55."}, {})
