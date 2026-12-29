"""Source-grounded report summaries and verification tasks."""
import re

LIMIT = re.compile(
    r"\b(?:cannot|can['’]t|(?:could|did|does|was|is|were|would) not|unable to) "
    r"(?:be )?(?:identif\w*|confirm\w*|determin\w*|establish\w*|verif\w*|recogniz\w*|recall\w*)"
    r"|\b(?:unknown|unconfirmed|unidentified|unclear|uncertain|inconclusive)\b"
    r"|(?:पुष्टि नहीं|पहचान नहीं|स्पष्ट नहीं|अज्ञात|अनिश्चित|पहचान न सका|पहचान न सकी)"
    r"|\b(?:confirm|identify|pehchan|pehchaan|pata|clear) (?:nahi|nahin|nhi)\b", re.I)


def effective_verdict(flag):
    decision = str(flag.get("reviewer_decision")).lower()
    return {"dismissed": "explained_away", "confirmed": "survived"}.get(decision, flag.get("skeptic_verdict"))


def citation(row):
    return " | ".join(str(row[k]) for k in ("claim_id", "source_file_id", "source_ref") if row.get(k))


def cited_text(row):
    return f"[{citation(row)}] {row.get('text', '')}"


def findings(report):
    claims = report.get("all_claims", [])
    by_id = {c["claim_id"]: c for c in claims}
    limits = [cited_text(c) for c in claims if LIMIT.search(c["text"])]
    tasks, observations = [], []
    for section, status in (("contradictions_survived", "Disputed"), ("contradictions_pending", "Pending")):
        for flag in report.get(section, []):
            pair = [by_id.get(flag.get(k)) for k in ("claim_a", "claim_b")]
            sources = " / ".join(f"[{citation(c)}]" for c in pair if c)
            observations.append(f"{status} [{flag['flag_id']}] {flag['description']} {sources}".strip())
            if not all(pair):
                continue
            times = sorted({str(c['when']) for c in pair if c.get('when')})
            scope = " / ".join(times) or "reported interval"
            action = f"Compare independent footage or logs at {scope} against both accounts."
            if len(times) > 1:
                action += " Check clock offsets, approximate times and whether these were separate events."
            if any(re.search(r"\b(?:carr\w+|held|holding|possession)\b", c["text"], re.I) for c in pair):
                action += " Verify possession and any handoff separately from timing."
            tasks.append(f"[{flag['flag_id']}] {action}")
    checks = (
        (r"\b(?:badge|pass|card|token)\s+[\w-]*\d", "Compare issuance records and footage to identify the actual credential user."),
        (r"\b(?:missing|disappeared|unaccounted for)\b", "Compare the last confirmed inventory with discovery and check intervening access."),
        (r"\b(?:scheduled|planned)\b", "Check completion records before treating the planned event as completed."),
    )
    for c in claims:
        text = c["text"]
        if LIMIT.search(text):
            action = ("Check footage and interview the observer about distinguishing features."
                      if re.search(r"\b(?:person|individual|driver|man|woman)\b", text, re.I)
                      else "Seek independent identifiers or records before relying on this association.")
            tasks.append(f"[{citation(c)}] {action}")
        for pattern, action in checks:
            if re.search(pattern, text, re.I):
                tasks.append(f"[{citation(c)}] {action}")
        if re.search(r"\b(?:missing|disappeared|unaccounted for|logged|recovered|seized)\b", text, re.I):
            observations.append(cited_text(c))
    if not observations:
        for c in claims:
            if c.get("when") and not LIMIT.search(c["text"]):
                observations.append(cited_text(c))
                if len(observations) == 3:
                    break
    return {"observations": observations, "limitations": limits, "verification_tasks": tasks}
