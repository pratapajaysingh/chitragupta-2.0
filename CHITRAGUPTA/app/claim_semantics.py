"""Conservative, shared context for persisted claims and legacy projections.

Unknown fields stay unknown. Extraction confidence and file integrity never
establish factual truth.
"""
from copy import deepcopy
import re

_RECORDING_TIME = re.compile(
    r"(?:^|\|)\s*recorded_at:\s*(?P<value>(?:\d{4}-\d{2}-\d{2}[T ])?"
    r"(?P<clock>\d{1,2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?))\s*(?=\||$)", re.I,
)
_METADATA = re.compile(r"(?:case (?:id|reference|number)|document (?:title|type|version)|file (?:name|format)):\s*[^.!?]+[.]?", re.I)
_SOURCE_FIELDS = ("subject", "predicate", "object", "location", "temporal_expression")
_CATEGORIES = frozenset({"incident_assertion", "source_qualification", "document_metadata", "administrative", "context"})
_SOURCE_LEAD = r"\b(?:according to|según|selon|d['’]après|laut)\b"
_ATTRIBUTION = re.compile(
    rf"\b(?:{_SOURCE_LEAD}\s+(?P<before>[^,;:!?।]+?)"
    r"|(?P<after>[^,;:!?।]+?)\s+के अनुसार)\s*,",
    re.I,
)
_ATTRIBUTION_CUE = re.compile(rf"{_SOURCE_LEAD}|के अनुसार", re.I)
_ARTICLE = re.compile(r"^(?:the|a|an)\s+", re.I)
_SPEAKER_HEADING = re.compile(r"^[^:,.!?।]+\bstates:\s*", re.I)
_ROW_STATEMENT = re.compile(r"(?:(?:witness|speaker|recorded_at):\s*[^|]+\|\s*)*statement:\s*", re.I)
_OBSERVED = re.compile(
    r"^(?P<cue>I (?:(?:did not|could not|cannot|was unable to) (?:see|hear)|saw|heard)|"
    r"(?:no (?:pude )?)(?:ver|oír)|(?:no )?(?:vi|oí)|"
    r"je n['’]ai pas (?:pu (?:voir|entendre)|vu|entendu)|j['’]ai (?:vu|entendu)|"
    r"मैंने (?:(?:नहीं )?(?:देखा|सुना)|[^।.!?]+? (?:नहीं )?(?:देखा|सुना)(?=[।.!?]|$)))"
    r"(?:\s+|(?=[।.!?]|$))", re.I,
)
_NEGATIVE_OBSERVATION = re.compile(r"\b(?:not|cannot|unable|no|pas)\b|नहीं", re.I)
_HINDI_REPORTED_OBSERVATION = re.compile(
    r"^[\u0900-\u097F]+(?:\s+[\u0900-\u097F]+){0,3}\s+ने\s+"
    r"(?:[^।.!?]+?\s+)?(?P<cue>(?:नहीं\s+)?(?:देख[ाीे]|सुन[ाीे]))[।.!]?\s*$",
)
_OBSERVATION_TIME = re.compile(
    r"^(?:at |(?:from [^,;.!?]+? at ))(?:(?:about|around|approximately)\s+)?\d{1,2}:\d{2},\s*", re.I,
)
_AMBIGUOUS = re.compile(r"[;:?]|\b(?:if|but|unless|might|maybe|si|pero|mais)\b|अगर|लेकिन", re.I)
_QUALIFIER = re.compile(
    r"\b(?:approximately|roughly|about(?=\s+\d)|around(?=\s+\d)|possibly|perhaps|"
    r"aproximadamente|quizá|(?:environ|vers)(?=\s+\d)|peut-être|possible(?=\s+que))\b|लगभग|शायद", re.I,
)
_FIRST_PERSON = re.compile(r"\b(?:I|we|yo|je|nous)\b|\bj['’]|मैंने|हमने|(?<!\w)मैं", re.I)
_OBSERVATION_VERB = re.compile(
    r"\b(?:saw|see|observed|observe|noticed|notice|heard|hear|watched|vi|vio|oí|oyó|ver|oír|vu|entendu|voir|entendre)\b"
    r"|देख[ाीे]|सुन[ाीे]", re.I,
)
_NEGATED_OBSERVATION_PREFIX = re.compile(
    r"(?:\b(?:not|never|cannot|can['’]t|unable to|no|nunca|pas|jamais)\b|n['’]t\b|नहीं|न)"
    r"\s+(?:(?:pude|pudo|pu)\s+)?$", re.I,
)
_OBSERVATION_CAVEAT = re.compile(
    r",\s+(?:mais cela ne permet pas de savoir|but (?:that|this) (?:does not|cannot) (?:establish|show)|"
    r"pero eso no (?:permite saber|demuestra))\b", re.I,
)
_OBSERVATION_TYPES = {"firsthand_account", "reported_observation", "non_observation"}

