"""
Network Agent — graph analysis of entities extracted from vault data.

Builds a graph from claim co-occurrences, computes centrality metrics,
identifies clusters, and ranks entities by suspiciousness.
Returns JSON compatible with standard graph visualization formats.
"""

from __future__ import annotations

from .checkpoints import note_files

import logging
import re
from collections import defaultdict
from pathlib import Path

from ..vault.writer import VaultWriter
from ..vault.notes import parse_note
from ..vault import naming
from .entity_resolve import object_links, resolve_aliases, _words
from .identity import resolve_identities
from .findings import effective_verdict
from .evidence_graph import UNKNOWN_SIGHTING, recover_context, display_type, dispute_overlay

logger = logging.getLogger(__name__)


def _entity_text(value: str) -> str:
    """Normalize an entity label for conservative fuzzy matching."""
    value = re.sub(r"^(person|phone|place|device|account)-", "", value.lower())
    return _words(value)


def _infer_relation(claim_text: str, left: str, right: str, entity_meta: dict) -> str:
    """Label a pair only when both mentions frame the same explicit action."""
    for clause in re.split(r"[;!?।॥\n]|\.(?:\s|$)|\b(?:but|whereas|however|lekin|magar)\b|(?<!\S)(?:लेकिन|मगर)(?!\S)", claim_text or "", flags=re.I):
        text = _entity_text(clause)
        if re.search(r"(?<!\S)(?:नहीं|नही|मत|बिना|शायद|संभव|सकता|सकती|होगी|होगा|होंगे|अगर|यदि|nahi|nahin|nhi|mat|shayad|bina|sakta|sakti|hoga|hogi|agar|yadi)(?!\S)", text):
            continue
        # Keep negative possession separate from a preceding affirmative movement.
        text = re.split(r"\b(?:carrying no|without)\b", text)[0]
        if re.search(r"\b(?:not|never|denied|unable to|didn t|hasn t|isn t|wasn t|can t|should|unsure|scheduled?|schedules|planned|allegedly|may|might|could|cannot|possibly|no|if|whether|would|couldn t)\b", text):
            continue
        relation = _clause_relation(text, left, right, entity_meta)
        if relation != "mentioned_together":
            return relation
    return "mentioned_together"


