"""Generated sources and replay tests for the investigation pipeline."""
import asyncio
import json
import random
import sqlite3
from uuid import uuid4

import pytest

from app.agents import claims_builder, contradiction, coordinator, identity, network, snapshot
from app.agents.report import run_report_generation


def token():
    return uuid4().hex[:8]


@pytest.mark.parametrize("seed", [1, 42, 89])
def test_observation_scope_and_pairs(monkeypatch, seed):
    rng = random.Random(seed)
    hour, minute = rng.randrange(24), rng.randrange(54)
    clock = f"{hour:02}:{minute:02}"
    later = f"{hour:02}:{minute+4:02}"
    name = "Agent" + token()
    place = "Bay" + token()
    person = "PERSON-" + name.lower()

    def claim(text, when=clock):
        return dict(claim_id=token(), text=text, when=when, entities=[person, "DEVICE-" + place])

    async def overconfident(*args, **kwargs):
        pytest.fail("Compatible observations should not reach the model")

    monkeypatch.setattr(contradiction.llm_client, "chat_json", overconfident)
    for a, b in [
        (claim(f"{place} was listed as present."), claim(f"{place} was not found.", later)),
        (claim(f"{name} headed toward the {place}."), claim(f"I saw {name} in the {place}.")),
        (claim(f"{name} entered the {place}."), claim(f"I did not see {name} enter the {place}.")),
        (claim(f"{name} left the {place}."), claim(f"{name} did not leave the {place}.", later)),
    ]:
        for x, y in ((a, b), (b, a)):
            assert not contradiction._detect_conflicts([x, y], 15)
            assert asyncio.run(contradiction._compare_claim_pair(x, y)) is None

    a = claim(f"{name} entered the {place}.")
    b = claim(f"{name} did not enter the {place}.")
    state, = contradiction._detect_conflicts([
        claim(f"{place} was present."), claim(f"{place} was absent.")], 15)
    assert state["conflict_type"] == "state"
    rows = [a, b, dict(b), dict(a)]
    rng.shuffle(rows)
    flag, = contradiction._detect_conflicts(rows, 15)
    assert flag["conflict_type"] == "movement"
    reverse = dict(flag, claim_a=flag["claim_b"], claim_b=flag["claim_a"])
    assert len(snapshot.current_flags([flag, reverse, dict(flag, conflict_type="count")], rows, {})) == 2


@pytest.mark.parametrize("kind,suffix", [
    ("place", "desk"), ("place", "door"), ("device", "panel"), ("device", "controller")
])
def test_physical_identity_and_relations(kind, suffix):
    a, b, c = token(), token(), token()
    label = "Zone" + token()
    meta = {a: dict(label=label, type=kind), b: dict(label=f"{label} {suffix}", type=kind),
            c: dict(label=label, type="person")}
    claim = dict(claim_id=token(), text=f"{label} {suffix} is located in {label}.",
                 entities=[a, b, c], source_file_id=token())
    decisions = [dict(entity_a=a, entity_b=k, decision="same") for k in (b, c)]
    assert not identity.resolve_identities(meta, [claim], {a:b}, set(), decisions).aliases
    entities = [dict(key=k, name=m["label"], entity_type=m["type"]) for k, m in meta.items()]
    nodes, edges, _ = network._build_graph([claim], entities, decisions)
    assert set(nodes) == {a, b, c}
    edge, = [e for e in edges if {e["source"], e["target"]} == {a, b}]
    assert edge["directed_relations"] == [
        dict(source=b, target=a, relation="located_in", claim_id=claim["claim_id"])]


def test_identifier_cannot_bridge_two_kinds():
    keys = [token() for _ in range(3)]
    code = f"Z-{random.randrange(100, 999)}"
    meta = {k: dict(type="device", label=label)
            for k, label in zip(keys, (code, "badge " + code, "reader " + code))}
    decisions = [dict(entity_a=keys[0], entity_b=k, decision="same", canonical_entity=k) for k in keys[1:]]
    assert identity.resolve_identities(meta, [], {}, set(), decisions[:1]).aliases == {keys[0]:keys[1]}
    aliases = identity.resolve_identities(meta, [], {}, set(), decisions).aliases
    assert len(aliases) == 1