SEMANTICS_INSTRUCTIONS = (
    'Optional "semantics" object: "category" (incident_assertion, source_qualification, document_metadata, '
    'administrative, context), and "subject", "predicate", "object", "location", '
    '"temporal_expression" as exact substrings or null. "qualifiers" is a list of exact substrings. '
    'Optional "observation": {"type":"firsthand_account|reported_observation|non_observation", '
    '"polarity":"affirmative|negative|unknown", "quote":"one complete observation clause copied exactly"}. '
    'Polarity describes the observation, and inability to observe does not negate the event. '
    'Use a single explicit assertion. An intransitive predicate may have no object. Leave ambiguous roles, absent sources '
    'and unsupported interpretations null.'
)


def source_semantics(candidate, text, excerpt=None):
    """Accept only evidence spans, retaining provenance and factual status separately."""
    if not isinstance(candidate, dict):
        return {}
    result = {}
    for field in _SOURCE_FIELDS:
        value = candidate.get(field)
        if isinstance(value, str) and value.strip() and value in text and (excerpt is None or value in excerpt):
            result[field] = value
    qualifiers = candidate.get("qualifiers")
    if isinstance(qualifiers, list):
        result["qualifiers"] = list(dict.fromkeys(
            value for value in qualifiers if isinstance(value, str) and value.strip()
            and value in text and (excerpt is None or value in excerpt)))
    category = candidate.get("category")
    if (isinstance(category, str) and category in _CATEGORIES
            and (category != "incident_assertion" or (
                "subject" in result and "predicate" in result
                and (candidate.get("object") is None or "object" in result)))):
        result["category"] = category
    observation = candidate.get("observation")
    if isinstance(observation, dict):
        kind, polarity, quote = (observation.get(field) for field in ("type", "polarity", "quote"))
        if (isinstance(kind, str) and kind in _OBSERVATION_TYPES and isinstance(polarity, str)
                and polarity in {"affirmative", "negative", "unknown"} and isinstance(quote, str)
                and quote.strip() and quote in text and (excerpt is None or quote in excerpt)):
            result["observation"] = dict(type=kind, polarity=polarity, quote=quote)
    return result


def recording_time_match(text):
    """Only a clock in an explicitly labelled record field has this meaning."""
    return _RECORDING_TIME.search(text)


def speaker_of(source_ref):
    found = re.search(r", speaker ([^,]+)", str(source_ref or ""))
    return found[1] if found else ""


def _statement(text, source_ref):
    text = text.strip()
    if re.fullmatch(r"row \d+", source_ref):
        text = _ROW_STATEMENT.sub("", text, count=1)
    return _SPEAKER_HEADING.sub("", text, count=1)


def _attribution(statement):
    """Read a single, clause-initial attribution with an explicit boundary."""
    match = _ATTRIBUTION.match(statement)
    if not match:
        return None
    assertion = statement[match.end():].strip()
    if not assertion or _ATTRIBUTION_CUE.search(assertion):
        return None
    label = (match["before"] or match["after"]).strip()
    if ("." in label or _ATTRIBUTION_CUE.search(label)
            or re.search(r"\b(?:and|or|y|o|et|ou|perhaps|maybe|quizá|peut-être)\b|और|या|शायद", label, re.I)):
        return None
    return _ARTICLE.sub("", label), assertion


def _observation(statement):
    """Classify the observation clause itself, including explicit non-observation."""
    statement = _OBSERVATION_TIME.sub("", statement, count=1)
    statement = _OBSERVATION_CAVEAT.split(statement, maxsplit=1)[0]
    sentence = statement.rstrip(".!।")
    without_clocks = re.sub(r"\b\d{1,2}:\d{2}\b", "", sentence)
    if _AMBIGUOUS.search(without_clocks) or re.search(r"[.!।]", sentence):
        return None
    if match := _OBSERVED.match(statement):
        negative = bool(_NEGATIVE_OBSERVATION.search(match["cue"]))
        return ("non_observation" if negative else "firsthand_account",
                "negative" if negative else "affirmative", match["cue"])
    if match := _HINDI_REPORTED_OBSERVATION.fullmatch(statement):
        negative = bool(_NEGATIVE_OBSERVATION.search(match["cue"]))
        return ("non_observation" if negative else "reported_observation",
                "negative" if negative else "affirmative", sentence)
    return None


def claim_context(claim):
    """Project available context without mutating or upgrading legacy claims."""
    saved = claim.get("context") or {}
    ref = str(claim.get("source_ref") or "")
    location = {"reference": ref, "page": None, "start": None, "end": None,
                "offset_basis": None}
    match = re.match(r"page (\d+), chars (\d+)-(\d+)", ref)
    if match:
        location.update(page=int(match[1]), start=int(match[2]), end=int(match[3]),
                        offset_basis="Unicode character offsets, zero-based half-open, in pypdf page.extract_text() output")
    context = {
        "version": 1,
        "scope": "claim",
        "category": "unclassified",
        "epistemic_status": "unverified_assertion",
        "subject": None, "predicate": None, "object": None,
        "claimant": None, "underlying_source": None,
        "supplied_artifact_id": claim.get("source_file_id"),
        "extraction_text": claim.get("text", ""),
        "source_excerpt": None, "source_excerpt_basis": None,
        "extraction_text_basis": "legacy claim text; original extraction not retained",
        "source_location": location,
        "event_time": claim.get("when"), "recording_time": None,
        "temporal_expression": None,
        "time_precision": "unspecified" if claim.get("when") else "unknown",
        "location": None, "location_precision": "unknown",
        "polarity": "unknown", "observation_type": "unknown",
        "identity_certainty": "unknown", "qualifiers": [],
        "supporting_claim_ids": [], "opposing_claim_ids": [], "assumptions": [],
    }
    context.update(deepcopy(saved))
    # The actual persisted artifact link is authoritative, never an alternate ID.
    context["supplied_artifact_id"] = claim.get("source_file_id")
    return context