def _clause_relation(text, left, right, entity_meta):
    if any(entity_meta[k].get("unidentified_role") for k in (left, right)):
        return "mentioned_together"
    if entity_meta[left].get("type") == "unknown_person" and entity_meta[right].get("type") == "observed_object":
        if re.search(r"\b(?:person|individual) (?:in |wearing )?(?:\w+ ){0,4}carrying (?:a|an) ", text):
            return "reported_carrying"
    labels = [_entity_text(entity_meta[key].get("label", key)) for key in (left, right)]
    if not all(entity_meta[k].get("type") == "unknown_person" or
               (label and re.search(r"(?<!\S)" + re.escape(label) + r"(?!\S)", text))
               for k, label in zip((left, right), labels)):
        return "mentioned_together"
    actor, target = map(re.escape, labels)
    if entity_meta[left].get("type") == "device" and entity_meta[right].get("type") == "place" and re.search(
            r"\b"+actor+r" (?:opening|opened|exiting|exited) (?:the )?"+target+r"\b",text):
        return "access_logged"
    if entity_meta[right].get("type") == "unknown_person":
        if re.search(r"\b" + actor + r" (?:states )?(?:i )?" + UNKNOWN_SIGHTING, text):
            return "observed"
    if entity_meta[left].get("type") == "unknown_person":
        actor = r"(?:person|individual)"
    if entity_meta[left].get("type") == "unknown_person" and display_type(entity_meta[right]) == "vehicle":
        if re.search(r"\b" + actor + r" (?:\w+ ){0,9}towards? (?:a |an |the )?" + target + r"\b", text):
            return "reported_moving_toward"
    subject = r"\b" + actor + r"\s+"
    obj = r"(?:a |an |the )?" + target + r"\b"
    human = entity_meta[left].get("type") in ("person", "unknown_person")
    if human:
        # Require the grammatical subject, object and verb in the same clause.
        pair = r"(?<!\S)" + actor + r" (?:ने|ne) " + target
        if re.search(pair + r" (?:को|ko) (?:देखा|देखी|dekha|dekhi)(?!\S)", text):
            return "observed"
        if entity_meta[right].get("type") == "device":
            if re.search(pair + r" (?:को |ko )?(?:उठाया|उठाई|uthaya|uthayi|uthaaya|लिया|liya)(?!\S)", text):
                return "took"
            if re.search(pair + r" (?:पहना|पहनी|pehna|pehni)(?!\S)", text) and display_type(entity_meta[right]) == "clothing":
                return "wearing"
        if entity_meta[right].get("type") == "place" and re.search(
                r"(?<!\S)" + actor + " " + target + r" (?:में|mein|me) (?:गया|गई|gaya|gayi|gai)(?!\S)", text):
            return "movement"
        if re.search(r"\b" + target + r" (?:was|is|had been) (?:seen|observed|spotted) by " + actor + r"\b", text):
            return "observed"
        if entity_meta[right].get("type") == "place":
            route = r"(?:(?:crossed|passed|walked across) (?:[\w]+ ){1,5}and (?:then )?)?"
            if re.search(subject + route + r"(?:walked|went|passed|left|exited|came) (?:through|past|via) " + obj, text):
                return "movement"
            if re.search(subject + r"(?:crossed|walked across) " + obj, text):
                return "movement"
        if entity_meta[right].get("type") == "device":
            clothing = r"(?:(?:in|wearing) (?:a |an |the )?(?:\w+ ){0,3}(?:jacket|coat|shirt) )?"
            if re.search(subject + clothing + r"(?:left|leave|walked|walking|departed) with " + obj, text):
                return "seen_with"
        if re.search(subject + r"(?:was |is )?(?:holding|held|carrying|carried|transported) " + obj, text):
            return "carried"
        if re.search(r"\b" + target + r" (?:was|is|had been) (?:carried|held|transported) by " + actor + r"\b", text):
            return "carried"
        if re.search(subject + r"(?:saw|observed|watched|spotted|noticed|witnessed) " + obj, text):
            return "observed"
        if re.search(subject + r"(?:gave|handed|passed|delivered) (?:over )?" + obj + r" to\b", text):
            return "transferred"
        if re.search(subject + r"(?:came|come|walked|walk|stepped) out of (?:the )?(?:\w+ ){1,4}carrying " + obj, text):
            return "reported_carrying"
    if (human or display_type(entity_meta[left]) == "vehicle") and entity_meta[right].get("type") == "place":
        if re.search(subject + r"(?:enter|entered|exit|exited|leave|left|pass|passed|walked into|went into|came out of|come out of|departed from|arrived at|walk past|walked past) " + obj, text):
            return "movement"
    if entity_meta[left].get("type") == "person" and entity_meta[right].get("type") == "place":
        if re.search(r"\b" + actor + r" (?:remained|stayed) (?:inside|in|at) (?:the )?" + target + r"\b", text):
            return "reported_presence"
    for action, kind in ((r"(?:in|wearing) (?:a |an |the )?", "wearing"),
                         (r"(?:near|beside) (?:the )?", "near"),
                         (r"(?:labeled|labelled|marked) ", "labelled"),
                         (r"(?:is|was) located (?:in|inside) (?:the )?", "located_in"),
                         (r"(?:was |is )?assigned to (?:\w+ )?", "assigned_to"),
                         (r"(?:was |is |remained )?(?:visible |stored |kept )?(?:on|in|inside|at) (?:the )?", "located_at"),
                         (r"(?:entered|exited|left|passed) (?:the )?", "movement"),
                         (r"(?:saw|observed|watched) ", "observed")):
        if kind == "wearing" and (entity_meta[left].get("type") not in ("person", "unknown_person") or display_type(entity_meta[right]) != "clothing"):
            continue
        if kind == "movement" and entity_meta[right].get("type") != "place":
            continue
        if kind == "observed" and entity_meta[left].get("type") != "person":
            continue
        if re.search(r"\b"+actor+r"\s+"+action+target+r"\b", text):
            return kind
    if entity_meta[left].get("type") in ("person", "unknown_person") and re.search(
            r"\b" + actor + r" (?:leave|pass|exit|left|passed|leaving|passing|in|wearing) "
            r"(?:(?:the|a|an) )?(?:[\w]+ ){1,3}carrying (?:a |an |the )?" + target + r"\b", text):
        return "reported_carrying"
    if entity_meta[left].get("type") == "person" and re.search(
            r"\b"+actor+r" (?:moved|walked|ran) (?:to|toward|towards) (?:the )?"+target+r" and pushed (?:the )?"+target+r"\b",text):
        return "pushed"
    if entity_meta[left].get("type") == "person" and re.search(
            r"\b"+actor+r" was wearing [^.;]{1,70} and was carrying (?:a |an |the )?"+target+r"\b",text):
        return "carried"
    if re.search(r"\b"+actor+r" and (?:put|placed) it (?:in|inside) (?:the )?"+target+r"\b",text):
        return "placed_in"
    verbs = {"pushed": "assaulted", "hit": "assaulted", "attacked": "assaulted",
             "took": "took", "stole": "took", "picked up": "took",
             "carried": "carried", "carrying": "carried"}
    if entity_meta[left].get("type") != "person":
        return "mentioned_together"
    for verb, relation in verbs.items():
        pattern = (r"\b" + re.escape(labels[0]) + r"\b.{0,35}\b" + re.escape(verb) +
                   r"\b.{0,35}\b" + re.escape(labels[1]) + r"\b")
        reverse = (r"\b" + re.escape(labels[1]) + r"\b.{0,35}\b" + re.escape(verb) +
                   r"\b.{0,35}\b" + re.escape(labels[0]) + r"\b")
        if re.search(pattern, text) and not re.search(reverse, text) and re.search(
                r"\b"+re.escape(labels[0])+r"\s+(?:(?:was|is|had|then)\s+)?"+re.escape(verb)+r"\s+(?:(?:the|a|an)\s+)?"+re.escape(labels[1])+r"\b", text):
            return relation
    return "mentioned_together"


