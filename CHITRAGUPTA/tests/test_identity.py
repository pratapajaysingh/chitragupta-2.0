"""Identity Resolution: candidates -> agent suggestion -> user answer -> canonical graph."""

import asyncio
from unittest.mock import patch

from app.agents import identity
from app.agents.identity import (apply_person_decisions, candidate_pairs, normalise_suggestion,
                                 resolve_identities)
from app.agents.entity_resolve import resolve_aliases
from app.agents.network import _build_graph, identity_inputs
from app.llm import LLMError
from app.vault.writer import ClaimInput, EntityRef, VaultWriter

ENTITIES = [
    ("PERSON-dev-malik", "Dev Malik", "person"), ("PERSON-dev", "Dev", "person"),
    ("PERSON-leena-kapoor", "Leena Kapoor", "person"), ("PERSON-leena", "Leena", "person"),
    ("DEVICE-ac-17", "AC-17", "device"),
    ("DEVICE-sealed-blue-archival-case-labeled-ac-17", "sealed blue archival case labeled AC-17", "device"),
    ("DEVICE-b-41", "B-41", "device"), ("DEVICE-badge-b-41", "Badge B-41", "device"),
    ("PLACE-archive-room", "archive room", "place"), ("PLACE-reception", "reception", "place"),
]
CLAIMS = [
    ("CL-0001", "Dev Malik entered the archive room at 14:08.", ["PERSON-dev-malik", "PLACE-archive-room"]),
    ("CL-0002", "Dev passed reception at 14:18.", ["PERSON-dev", "PLACE-reception"]),
    ("CL-0003", "Leena Kapoor signed the register.", ["PERSON-leena-kapoor"]),
    ("CL-0004", "Leena carried the sealed blue archival case labeled AC-17.",
     ["PERSON-leena", "DEVICE-sealed-blue-archival-case-labeled-ac-17"]),
    ("CL-0005", "AC-17 was logged back into storage.", ["DEVICE-ac-17"]),
    ("CL-0006", "B-41 opened the archive door.", ["DEVICE-b-41", "PLACE-archive-room"]),
    ("CL-0007", "Badge B-41 was issued at reception.", ["DEVICE-badge-b-41", "PLACE-reception"]),
]


def data():
    claims_of = {}
    for cid, _text, keys in CLAIMS:
        for key in keys:
            claims_of.setdefault(key, []).append(cid)
    entities = [{"key": k, "name": n, "entity_type": t, "claims": claims_of.get(k, []), "evidence": ["EV-0001"]}
                for k, n, t in ENTITIES]
    claims = [{"claim_id": c, "text": t, "entities": e, "source_file_id": "EV-0001", "when": None}
              for c, t, e in CLAIMS]
    return claims, entities


def decision(a, b, answer, canonical=None, at="2026-01-01T00:00:00Z"):
    return {"entity_a": a, "entity_b": b, "decision": answer, "canonical_entity": canonical,
            "reviewed_by": "AJAY", "reviewed_at": at}


def labels(meta):
    return sorted(m["label"] for m in meta.values() if m["type"] != "place")


def test_object_description_and_unresolved_references():
    entities = [{"key": k, "name": label, "entity_type": kind} for k, label, kind in [
        ("D1", "ZX-93", "device"), ("D2", "yellow bag", "device"),
        ("P1", "him", "person"), ("L1", "across the street", "place")]]
    claims = [{"text": "A yellow canvas bag marked ZX-93 was found.", "entities": []},
              {"text": "The yellow bag was near him across the street.", "entities": ["D2", "P1", "L1"]},
              {"text": "ZX-93 was reported missing.", "entities": ["D1"]}]
    nodes, _, _ = _build_graph(claims, entities)
    assert set(nodes) == {"D1", "D2"}
    assert nodes["D1"]["review_status"] == "pending_review"
    nodes, _, _ = _build_graph(claims, entities, [decision("D1", "D2", "same", "D1")])
    assert set(nodes) == {"D1"}


def test_candidates_cover_the_expected_pairs_and_nothing_else():
    claims, entities = data()
    meta = {e["key"]: {"label": e["name"], "type": e["entity_type"]} for e in entities}
    pairs = {frozenset((p.label_a, p.label_b)) for p in candidate_pairs(meta, claims)}
    assert pairs == {
        frozenset(("Dev Malik", "Dev")), frozenset(("Leena Kapoor", "Leena")),
        frozenset(("AC-17", "sealed blue archival case labeled AC-17")),
        frozenset(("B-41", "Badge B-41")),
    }


