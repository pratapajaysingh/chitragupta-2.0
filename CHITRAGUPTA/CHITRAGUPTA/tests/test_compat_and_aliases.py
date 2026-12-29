from app.agents.compat import compatible_reason, location_hierarchy
from app.agents.entity_resolve import resolve_aliases, source_phrase

AREAS = {"text": "The main sales counter and the stockroom are separate areas inside Lotus Pharmacy."}


def claim(text):
    return {"text": text}


def test_stockroom_then_in_pharmacy_until_is_compatible():
    h = location_hierarchy([AREAS])
    entered = claim("I entered the stockroom at 19:16.")
    stayed = claim("I remained inside Lotus Pharmacy near the sales counter until 19:30.")
    assert compatible_reason(entered, stayed, h)
    # Outside the building, after the end time, or with a known start: not dismissed.
    assert not compatible_reason(claim("I was at Connaught Place at 19:16."), stayed, h)
    assert not compatible_reason(claim("I entered the stockroom at 19:45."), stayed, h)
    assert not compatible_reason(entered, claim("I was inside Lotus Pharmacy from 19:00 until 19:30."), h)


def test_identifier_and_phrases():
    meta = {k: {"label": v, "type": t} for k, v, t in [
        ("a", "B-17", "device"), ("b", "badge B-17", "device"), ("c", "door B-17", "device"),
        ("d", "sales count", "place")]}
    aliases, dropped = resolve_aliases({k: meta[k] for k in "abd"}, [])
    assert aliases == {"a": "b"} and dropped == {"d"}
    assert resolve_aliases({k: meta[k] for k in "bc"}, [])[0] == {}
    assert source_phrase("sales count", "crossed the sales counter area") == "sales counter"
