import asyncio
import json
from collections import Counter

from app.agents import contradiction, identity, timeline, network


def test_scoped_name_resolution():
    meta = {"P":dict(label="Anya Patel",type="person"),"S":dict(label="Anya",type="person")}
    rows = [dict(source_file_id="EV",source_ref="page 2, statement, speaker Jay Li",
                 text="I saw "+name+" enter.",entities=[key])
            for key,name in (("P","Anya Patel"),("S","Anya"))]
    def resolve(decisions=()):
        return identity.resolve_identities(meta,rows,{},set(),list(decisions)).aliases
    assert resolve()=={"S":"P"}
    for choice in ("different","skipped"):
        assert not resolve([dict(entity_a="P",entity_b="S",decision=choice)])
    meta["other"]=dict(label="Anya Xu",type="person")
    assert not resolve()
    del meta["other"]
    rows[1]["source_ref"]="page 2, statement, speaker Jo Raj"
    assert not resolve()


def test_range_and_direction():
    parts=timeline.expand_events(dict(text="From 05:40 to 06:10, the office was locked.",when="05:40"))
    assert "start" in timeline.event_label(parts[0])
    assert "end" in timeline.event_label(parts[1])
    meta={"L":{"label":"locker"},"O":{"label":"parcel"}}
    assert network._infer_relation("Parcel was inside the locker.","O","L",meta)=="located_at"
    assert network._infer_relation("Parcel was not inside the locker.","O","L",meta)=="mentioned_together"


def test_batch_coverage_and_untrusted_quotes(monkeypatch):
    monkeypatch.setenv("COMPARISON_BATCH_SIZE", "16")
    pairs=[(dict(claim_id=str(i),text="Mina was present.",entities=["PERSON-mina"]),
            dict(claim_id="B",text="Mina was absent.",entities=["PERSON-mina"])) for i in range(35)]
    calls=[]
    async def respond(messages,**kwargs):
        n=len(json.loads(messages[1]["content"]))
        calls.append(n)
        return {f"P{i}":False for i in range(n)}
    monkeypatch.setattr(contradiction.llm_client,"chat_json",respond)
    state={}
    assert asyncio.run(contradiction._compare_batches(pairs,state))==[]
    assert sorted(calls)==[3,16,16] and not state
    async def invalid(*args,**kwargs):
        return {"P0":dict(quote_a="bogus words",quote_b="Mina was absent.")}
    monkeypatch.setattr(contradiction.llm_client,"chat_json",invalid)
    assert not asyncio.run(contradiction._compare_batches(pairs[:1],state))
    assert state["analysis_errors"]


def test_bounded_retry_after_timeout(monkeypatch):
    monkeypatch.setenv("PDF_CLASSIFICATION_BATCH_SIZE", "8")
    from app.agents import claims_builder
    attempts = []

    async def timeout(*args, **kwargs):
        attempts.append(1)
        raise TimeoutError

    monkeypatch.setattr(claims_builder.llm_client, "chat_json", timeout)
    rows = [dict(file_type="pdf", file_id="EV", source_ref=str(i), extracted_text="Text") for i in range(16)]
    results = asyncio.run(claims_builder._pdf_batches(rows))
    assert len(attempts) == 6  # two batches of eight, retried as four groups of four
    assert len(results) == len(rows) and all(r["analysis_error"] for r in results.values())


def test_garment_is_not_actor():
    meta = {"X":dict(label="white coat",type="device"),"Y":dict(label="bag",type="device")}
    assert network._infer_relation("A patient in a white coat carried a bag.", "X","Y",meta) == "mentioned_together"


def test_retry_only_missing_pairs(monkeypatch):
    sizes = []
    async def answer(messages, **kwargs):
        payload = json.loads(messages[1]["content"])
        sizes.append(len(payload))
        return {"P0": False}
    monkeypatch.setattr(contradiction.llm_client, "chat_json", answer)
    claims = [dict(text="A source statement",claim_id=str(i)) for i in range(3)]
    state = {}
    assert asyncio.run(contradiction._compare_batches([(claims[0],c) for c in claims[1:]],state)) == []
    assert sizes == [2,1] and not state


def test_different_speakers_uncertainty():
    a = dict(text="I cannot identify the courier.",source_ref="page 1, speaker Zoya")
    b = dict(text="I saw Ali carry the box.",source_ref="page 1, speaker Tara")
    assert contradiction._outside_scope(a,b)
    b["source_ref"] = a["source_ref"]
    assert not contradiction._outside_scope(a,b)


