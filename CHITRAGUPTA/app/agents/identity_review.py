"""Case scoped identity decisions for graph construction."""
import json
import re
from difflib import SequenceMatcher
from threading import RLock

from ..vault.writer import VaultWriter

_lock = RLock()


def _path(case_id):
    if not re.fullmatch(r"CASE-\d{3,}", case_id):
        raise ValueError("Invalid case ID")
    return VaultWriter.get_writer().root / case_id / "identity_decisions.json"


def decisions(case_id):
    path = _path(case_id)
    with _lock:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def candidates(meta, records):
    answered = {frozenset((r["left"], r["right"])) for r in records}
    result = []
    keys = sorted(meta)
    for i, left in enumerate(keys):
        for right in keys[i + 1:]:
            if frozenset((left, right)) in answered:
                continue
            a, b = (str(meta[k]["label"]).lower() for k in (left, right))
            ids_a = set(re.findall(r"\b[a-z]{1,5}-?\d+\b", a))
            ids_b = set(re.findall(r"\b[a-z]{1,5}-?\d+\b", b))
            if meta[left]["type"] != meta[right]["type"] and not (ids_a & ids_b):
                continue
            if ids_a and ids_b and ids_a != ids_b:
                continue
            if a == b or (ids_a & ids_b) or a in b or b in a or SequenceMatcher(None, a, b).ratio() >= 0.84:
                result.append({"left": left, "right": right, "left_label": meta[left]["label"],
                               "right_label": meta[right]["label"]})
    return result


def save_decision(case_id, left, right, decision, user_id):
    if decision not in {"same", "different", "skip"} or left == right:
        raise ValueError("Invalid decision")
    from .network import _load_vault_data
    _, entities = _load_vault_data(case_id)
    keys = {e["key"] for e in entities if e.get("key")}
    if left not in keys or right not in keys:
        raise ValueError("Unknown entity")
    path = _path(case_id)
    with _lock:
        rows = decisions(case_id)
        pair = {left, right}
        rows = [r for r in rows if {r["left"], r["right"]} != pair]
        rows.append(dict(left=left, right=right, decision=decision, user_id=user_id))
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        temp.replace(path)


def apply_decisions(aliases, records):
    # Explicit decisions take precedence over automatic aliases.
    protected = {k for r in records for k in (r["left"], r["right"])}
    result = {a: b for a, b in aliases.items() if a not in protected and b not in protected}
    for r in records:
        if r["decision"] == "same":
            a, b = r["left"], r["right"]
            while b in result:
                b = result[b]
            if a != b:
                result[a] = b
    for key in list(result):
        seen = set()
        target = key
        while target in result and target not in seen:
            seen.add(target)
            target = result[target]
        if target in seen:
            result.pop(key, None)
        else:
            result[key] = target
    return result
