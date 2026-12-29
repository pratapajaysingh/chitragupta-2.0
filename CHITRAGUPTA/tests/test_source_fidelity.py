"""PDF evidence must not be shown as something it is not."""
import asyncio
import io

from app.agents.claims_builder import _without_invented_zone
from app.agents.contradiction import _qualify_times
from app.agents.entity_resolve import object_links
from app.routers.agent_router import _display_time, _format_lead


def test_no_timezone_is_assumed():
    assert _display_time("19:10") == "19:10 (timezone unknown)"
    assert _display_time("2026-04-18T19:10:00+05:30") == "2026-04-18 13:40:00 UTC"
    assert _without_invented_zone("2026-04-18T19:10:00Z", "at 19:10") == "2026-04-18T19:10:00"
    assert _without_invented_zone("2026-04-18T19:10:00Z", "at 19:10 UTC").endswith("Z")


def test_approximate_time_gap():
    a = "At approximately 19:18 I saw him leave carrying a blue cooler."
    b = "I left at 19:20 without any cooler."
    assert "carried vs. no cooler" in _qualify_times(a, b, "x")
    assert _qualify_times("At about 19:18 he left.", "He left at 19:20.", "x") is None
    assert _qualify_times("At about 19:18 he left.", "He left at 19:50.", "x") == "x"


def test_cooler_linking():
    meta = {"D-c": {"type": "device", "label": "cooler"},
            "D-l": {"type": "device", "label": "blue insulin cooler LC-42"}}
    claim = lambda key, text: {"entities": [key], "text": text, "source_file_id": "EV-1"}
    named = claim("D-l", "one cooler marked LC-42")
    assert object_links(meta, [named, claim("D-c", "the cooler was missing")]) == [("D-c", "D-l", True)]
    assert object_links(meta, [named, claim("D-c", "carrying a cooler")]) == [("D-c", "D-l", False)]


def test_lead_is_readable():
    text = "\n".join(_format_lead({"entity_label": "A", "suggestion": "Next: check."}))
    assert "{" not in text and "Next: check." in text


def test_pdf_statement_and_badge_split(monkeypatch):
    import pypdf
    from app.agents import extractor

    page = ("Incident record\n"
            "The access log records badge B-17, assigned to employee Arjun Rao, opening the door at 19:16.\n"
            "Statement A - Cashier Meera Shah\n"
            "Meera Shah states: I saw Arjun Rao leave at 19:18. He left through the front door at 19:21.\n"
            "Separate object records\n"
            "A red box remained on the counter.")

    class Reader:
        def __init__(self, _):
            self.pages = [type("P", (), {"extract_text": lambda self: page})()]

    monkeypatch.setattr(pypdf, "PdfReader", Reader)
    out = asyncio.run(extractor._extract_pdf(b"", "EV-1"))
    refs = {e.text: e.source_ref for e in out}
    assert "Badge B-17 is assigned to employee Arjun Rao." in refs
    use = next(t for t in refs if refs[t].endswith("badge use"))
    assert "Arjun" not in use and "opening the door" in use
    assert ", statement" in next(r for t, r in refs.items() if t.startswith("He left"))
    assert ", statement" not in next(r for t, r in refs.items() if "red box" in t)


def test_pdf_speaker_does_not_leak_into_following_narrative(monkeypatch):
    import pypdf
    from app.agents import extractor

    page = ("Omar Khan states: At 09:29 I saw a person carry a box.\n"
            "I could not identify the person.\n"
            "At 09:32, Maya found cabinet R4 open and SB-62 missing.\n"
            "The report does not identify the silver box as SB-62.")

    class Reader:
        def __init__(self, _):
            self.pages = [type("P", (), {"extract_text": lambda self: page})()]

    monkeypatch.setattr(pypdf, "PdfReader", Reader)
    out = asyncio.run(extractor._extract_pdf(b"", "EV-1"))
    by_text = {e.text: e.source_ref for e in out}
    assert ", speaker Omar Khan" in by_text["I could not identify the person."]
    assert ", speaker " not in by_text["At 09:32, Maya found cabinet R4 open and SB-62 missing."]
    assert ", statement" not in by_text["The report does not identify the silver box as SB-62."]
