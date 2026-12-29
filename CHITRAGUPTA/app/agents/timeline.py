"""Turn claims into timeline events without adding anything the source does not say."""

from __future__ import annotations

import re

_CLOCK = re.compile(r"\b(?:[01]?\d|2[0-3]):[0-5]\d\b")
_SCHEDULED = re.compile(r"\b(?:schedul\w*|planned|due|expected)\b", re.I)


def speaker_of(source_ref: str | None) -> str:
    found = re.search(r", speaker ([^,]+)", str(source_ref or ""))
    return found.group(1) if found else ""


def expand_events(claim: dict) -> list[dict]:
    """One event per clock time in a claim; each keeps the claim's full source text."""
    text = " ".join(str(claim.get("text") or "").split())
    when = claim.get("when")
    if not when or not text:
        return []
    # Structured rows have a recording time separate from times quoted in the statement.
    recorded = re.search(r"(?:^|\|)\s*recorded_at:\s*(\d{1,2}:\d{2})\s*(?:\||$)", text, re.I)
    clocks = [m for m in _CLOCK.finditer(text) if not recorded or m.span() != recorded.span(1)]
    base = {"speaker": speaker_of(claim.get("source_ref")), "text": text,
            "source_ref": claim.get("source_ref")}
    # A full date-time already names its own instant; do not replace it.
    if not clocks or not _CLOCK.fullmatch(str(when)):
        return [dict(base, when=when, event_status="recorded", part="")]
    events, previous_end = [], 0
    for number, clock in enumerate(clocks, start=1):
        lead = text[previous_end:clock.start()]
        previous_end = clock.end()
        events.append(dict(
            base, when=clock.group(),
            event_status="scheduled" if _SCHEDULED.search(lead) else "recorded",
            part=f"{number} of {len(clocks)}" if len(clocks) > 1 else "",
        ))
    return events


def approximate(event: dict) -> bool:
    return bool(re.search(r"\b(?:about|approximately|around|roughly|circa|lagbhag|kareeb|करीब|लगभग|approx\.?)\s+" +
                          re.escape(str(event.get("when"))) + r"\b", event["text"], re.I))


def event_label(event: dict) -> str:
    tags = []
    text = event["text"]
    text = re.sub(r"^.*?\|\s*[^|]*\|\s*\d{1,2}\s+\w+\s+\d{4}\s+(?=On\s+\d)", "", text)
    clocks = list(_CLOCK.finditer(text))
    if len(clocks) == 2 and event.get("part"):
        first = event["part"].startswith("1 ")
        if (re.search(r"\b(?:between|from)\s+(?:approximately\s+|about\s+)?$", text[:clocks[0].start()], re.I)
                and re.fullmatch(r"\s*(?:and|to|[-])\s*", text[clocks[0].end():clocks[1].start()], re.I)):
            boundary = "start" if first else "end"
            return f"Reported time window {boundary} ({event['when']}) - " + text[clocks[1].end():].lstrip(", ")
        badge = re.search(r"\b(?:badge|card|pass|token)\s+[\w-]+", text, re.I)
        if badge and re.search(r"\bexit\b", text, re.I):
            return (text[badge.start():clocks[0].end()] if first else
                    f"{badge[0]} · exit registered at {clocks[1][0]}")
        if _SCHEDULED.search(text) and re.search(r"\b(?:created|prepared|issued)\b", text, re.I):
            split = _SCHEDULED.search(text, clocks[0].end())
            if split:
                if first:
                    context = re.sub(r"\s+(?:at|by|for)\s*$", "", text[:clocks[1].start()], flags=re.I)
                    return context.rstrip()
                text = text[split.end():].strip()
    if event.get("event_status") == "scheduled":
        tags.append("[SCHEDULED - not confirmed as completed]")
    if event.get("part") and text == event["text"]:
        tags.append(f"[time {event['part']} in this sentence]")
    if event.get("speaker") and not text.startswith(event["speaker"] + " states:"):
        tags.append(f"{event['speaker']}:")
    return " ".join(tags + [text])