def test_nothing_is_merged_without_an_answer_and_nodes_are_marked_for_review():
    claims, entities = data()
    meta, _edges, aliases = _build_graph(claims, entities, decisions=[])
    assert aliases == {}
    assert {"Dev Malik", "Dev", "B-41", "Badge B-41", "AC-17"} <= set(labels(meta))
    assert meta["PERSON-dev"]["review_status"] == "pending_review"
    assert meta["PERSON-dev-malik"]["identity_review_with"] == ["Dev"]


def test_same_answer_merges_references_into_one_canonical_node():
    claims, entities = data()
    meta, edges, aliases = _build_graph(
        claims, entities, [decision("PERSON-dev", "PERSON-dev-malik", "same", "PERSON-dev-malik")])
    assert aliases == {"PERSON-dev": "PERSON-dev-malik"}
    assert "PERSON-dev" not in meta
    node = meta["PERSON-dev-malik"]
    assert node["claim_count"] == 2 and node["aliases"] == ["Dev"] and "review_status" not in node
    touching = {e["source"] for e in edges} | {e["target"] for e in edges}
    assert "PERSON-dev" not in touching
    assert any({e["source"], e["target"]} == {"PERSON-dev-malik", "PLACE-reception"} for e in edges)


def test_user_can_choose_the_shorter_name_as_canonical():
    claims, entities = data()
    meta, _, aliases = _build_graph(claims, entities, [decision("PERSON-dev", "PERSON-dev-malik", "same", "PERSON-dev")])
    assert aliases == {"PERSON-dev-malik": "PERSON-dev"} and "PERSON-dev" in meta


def test_different_answer_keeps_two_nodes_without_review_status():
    claims, entities = data()
    meta, _, aliases = _build_graph(claims, entities, [decision("PERSON-dev", "PERSON-dev-malik", "different")])
    assert "PERSON-dev" in meta and "PERSON-dev-malik" in meta and aliases == {}
    assert "review_status" not in meta["PERSON-dev"]


def test_skipped_keeps_two_nodes_with_temporary_status():
    claims, entities = data()
    meta, _, _ = _build_graph(claims, entities, [decision("PERSON-dev", "PERSON-dev-malik", "skipped")])
    assert meta["PERSON-dev"]["review_status"] == "skipped"
    assert meta["PERSON-dev-malik"]["review_status"] == "skipped"


def test_name_heuristic_never_merges_a_candidate_pair_but_user_answer_does():
    claims, entities = data()
    raw = {e["key"]: {"label": e["name"], "type": e["entity_type"]} for e in entities}
    heuristic, dropped = resolve_aliases(raw, claims)
    assert heuristic.get("DEVICE-b-41") == "DEVICE-badge-b-41"  # old behaviour: silent merge
    result = resolve_identities(raw, claims, heuristic, dropped, [])
    assert "DEVICE-b-41" not in result.aliases
    result = resolve_identities(raw, claims, heuristic, dropped,
                                [decision("DEVICE-b-41", "DEVICE-badge-b-41", "same", "DEVICE-badge-b-41")])
    assert result.aliases["DEVICE-b-41"] == "DEVICE-badge-b-41"


def test_ambiguous_short_name_is_never_suggested_as_same():
    claims, _ = data()
    meta = {"PERSON-dev-malik": {"label": "Dev Malik", "type": "person"},
            "PERSON-dev-sharma": {"label": "Dev Sharma", "type": "person"},
            "PERSON-dev": {"label": "Dev", "type": "person"}}
    claims = [{"claim_id": "CL-1", "text": "x", "entities": list(meta)}]
    pair = candidate_pairs(meta, claims)[0]
    assert pair.ambiguous_with
    out = normalise_suggestion({"recommendation": "same_entity", "confidence": 0.95}, pair)
    assert out["recommendation"] == "needs_human_review"


