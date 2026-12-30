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
_HINDI_WINDOW_JOIN = re.compile(r"\s*(?:बजे\s+)?से\s*(?:लगभग\s+)?")
_HINDI_WINDOW_END = re.compile(r"\s*(?:बजे\s+)?तक(?=\s|[।.!?,]|$)")
_WINDOW_DATE = rf"(?:{_DATE}|\d{{1,2}}[./-]\d{{1,2}}(?:[./-]\d{{2,4}})?)"
_WINDOW_DATE_PREFIX = re.compile(rf"\b(?:on\s+)?{_WINDOW_DATE}(?:T|\s+(?:at\s+)?)$", re.I)
_WINDOW_ZONE = (
    r"(?:(?:UTC|GMT)\b(?:\s*[+-]\s*\d{1,2}(?::?\d{2})?)?"
    r"|(?:[ECMP][SD]T|[EC]ET|[EC]EST|IST|JST|KST|[AN][A-Z]{1,3}T)\b"
    r"|[A-Z][A-Z_]+/[A-Z][A-Z_+-]+(?:/[A-Z][A-Z_+-]+)?\b"
    r"|Z\b|[+-]\d{2}:?\d{2}(?!\d))"
)
_WINDOW_CLOCK = re.compile(
    rf"{_CLOCK_VALUE}(?P<qualifier>\s*(?:(?P<meridiem>[ap]\.?\s*m\b\.?)|{_WINDOW_ZONE}))?",
    re.I,
)
_SPACED_DASH_CLOCK = re.compile(r"\s+-(?P<endpoint>(?:[01]?\d|2[0-3]):[0-5]\d)\b")
_WINDOW_SCOPE = re.compile(
    rf"^\s*(?:on\s+)?{_WINDOW_DATE}\b",
    re.I,
)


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
    if ambiguous_time_window(text):
        return None
    recorded = recording_time_match(text)
    clock = next((match for match in _PDF_CLOCK.finditer(text)
                  if not recorded or match.span() != recorded.span("clock")), None)
    return _clock_value(text, clock) if clock else None


def _window_start(text, start):
    prefix = text[:start.start()]
    start_date = _WINDOW_DATE_PREFIX.search(prefix)
    cue = _WINDOW_OPEN.search(prefix[:start_date.start()] if start_date else prefix)
    return cue, start_date


def _window_between(text, start, end):
    cue, start_date = _window_start(text, start)
    separator = text[start.end():end.start()]
    start_scope = _WINDOW_SCOPE.match(separator)
    end_date = _WINDOW_DATE_PREFIX.search(separator)
    separator = separator[start_scope.end() if start_scope else 0:end_date.start() if end_date else None]
    suffix = text[end.end():]
    end_scope = _WINDOW_SCOPE.match(suffix)
    hindi_end = _HINDI_WINDOW_END.match(suffix[end_scope.end():] if end_scope else suffix)
    if cue and _WINDOW_JOIN[cue["kind"].lower()].fullmatch(separator):
        expression = text[cue.start():end.end()]
    elif hindi_end and _HINDI_WINDOW_JOIN.fullmatch(separator):
        expression = text[start.start():end.end() + hindi_end.end()]
    else:
        return None
    # The clock-only representation cannot preserve endpoint or whole-range scope.
    scoped = any((start_date, end_date, start_scope, end_scope,
                  start["zone"], end["zone"], start["qualifier"], end["qualifier"]))
    return start, end, expression, scoped


def _window_clocks(text):
    recorded = recording_time_match(text)
    clocks = [clock for clock in _WINDOW_CLOCK.finditer(text)
              if not recorded or clock.span("clock") != recorded.span("clock")]
    endpoints = []
    for index, clock in enumerate(clocks):
        qualifier = clock["qualifier"] or ""
        dash = _SPACED_DASH_CLOCK.fullmatch(qualifier)
        if dash:
            cue, _ = _window_start(text, clock)
            next_clock = clocks[index + 1] if index + 1 < len(clocks) else None
            # A spaced dash can start a second endpoint. Keep it as an offset
            # when a following clock already completes the range.
            if cue and cue["kind"].lower() == "from" and (
                next_clock is None or _window_between(text, clock, next_clock) is None
            ):
                qualifier_start = clock.start("qualifier")
                endpoints.append(_WINDOW_CLOCK.match(text, clock.start(), qualifier_start))
                endpoints.append(_WINDOW_CLOCK.match(text, qualifier_start + dash.start("endpoint")))
                continue
        endpoints.append(clock)
    return endpoints


def _clock_windows(text, clocks):
    for start, end in zip(clocks, clocks[1:]):
        if window := _window_between(text, start, end):
            yield window


def mask_clock_meridiem_periods(text):
    """Mask nonterminal meridiem dots for sentence splitting, preserving offsets."""
    clocks = _window_clocks(text)
    range_starts = {start.start() for start, *_ in _clock_windows(text, clocks)}
    masked = list(text)
    for clock in clocks:
        if clock["meridiem"]:
            start, end = clock.span("meridiem")
            for index in range(start, end):
                if text[index] == "." and (index < end - 1 or clock.start() in range_starts):
                    masked[index] = " "
    return "".join(masked)


def ambiguous_time_window(text):
    return any(window[3] for window in _clock_windows(text, _window_clocks(text)))


def source_time_range(text):
    """Keep explicit clock endpoints as written, without assigning a day or duration."""
    clocks = _window_clocks(text)
    if len(clocks) != 2:
        return None
    window = _window_between(text, *clocks)
    if not window or window[3]:
        return None
    start, end, expression, _ = window
    return {"start": start.group(), "end": end.group(), "expression": expression}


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
    window = source_time_range(text)
    if str(claim.get("source_ref") or "").startswith(("row ", "sheet ")):
        context = claim.get("context") or {}
        if excerpt := context.get("source_excerpt"):
            text = " ".join(excerpt.split())
            recorded = None
            window = source_time_range(text)
    if ambiguous_time_window(text):
        return []
    clock_format = _PDF_CLOCK if pdf or window else _CLOCK
    clocks = [m for m in clock_format.finditer(text) if not recorded or m.span() != recorded.span("clock")]
    if recorded and not clocks and when == recorded["clock"]:
        return []
    if not clocks or (not pdf and not window and not _CLOCK.fullmatch(str(when))):
        return [dict(base, when=when, event_status="recorded", part="")]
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