@pytest.mark.parametrize("seed", [3, 9])
def test_replay_report_audit_and_graph(client, test_db, officer_headers, judge_headers, monkeypatch, seed):
    rng = random.Random(seed)
    user = test_db.execute("SELECT user_id FROM users LIMIT 1").fetchone()[0]
    case = f"CASE-{rng.randrange(1000, 99999)}"
    other = f"CASE-{rng.randrange(100000, 999999)}"
    title, other_title = token(), token()
    for key, name in ((case, title), (other, other_title)):
        test_db.execute("INSERT INTO cases VALUES (?,?,?,?)", (key, name, user, "2025-01-01"))
    place = "Port" + token()
    person = "Pat" + token()
    clock = f"{rng.randrange(22):02}:{rng.randrange(60):02}"
    count = rng.randrange(2, 6)
    action = "did not enter" if seed == 9 else "entered"
    row = f"23:59,{person} {action} {place} at {clock}.\n"
    payload = ("recorded_at,statement\n" + row * count).encode()
    endpoint = f"/cases/{case}"
    res = client.post(endpoint+"/evidence", headers=officer_headers, files={"upload": (token()+".csv", payload)})
    assert res.status_code == 201, res.text
    file_id = res.json()["file_id"]
    extract = coordinator.run_extraction

    async def duplicate(*args):
        rows = await extract(*args)
        rows.append(dict(rows[0]))
        rng.shuffle(rows)
        return rows

    async def classify(*args):
        return dict(when="23:59", text=f"enter {place} at {clock}.",
                    entities=[dict(type="person", value=person), dict(type="place", value=place)])

    async def no_conflict(*args, **kwargs):
        return {"conflict": False}

    monkeypatch.setattr(coordinator, "run_extraction", duplicate)
    monkeypatch.setattr(claims_builder, "_classify_extraction", classify)
    monkeypatch.setattr(contradiction.llm_client, "chat_json", no_conflict)
    for _ in range(2):
        run = coordinator._create_run(test_db, case, user)
        asyncio.run(coordinator._run_pipeline(case, run, user))
        report = coordinator.get_analysis_result(case, run)
        assert report["case_name"] == title
        state = report["global_case_state"]
        assert len(state["duplicate_extractions"]) == 1
        assert state["duplicate_extractions"][0]["retained_claim_id"] in state["claim_ids"]
        assert len(report["all_claims"]) == len(report["timeline"]) == count
        assert {item["when"] for item in report["timeline"]} == {clock}
        assert len({item["source_ref"] for item in report["timeline"]}) == count
        assert report["evidence_inventory"][0]["claims_count"] == count
        assert client.get(endpoint+"/claims", headers=officer_headers).json()["count"] == count
        timeline = client.get(endpoint+"/timeline", headers=officer_headers).json()
        assert sum(e[3] == file_id for e in timeline["events"]) == count
        graph = client.get(endpoint+"/graph", headers=officer_headers).json()
        edge, = graph["edges"]
        assert edge["weight"] == count and set(edge["claims"]) == set(state["claim_ids"])
        if seed == 9:
            assert edge["evidence_level"] == "co_occurrence"
        assert all(action in claim["text"] for claim in report["all_claims"])
        assert all(n["claim_count"] == count for n in graph["nodes"])

    audit = client.get(endpoint+"/audit", headers=officer_headers).json()["logs"]
    assert any(time and actor == "Analysis agent" and file_id in detail for time, actor, detail in audit)
    assert any(run in detail and state["claim_ids"][0] in detail for _, _, detail in audit)
    assert "entered" not in json.dumps(audit)
    with pytest.raises(sqlite3.IntegrityError):
        test_db.execute("DELETE FROM audit_log WHERE case_id=?", (case,))
    updated = token()
    test_db.execute("UPDATE cases SET name=? WHERE case_id=?", (updated, case))
    text = client.get(endpoint+"/report/download", headers=judge_headers).text
    assert updated in text and other_title not in text and file_id in text
    assert asyncio.run(run_report_generation(other))["case_name"] == other_title
    test_db.execute("UPDATE cases SET name='  ' WHERE case_id=?", (case,))
    assert asyncio.run(run_report_generation(case))["case_name"] == "Case name unavailable"