def _load_vault_data(case_id: str) -> tuple[list[dict], list[dict]]:
    """Load all claims and entity notes from the vault for a case."""
    writer = VaultWriter.get_writer()
    case_path = writer.root / case_id

    claims: list[dict] = []
    entities: list[dict] = []

    # Load claims
    claims_dir = case_path / "claims"
    if claims_dir.exists():
        for md_file in note_files(claims_dir, case_id, "claim"):
            if md_file.name.startswith("."):
                continue
            try:
                text = md_file.read_text(encoding="utf-8")
                fm, _ = parse_note(text)
                if fm.get("type") == "claim" and fm.get("status") != "stale":
                    claims.append(fm)
            except Exception:
                logger.exception("Unreadable case note %s", md_file.name)
                raise

    # Load entities
    entities_dir = case_path / "entities"
    if entities_dir.exists():
        for subdir in entities_dir.iterdir():
            if not subdir.is_dir():
                continue
            for md_file in sorted(subdir.glob("*.md")):
                if md_file.name.startswith("."):
                    continue
                try:
                    text = md_file.read_text(encoding="utf-8")
                    fm, _ = parse_note(text)
                    if fm.get("type") == "entity":
                        entities.append(fm)
                except Exception:
                    logger.exception("Unreadable entity %s", md_file.name)
                    raise

    _restore_mentions(claims, entities)
    # Entity notes accumulate across historical runs. Only entities supported by
    # this run's selected claims belong in its graph; otherwise removed evidence
    # can leave stale, disconnected nodes behind.
    active_entity_keys = {key for claim in claims for key in claim.get("entities", [])}
    entities = [entity for entity in entities if entity.get("key") in active_entity_keys]
    return claims, entities


def _document_roles(claims, entities):
    """Link an explicitly numbered participant to a unique role in that document."""
    people = {e["name"].casefold(): e["key"] for e in entities
              if e.get("entity_type") == "person" and e.get("name")}
    by_file = defaultdict(list)
    for c in claims:
        c.pop("_local_roles", None)
        if c.get("source_file_id"):
            by_file[c["source_file_id"]].append(c)
    for rows in by_file.values():
        roles = defaultdict(set)
        for c in rows:
            text = str(c.get("text",""))
            for name, key in people.items():
                if not re.fullmatch(r"(?:person|subject|individual|witness|suspect|officer|employee) [a-z0-9]+",name):
                    continue
                match = re.search(r"\b"+re.escape(name)+r"\s*:\s*(?:an? |the )?([\w-]+)(?:\s+(?:inside|outside|at|from|in|on)\b|[.,;]|$)", text,re.I)
                if match and match[1].lower() not in {"person","individual","unknown","unidentified"}:
                    roles[match[1].lower()].add(key)
                desc = re.search(r"\b"+re.escape(name)+r"\s*:\s*[^.;:]{0,45}?\bwearing (?:an? |the )?([\w-]+ [\w-]+)",text,re.I)
                if desc:
                    roles["wearing "+desc[1].lower()].add(key)
        active = None
        for c in rows:
            text = str(c.get("text","")).lower()
            text = re.sub(r"\bwearing (?:an?|the) ", "wearing ", text)
            if re.search(r"\b(?:another|second|other|different|unknown|unidentified) (?:person|individual)\b",text) or "states:" in text:
                active = None
            refs = {}
            for phrase, keys in roles.items():
                if len(keys)!=1 or not re.search(r"\b"+re.escape(phrase)+r"\b",text):
                    continue
                key = next(iter(keys))
                if phrase.startswith("wearing "):
                    if re.search(r"\bthe (?:person|individual) (?:was |is )?"+re.escape(phrase)+r"\b",text):
                        active = key
                else:
                    refs[phrase] = key
            if active and re.search(r"\bthe (?:person|individual)\b",text):
                refs["the person" if "the person" in text else "the individual"] = active
            if refs:
                c["_local_roles"] = refs
                c["entities"] = list(dict.fromkeys([*(c.get("entities") or []),*refs.values()]))