def test_source_role_links():
    entities = [dict(name=name,key=key,entity_type=kind) for name,key,kind in (
        ("Person X","PERSON-x","person"),("Person Y","PERSON-y","person"),
        ("silver suitcase","DEVICE-suitcase","device"))]
    lines = ["The person was wearing a pink scarf and was carrying a silver suitcase.",
             "The person moved toward the guard and pushed the guard.",
             "Person X: Individual wearing a pink scarf.", "Person Y: Guard inside the hall."]
    claims = [dict(text=t,entities=[e["key"] for e in entities if e["name"] in t],
                   claim_id=str(i),source_file_id="F") for i,t in enumerate(lines)]
    network._restore_mentions(claims,entities)
    _, edges, _ = network._build_graph(claims,entities)
    assert ("PERSON-x","PERSON-y","pushed") in [(e["source"],e["target"],e["relation"]) for e in edges]


def test_restore_omitted_subject_before_scoped_resolution():
    people = [dict(key="PERSON-ira",name="Ira",entity_type="person"),
              dict(key="PERSON-ira-das",name="Ira Das",entity_type="person")]
    claims = [dict(claim_id=str(i),text=text,source_file_id="F",
                   source_ref="page 1, statement, speaker Ava Das", entities=keys)
              for i,(text,keys) in enumerate([
                  ("I saw Ira Das exit.",["PERSON-ira-das"]),
                  ("I saw Ira carry a box.",[]),
                  ("I cannot read the label on the box Ira carried.",["PERSON-ira"])])]
    network._restore_mentions(claims,people)
    assert claims[1]["entities"]==["PERSON-ira"]
    assert network._build_graph(claims,people)[2]["PERSON-ira"]=="PERSON-ira-das"


def test_literal_source_validation():
    from app.agents.claims_builder import _source_entities
    vals = [{"type":"object","value":"red carry bag"}]
    assert _source_entities(vals,"red carry-bag")==[{"type":"device","value":"red carry-bag"}]
    assert _source_entities(vals,"a bag") is None


def test_skeptic_incompatible_and_open_interval(monkeypatch):
    from app.agents import skeptic
    a = "Ari left the office at 11:40."
    b = "Ari stayed inside until 11:55."
    reply = dict(relation="incompatible",quote_a=a,quote_b=b,reasoning="Overlap claimed")
    async def answer(*args,**kwargs):
        return reply
    monkeypatch.setattr(skeptic.llm_client,"chat_json",answer)
    flag = {}
    assert asyncio.run(skeptic._review_quoted(flag,a,b))=="pending"
    assert "interval end" in flag["skeptic_reasoning"]
    reply["quote_b"]="Ari did not leave at 11:40."
    assert asyncio.run(skeptic._review_quoted({},a,reply["quote_b"]))=="survived"


def test_timeout_splits_comparisons(monkeypatch):
    sizes = []
    async def respond(messages, **kwargs):
        payload = json.loads(messages[1]["content"])
        sizes.append(len(payload))
        if len(sizes)==1:
            raise contradiction.llm_client.LLMTimeoutError("timeout")
        return {k:False for k in payload}
    monkeypatch.setattr(contradiction.llm_client, "chat_json", respond)
    pairs = [(dict(text="First",claim_id=str(i)),dict(text="Second",claim_id="B")) for i in range(8)]
    state = {}
    assert asyncio.run(contradiction._compare_batches(pairs,state))==[]
    assert sizes == [8,4,4] and not state


def test_adjacent_pages_same_witness():
    rows=[dict(claim_id=str(i),source_file_id="E",source_ref=f"page {i+1}, statement, speaker Ana Lim",
               text=f"Ana Lim states: I saw {name} pass the west gate carrying a green bag.",
               entities=[key],when="11:10")
          for i,(name,key) in enumerate([("Ravi Jain","PERSON-ravi-jain"),("Ravi","PERSON-ravi")])]
    meta={c["entities"][0]:dict(label=n,type="person") for c,n in zip(rows,["Ravi Jain","Ravi"])}
    assert identity.resolve_identities(meta,rows,{},set(),[]).aliases=={"PERSON-ravi":"PERSON-ravi-jain"}
    rows[1]["source_file_id"]="Other"
    assert not identity.resolve_identities(meta,rows,{},set(),[]).aliases
    denial=dict(text="I saw Ravi Jain pass the west gate without any bag.",entities=["PERSON-ravi-jain"],when="11:10")
    assert contradiction._check_possession_conflict(rows[0],denial)
    denial["text"]=denial["text"].replace("west","east")
    assert not contradiction._check_possession_conflict(rows[0],denial)