@pytest.mark.parametrize("reverse", [True, False])
def test_disputed_observation_is_linked_once_and_identity_is_guarded(
        client, test_db, officer_headers, monkeypatch, reverse):
    case = client.post("/cases", json={"name": token()}, headers=officer_headers).json()["case_id"]
    user = test_db.execute("SELECT created_by FROM cases WHERE case_id=?", (case,)).fetchone()[0]
    endpoint = f"/cases/{case}"
    name, area, item = "Lee" + token(), "Atrium" + token(), "parcel" + token()
    clock = f"{random.randrange(19):02}:{random.randrange(60):02}"
    statements = [f"I saw {name} with a blue {item} in {area} at {clock}. The index mentions {area} desk.",
                  f"I saw {name} in {area} at {clock}. They were not carrying a sack or {item}."]
    if reverse:
        statements.reverse()
    rows = [f"{token()},{statement}" for statement in statements]
    csv = ("speaker,statement\n" + "\n".join(rows) + "\n").encode()
    file_id = client.post(endpoint+"/evidence", headers=officer_headers,
                          files={"upload": (token()+".csv", csv)}).json()["file_id"]

    async def classify(*args):
        return dict(when=clock, entities=[dict(type="person", value=name),
                                         dict(type="place", value=area),
                                         dict(type="place", value=area + " desk")])

    async def unexpected(*args, **kwargs):
        pytest.fail("A rule-based finding should not require a model")

    monkeypatch.setattr(claims_builder, "_classify_extraction", classify)
    monkeypatch.setattr(contradiction.llm_client, "chat_json", unexpected)
    monkeypatch.setattr(identity, "chat_json", unexpected)
    for _ in range(2):
        run = coordinator._create_run(test_db, case, user)
        asyncio.run(coordinator._run_pipeline(case, run, user))
        report = coordinator.get_analysis_result(case, run)
        flag, = report["contradictions_survived"]
        assert flag["conflict_type"] == "possession"
        assert {s["source_file_id"] for s in flag["sources"]} == {file_id}
        assert len({s["source_ref"] for s in flag["sources"]}) == 2
        assert client.get(endpoint+"/flags", headers=officer_headers).json()["count"] == 1
        review = test_db.execute("SELECT detail FROM audit_log WHERE case_id=? AND action='analysis.review' "
                                 "ORDER BY audit_id DESC LIMIT 1", (case,)).fetchone()[0]
        assert all(flag[k] in review for k in ("claim_a", "claim_b", "flag_id"))
    review_url = endpoint + "/flags/" + flag["flag_id"] + "/review"
    comment = token()
    response = client.post(review_url, headers=officer_headers, json=dict(decision="dismissed", comment=comment))
    assert response.status_code == 200
    state = report["global_case_state"]
    assert asyncio.run(contradiction.run_contradiction_check(case, run, state)) == [flag["flag_id"]]
    stored, = client.get(endpoint+"/flags", headers=officer_headers).json()["flags"]
    assert stored["reviewer_comment"] == comment and stored["reviewer_decision"] == "dismissed"
    question, = client.get(endpoint+"/identity/questions", headers=officer_headers).json()["questions"]
    assert question["identity_limit"] and question["suggestion"]["recommendation"] != "same_entity"
    a, b = question["entity_a"], question["entity_b"]
    for route, body in [("/identity/decisions", dict(entity_a=a, entity_b=b)),
                        ("/identity-review", dict(left=a, right=b))]:
        response = client.post(endpoint+route, headers=officer_headers, json=dict(body, decision="same"))
        assert response.status_code == 409 and response.json()["detail"] == question["identity_limit"]


def test_retry_keeps_distinct_content_and_positions(test_db):
    user = test_db.execute("SELECT user_id FROM users LIMIT 1").fetchone()[0]
    case = "CASE-" + str(random.randrange(1000, 99999))
    test_db.execute("INSERT INTO cases VALUES (?,?,?,?)", (case, token(), user, "2025-02-01"))
    run = coordinator._create_run(test_db, case, user)
    row = dict(run_id=run, file_id=token(), source_ref=token(), extracted_text=token())
    rows = [row, dict(row, source_ref=token()), dict(row, file_id=token()), dict(row, extracted_text=token())]
    assert not coordinator._save_extractions(test_db, rows)
    trace = coordinator._save_extractions(test_db, rows[::-1])
    assert len({x["retained_claim_id"] for x in trace}) == len(rows)
    assert test_db.execute("SELECT COUNT(*) FROM extractions WHERE run_id=?", (run,)).fetchone()[0] == len(rows)