def test_model_output_is_validated():
    claims, entities = data()
    meta = {e["key"]: {"label": e["name"], "type": e["entity_type"]} for e in entities}
    pair = candidate_pairs(meta, claims)[0]
    junk = normalise_suggestion({"recommendation": "merge_them_all", "confidence": "high"}, pair)
    assert junk["recommendation"] == "needs_human_review" and junk["confidence"] == 0.0
    weak = normalise_suggestion({"recommendation": "same_entity", "confidence": 0.2, "reason": "r"}, pair)
    assert weak["recommendation"] == "needs_human_review"
    good = normalise_suggestion({"recommendation": "same_entity", "confidence": 0.8,
                                 "identity_signals": ["a"], "questions_for_user": ["q?"]}, pair)
    assert good["recommendation"] == "same_entity" and good["questions_for_user"] == ["q?"]


def test_agent_sends_the_prompt_and_falls_back_when_model_is_down():
    claims, entities = data()
    meta = {e["key"]: {"label": e["name"], "type": e["entity_type"]} for e in entities}
    pair = next(p for p in candidate_pairs(meta, claims) if p.label_b == "Dev")
    context = identity.pair_context(pair, meta, claims)
    seen = {}

    async def fake(messages, **kw):
        seen["messages"] = messages
        return {"recommendation": "same_entity", "confidence": 0.8, "reason": "same site, 10 min apart"}

    with patch.object(identity, "chat_json", fake):
        out = asyncio.run(identity.review_pair(pair, context))
    assert out["source"] == "llm" and out["recommendation"] == "same_entity"
    assert seen["messages"][0]["content"].startswith("You are the Entity Identity Resolution Agent")
    assert "Dev Malik entered the archive room" in seen["messages"][1]["content"]

    async def down(*a, **k):
        raise LLMError("offline")

    with patch.object(identity, "chat_json", down):
        out = asyncio.run(identity.review_pair(pair, context))
    assert out["source"] == "heuristic" and out["recommendation"] == "needs_human_review"


def test_contradiction_stage_follows_the_same_answers():
    auto = {"PERSON-dev": "PERSON-dev-malik"}
    assert apply_person_decisions(auto, [decision("PERSON-dev", "PERSON-dev-malik", "different")]) == {}
    assert apply_person_decisions(auto, []) == auto
    assert apply_person_decisions({}, [decision("PERSON-leena", "PERSON-leena-kapoor", "same", "PERSON-leena-kapoor")]) \
        == {"PERSON-leena": "PERSON-leena-kapoor"}


def _seed_vault(case_id):
    writer = VaultWriter.get_writer()
    writer.ensure_case(case_id)
    writer.sync_evidence_note({
        "case_id": case_id, "file_id": "EV-0001", "original_filename": "statement.txt", "file_type": "txt",
        "size_bytes": 10, "sha256": "ab" * 32, "ledger_entry_no": 1, "status": "verified",
        "uploaded_by": "officer_17", "uploaded_at": "2026-01-01T10:00:00Z"})
    kinds = {"PERSON": "person", "DEVICE": "device", "PLACE": "place"}
    names = {k: (n, kinds[k.split("-")[0]]) for k, n, _ in ENTITIES}
    for cid, text, keys in CLAIMS:
        writer.write_claim(case_id, ClaimInput(
            claim_id=cid, source_file_id="EV-0001", source_ref="p1", claim_type="statement", text=text,
            when="2026-01-01T14:08:00Z", confidence=0.9,
            entities=tuple(EntityRef(names[k][1], names[k][0]) for k in keys)))


