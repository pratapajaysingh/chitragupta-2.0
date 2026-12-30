"""Source-grounded report summaries and verification tasks."""
import re

from ..claim_semantics import claim_context

LIMIT = re.compile(
    r"\b(?:cannot|can['’]t|(?:could|did|does|was|is|were|would) not|unable to) "
    r"(?:be )?(?:identif\w*|confirm\w*|determin\w*|establish\w*|verif\w*|recogniz\w*|recall\w*)"
    r"|\b(?:unknown|unconfirmed|unidentified|unclear|uncertain|inconclusive)\b"
    r"|(?:पुष्टि नहीं|पहचान नहीं|स्पष्ट नहीं|अज्ञात|अनिश्चित|पहचान न सका|पहचान न सकी)"
    r"|\b(?:confirm|identify|pehchan|pehchaan|pata|clear) (?:nahi|nahin|nhi)\b", re.I)


def completion_is_open(text):
    """Recognize a plan unless the same clause sequence reports its completion."""
    if not re.search(r"\b(?:scheduled|planned)\b", text, re.I):
        return False
    return not re.search(
        r"(?:\band\s+|;\s*)(?:(?:was|were)\s+)?(?:completed|carried out|performed)"
        r"(?=\s+(?:at|on|by)\b|[.!?]|\s*$)", text, re.I)


def effective_verdict(flag):
    decision = str(flag.get("reviewer_decision")).lower()
    return {"dismissed": "explained_away", "confirmed": "survived"}.get(decision, flag.get("skeptic_verdict"))


def citation(row):
    return " | ".join(str(row[k]) for k in ("claim_id", "source_file_id", "source_ref") if row.get(k))


def cited_text(row):
    return f"[{citation(row)}] {row.get('text', '')}"


def source_attribution(row):
    context = claim_context(row)
    details = []
    if claimant := context.get("claimant"):
        details.append(f"Claimant: {claimant}")
    if source := context.get("underlying_source"):
        details.append(f"Source described in artifact: {source}")
    return " · ".join(details)


_TRANSITION = re.compile(
    r"\b(?:missing|unaccounted for|disappeared|could (?:not|no longer) (?:be located|locate))\b", re.I,
)
_CREDENTIAL = re.compile(r"\b(?:badge|pass|card|token)\s+[\w-]*\d", re.I)
_RECORD_UNAVAILABLE = re.compile(
    r"\b(?:footage|recording|access (?:logs?|records?))(?: for [^.!?;]+?)? (?:was |were |is |are )?"
    r"(?:overwritten|unavailable|deleted|destroyed|not retained)\b", re.I,
)
OBJECTIVE_LABELS = {
    "chronology": "Establish chronology",
    "identity": "Resolve identity",
    "evidence_recovery": "Locate missing evidence",
}
_OBJECTIVE_LEADS = {
    "chronology": {"Competing accounts", "Event completion", "Unknown transition"},
    "identity": {"Credential use", "Source limitation"},
    "evidence_recovery": {"Unknown transition", "Source limitation", "Record unavailable"},
}


def rank_leads(leads, objective=None):
    preferred = _OBJECTIVE_LEADS.get(objective, ())
    ranked = [dict(lead, priority="high") if lead.get("entity_label") in preferred else lead for lead in leads]
    return sorted(ranked, key=lambda lead: (
        lead.get("entity_label") not in preferred, lead.get("priority") != "high",
        lead.get("feasibility") == "limited", lead.get("entity_label") or "", lead.get("claim_ids") or [],
    ))


def findings(report):
    claims = report.get("all_claims", [])
    by_id = {c["claim_id"]: c for c in claims}
    limits = [cited_text(c) for c in claims if LIMIT.search(c["text"]) or _RECORD_UNAVAILABLE.search(c["text"])
              or claim_context(c)["observation_type"] == "non_observation"]
    tasks, observations = [], []
    for section, status in (("contradictions_survived", "Disputed"), ("contradictions_pending", "Pending")):
        for flag in report.get(section, []):
            pair = [by_id.get(flag.get(k)) for k in ("claim_a", "claim_b")]
            sources = " / ".join(f"[{citation(c)}]" for c in pair if c)
            observations.append(f"{status} [{flag['flag_id']}] {flag['description']} {sources}".strip())
            if conditions := (flag.get("assessment") or {}).get("conditions"):
                observations.append(f"[{flag['flag_id']}] Conditions for a direct conflict: {conditions} {sources}".strip())
            if not all(pair):
                continue
            times = sorted({str(c['when']) for c in pair if c.get('when')})
            scope = " / ".join(times) or "reported interval"
            action = f"If available, compare independent footage or logs at {scope} against both accounts."
            if len(times) > 1:
                action += " Check clock offsets, approximate times and whether these were separate events."
            if any(re.search(r"\b(?:carr\w+|held|holding|possession)\b", c["text"], re.I) for c in pair):
                action += " Verify possession and any handoff separately from timing."
            tasks.append(f"[{flag['flag_id']}] {action}")
    checks = (
        (r"\b(?:badge|pass|card|token)\s+[\w-]*\d", "If available, compare issuance records and footage to identify the actual credential user."),
        (r"\b(?:missing|disappeared|unaccounted for)\b", "Establish the last known state and discovery; if available, compare inventory and intervening access records."),
    )
    ranked_observations = []
    for c in claims:
        text = c["text"]
        if LIMIT.search(text):
            action = ("If available, check footage and interview the observer about distinguishing features."
                      if re.search(r"\b(?:person|individual|driver|man|woman)\b", text, re.I)
                      else "Seek independent identifiers or records before relying on this association.")
            tasks.append(f"[{citation(c)}] {action}")
        for pattern, action in checks:
            if re.search(pattern, text, re.I):
                tasks.append(f"[{citation(c)}] {action}")
        if completion_is_open(text):
            tasks.append(f"[{citation(c)}] If available, check completion records for the planned event.")
        if claim_context(c)["category"] in {"document_metadata", "administrative"}:
            continue
        if _TRANSITION.search(text) or re.search(r"\b(?:recovered|seized)\b", text, re.I):
            ranked_observations.append((1, cited_text(c)))
        elif re.search(r"\blogged\b", text, re.I):
            ranked_observations.append((2, cited_text(c)))
    observations.extend(observation for _, observation in sorted(ranked_observations))
    if not observations:
        for c in claims:
            if (c.get("when") and not LIMIT.search(c["text"])
                    and claim_context(c)["category"] not in {"document_metadata", "administrative"}):
                observations.append(cited_text(c))
                if len(observations) == 3:
                    break
    return {"observations": observations, "limitations": limits, "verification_tasks": tasks}