def _restore_mentions(claims, entities):
    """Restore omitted mentions only when the case has a unique matching name."""
    _document_roles(claims, entities)
    recover_context(claims, entities)
    names = defaultdict(set)
    # Recover explicitly marked inventory identifiers and unconfirmed descriptions.
    known = {str(e.get("name", "")).casefold(): e["key"] for e in entities if e.get("key")}
    for claim in claims:
        text = str(claim.get("text") or "")
        mentions = re.findall(r"\b(?:marked|labelled|labeled|numbered)\s+([A-Z]{1,6}-?\d+\w*)\b", text, re.I)
        mentions += re.findall(r"\b(?:identifies|identify|identified)\s+the\s+([\w-]+(?:\s+[\w-]+){0,3}?)\s+(?:seen|as)\b", text, re.I)
        for match in re.finditer(r"\b(badge|card|token)\s+([A-Z]{1,6}-?\d+\w*)\b",text,re.I):
            name = match[0].casefold()
            key = known.get(name)
            if not key:
                key = naming.entity_key("device",match[0])
                known[name] = key
                entities.append(dict(key=key,name=match[0],entity_type="device",claims=[],evidence=[]))
            if key not in (claim.get("entities") or []):
                claim["entities"] = [*(claim.get("entities") or []), key]
        for label in mentions:
            key = known.get(label.casefold())
            if not key:
                key = naming.entity_key("device", label)
                known[label.casefold()] = key
                entities.append(dict(key=key, name=label, entity_type="device", claims=[], evidence=[]))
            if key not in (claim.get("entities") or []):
                claim["entities"] = [*(claim.get("entities") or []), key]
    for entity in entities:
        label = str(entity.get("name") or "").strip()
        key = entity.get("key")
        if not key or not label:
            continue
        kind = entity.get("entity_type")
        if kind == "person" and label[:1].isupper():
            names[label].add(key)
            if len(label.split()) > 1 and len(label.split()[0]) >= 3:
                names[label.split()[0]].add(key)
        elif kind == "place" and len(label) >= 4:
            names[label].add(key)
            if label.lower().endswith(" desk"):
                names[label[:-5]].add(key)
        elif re.fullmatch(r"[A-Za-z]+-?\d+", label):
            names[label].add(key)
            if kind in ("account", "place") and any(re.search(
                    r"\b(?:marked|labelled|labeled|badge|cabinet|crate|serial)\s+" + re.escape(label) + r"\b",
                    str(c.get("text") or ""), re.I) for c in claims):
                entity["entity_type"] = "device"
        if kind in ("account", "place", "device") and re.search(
                r"\b(?:crate|badge|cabinet|container|case|pouch|box)\s+(?:labeled\s+)?[a-z]+-?\d+\b", label, re.I):
            entity["entity_type"] = "device"
        if re.fullmatch(r"(?:electronic |access |dispatch |inventory )?(?:log|sheet|record)", label, re.I):
            entity["entity_type"] = "record"
    place_labels = sorted({e["name"] for e in entities if e.get("entity_type") == "place" and e.get("name")}, key=len, reverse=True)
    # Match the longest place at each offset. A short form may still occur separately.
    places = re.compile(r"\b(?:" + "|".join(re.escape(x).replace(r"\ ", "[ -]") for x in place_labels) + r")\b", re.I) if place_labels else None
    role_labels = {e["key"]: e.get("name", "").casefold() for e in entities if e.get("key") and e.get("name")}
    for claim in claims:
        text = str(claim.get("text") or "")
        literal_places = {m[0].lower().replace("-", " ") for m in places.finditer(text)} if places else set()
        keys = list(claim.get("entities") or [])
        if re.search(r"\b(?:scheduled?|schedules|planned)\b", text, re.I) and claim.get("claim_id"):
            event_id = "EVENT-" + claim["claim_id"]
            if event_id not in keys:
                keys.append(event_id)
            if not any(e.get("key") == event_id for e in entities):
                clocks = re.findall(r"\b\d{1,2}:\d{2}\b", text)
                action = re.search(r"\b(collection|delivery|pickup|dispatch|transfer|departure|arrival)\b",
                                   re.split(r"\b(?:schedul\w*|planned)\b", text, flags=re.I)[-1], re.I)
                title = "Scheduled " + (action[0].lower() if action else "event")
                if clocks:
                    title += " · " + clocks[-1]
                entities.append({"key": event_id, "name": title,
                                 "entity_type": "event", "claims": [claim["claim_id"]],
                                 "evidence": [claim.get("source_file_id")]})
        for name, matches in names.items():
            # A short literal can have both an exact node and several possible full names.
            # Restore only the literal ID, then let scoped identity resolution handle it.
            if len(matches)>1 and re.search(r"\b"+re.escape(name)+r"\b",text):
                exact = known.get(name.casefold())
                if exact in matches and exact.startswith("PERSON-") and not re.search(
                        r"\b"+re.escape(name)+r"\s+[A-Z][a-z]+\b",text):
                    matches = {exact}
            if name.casefold() in {"gate", "entrance", "desk"}:
                continue
            if len(matches) == 1 and re.search(r"\b" + re.escape(name) + r"\b", text, re.I):
                key = next(iter(matches))
                if key.startswith("PLACE-") and name.lower().replace("-", " ") not in literal_places:
                    continue
                if key.startswith("PERSON-") and not re.search(r"\b" + re.escape(name) + r"\b", text):
                    continue
                if key.startswith("PERSON-") and len(name.split()) == 1 and re.search(
                        r"\b" + re.escape(name) + r"\s+[A-Z][a-z]+\b", text):
                    continue
                if key not in keys:
                    keys.append(key)
        # A role the source explicitly cannot identify is not a named person or device.
        for match in re.finditer(
                r"\b(?:could not|cannot|did not|unable to|couldn't) (?:identify|recognize|recognise) "
                r"(?:the |a |an )?(driver|rider|passenger|guard|visitor|witness|caller|employee|operator|courier|owner)\b"
                r"(?!\s+(?:of\s+)?(?:software|license|licence|card|device|program|file)\b)", text, re.I):
            role = match[1].lower()
            if not claim.get("claim_id"):
                continue
            keys = [k for k in keys if role_labels.get(k) != role]
            key = f"UNIDENTIFIED-{claim['claim_id']}-{role}"
            if key not in role_labels:
                name = f"Unidentified {role} · {claim['claim_id']}"
                entities.append(dict(key=key, name=name, entity_type="unknown_person", unidentified_role=role, claims=[], evidence=[]))
                role_labels[key] = name.casefold()
            if key not in keys:
                keys.append(key)
        claim["entities"] = keys