def event_context(claim, event):
    """Bind a derived timeline entry to its own time, retaining claim provenance."""
    context = claim_context(claim)
    context.update(scope="event", event_time=event.get("when"))
    if window := event.get("time_range"):
        context.update(time_range=dict(window), time_range_boundary=event["time_range_boundary"],
                       temporal_expression=window["expression"], time_precision="unspecified")
    if event.get("approximate"):
        context["time_precision"] = "approximate"
    return context


def extraction_context(text, source_ref, file_id, when, source_excerpt=None, semantics=None):
    """Retain the complete extraction; do not mislabel transformed PDF rows as quotes."""
    context = claim_context(dict(text=text, source_ref=source_ref,
                                 source_file_id=file_id, when=when))
    normalized_excerpt = source_excerpt
    if source_excerpt is not None and source_ref.startswith("page "):
        normalized_excerpt = " ".join(source_excerpt.split())
    grounded = source_semantics(semantics, text, normalized_excerpt)
    model_observation = grounded.pop("observation", None)
    context.update(grounded)
    statement = _statement(text, source_ref)
    if source_excerpt is not None and source_ref.startswith(("row ", "sheet ")):
        statement = source_excerpt.strip()
    raw_statement = _statement(normalized_excerpt, source_ref) if normalized_excerpt is not None else statement
    attribution = _attribution(statement)
    if attribution and attribution == _attribution(raw_statement):
        context["underlying_source"], statement = attribution
        raw_statement = statement
    context["extraction_text_basis"] = "extraction row; may be whitespace-normalized or structurally transformed, not a verbatim artifact quote"
    if source_excerpt is not None:
        context["source_excerpt"] = source_excerpt
        if source_ref.startswith("row "):
            context["source_excerpt_basis"] = "Exact decoded CSV statement field at the cited record"
        elif source_ref.startswith("sheet "):
            cell = re.search(r", statement cell ([A-Z]+\d+)$", source_ref)
            context["source_excerpt_basis"] = (f"Exact text value of worksheet cell {cell[1]}" if cell else
                                               "Exact text value of column A at the cited worksheet row")
        else:
            context["source_excerpt_basis"] = "Verbatim span of raw pypdf page.extract_text() output; not original PDF bytes or an independently supplied underlying record"
    speaker = speaker_of(source_ref)
    if speaker:
        context["claimant"] = speaker
        context["observation_type"] = "reported_statement"
    if observation := _observation(statement):
        if observation == _observation(raw_statement):
            kind, polarity, cue = observation
            context.update(observation_type=kind, polarity=polarity, polarity_scope="observation", observation_cue=cue)
            if kind == "non_observation":
                context["category"] = "source_qualification"
    elif model_observation:
        kind, polarity, quote = (model_observation[field] for field in ("type", "polarity", "quote"))
        clauses = {part.strip().rstrip(".!।") for part in statement.split(";")}
        cue = _OBSERVATION_VERB.search(quote)
        negative = bool(cue and _NEGATED_OBSERVATION_PREFIX.search(quote[:cue.start()]))
        if (quote.strip().rstrip(".!।") in clauses and (kind != "non_observation" or polarity == "negative")
                and cue
                and (polarity == "unknown" or negative == (polarity == "negative"))):
            if kind == "firsthand_account" and not _FIRST_PERSON.search(quote):
                kind = "reported_observation"
            context.update(observation_type=kind, polarity=polarity, polarity_scope="observation",
                           observation_cue=quote, observation_basis="model annotation of quoted clause")
            if kind == "non_observation":
                context["category"] = "source_qualification"
    explicit_qualifiers = [match[0] for match in _QUALIFIER.finditer(statement) if match[0] in raw_statement]
    grounded_qualifiers = [value for value in context["qualifiers"] if value in raw_statement
                           and not any(cue != value and cue in value for cue in explicit_qualifiers)]
    grounded_qualifiers.extend(explicit_qualifiers)
    context["qualifiers"] = list(dict.fromkeys(grounded_qualifiers))
    if _METADATA.fullmatch(text.strip()):
        context.update(category="document_metadata", observation_type="artifact_content",
                       epistemic_status="artifact_content")
    if recorded := recording_time_match(text):
        context["recording_time"] = recorded["value"]
    return context
