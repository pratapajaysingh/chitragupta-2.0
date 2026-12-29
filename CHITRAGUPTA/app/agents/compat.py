"""Deterministic checks that two claims can both be true (location hierarchy and time)."""

from __future__ import annotations

import re

_NEGATION = re.compile(r"\b(?:not|never|no|nobody|without|cannot)\b|n't\b", re.I)
_CLOCK = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
# Words that show the claim is about an object or action, not only where someone was.
_ACTION = re.compile(r"\b(?:carry|carried|carrying|took|take|holding|removed|opened|cooler|container|left|leave|exit\w*)\b", re.I)


def _clean(name: str) -> str:
    return re.sub(r"^(?:the|a|an)\s+", "", " ".join(name.lower().split()))


def location_hierarchy(claims: list[dict]) -> dict[str, str]:
    """Return {inner place: containing place}, using only statements in the evidence."""
    parents: dict[str, str] = {}
    name = r"(?:[Tt]he )?([\w' -]+?)"
    building = r"([A-Z][\w']*(?: [A-Z][\w']*)*)"
    for claim in claims:
        text = str(claim.get("text") or "")
        for m in re.finditer(rf"{name} and {name} are (?:separate )?(?:areas|rooms|parts|sections) (?:inside|within|of|in) {building}", text):
            parents[_clean(m.group(1))] = parents[_clean(m.group(2))] = _clean(m.group(3))
        for m in re.finditer(rf"{name} is (?:located )?(?:inside|within|part of) {building}", text):
            parents[_clean(m.group(1))] = _clean(m.group(2))
    return parents


def _places(text: str, hierarchy: dict[str, str]) -> set[str]:
    text = text.lower()
    known = set(hierarchy) | set(hierarchy.values())
    # "stockroom" alone also refers to "pharmacy stockroom" and similar.
    return {p for p in known if re.search(rf"\b{re.escape(p)}\b", text)}


def _within(inner: str, outer: str, hierarchy: dict[str, str]) -> bool:
    seen = set()
    while inner not in seen:
        if inner == outer:
            return True
        seen.add(inner)
        inner = hierarchy.get(inner, inner)
    return False


def _times(claim: dict) -> list[int]:
    return [int(h) * 60 + int(m) for h, m in _CLOCK.findall(str(claim.get("text") or ""))]


def compatible_reason(a: dict, b: dict, hierarchy: dict[str, str], same_time: bool = False) -> str | None:
    """Why both claims can be true, or None when this check cannot tell.

    same_time=True is for the rule-based place checks, where nested places are enough.
    """
    for first, second in ((a, b), (b, a)):
        until_text, other_text = str(first.get("text") or ""), str(second.get("text") or "")
        if re.search(r"\b(?:cannot|could not|unable to|did not) (?:confirm|read|identify|verify)\b[^.;]*\b(?:label|serial|marking|identity)\b", until_text, re.I) and not _times(first):
            if re.search(r"\b(?:without|carrying|holding|carried)\b", other_text, re.I):
                return "Unconfirmed identification does not establish possession at the other observation time."
        if re.search(r"\b(?:remained|stayed) (?:inside|in)\b.*\buntil\b", until_text, re.I) and re.search(
                r"\b(?:pass(?:ed|ing)?|walk(?:ed|ing)? past)\s+(?:the )?(?:reception|lobby|desk|counter|foyer)\b", other_text, re.I
        ) and not re.search(r"\b(?:exited|left|outside|departed)\b", other_text, re.I):
            return "Passing an interior checkpoint does not establish departure from the building."
        if re.search(r"\b(?:recorded|logged|listed)\b", until_text, re.I) and re.search(
                r"\b(?:missing|carried|carrying|with that)\b", other_text, re.I):
            earlier, later = _times(first), _times(second)
            if len(earlier) == len(later) == 1 and earlier[0] < later[0] and not re.search(
                    r"\b(?:until|throughout|remained|never)\b", until_text, re.I):
                return "The inventory record establishes a single observation. The later observation can coexist with it."
        if _NEGATION.search(until_text):
            continue
        state = re.search(r"\b(?:remained|stayed|was|were)\b[^.;]*?\b(?:inside|in|at)\b[^.;]*?\buntil\b", until_text, re.I)
        if not state or re.search(r"\b(?:from|since|between|throughout)\b", until_text, re.I):
            continue
        end, others = _times(first), _times(second)
        outer = _places(state.group(), hierarchy)
        inner = _places(other_text, hierarchy)
        # An exit from the containing place itself can still conflict.
        leaves_outer = any(re.search(rf"\b(?:left|leave|exit\w*)\s+(?:the\s+)?{re.escape(p)}", other_text, re.I)
                           for p in outer)
        if (len(end) == 1 and others and max(others) <= end[0] and not leaves_outer
                and not _NEGATION.search(other_text)
                and any(_within(i, o, hierarchy) for i in inner for o in outer)):
            return ("Compatible: the 'until' claim gives no start time, and the earlier event "
                    "is at a place inside the same location.")
    if same_time:
        ta, tb = str(a.get("text") or ""), str(b.get("text") or "")
        pa, pb = _places(ta, hierarchy), _places(tb, hierarchy)
        if (pa and pb and not any(_NEGATION.search(t) or _ACTION.search(t) for t in (ta, tb))
                and any(_within(x, y, hierarchy) or _within(y, x, hierarchy) for x in pa for y in pb)):
            return "Compatible: one location contains the other."
    return None
