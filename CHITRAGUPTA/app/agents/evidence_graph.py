"""Conservative literal mentions and claim-level overlays for the investigation graph."""
import re

from ..vault import naming
from .timeline import speaker_of
from .findings import effective_verdict

UNKNOWN_SIGHTING = r"(?:saw|observed|watched) (?:an? |the )?(?:unknown |unidentified )?(?:person|individual)\b"
PLACE = re.compile(
    r"\b(?:at|near|inside|outside|into|entered|opening|opened|passed?|pass|leave|left|from|to|in) "
    r"(?:the )?((?:[\w-]+ ){0,2}(?:room|entrance|desk|bay|lobby|gate|terminal|warehouse|station|archive|exit|office|hall))\b(?![ -](?:room|entrance|desk|bay|lobby|gate|terminal|warehouse|station|archive|exit|office|hall|door|panel|reader|controller)\b)", re.I)
ITEM = re.compile(r"\b(?:a|an|the) ((?:[\w-]+ ){0,2}(?:jacket|coat|shirt|car|van|truck|sedan|motorcycle|crate|pouch|box|suitcase))\b", re.I)
CODE = re.compile(r"\b(?:crate|carton|container|package|case|pouch|box|bag) ([A-Z]{1,8}-?\d+\w*)\b")
KINDS = {
    "credential": r"badge|card|pass|token",
    "vehicle": r"car|van|truck|sedan|motorcycle",
    "clothing": r"jacket|coat|shirt",
    "storage": r"cabinet|locker|shelf|drawer",
    "object": r"box|crate|bag|pouch|suitcase|container|package",
}


def display_type(meta):
    if meta.get("type") == "device":
        for kind, nouns in KINDS.items():
            if re.search(r"\b(?:" + nouns + r")\b", meta["label"], re.I):
                return kind
        if re.fullmatch(r"[A-Z]+-?\d+\w*", meta["label"]):
            return "identifier"
    return meta.get("type", "unknown")


def recover_context(claims, entities):
    known = {e["name"].casefold(): e["key"] for e in entities if e.get("name") and e.get("key")}
    for row in claims:
        text = row.get("text") or ""
        if not row.get("claim_id"):
            continue
        mentions = [(m[1], "place") for m in PLACE.finditer(text)]
        mentions += [(m[1], "device") for m in CODE.finditer(text)]
        mentions += [(m[0], "device") for m in re.finditer(r"\b(?:cabinet|locker|drawer) [A-Z]+-?\d+\b", text, re.I)]
        for match in ITEM.finditer(text):
            label = match[1]
            if re.search(r"\b(?:carrying|saw|in|toward|with|no|without|of|and|the)\b", label, re.I):
                continue
            if len(label.split()) == 1:
                continue
            if any(label.casefold().endswith(" " + name) for name in known if " " in name):
                continue
            mentions.append((label, "device"))
        if re.search(r"\b" + UNKNOWN_SIGHTING, text, re.I):
            mentions.append(("Unidentified individual · " + row["claim_id"], "unknown_person"))
            carried = re.search(r"\bcarrying (?:a|an) (box|bag|parcel|case|package|suitcase)\b", text, re.I)
            if carried:
                mentions.append((carried[1] + " · " + row["claim_id"], "observed_object"))
        for label, kind in mentions:
            if kind in ("place", "device") and (len(label) > 96 or re.search(r"\b(?:and|or|a|the|toward|at|from|to|in)\b", label, re.I)):
                continue
            key = known.get(label.casefold())
            if not key:
                key = ("UNIDENTIFIED-" + row["claim_id"] if kind == "unknown_person"
                       else "OBSERVED-" + row["claim_id"] if kind == "observed_object"
                       else naming.entity_key(kind, label))
                known[label.casefold()] = key
                entities.append(dict(key=key, name=label, entity_type=kind, claims=[], evidence=[]))
            if key not in (row.get("entities") or []):
                row["entities"] = [*(row.get("entities") or []), key]


def dispute_overlay(events, flags, meta):
    """Keep testimony nodes separate from entity counts and centrality."""
    by_id = {e["id"]: e for e in events}
    nodes, edges = {}, []

    def quote(cid):
        return dict(claim_id=cid, **{field: by_id[cid].get(field)
                                    for field in ("text", "source_file_id", "source_ref", "when", "context")})

    for flag in flags:
        a, b = flag.get("claim_a"), flag.get("claim_b")
        if a == b or a not in by_id or b not in by_id:
            continue
        verdict = effective_verdict(flag)
        if verdict == "explained_away":
            continue
        review_status = "survived" if verdict == "survived" else "pending"
        for cid in (a, b):
            if cid in nodes:
                if review_status not in nodes[cid]["review_statuses"]:
                    nodes[cid]["review_statuses"].append(review_status)
                continue
            event = by_id[cid]
            speaker = speaker_of(event.get("source_ref"))
            nodes[cid] = dict(id="CLAIM-" + cid, type="claim", label=f"{speaker or cid} · {event.get('when') or cid}",
                              description=event["text"], claim_count=1, review_statuses=[review_status])
            for key in event["entities"]:
                author = speaker and speaker in [meta[key]["label"], *meta[key].get("aliases", [])]
                edges.append(dict(source=key if author else nodes[cid]["id"],
                                  target=nodes[cid]["id"] if author else key, directed=True,
                                  relation="stated" if author else "mentions", claims=[cid], quotes=[quote(cid)],
                                  evidence_level="explicit_relation"))
        conflict = verdict == "survived"
        edges.append(dict(source=nodes[a]["id"], target=nodes[b]["id"], claims=[a, b], quotes=[quote(a), quote(b)],
                          conflict=conflict, review_status=review_status,
                          relation="contradicts" if conflict else "needs verification",
                          rationale=flag.get("skeptic_reasoning") or flag.get("description"),
                          assessment=flag.get("assessment"),
                          evidence_level="conflict" if conflict else "uncertain"))
    return dict(nodes=list(nodes.values()), edges=edges)


def unidentified_key(claim_id, role):
    return f"UNIDENTIFIED-{claim_id}-{role}"


def comparison_entity(key, claim_id):
    """Drop only this claim's generated ID, retaining any unidentified role."""
    if claim_id:
        prefix = unidentified_key(claim_id, "")
        if key.startswith(prefix):
            return "UNIDENTIFIED-" + key[len(prefix):]
        for kind in ("EVENT-", "OBSERVED-", "UNIDENTIFIED-"):
            if key == kind + claim_id:
                return kind
    return key