def test_api_question_answer_graph_round_trip(client, test_env, test_db, officer_headers, judge_headers):
    case_id = client.post("/cases", json={"name": "Archive"}, headers=officer_headers).json()["case_id"]
    _seed_vault(case_id)

    async def model(messages, **kw):
        return {"recommendation": "same_entity", "confidence": 0.82, "reason": "same building, ten minutes apart",
                "identity_signals": ["name contained"], "questions_for_user": ["same person?"]}

    with patch.object(identity, "chat_json", model):
        res = client.get(f"/cases/{case_id}/identity/questions", headers=officer_headers)
    assert res.status_code == 200
    body = res.json()
    assert body["pending"] == 4
    q = next(x for x in body["questions"] if x["label_b"] == "Dev")
    assert q["question"] == "Kya “Dev Malik” aur “Dev” ek hi person hain?"
    assert "14:08" in q["evidence_a"]["text"] and "14:18" in q["evidence_b"]["text"]
    assert q["suggestion"]["recommendation"] == "same_entity"

    graph = client.get(f"/cases/{case_id}/graph", headers=officer_headers).json()
    assert {"Dev Malik", "Dev"} <= {n["label"] for n in graph["nodes"]}
    assert graph["identity_review"]["pending"] == 8

    # Judges can read but not answer.
    body = {"entity_a": q["entity_a"], "entity_b": q["entity_b"], "decision": "same"}
    assert client.post(f"/cases/{case_id}/identity/decisions", json=body, headers=judge_headers).status_code == 403
    bad = client.post(f"/cases/{case_id}/identity/decisions", headers=officer_headers,
                      json={**body, "entity_b": "PERSON-nobody"})
    assert bad.status_code == 422

    saved = client.post(f"/cases/{case_id}/identity/decisions", json=body, headers=officer_headers)
    assert saved.status_code == 200
    assert saved.json() == {"entity_a": q["entity_a"], "entity_b": q["entity_b"], "decision": "same",
                            "canonical_entity": "PERSON-dev-malik", "reviewed_by": "officer_17"}

    graph = client.get(f"/cases/{case_id}/graph", headers=officer_headers).json()
    people = [n["label"] for n in graph["nodes"] if n["type"] == "person"]
    assert "Dev" not in people and people.count("Dev Malik") == 1

    skip = {"entity_a": "PERSON-leena", "entity_b": "PERSON-leena-kapoor", "decision": "skip"}
    assert client.post(f"/cases/{case_id}/identity/decisions", json=skip, headers=officer_headers).status_code == 200
    with patch.object(identity, "chat_json", model):
        again = client.get(f"/cases/{case_id}/identity/questions", headers=officer_headers).json()
    assert again["pending"] == 2 and again["skipped"] == 1  # Dev question is gone, Leena asked again later
    assert again["questions"][-1]["status"] == "skipped"


def test_placeholder_labels_are_not_treated_as_shortened_names():
    meta = {"PERSON-person-a": {"label": "Person A", "type": "person"},
            "PERSON-person-b": {"label": "Person B", "type": "person"},
            "PERSON-first-person": {"label": "First person", "type": "person"},
            "PERSON-person-in-a-grey-jacket": {"label": "person in a grey jacket", "type": "person"}}
    claims = [{"claim_id": "CL-1", "text": "x", "entities": list(meta)}]
    assert candidate_pairs(meta, claims) == []


def test_slow_identity_is_backgrounded_and_failures_cached(client, officer_headers, monkeypatch):
    import time
    from threading import Event
    case = client.post("/cases", json={"name":"Delayed"}, headers=officer_headers).json()["case_id"]
    _seed_vault(case)
    release = Event()
    calls = []

    async def slow(*args, **kw):
        calls.append(1)
        await asyncio.to_thread(release.wait, 2)
        raise LLMError("offline")

    monkeypatch.setattr(identity, "chat_json", slow)
    def questions():
        return client.get(f"/cases/{case}/identity/questions", headers=officer_headers).json()

    with client:
        try:
            started = time.monotonic()
            assert questions()["review_pending"]
            assert questions()["pending"] == 4
            assert time.monotonic() - started < 1
            assert len(calls) == 1
        finally:
            release.set()
        for _ in range(20):
            if not questions()["review_pending"]:
                break
            time.sleep(.05)
        assert questions()["pending"] == 4
        assert len(calls) == 4


def test_stale_different_answer_does_not_crash_graph():
    # Purged evidence may leave a decision referring to an entity absent from the vault.
    meta = {"DEVICE-sb-62": {"label": "SB-62", "type": "device"},
            "DEVICE-silver-box": {"label": "silver box SB-62", "type": "device"}}
    claims = [{"claim_id": "CL-1", "text": "silver box SB-62 found", "entities": list(meta),
               "source_ref": "page 1, chars 1-40", "source_file_id": "EV-0001"}]
    decisions = [
        {"entity_a": "DEVICE-sb-62", "entity_b": "DEVICE-silver-box", "decision": "same"},
        {"entity_a": "DEVICE-sb-62", "entity_b": "DEVICE-removed", "decision": "different"},
    ]
    result = resolve_identities(meta, claims, {}, set(), decisions)
    assert set(result.aliases) <= set(meta)