def investigation_leads(claims, flags):
    """Group open questions by the source scope and evidence that can answer them."""
    by_id = {claim["claim_id"]: claim for claim in claims if claim.get("claim_id")}
    groups = {}

    def add(kind, ids, question, request, gain, priority, dependency=None):
        rows = [by_id[cid] for cid in sorted(set(ids)) if cid in by_id]
        if not rows:
            return
        # Match dated occurrences across artifacts, but keep local clocks and
        # undated gaps tied to their source.
        scope = tuple(sorted({
            ("" if re.match(r"^\d{4}-\d{2}-\d{2}T", str(row.get("when"))) else row.get("source_file_id") or "",
             row.get("when") or "")
            for row in rows
        }))
        entities = tuple(sorted({entity for row in rows for entity in row.get("entities") or []}))
        key = ((kind, scope, entities, request) if entities and all(time for _, time in scope) else
               (kind, tuple(row["claim_id"] for row in rows), request))
        lead = groups.setdefault(key, dict(
            entity_label=kind, entity_type="verification", priority=priority,
            claim_ids=set(), questions=set(), dependencies=set(), evidence_request=request,
            information_gain=gain, uncertainty="unresolved",
            feasibility="unknown",
        ))
        lead["claim_ids"].update(row["claim_id"] for row in rows)
        lead["questions"].add(question)
        if dependency:
            lead["dependencies"].add(dependency)
        if any(_RECORD_UNAVAILABLE.search(row["text"]) for row in rows):
            lead["feasibility"] = "limited"

    for flag in flags:
        if effective_verdict(flag) == "explained_away":
            continue
        a, b = flag.get("claim_a"), flag.get("claim_b")
        if a in by_id and b in by_id and a != b:
            assessment = flag.get("assessment") or {}
            conditions = assessment.get("conditions")
            question = f"Do {a} and {b} describe the same occurrence under comparable conditions?"
            if conditions:
                question += " Check this condition: " + conditions
            resolution = assessment.get("resolution", "").strip()
            add("Competing accounts", [a, b],
                question,
                (f"If available, consider this evidence request: {resolution}" if resolution else
                 "If available, compare the original accounts and contemporaneous records for the cited event."),
                "Distinguish a material disagreement from separate observations or changing conditions.",
                "high", flag.get("flag_id"))

    for cid, claim in by_id.items():
        text = claim.get("text") or ""
        if claim_context(claim)["category"] in {"document_metadata", "administrative"}:
            continue
        if _RECORD_UNAVAILABLE.search(text):
            add("Record unavailable", [cid],
                "What other source can cover the gap left by this unavailable record?",
                "If available, seek a retained copy or a separate contemporaneous record.",
                "Document the record limitation and establish what can still be checked.", "medium")
        if LIMIT.search(text) or claim_context(claim)["observation_type"] == "non_observation":
            add("Source limitation", [cid],
                "What would resolve the limitation described by this source?",
                "If available, consult the original record or ask the source which details they could establish.",
                "Determine whether the asserted association or outcome is supported.", "medium")
        if completion_is_open(text):
            add("Event completion", [cid],
                "Did the planned event occur, and when?",
                "If available, compare the plan with a completion record or independent observation.",
                "Establish the event outcome and actual time.", "medium")
        if _TRANSITION.search(text):
            add("Unknown transition", [cid],
                "When did the state change between the last known observation and discovery?",
                "If available, compare dated observations or records covering the gap.",
                "Narrow the unknown interval and separate possible explanations.", "high")
        if (str(claim.get("source_ref") or "").endswith(", badge assignment")
                or _CREDENTIAL.search(text)):
            add("Credential use", [cid],
                "Who, if anyone, used the assigned credential during the relevant event?",
                "If available, compare original assignment and use records with independent observations.",
                "Distinguish administrative assignment from observed use.", "medium")

    leads = []
    for lead in groups.values():
        lead["claim_ids"] = sorted(lead["claim_ids"])
        lead["questions"] = sorted(lead["questions"])
        lead["dependencies"] = sorted(lead["dependencies"])
        lead["suggestion"] = " ".join([*lead["questions"], lead["evidence_request"], lead["information_gain"]])
        leads.append(lead)
    return rank_leads(leads)
