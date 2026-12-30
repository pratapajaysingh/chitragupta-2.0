"""Phase 1 regressions use unrelated names and inputs, with no provider traffic."""
import asyncio
import json

from app.agents import checkpoints, claims_builder, contradiction, identity, network


def test_partial_response_retries_only_missing_and_ambiguous_rows(monkeypatch):
    calls = []

    async def provider(messages, **kwargs):
        rows = json.loads(messages[-1]["content"])
        calls.append([r["text"] for r in rows])
        if len(calls) == 1:
            return {"items": [{"index": 2, "entities": [{"type": "person", "value": "Uma"}]},
                              {"index": 0, "entities": []}, {"index": 0, "entities": []},
                              {"index": True, "entities": []}]}
        return {"items": [{"index": r["index"], "entities": []} for r in reversed(rows)]}

    monkeypatch.setattr(claims_builder.llm_client, "chat_json", provider)
    monkeypatch.setenv("PDF_CLASSIFICATION_BATCH_SIZE", "4")
    rows = [dict(file_type="pdf", file_id="F", source_ref=str(i), extracted_text=text)
            for i, text in enumerate(["First", "Next", "Uma arrived"])]
    cache = asyncio.run(claims_builder._pdf_batches(rows))
    assert calls == [["First", "Next", "Uma arrived"], ["First", "Next"]]
    assert cache["F", "2", "Uma arrived"]["entities"] == [{"type": "person", "value": "Uma"}]


def test_literal_entity_deduplication():
    items = [{"type": "object", "value": "carry-bag"}, {"type": "device", "value": "Carry bag"}]
    assert claims_builder._source_entities(items, "A carry\u2011bag") == [
        {"type": "device", "value": "carry\u2011bag"}]
    assert claims_builder._source_entities(items, "A carrier bag") is None


def test_checkpoint_matches_only_equivalent_sources(monkeypatch):
    cache, calls = {}, []

    class Journal:
        def key(self, name, payload):
            return name, json.dumps(payload)
        def read(self, key):
            return cache.get(key)
        def write(self, key, value):
            cache[key] = value
        def progress(self, *args):
            pass

    async def provider(messages, **kwargs):
        calls.append(1)
        return {"P0": False}

    monkeypatch.setattr(contradiction.llm_client, "chat_json", provider)
    token = checkpoints.current.set(Journal())
    try:
        a = dict(claim_id="A", text="A person arrived.", source_ref="page 1",
                 entities=["UNIDENTIFIED-A", "PLACE-port"])
        b = dict(claim_id="B", text="A person left.", entities=["PLACE-port"])
        for row in (a, dict(a, claim_id="C", entities=["PLACE-port", "UNIDENTIFIED-C"]),
                    dict(a, source_ref="page 2"), dict(a, entities=["PLACE-terminal"])):
            asyncio.run(contradiction._compare_batches([(row, b)], {}))
        assert len(calls) == 3
    finally:
        checkpoints.current.reset(token)


def test_departures_require_the_same_actor_and_time():
    person = "PERSON-lin"
    def check(text):
        return contradiction._check_departure_conflict(
            dict(text=text, entities=[person]), dict(text="Lin did not leave at 08:15.", entities=[person]))
    assert check("Lin saw Jules leave at 08:15.") is None
    assert check("Lin might leave at 08:15.") is None
    assert check("Lin left at 08:10 and returned at 08:15.") is None
    assert check("Lin crossed the atrium and left at 8:15.")["conflict_type"] == "departure"


def test_explicit_uncertainty_has_word_boundaries():
    meta = {"a": dict(label="K-92", type="device"), "b": dict(label="case", type="device")}
    assert identity.identity_limit("a", "b", meta, [dict(text="Unable to identify the case as K-92.")])
    assert not identity.identity_limit("a", "b", meta, [dict(text="Unable to identify the suitcase as K-92.")])


def test_passive_observation_and_negative_evidence():
    meta = {"p": dict(label="Lin", type="person"), "v": dict(label="van", type="device"),
            "d": dict(label="gate", type="place")}
    assert network._infer_relation("A van was spotted by Lin.", "p", "v", meta) == "observed"
    assert network._infer_relation("Lin went through the gate.", "p", "d", meta) == "movement"
    assert network._infer_relation("Lin was unable to confirm Lin carried a van.", "p", "v", meta) == "mentioned_together"


def test_coordinated_motion_and_association_are_not_possession():
    meta = {"p": dict(label="Lin", type="person"), "d": dict(label="exit", type="place"),
            "h": dict(label="hall", type="place"), "o": dict(label="green bag", type="device"),
            "u": dict(label="Unidentified", type="unknown_person")}
    text = "Lin crossed the hall and went through the exit."
    for key in ("d", "h"):
        assert network._infer_relation(text, "p", key, meta) == "movement"
    sighting = "I saw a person wearing a wool coat leave with a green bag."
    assert network._infer_relation(sighting, "u", "o", meta) == "seen_with"
    assert network._infer_relation("Lin left without a green bag.", "p", "o", meta) == "mentioned_together"


def test_unpublished_retry_does_not_leak_old_notes(monkeypatch, tmp_path):
    import sqlite3
    from app.agents import snapshot
    db = tmp_path / "runs.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE analysis_runs(case_id,run_id,status,result_json,started_at,error_detail)")
        conn.executemany("INSERT INTO analysis_runs VALUES (?,?,?,?,?,NULL)", [
            ("test", "old", "failed", None, 1),
            ("test", "new", "building_claims", None, 2)])
    conn.close()
    monkeypatch.setattr(snapshot, "get_connection", lambda: sqlite3.connect(db))
    assert snapshot.published_state("legacy") == {}
    for kind in ("claim", "flag", "entity"):
        assert snapshot.published_state("test")[kind + "_ids"] == []
