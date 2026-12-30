"""Turn claims into timeline events without adding anything the source does not say."""

from __future__ import annotations

import re
from datetime import date
from ..claim_semantics import recording_time_match, speaker_of

_CLOCK = re.compile(r"\b(?:[01]?\d|2[0-3]):[0-5]\d\b")
_SCHEDULED = re.compile(r"\b(?:schedul\w*|planned|due|expected)\b", re.I)


_DATE = r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)"
_DATE_BEFORE = re.compile(
    rf"(?P<date>{_DATE})(?:T|\s+(?:at\s+)?(?:(?:about|around|approximately)\s+)?)$",
    re.IGNORECASE,
)
_DATE_AFTER = re.compile(rf"^\s+(?:on\s+)?(?P<date>{_DATE})", re.IGNORECASE)
_CLOCK_VALUE = (
    r"(?<!\d)(?P<clock>(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:[.,]\d+)?)?)"
    r"(?![\d:])(?P<zone>Z|[+-]\d{2}:?\d{2})?"
)
_PDF_CLOCK = re.compile(_CLOCK_VALUE)
_WINDOW_OPEN = re.compile(
    r"\b(?P<kind>between|from|entre|desde|de)\s+(?:(?:about|approximately|around|aproximadamente|environ)\s+)?$",
    re.I,
)
_WINDOW_JOIN = {
    "between": re.compile(r"\s+and\s+(?:(?:about|approximately|around)\s+)?", re.I),
    "from": re.compile(r"\s*(?:\bto\b|[-–])\s*(?:(?:about|approximately|around)\s+)?", re.I),
    "entre": re.compile(r"\s+(?:y|et)\s+(?:(?:aproximadamente|environ)\s+)?", re.I),
    "desde": re.compile(r"\s+hasta\s+(?:aproximadamente\s+)?", re.I),
    "de": re.compile(r"\s+à\s+(?:environ\s+)?", re.I),
}


def _clock_value(text, clock):
    before = _DATE_BEFORE.search(text[:clock.start()])
    after = _DATE_AFTER.match(text[clock.end():])
    dates = {match["date"] for match in (before, after) if match is not None}
    if len(dates) != 1:
        return clock.group()
    try:
        day = date.fromisoformat(dates.pop())
    except ValueError:
        return clock.group()
    hour, _, rest = clock["clock"].partition(":")
    return f"{day.isoformat()}T{int(hour):02d}:{rest}{clock['zone'] or ''}"


def source_time(text):
    """Return the first literal source clock, preserving a locally attached date."""
    recorded = recording_time_match(text)
    clock = next((match for match in _PDF_CLOCK.finditer(text)
                  if not recorded or match.span() != recorded.span("clock")), None)
    return _clock_value(text, clock) if clock else None


def source_time_range(text):
    """Keep explicit clock endpoints as written, without assigning a day or duration."""
    recorded = recording_time_match(text)
    clocks = [clock for clock in _PDF_CLOCK.finditer(text)
              if not recorded or clock.span() != recorded.span("clock")]
    if len(clocks) != 2:
        return None
    start, end = clocks
    cue = _WINDOW_OPEN.search(text[:start.start()])
    if not cue or not _WINDOW_JOIN[cue["kind"].lower()].fullmatch(text[start.end():end.start()]):
        return None
    # A trailing date, zone, or meridiem can scope one or both endpoints. Keep
    # clock-only windows here and allow the source text to retain other forms.
    if any(clock["zone"] or _DATE_AFTER.match(text[clock.end():])
           or re.match(r"\s*(?:a\.?m\.?|p\.?m\.?)\b", text[clock.end():], re.I)
           for clock in clocks):
        return None
    return {"start": start.group(), "end": end.group(), "expression": text[cue.start():end.end()]}


def expand_events(claim: dict) -> list[dict]:
    """One event per clock time in a claim; each keeps the claim's full source text."""
    text = " ".join(str(claim.get("text") or "").split())
    when = claim.get("when")
    if not when or not text:
        return []
    # Structured rows have a recording time separate from times quoted in the statement.
    recorded = recording_time_match(text)
    base = {"speaker": speaker_of(claim.get("source_ref")), "text": text,
            "source_ref": claim.get("source_ref")}
    # A full date-time already names its own instant; do not replace it.
    pdf = str(claim.get("source_ref") or "").startswith("page ")
    clock_format = _PDF_CLOCK if pdf else _CLOCK
    clocks = [m for m in clock_format.finditer(text) if not recorded or m.span() != recorded.span("clock")]
    if recorded and not clocks and when == recorded["clock"]:
        return []
    if not clocks or (not pdf and not _CLOCK.fullmatch(str(when))):
        return [dict(base, when=when, event_status="recorded", part="")]
    window = source_time_range(text) if pdf else None
    events, previous_end = [], 0
    for number, clock in enumerate(clocks, start=1):
        lead = text[previous_end:clock.start()]
        previous_end = clock.end()
        events.append(dict(
            base, when=_clock_value(text, clock) if pdf else clock.group(),
            event_status="scheduled" if _SCHEDULED.search(lead) else "recorded",
            part=f"{number} of {len(clocks)}" if len(clocks) > 1 else "",
        ))
        if window:
            events[-1].update(time_range=window, time_range_boundary="start" if number == 1 else "end",
                              event_status=events[0]["event_status"])
    return events


def approximate(event: dict) -> bool:
    clock = re.search(r"(?:[01]?\d|2[0-3]):[0-5]\d", str(event.get("when")))
    if not clock:
        return False
    hour, minute = clock.group().split(":")
    source_clock = f"{int(hour)}:{minute}"
    if int(hour) < 10:
        source_clock = "0?" + source_clock
    return bool(re.search(r"\b(?:about|approximately|around|roughly|circa|lagbhag|kareeb|करीब|लगभग|approx\.?|aproximadamente|environ)\s+"
                          + source_clock + r"\b", event["text"], re.I))


def event_label(event: dict) -> str:
    tags = []
    text = event["text"]
    context = event.get("context") or event
    boundary = context.get("time_range_boundary")
    text = re.sub(r"^.*?\|\s*[^|]*\|\s*\d{1,2}\s+\w+\s+\d{4}\s+(?=On\s+\d)", "", text)
    clocks = list(_CLOCK.finditer(text))
    if not boundary and len(clocks) == 2 and event.get("part"):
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
    if boundary:
        tags.append(f"[Reported time window {boundary}]")
    elif event.get("part") and text == event["text"]:
        tags.append(f"[time {event['part']} in this sentence]")
    if event.get("speaker") and not text.startswith(event["speaker"] + " states:"):
        tags.append(f"{event['speaker']}:")
    return " ".join(tags + [text])
