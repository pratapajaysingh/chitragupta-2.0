"""Entity clean-up: full source phrases, identifier aliases, incomplete phrases."""

from __future__ import annotations

import re

_IDENTIFIER = re.compile(r"\b[A-Z]{1,5}-?\d+[A-Z0-9]*\b", re.I)
# Words that cannot end a name: the phrase was cut before its noun.
_INCOMPLETE_END = {"count", "of", "the", "a", "an", "and", "or", "near", "at", "in", "to", "with", "main"}
_GENERIC = {"person", "unknown person", "the person", "shop", "store", "the shop", "the store"}


def source_phrase(value: str, source: str) -> str:
    """Finish words the model cut off, using the source text ("sales count" -> "sales counter")."""
    value = " ".join(value.split())
    flat = " ".join(source.split())
    if re.search(rf"(?<![\w-]){re.escape(value)}(?![\w-])", flat, re.I):
        return value
    match = re.search(rf"(?<![\w-]){re.escape(value)}[\w-]*", flat, re.I) if len(value) >= 3 else None
    return match.group() if match else value


def _words(label: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", label.lower()).split())


def object_links(meta: dict[str, dict], claims: list[dict]) -> list[tuple[str, str, bool]]:
    """Link "cooler" to "blue insulin cooler LC-42": (generic id, specific id, certain).

    Certain only if every claim naming the generic object says "the <noun>" and comes
    from a file that names exactly one identified object of that kind.
    """
    identified: dict[str, list[str]] = {}
    for key, m in meta.items():
        if m["type"] == "device" and _IDENTIFIER.search(m["label"]):
            words = _words(_IDENTIFIER.sub("", m["label"])).split()
            if len(words) > 1:
                identified.setdefault(words[-1], []).append(key)
    links = []
    for key, m in meta.items():
        words = _words(m["label"]).split()
        if m["type"] != "device" or not words or _IDENTIFIER.search(m["label"]):
            continue
        noun = words[-1]
        matches = identified.get(noun, [])
        if len(matches) != 1:
            continue
        mine = [c for c in claims if key in (c.get("entities") or [])]
        files = {c.get("source_file_id") for c in claims if matches[0] in (c.get("entities") or [])}
        certain = len(words) == 1 and bool(mine) and all(
            c.get("source_file_id") in files
            and re.search(rf"\bthe {noun}\b", str(c.get("text") or ""), re.I)
            and not re.search(rf"\b(?:a|an|another) (?:\w+ )?{noun}\b", str(c.get("text") or ""), re.I)
            for c in mine)
        links.append((key, matches[0], certain))
    return links


def person_aliases(keys) -> dict[str, str]:
    """{"PERSON-dev": "PERSON-dev-malik"} when only one full name starts with that first name."""
    people = {k for k in keys if k.startswith("PERSON-") and "unknown" not in k.lower()}
    aliases = {}
    for short in people:
        full = [k for k in people if k.startswith(short + "-")]
        if "-" not in short.removeprefix("PERSON-") and len(full) == 1:
            aliases[short] = full[0]
    return aliases


def clarification_candidates(meta: dict[str, dict], claims: list[dict]) -> list[dict]:
    """Return conservative same-entity questions; candidates are never auto-merged."""
    candidates = []
    keys = list(meta)
    for index, left in enumerate(keys):
        for right in keys[index + 1:]:
            a, b = meta[left], meta[right]
            if a.get("type") != b.get("type") or a.get("type") not in {"person", "place", "device"}:
                continue
            la, lb = _words(str(a.get("label", ""))), _words(str(b.get("label", "")))
            if not la or not lb or la == lb or min(len(la), len(lb)) < 3:
                continue
            # Ask only for plausible aliases: shared name token or identifier.
            shared_token = set(la.split()) & set(lb.split())
            ids_a = {x.upper() for x in _IDENTIFIER.findall(la)}
            ids_b = {x.upper() for x in _IDENTIFIER.findall(lb)}
            if not shared_token and not ids_a.intersection(ids_b):
                continue
            evidence = []
            for claim in claims:
                ent = set(claim.get("entities") or [])
                if left in ent or right in ent:
                    evidence.append({"claim_id": claim.get("claim_id"), "text": str(claim.get("text") or "")[:240]})
            if not evidence:
                continue
            candidates.append({"entity_a": left, "label_a": a.get("label", left),
                               "entity_b": right, "label_b": b.get("label", right),
                               "question": f"Are ‘{a.get('label', left)}’ and ‘{b.get('label', right)}’ the same {a.get('type')}?",
                               "evidence": evidence[:4], "status": "needs_user_review"})
    return candidates


def resolve_aliases(meta: dict[str, dict], claims: list[dict]) -> tuple[dict[str, str], set[str]]:
    """Return ({alias id: canonical id}, {ids of incomplete phrases to drop})."""
    text = " ".join(" ".join(str(c.get("text") or "").split()) for c in claims).lower()
    dropped = set()
    for key, m in meta.items():
        label = _words(m["label"])
        if label and m["type"] in ("place", "device") and label.split()[-1] in _INCOMPLETE_END:
            dropped.add(key)

    aliases: dict[str, str] = {}
    live = [k for k in meta if k not in dropped]
    labels = {k: _words(meta[k]["label"]) for k in live}

    def merge(group: list[str]) -> None:
        group = [k for k in group if k not in aliases]
        if len(group) > 1:
            best = max(group, key=lambda k: (len(labels[k]), k))
            aliases.update({k: best for k in group if k != best})

    # Same type and identical label.
    same: dict[tuple, list[str]] = {}
    for k in live:
        if labels[k] not in _GENERIC and len(labels[k]) >= 6:
            same.setdefault((meta[k]["type"], labels[k]), []).append(k)
    for group in same.values():
        merge(group)

    merge_people = person_aliases(k for k in live if meta[k]["type"] == "person")
    aliases.update(merge_people)

    # "reception" and "reception desk" name the same spot.
    for short in (k for k in live if meta[k]["type"] == "place"):
        for long in live:
            if meta[long]["type"] == "place" and labels[long] == labels[short] + " desk":
                merge([short, long])

    # Devices with one identifier: "B-17" and "badge B-17".
    by_id: dict[str, list[str]] = {}
    for k in live:
        ids = _IDENTIFIER.findall(meta[k]["label"])
        # The model may type one object as device, place or account ("C3", "cabinet C3").
        if meta[k]["type"] in ("device", "place", "account") and len(ids) == 1 \
                and _IDENTIFIER.sub("", meta[k]["label"]).count(" ") <= 1:
            by_id.setdefault(ids[0].upper(), []).append(k)
    for ident, group in by_id.items():
        described = [_words(_IDENTIFIER.sub("", meta[k]["label"])) for k in group]
        kinds = {d.split()[-1] for d in described if d}
        if len(kinds) <= 1:  # "badge B-17" and "door B-17" stay separate
            merge(group)

    # Places: a shorter name that the source only uses as a variant of one longer name.
    places = [k for k in live if meta[k]["type"] == "place"]
    for short in places:
        longer = []
        for k in places:
            if k == short or not labels[k].endswith(" " + labels[short]):
                continue
            prefix = labels[k][: -len(labels[short])].strip()
            # "Pharmacy stockroom" is the stockroom of a known "... Pharmacy".
            if any(labels[o] != labels[k] and labels[o].endswith(" " + prefix) for o in places):
                longer.append(k)
        if len(longer) == 1:
            merge([short, longer[0]])
    # "sales counter area" / "main sales counter": same head after dropping these two words.
    heads: dict[str, list[str]] = {}
    for k in places:
        head = re.sub(r"^main | area$", "", labels[k])
        if " " in head:
            heads.setdefault(head, []).append(k)
    for group in heads.values():
        merge(group)

    for generic, specific, certain in object_links({k: meta[k] for k in live}, claims):
        if certain:
            aliases[generic] = specific

    # Flatten chains so edges always point at a node that exists.
    for k in list(aliases):
        while aliases[k] in aliases:
            aliases[k] = aliases[aliases[k]]
    return aliases, dropped