def test_structured_assessments_keep_questions_out_of_direct_conflicts(monkeypatch):
    a = dict(claim_id="CL-0001", text="The north lift stopped at 09:16.")
    b = dict(claim_id="CL-0002", text="The lift ran at 09:16.")
    rows = [
        dict(classification="direct_contradiction", description="Opposing operating states.",
             conditions="Both sources must refer to the north lift.",
             resolution="If available, compare equipment identifiers in maintenance records.",
             quote_a=a["text"], quote_b=b["text"]),
        dict(classification="compatible", description="These may describe different lifts.",
             conditions="", resolution="", quote_a=a["text"], quote_b=b["text"]),
    ]

    async def respond(*args, **kwargs):
        return {"P0": rows[0], "P1": rows[1]}

    monkeypatch.setattr(contradiction.llm_client, "chat_json", respond)
    assessments = []
    flags = asyncio.run(contradiction._compare_batches([
        (a, b), (dict(a, claim_id="CL-0003"), b)], {}, assessments))
    assert [row["classification"] for row in assessments] == ["apparent_conflict", "compatible"]
    assert assessments[0]["claim_b"] == b["claim_id"]
    assert len(flags) == 1 and flags[0]["conflict_type"] == "needs_verification"


def test_legacy_pair_payload_cannot_create_a_direct_flag():
    a = dict(claim_id="A", text="The service was running.")
    b = dict(claim_id="B", text="The service was unavailable.")
    legacy = dict(quote_a=a["text"], quote_b=b["text"], description="Possibly different states.")
    assert contradiction._assess_pair(a, b, dict(legacy, conflict=False))["flag"] is None
    decision = contradiction._assess_pair(a, b, dict(legacy, conflict=True))
    assert decision["assessment"]["classification"] == "apparent_conflict"
    assert decision["flag"]["conflict_type"] == "needs_verification"


def test_comparison_keeps_same_minute_transition_and_different_claim_times_open():
    a = dict(claim_id="A", entities=["PERSON-asha"], text="Asha left the north archive at 10:00.")
    b = dict(claim_id="B", entities=["PERSON-asha"], text="Asha was seen in the north archive at 10:00.")
    reply = dict(classification="apparent_conflict", description="The accounts differ.", conditions="",
                 resolution="", quote_a=a["text"], quote_b=b["text"])
    decision = contradiction._assess_pair(a, b, reply)
    assert decision["assessment"]["classification"] == "open_verification_question"
    assert decision["flag"]["conflict_type"] == "needs_verification"

    a.update(text="Asha was in the north archive.", when="2026-03-04T10:00")
    b.update(text="Asha was outside the north archive.", when="2026-03-04T10:10")
    reply.update(classification="direct_contradiction", quote_a=a["text"], quote_b=b["text"])
    decision = contradiction._assess_pair(a, b, reply)
    assert decision["assessment"]["classification"] == "open_verification_question"
    assert "timestamps" in decision["assessment"]["conditions"]


def test_nearby_approximate_clocks_keep_anchored_receipt_question_open():
    a = dict(claim_id="CL-0001", entities=["DEVICE-h6"], text="Run H6 started at around 09:15.")
    b = dict(claim_id="CL-0002", entities=["DEVICE-h6"],
             text="The H6 receipt was logged at 09:17. When did H6 actually receive the command?")
    reply = dict(classification="open_verification_question", description="The receipt time is unresolved.",
                 conditions="", resolution="Check the relay's receipt clock.", quote_a=a["text"], quote_b=b["text"])

    decision = contradiction._assess_pair(a, b, reply)
    assert decision["assessment"]["classification"] == "open_verification_question"
    assert decision["flag"]["conflict_type"] == "needs_verification"
    assert decision["assessment"]["resolution"] == reply["resolution"]

    # The same clock tolerance still screens a claimed contradiction.
    apparent = contradiction._assess_pair(a, b, dict(reply, classification="apparent_conflict"))
    assert apparent["assessment"]["classification"] == "insufficient_information"
    assert apparent["flag"] is None


def test_comparison_limit_counts_unprocessed_pairs_and_legacy_responses(monkeypatch):
    pairs = [(dict(claim_id=f"A{i}", text="The bag was there."),
              dict(claim_id="B", text="The bag was seen.")) for i in range(104)]
    received = 0

    async def respond(messages, **kwargs):
        nonlocal received
        payload = json.loads(messages[1]["content"])
        received += len(payload)
        return dict.fromkeys(payload, False)

    monkeypatch.setattr(contradiction.llm_client, "chat_json", respond)
    state, assessed, deferred = {}, [], Counter()
    assert not asyncio.run(contradiction._compare_batches(pairs, state, assessed, deferred=deferred))
    assert received == len(assessed) == 100
    assert deferred["pair_limit"] == 4
    assert state["analysis_errors"] == ["Comparison limit reached. Resume for remaining pairs"]
    coverage = contradiction.comparison_coverage(len(pairs), {}, assessed)
    assert (coverage["evaluated"], coverage["unevaluated"]) == (0, 104)
