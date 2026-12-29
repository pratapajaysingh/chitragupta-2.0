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
    clocks = list(_CLOCK.finditer(text))
    base = {"speaker": speaker_of(claim.get("source_ref")), "text": text}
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


def event_label(event: dict) -> str:
    tags = []
    if event.get("event_status") == "scheduled":
        tags.append("[SCHEDULED - not confirmed as completed]")
    if event.get("part"):
        tags.append(f"[time {event['part']} in this sentence]")
    if event.get("speaker"):
        tags.append(f"{event['speaker']}:")
    return " ".join(tags + [event["text"]])