def _load_flags(case_id: str) -> list[dict]:
    flags = []
    for path in note_files(VaultWriter.get_writer().root / case_id / "flags", case_id, "flag"):
        try:
            flags.append(parse_note(path.read_text(encoding="utf-8"))[0])
        except Exception as exc:
            logger.warning("Could not read flag %s: %s", path.name, exc)
    return flags


def _raw_entity_meta(entities: list[dict]) -> tuple[dict, dict, dict]:
    """Extracted entities exactly as the vault holds them: {key: meta}, claim sets, evidence sets."""
    entity_meta: dict[str, dict] = {}
    claim_sets: dict[str, set] = {}
    evidence_sets: dict[str, set] = {}
    for ent in entities:
        key = ent.get("key", "")
        if key:
            entity_meta[key] = {
                "id": key,
                "label": "Unknown person" if key == "PERSON-UNKNOWN" else ent.get("name", key),
                "type": ent.get("entity_type", "unknown"),
                  **({"unidentified_role": ent["unidentified_role"]} if ent.get("unidentified_role") else {}),
            }
            claim_sets[key] = set(ent.get("claims", []))
            evidence_sets[key] = set(ent.get("evidence", []))
    return entity_meta, claim_sets, evidence_sets


def _resolve_references(claims, meta):
    """Resolve explicit same-claim antecedents only. Never alias a pronoun across claims."""
    for claim in claims:
        keys = claim.get("entities") or []
        text = str(claim.get("text") or "")
        for key in list(keys):
            word = str(meta.get(key, {}).get("label", "")).lower()
            if word not in {"him", "her", "them", "he", "she", "they"}:
                continue
            before = re.split(r"\b" + word + r"\b", text, maxsplit=1, flags=re.I)
            if len(before) != 2:
                continue
            people = [k for k, item in meta.items() if item["type"] == "person"
                      and k != key and re.search(r"\b" + re.escape(item["label"]) + r"\b", before[0], re.I)]
            if len(people) == 1 and re.search(r"[.!?]\s*$", before[0]) and word in {"he", "she", "they"}:
                keys = list(dict.fromkeys(people[0] if k == key else k for k in keys))
                claim["entities"] = keys


def identity_inputs(case_id: str) -> tuple[dict, list[dict], set[str]]:
    """What the Identity Resolution Agent needs: raw entities, claims, and phrases to ignore."""
    claims, entities = _load_vault_data(case_id)
    entity_meta, _, _ = _raw_entity_meta(entities)
    _resolve_references(claims, entity_meta)
    return entity_meta, claims, resolve_aliases(entity_meta, claims)[1]


def _load_identity_decisions(case_id: str) -> list[dict]:
    """The investigator's saved answers. Without them the graph keeps every candidate pair apart."""
    from .. import identity_store
    from ..db import get_connection
    try:
        conn = get_connection()
        try:
            return identity_store.load_decisions(conn, case_id)
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("Could not load identity decisions for %s: %s", case_id, exc)
        raise


