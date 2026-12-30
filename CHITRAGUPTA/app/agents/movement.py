"""Shared vocabulary for interpreting conservative action clauses."""

import re

HINDI_PICKUP = r"(?:उठाई|उठाया|लिया|ली)"
DEPARTURE = r"(?:leave|left|exit|exited|departed from)"
PRESENCE = r"(?:was|remained|stayed) (?:inside|in|at)"
MOVEMENT = (
    rf"(?:{DEPARTURE}|enter|entered|arrived at|pass|passed|walked? past|"
    r"walked into|went into|came out of|come out of)"
)


_NONASSERTION = re.compile(
    r"\b(?:if|unless|whether|rumou?r|hypothetical)\b"
    r"|\b(?:deny|denies|denied|disput(?:e|es|ed))\s+(?:that|the (?:claim|assertion))\b"
    r"|(?<!\S)(?:अगर|यदि|agar|yadi)(?!\S)", re.I,
)


def uncertain_assertion(text):
    """Recognize statements that put an action inside a question, condition or denial."""
    return "?" in text or bool(_NONASSERTION.search(text))