def test_validation_003_provenance_publication(client, test_db, officer_headers, judge_headers, monkeypatch):
    """Exercise actual local PDF bytes through publication with a stub entity provider."""
    import os
    from pathlib import Path
    from pypdf import PdfReader

    directory = os.getenv("VALIDATION_PDFS")
    if not directory:
        pytest.skip("Set VALIDATION_PDFS to the evidence directory")
    source = Path(directory) / "CASE-VALIDATION-003_EVIDENCE.pdf"
    pages = [page.extract_text() for page in PdfReader(source).pages]
    created = client.post("/cases", headers=officer_headers, json={"name": "Local provenance replay"})
    assert created.status_code == 201
    case = created.json()["case_id"]
    endpoint = f"/cases/{case}"
    uploaded = client.post(endpoint + "/evidence", headers=officer_headers,
                           files={"upload": (source.name, source.read_bytes())})
    assert uploaded.status_code == 201
    file_id = uploaded.json()["file_id"]

    async def provider(messages, **kwargs):
        if "Classify independent evidence rows" in messages[0]["content"]:
            payload = json.loads(messages[-1]["content"])
            return {"items": [{"index": row["index"], "entities": []} for row in payload]}
        if "Each key is an independent pair" in messages[0]["content"]:
            return {key: False for key in json.loads(messages[-1]["content"])}
        pytest.fail("Unexpected provider call during local replay")

    monkeypatch.setattr(claims_builder.llm_client, "chat_json", provider)
    user = test_db.execute("SELECT created_by FROM cases WHERE case_id=?", (case,)).fetchone()[0]
    run = coordinator._create_run(test_db, case, user)
    asyncio.run(coordinator._run_pipeline(case, run, user))
    result = coordinator.get_analysis_result(case, run)
    assert result["all_claims"]
    by_id = {claim["claim_id"]: claim for claim in result["all_claims"]}
    for claim in by_id.values():
        context = claim["context"]
        loc = context["source_location"]
        assert context["source_excerpt"] == pages[loc["page"] - 1][loc["start"]:loc["end"]]
        assert context["supplied_artifact_id"] == file_id

    graph_response = client.get(endpoint + "/graph", headers=officer_headers)
    assert graph_response.status_code == 200
    graph = graph_response.json()
    timeline_response = client.get(endpoint + "/timeline", headers=officer_headers)
    assert timeline_response.status_code == 200
    timeline = timeline_response.json()
    report_response = client.get(endpoint + "/report", headers=judge_headers)
    assert report_response.status_code == 200
    report = report_response.json()
    for event in graph["events"]:
        assert event["context"]["source_excerpt"] == by_id[event["id"]]["context"]["source_excerpt"]
    for event in report["timeline"]:
        assert event["context"]["event_time"] == event["when"]
    assert {event["claim_id"] for event in graph["timeline_events"]} == {
        event["claim_id"] for event in report["timeline"]}
    from app.agents.report_integrity import verify
    focused = client.get(endpoint + "/report?objective=identity", headers=judge_headers).json()
    verify(focused, case, run)
    assert focused["investigation_objective"] == "identity"
    assert focused["original_report_hash"] == result["report_hash_sha256"]
    assert report["case_summary"]["candidate_flags"] >= report["case_summary"]["contradictions_survived"]
    text = client.get(endpoint + "/report/download", headers=judge_headers).text
    assert "Integrity verified" in text
    if artifact_path := os.getenv("CHITRAGUPTA_QA_ARTIFACTS"):
        output = Path(artifact_path)
        output.mkdir(parents=True, exist_ok=True)
        for name, data in (("graph", graph), ("timeline", timeline), ("report", report)):
            (output / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        (output / "report.txt").write_text(text, encoding="utf-8")