def _build_graph(claims: list[dict], entities: list[dict],
                 decisions: list[dict] | None = None) -> tuple[dict, list, dict]:
    """
    Build a co-occurrence graph from vault data.

    Nodes = entities (people, accounts, phones, places, devices)
    Edges = co-occurrence in a claim (both entities appear in same claim)

    Returns:
        nodes: dict of {node_id: {id, label, type, claim_count, evidence_count}}
        edges: list of {source, target, weight, claims}
    """
    # Build entity metadata index. Claim/evidence IDs are sets so merges never double count.
    entity_meta, _, evidence_sets = _raw_entity_meta(entities)
    # Count claims from this run, excluding historical vault backlinks.
    claim_sets = {key: set() for key in entity_meta}

    # Identity resolution comes first: the graph never uses raw extracted names.
    # Only answers the investigator gave merge similar mentions; the rest stay apart.
    heuristic_aliases, dropped = resolve_aliases(entity_meta, claims)
    _resolve_references(claims, entity_meta)
    identity = resolve_identities(entity_meta, claims, heuristic_aliases, dropped, decisions or [])
    dynamic_aliases = identity.aliases
    for key in dropped:
        entity_meta.pop(key)
    for alias, canonical in dynamic_aliases.items():
        source = entity_meta.pop(alias)
        entity_meta[canonical].setdefault("aliases", []).append(source["label"])
        claim_sets[canonical] |= claim_sets.pop(alias)
        evidence_sets[canonical] |= evidence_sets.pop(alias)
    for node, info in identity.review.items():
        if node in entity_meta:
            entity_meta[node]["review_status"] = info["status"]
            entity_meta[node]["identity_review_with"] = sorted(set(info["with"]))
            entity_meta[node]["description"] = (
                "Identity under review: may be the same as " + ", ".join(sorted(set(info["with"]))) +
                (" (skipped for now)." if info["status"] == "skipped" else "."))

    # Build co-occurrence edges from claims
    edge_weights: dict[tuple[str, str, str], int] = defaultdict(int)
    edge_claims: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    edge_relations: dict[tuple[str, str, str], dict[str, int]] = defaultdict(lambda: defaultdict(int))

    for claim in claims:
        claim_entities = []
        for ent_key in claim.get("entities", []):
            canonical = dynamic_aliases.get(ent_key, ent_key)
            if canonical in entity_meta and canonical not in claim_entities:
                claim_entities.append(canonical)
        claim_id = claim.get("claim_id", "")
        for role_item in claim.get("roles") or []:
            if not isinstance(role_item, dict):
                continue
            try:
                role_key = naming.entity_key("person", str(role_item.get("entity", "")))
            except ValueError:
                continue
            role_key = dynamic_aliases.get(role_key, role_key)
            if role_key in claim_entities and role_key in entity_meta:
                role = str(role_item.get("role") or "").strip()
                if role:
                    entity_meta[role_key].setdefault("role_evidence", []).append({
                        "role": role, "claim_id": claim_id,
                        "source_file_id": claim.get("source_file_id"),
                    })

        # Ensure all entities appear as nodes
        for ent_key in claim_entities:
            entity_meta.setdefault(ent_key, {"id": ent_key, "label": ent_key, "type": "unknown"})
            claim_sets.setdefault(ent_key, set()).add(claim_id)

        wording = claim.get("text", "")
        source = str(claim.get("source_ref") or "")
        speaker = re.search(r", speaker ([^,]+)",source)
        subject = re.search(r", subject ([^,]+)",source)
        if speaker and ", statement" in source:
            wording = re.sub(r"\bI\b",lambda _:speaker[1],wording)
        if subject:
            wording = re.sub(r"^(He|She)\b",lambda _:subject[1],wording)
        roles = claim.get("_local_roles", {})
        if roles:
            def role_label(match):
                actor = roles[match[0].lower()]
                return entity_meta.get(dynamic_aliases.get(actor,actor),{}).get("label",match[0])
            wording = re.sub(r"\b(?:"+"|".join(map(re.escape,roles))+r")\b",role_label,wording,flags=re.I)
        for key in claim_entities:
            if claim.get("source_file_id"):
                evidence_sets[key].add(claim["source_file_id"])
            for alias in entity_meta[key].get("aliases", []):
                if not re.search(r"\b" + re.escape(entity_meta[key]["label"]) + r"\b", wording):
                    wording = re.sub(r"\b" + re.escape(alias) + r"\b", lambda _: entity_meta[key]["label"], wording)
        # Add edges for all pairs
        for i, e1 in enumerate(claim_entities):
            for e2 in claim_entities[i + 1:]:
                if e1 == e2:
                    continue
                relation = _infer_relation(wording, e1, e2, entity_meta)
                left, right = e1, e2
                if relation == "mentioned_together":
                    relation = _infer_relation(wording, e2, e1, entity_meta)
                    left, right = e2, e1
                if relation == "mentioned_together":
                    left, right = sorted((e1, e2))
                key = (left, right, relation)
                edge_weights[key] += 1
                if "EVENT-" + claim_id in key[:2]:
                    relation = "mentioned_in_schedule"
                edge_relations[key][relation] += 1
                if claim_id:
                    edge_claims[key].append(claim_id)

    for key, meta in entity_meta.items():
        meta["claim_count"] = len(claim_sets.get(key, ()))
        meta["evidence_count"] = len(evidence_sets.get(key, ()))

    edges = [
        {
            "source": k[0],
            "target": k[1],
            "weight": w,
            "claims": edge_claims[k],
            "directed_relations": [
                dict(source=k[0], target=k[1], relation=k[2], claim_id=cid)
                for cid in edge_claims[k] if k[2] != "mentioned_together"
            ],
            "relation": max(
                (r for r in edge_relations[k] if r != "mentioned_together"),
                key=edge_relations[k].get,
                default="mentioned_together",
            ),
            "relation_counts": dict(edge_relations[k]),
            "evidence_level": (
                "explicit_relation"
                if any(r != "mentioned_together" for r in edge_relations[k])
                else "co_occurrence"
            ),
        }
        for k, w in edge_weights.items()
    ]

    # Possible but unproven matches are shown, never merged.
    distinct = {frozenset(dynamic_aliases.get(k, k) for k in (d["entity_a"], d["entity_b"]))
                for d in decisions or [] if d["decision"] == "different"}
    from .identity import source_disclaimer
    uncertain_pairs = {}
    for edge in edges:
        left, right = edge["source"], edge["target"]
        if (edge["relation"] in ("mentioned_together", "labelled")
                and entity_meta[left]["type"] == entity_meta[right]["type"] == "device"
                and (source_disclaimer(left, right, entity_meta, claims)
                     or frozenset((left, right)) in distinct and edge["relation"] == "labelled")):
            pair = frozenset((left, right))
            if pair in uncertain_pairs:
                prior = uncertain_pairs[pair]
                prior["claims"] = sorted(set(prior["claims"] + edge["claims"]))
                prior["weight"] = len(prior["claims"])
                edge["claims"] = []
                continue
            uncertain_pairs[pair] = edge
            edge.update(relation="identity_unconfirmed", evidence_level="uncertain", directed_relations=[])
    for generic, specific, certain in object_links(entity_meta, claims):
        if certain or frozenset((generic, specific)) in distinct:
            continue
        if any({edge["source"], edge["target"]} == {generic, specific} for edge in edges):
            continue
        edges.append({
            "source": min(generic, specific), "target": max(generic, specific), "weight": 0,
            "claims": sorted(claim_sets.get(generic, ())), "relation": "possibly_same_object (unconfirmed)",
            "relation_counts": {}, "evidence_level": "uncertain",
        })

    supported = {dynamic_aliases.get(k, k) for c in claims for k in c.get("entities") or []}
    entity_meta = {k: v for k, v in entity_meta.items() if k in supported}
    edges = [e for e in edges if e["source"] in entity_meta and e["target"] in entity_meta
             and e["source"] != e["target"] and e["claims"]]
    sources = {c.get("claim_id"): {k: c.get(k) for k in ("text","when","source_file_id","source_ref","claim_id")} for c in claims}
    for edge in edges:
        edge["quotes"] = [sources[k] for k in dict.fromkeys(edge["claims"]) if k in sources]
        edge["directed"] = edge["relation"] in {"seen_with","transferred","reported_presence","reported_moving_toward","reported_carrying","wearing","labelled","located_in","access_logged","pushed","placed_in","assaulted","took","carried","assigned_to","located_at","movement","observed"}
    node_ids = {node["id"] for node in entity_meta.values()}
    if len(node_ids) != len(entity_meta) or node_ids.intersection(dynamic_aliases):
        raise ValueError("Duplicate or unresolved canonical graph identity")
    return entity_meta, edges, dynamic_aliases


def _build_events(claims: list[dict], entity_meta: dict, aliases: dict[str, str]) -> list[dict]:
    """Expose source-backed claims as events without inventing actions."""
    events = []
    for claim in claims:
        text = str(claim.get("text") or "").strip()
        if not text:
            continue
        entity_ids = []
        for raw in claim.get("entities") or []:
            key = aliases.get(str(raw), str(raw))
            if key in entity_meta and key not in entity_ids:
                entity_ids.append(key)
        events.append({
            "id": claim.get("claim_id"),
            "type": claim.get("claim_type") or "statement",
            "text": text,
            "when": claim.get("when"),
            "source_file_id": claim.get("source_file_id"),
            "source_ref": claim.get("source_ref"),
            "entities": entity_ids,
        })
    return events


def _compute_degree_centrality(entity_meta: dict, edges: list) -> dict[str, int]:
    """Compute degree (number of direct connections) for each node."""
    degree: dict[str, int] = defaultdict(int)
    for edge in edges:
        if edge.get("evidence_level") == "uncertain":
            continue
        degree[edge["source"]] += 1
        degree[edge["target"]] += 1
    return dict(degree)


def _compute_suspiciousness(
    entity_meta: dict,
    degree: dict[str, int],
    edges: list,
) -> dict[str, float]:
    """
    Rank entities by suspiciousness score (0.0–1.0).

    Factors:
    - Degree centrality (normalized): 40%
    - Claim count (normalized): 40%
    - Evidence count (normalized): 20%
    """
    if not entity_meta:
        return {}

    max_degree = max(degree.values(), default=1) or 1
    max_claims = max(e.get("claim_count", 0) for e in entity_meta.values()) or 1
    max_evidence = max(e.get("evidence_count", 0) for e in entity_meta.values()) or 1

    scores: dict[str, float] = {}
    for node_id, meta in entity_meta.items():
        d_score = degree.get(node_id, 0) / max_degree
        c_score = meta.get("claim_count", 0) / max_claims
        e_score = meta.get("evidence_count", 0) / max_evidence
        scores[node_id] = round(0.4 * d_score + 0.4 * c_score + 0.2 * e_score, 3)

    return scores


def _find_clusters(entity_meta: dict, edges: list) -> dict[str, int]:
    """
    Simple union-find clustering.
    Returns {node_id: cluster_id}.
    """
    parent: dict[str, str] = {k: k for k in entity_meta}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for edge in edges:
        s, t = edge["source"], edge["target"]
        if s in parent and t in parent and edge.get("evidence_level") != "uncertain":
            union(s, t)

    # Assign numeric cluster IDs
    root_to_cluster: dict[str, int] = {}
    cluster_counter = 0
    result: dict[str, int] = {}
    for node_id in entity_meta:
        root = find(node_id)
        if root not in root_to_cluster:
            root_to_cluster[root] = cluster_counter
            cluster_counter += 1
        result[node_id] = root_to_cluster[root]

    return result


def _generate_leads(
    entity_meta: dict,
    suspiciousness: dict[str, float],
    degree: dict[str, int],
    top_n: int = 5,
    claims: list[dict] | None = None,
    flags: list[dict] | None = None,
) -> list[dict]:
    """Generate investigation lead suggestions for the top-N most suspicious entities."""
    ranked = sorted(suspiciousness.items(), key=lambda x: x[1], reverse=True)[:top_n]
    leads = []
    for node_id, score in ranked:
        meta = entity_meta.get(node_id, {})
        leads.append({
            "entity_id": node_id,
            "entity_label": meta.get("label", node_id),
            "entity_type": meta.get("type", "unknown"),
            "suspiciousness_score": score,
            "degree": degree.get(node_id, 0),
            "claim_count": meta.get("claim_count", 0),
            "suggestion": _lead_suggestion(node_id, meta, claims or [], flags or []),
        })
    return leads


def _lead_suggestion(node_id: str, meta: dict, claims: list[dict], flags: list[dict]) -> str:
    """What this case's claims say about the entity, and what to verify next."""
    etype = meta.get("type", "unknown")
    label = meta.get("label", node_id)
    mine = [c for c in claims if node_id in (c.get("entities") or [])]
    ids = {c.get("claim_id") for c in mine}
    cited = ", ".join(sorted(i for i in ids if i)[:6]) or "none"
    times = sorted({t for c in mine for t in re.findall(r"\b\d{1,2}:\d{2}\b", str(c.get("text") or ""))})
    window = f" between {times[0]} and {times[-1]}" if len(times) > 1 else (f" around {times[0]}" if times else "")

    parts = [f"Claims: {cited}."]
    disputed = [f"{f.get('claim_a')} vs {f.get('claim_b')}" for f in flags
                if effective_verdict(f) != "explained_away"
                and {f.get("claim_a"), f.get("claim_b")} & ids]
    if disputed:
        parts.append(f"Disputed: {'; '.join(disputed[:3])}.")
    if any(str(c.get("source_ref", "")).endswith(", badge assignment") for c in mine):
        parts.append("Badge assignment does not show who used the badge.")
    if any("cannot identify" in str(c.get("text") or "").lower() for c in mine):
        parts.append("The source says an identification could not be made.")

    if etype == "person":
        action = f"Get independent corroboration (CCTV or another witness) of {label}'s movements{window}."
    elif etype == "place":
        action = f"Ask for CCTV and entry records covering {label}{window}."
    elif etype == "credential" or (etype == "device" and "badge" in label.lower()):
        action = f"Establish who held {label}{window}; compare the raw access log with CCTV."
    elif etype in ("device", "object", "storage", "identifier"):
        action = f"Verify where {label} was{window} (stock record, photo, recovery search)."
    elif etype == "account":
        action = f"Request the statement and transaction history for {label}."
    elif etype == "phone":
        action = f"With lawful authority, request call records for {label}{window}."
    else:
        action = f"Verify the references to {label}."
    return " ".join(parts + ["Next: " + action])


async def run_network_analysis(case_id: str) -> dict:
    """
    Build the entity network graph for a case.

    Returns a dict with:
      - nodes: list of node objects
      - edges: list of edge objects
      - clusters: dict of {node_id: cluster_id}
      - suspiciousness: dict of {node_id: score}
      - investigation_leads: list of lead suggestions
      - summary: overall summary stats
    """
    claims, entities = _load_vault_data(case_id)

    entity_meta, edges, aliases = _build_graph(claims, entities, _load_identity_decisions(case_id))
    events = _build_events(claims, entity_meta, aliases)
    degree = _compute_degree_centrality(entity_meta, edges)
    suspiciousness = _compute_suspiciousness(entity_meta, degree, edges)
    clusters = _find_clusters(entity_meta, edges)
    canonical = [dict(c, entities=[aliases.get(e, e) for e in c.get("entities") or []]) for c in claims]
    from .snapshot import current_flags
    flags = current_flags(_load_flags(case_id), claims, {})
    for meta in entity_meta.values():
        meta["type"] = display_type(meta)
    leads = _generate_leads(entity_meta, suspiciousness, degree, claims=canonical, flags=flags)

    # Build final node list with all computed properties
    nodes = []
    for node_id, meta in entity_meta.items():
        nodes.append({
            **meta,
            "degree": degree.get(node_id, 0),
            "suspiciousness": suspiciousness.get(node_id, 0.0),
            "cluster": clusters.get(node_id, 0),
        })

    # Sort nodes by suspiciousness descending
    nodes.sort(key=lambda n: n["suspiciousness"], reverse=True)

    num_clusters = len(set(clusters.values())) if clusters else 0

    return {
        "case_id": case_id,
        "nodes": nodes,
        "edges": edges,
        "identity_review": {
            "pending": sum(1 for n in nodes if n.get("review_status") == "pending_review"),
            "skipped": sum(1 for n in nodes if n.get("review_status") == "skipped"),
        },
        "events": events,
        "disputes": dispute_overlay(events, flags, entity_meta),
        "clusters": clusters,
        "suspiciousness": suspiciousness,
        "investigation_leads": leads,
        "summary": {
            "total_entities": len(nodes),
            "total_edges": len(edges),
            "total_clusters": num_clusters,
            "total_claims": len(claims),
            "top_entity": nodes[0]["label"] if nodes else None,
        },
    }
