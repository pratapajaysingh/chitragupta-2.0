"""Regression checks for the two-axis review. Only disposable data is used."""
import json

import pytest

from app.agents.report import _digest
from app.vault.writer import VaultWriter


def publish(conn, case, report):
    conn.execute("""INSERT INTO analysis_runs(run_id, case_id, status, started_at, started_by, result_json)
                    VALUES ('published',?,'completed','now','user',?)""", (case, json.dumps(report)))


@pytest.fixture
def case(client, admin_headers):
    return client.post('/cases', headers=admin_headers, json={'name':'QA'}).json()['case_id']


@pytest.mark.parametrize('failure', ['empty','foreign','wrong_run','unsigned'])
def test_invalid_report_never_exported(client, admin_headers, test_db, case, failure):
    report = {'case_id': case, 'all_claims': []}
    if failure == 'foreign':
        report['case_id'] = 'CASE-909'
    if failure == 'wrong_run':
        report['global_case_state'] = {'run_id':'old'}
    if failure != 'unsigned':
        report['report_hash_sha256'] = 'invalid' if failure == 'empty' else _digest(report)
    publish(test_db,case,report)
    for route in ('report','report/download?format=json','analysis/result','timeline'):
        assert client.get(f'/cases/{case}/{route}',headers=admin_headers).status_code == 409


@pytest.mark.parametrize('missing_folder',[True,False])
def test_missing_published_claim(client, admin_headers, test_db, case, missing_folder):
    report = {'case_id':case, 'all_claims':[{'claim_id':'CL-0001'}],
              'global_case_state':{'claim_ids':['CL-0001']}}
    report['report_hash_sha256'] = _digest(report)
    publish(test_db,case,report)
    if not missing_folder:
        VaultWriter.get_writer().ensure_case(case)
    for route in ('identity/questions','graph','claims','timeline','report','flags'):
        assert client.get(f'/cases/{case}/{route}',headers=admin_headers).status_code == 503


@pytest.fixture
def flag(case):
    writer=VaultWriter.get_writer()
    path=writer.root/case/'flags/FLAG-0001.md'
    writer.save(path,dict(type='flag',case_id=case,flag_id=path.stem,description='Test'))
    return path


def test_failed_audit_does_not_change_flag(client,admin_headers,test_db,case,flag):
    before=flag.read_bytes()
    test_db.execute("""CREATE TRIGGER fail_review BEFORE INSERT ON audit_log
        WHEN NEW.action='flag_review' BEGIN SELECT RAISE(ABORT,'test failure'); END""")
    response=client.post(f'/cases/{case}/flags/{flag.stem}/review',headers=admin_headers,
                         json=dict(decision='confirmed',comment='checked'))
    assert response.status_code == 503
    assert flag.read_bytes() == before


def test_review_counts_after_reload(client,admin_headers,case,flag):
    base=f'/cases/{case}/flags'
    for decision,verdict in [('Confirmed','survived'),('Dismissed','explained_away')]:
        response=client.post(f'{base}/{flag.stem}/review', headers=admin_headers,
                            json=dict(decision=decision,comment='checked'))
        assert response.status_code==200
        feed=client.get(base,headers=admin_headers).json()
        assert feed['pending_review']==0 and feed[verdict]==1
        assert feed['flags'][0]['effective_verdict']==verdict
        assert feed['flags'][0]['skeptic_verdict'] is None


def test_explicit_model_can_run_without_default_text_model(test_env, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from app import llm

    async def create(**kwargs):
        assert kwargs["model"] == "local-vision"
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))])

    async def close():
        pass

    def transport(**kwargs):
        assert kwargs["base_url"] == "http://vision.local/v1"
        client = SimpleNamespace(close=close, with_options=lambda **options: client,
                                 chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        return client

    monkeypatch.setenv("LLM_MODEL", "")
    monkeypatch.setenv("VISION_MODEL", "local-vision")
    monkeypatch.setenv("VISION_BASE_URL", "http://vision.local/v1")
    monkeypatch.setattr(llm, "AsyncOpenAI", transport)
    assert asyncio.run(llm.chat([], model="local-vision")) == "ok"


def test_same_minute_transition_is_a_review_item():
    from app.agents.contradiction import _check_departure_conflict

    claims = [
        {"text": "Nora Vale exited the workshop at 8:12.", "entities": ["PERSON-nora-vale"]},
        {"text": "Nora Vale was inside the workshop at 08:12.", "entities": ["PERSON-nora-vale"]},
    ]
    assert _check_departure_conflict(*claims)["conflict_type"] == "needs_verification"


def test_multiple_explicit_dates_survive_timeline_expansion():
    from app.agents.timeline import expand_events

    events = expand_events({
        "text": "At 8:15 on 2025-09-10 the gate opened, and at 09:00 on 2025-09-11 it closed.",
        "when": "8:15",
        "source_ref": "page 1, chars 0-80",
    })
    assert [event["when"] for event in events] == ["2025-09-10T08:15", "2025-09-11T09:00"]


def test_named_carriers_keep_literal_spelling_and_object_label():
    from app.agents.claims_builder import _explicit_mentions

    assert _explicit_mentions("Ana María O’Neil transported a bag UD-19 at 7:30.", []) == [
        {"type": "person", "value": "Ana María O’Neil"},
    ]


def test_same_departure_clock_in_distinct_places_is_not_a_conflict():
    from app.agents.contradiction import _detect_conflicts

    rows = [
        dict(claim_id="CL-1", text="Ada Sen left the depot at 09:10."),
        dict(claim_id="CL-2", text="Ada Sen did not leave the annex at 09:10."),
    ]
    for row in rows:
        row.update(entities=["PERSON-ada-sen"], when="09:10")
    assert _detect_conflicts(rows, 15) == []


@pytest.mark.parametrize("text", [
    "If Ada Sen left the depot but Ravi Rao stole the badge, call the supervisor.",
    "Ada Sen denies that Ravi Rao stole the badge.",
    "Ada Sen asked, “Ravi Rao stole the badge?”",
    "Ada Sen disputed the claim that Ravi Rao stole the badge.",
    "The officer reported a false rumor that Ravi Rao stole the badge.",
])
def test_denials_and_conditional_actions_do_not_create_accusations(text):
    from app.agents.network import _infer_relation

    meta = {"p": {"label": "Ravi Rao", "type": "person"}, "d": {"label": "badge", "type": "device"}}
    assert _infer_relation(text, "p", "d", meta) == "mentioned_together"


def test_presence_recovers_the_place_used_by_graph_and_comparison():
    from app.agents.claims_builder import _explicit_mentions
    from app.agents.network import _infer_relation

    text = "Zara Lee stayed inside the depot at 08:12."
    mentions = _explicit_mentions(text, [{"type": "person", "value": "Zara Lee"}])
    assert mentions[-1] == {"type": "place", "value": "depot"}
    meta = {item["type"]: {"label": item["value"], "type": item["type"]} for item in mentions}
    assert _infer_relation(text, "person", "place", meta) == "reported_presence"


def test_committed_review_is_available_when_vault_mirror_fails(
    client, admin_headers, test_db, case, flag, monkeypatch
):
    original = flag.read_bytes()

    def fail_mirror(*args):
        raise OSError("sharing violation")

    monkeypatch.setattr(VaultWriter, "sync_flag_review", fail_mirror)
    url = f"/cases/{case}/flags"
    response = client.post(f"{url}/{flag.stem}/review", headers=admin_headers,
                           json={"decision": "confirmed", "comment": "Checked source"})
    assert response.status_code == 200
    assert flag.read_bytes() == original
    assert client.get(url, headers=admin_headers).json()["survived"] == 1
    assert test_db.execute("SELECT COUNT(*) FROM audit_log WHERE action='flag_review'").fetchone()[0] == 1
    monkeypatch.undo()
    assert client.get(url, headers=admin_headers).json()["survived"] == 1
    assert VaultWriter.get_writer().read(flag)["reviewer_decision"] == "confirmed"


def test_timeline_keeps_its_publication_when_a_new_run_appears(
    client, admin_headers, test_db, case, monkeypatch
):
    from app.agents import contradiction
    from app.vault.writer import ClaimInput

    upload = client.post(f"/cases/{case}/evidence", headers=admin_headers,
                         files={"upload": ("fixture.csv", b"id\n1\n")})
    assert upload.status_code == 201
    writer = VaultWriter.get_writer()
    file_id = upload.json()["file_id"]
    writer.sync_evidence_note(test_db.execute("SELECT * FROM evidence_files WHERE file_id=?", (file_id,)).fetchone())
    for suffix, time in (("1", "08:10"), ("2", "11:15")):
        cid = f"CL-000{suffix}"
        writer.write_claim(case, ClaimInput(cid, file_id, f"page {suffix}",
                                           "statement", f"Event {suffix} at {time}.", time))

    def report(run_id, cid):
        result = {"case_id": case, "global_case_state": {"run_id": run_id, "claim_ids": [cid]}}
        result["report_hash_sha256"] = _digest(result)
        return json.dumps(result)

    test_db.execute(
        "INSERT INTO analysis_runs(run_id,case_id,status,started_at,started_by,result_json)"
        " VALUES ('old',?,'completed','1','user',?)",
        (case, report("old", "CL-0001")),
    )
    load = contradiction._load_claims

    def switch_after_claim_read(*args, **kwargs):
        claims = load(*args, **kwargs)
        test_db.execute(
            "INSERT INTO analysis_runs(run_id,case_id,status,started_at,started_by,result_json)"
            " VALUES ('new',?,'completed','2','user',?)",
            (case, report("new", "CL-0002")),
        )
        return claims

    monkeypatch.setattr(contradiction, "_load_claims", switch_after_claim_read)
    response = client.get(f"/cases/{case}/timeline", headers=admin_headers).json()
    assert response["run_id"] == "old"
    assert [entry["claim_id"] for entry in response["event_sources"] if entry] == ["CL-0001"]
    monkeypatch.setattr(contradiction, "_load_claims", load)
    base = f"/cases/{case}"
    assert client.get(f"{base}/analysis/publication", headers=admin_headers).json()["run_id"] == "new"
    for route in ("graph", "flags"):
        view = client.get(f"{base}/{route}?run_id=old", headers=admin_headers).json()
        assert view["run_id"] == "old"
    assert client.get(f"{base}/report?run_id=old", headers=admin_headers).json()["global_case_state"]["run_id"] == "old"



def test_pdf_source_time_preserves_seconds_and_qualified_dates():
    from app.agents.timeline import source_time

    assert source_time("The sensor opened 2025-05-21 at about 9:10:45.") == "2025-05-21T09:10:45"
    assert source_time("Recorded at 2025-05-21T09:10:45+0530.") == "2025-05-21T09:10:45+0530"


@pytest.mark.parametrize("first, second", [
    ("Ada Sen denies that Ravi Rao left the depot at 09:10.", "Ravi Rao did not leave the depot at 09:10."),
    ("If Ada called but Ravi Rao left the depot at 09:10, tell the supervisor.", "Ravi Rao did not leave the depot at 09:10."),
    ("Ravi Rao left the depot at 09:10 UTC.", "Ravi Rao did not leave the depot at 09:10 CET."),
    ("Ravi Rao left the depot on 2025-05-21 at 09:10+0000.",
     "Ravi Rao did not leave the depot on 2025-05-21 at 09:10+0200."),
])
def test_departure_requires_an_assertion_on_the_same_source_clock(first, second):
    from app.agents.contradiction import _detect_conflicts

    rows = [dict(claim_id=f"CL-{i}", text=text, entities=["PERSON-ravi-rao"], when="09:10")
            for i, text in enumerate((first, second))]
    assert _detect_conflicts(rows, 15) == []


def test_review_cannot_move_to_a_changed_vault_flag(client, admin_headers, case, flag):
    url = f"/cases/{case}/flags"
    assert client.post(f"{url}/{flag.stem}/review", headers=admin_headers,
                       json={"decision": "confirmed", "comment": "Checked source"}).status_code == 200
    writer = VaultWriter.get_writer()
    changed = dict(writer.read(flag), claim_a="CL-0999")
    writer.save(flag, changed)
    assert client.get(url, headers=admin_headers).status_code == 503


@pytest.mark.parametrize("object_label", ["नीला थैला", "थैला"])
def test_hindi_pickup_recovers_missing_literal_subject(object_label):
    from app.agents.claims_builder import _explicit_mentions
    from app.agents.network import _infer_relation

    text = "समीरा वर्मा ने नीला थैला उठाया।"
    given = [{"type": "device", "value": object_label}]
    mentions = _explicit_mentions(text, given)
    assert {"type": "person", "value": "समीरा वर्मा"} in mentions
    assert [item["value"] for item in mentions if item["type"] == "device"] == ["नीला थैला"]
    meta = {item["type"]: {"label": item["value"], "type": item["type"]} for item in mentions}
    assert _infer_relation(text, "person", "device", meta) == "took"
    for subject in ("किसी व्यक्ति", "डॉक्टर", "पड़ोसी", "संदिग्ध", "चौकीदार", "सुरक्षा प्रहरी",
                    "महिला परिचारिका", "सफाईकर्मी", "मुंशी", "मज़दूर"):
        assert _explicit_mentions(f"{subject} ने नीला थैला उठाया।", given) == given


def test_empty_pin_survives_first_publication(client, admin_headers, test_db, case):
    base = f"/cases/{case}"
    assert client.get(base + "/analysis/publication", headers=admin_headers).json()["run_id"] is None
    pinned = {"run_id": "unpublished"}
    assert client.get(base + "/timeline", params=pinned, headers=admin_headers).status_code == 409
    report = {"case_id": case, "global_case_state": {"run_id": "published", "claim_ids": []}}
    report["report_hash_sha256"] = _digest(report)
    publish(test_db, case, report)
    for route in ("timeline", "graph", "flags", "report", "report/download"):
        assert client.get(f"{base}/{route}", params=pinned, headers=admin_headers).status_code == 409
    assert client.get(base + "/analysis/publication", headers=admin_headers).json()["run_id"] == "published"


def test_skeptic_only_review_clears_unrecorded_vault_decision(test_db, case, flag):
    from app import flag_reviews
    from app.agents.snapshot import notes
    from app.agents.findings import effective_verdict

    writer = VaultWriter.get_writer()
    flag_reviews.save(test_db, case, writer.read(flag), {"skeptic_verdict": "survived"},
                      user_id=None, action="analysis.review", result="survived", detail="fixture")
    writer.set_flag_review(case, flag.stem, reviewer_decision="dismissed")
    projected, = notes(case, "flag")
    assert effective_verdict(projected) == "survived"
    assert writer.read(flag).get("reviewer_decision") is None


def test_pickup_recovery_requires_named_subject():
    from app.agents.claims_builder import _explicit_mentions
    from app.agents.network import _infer_relation

    for text in ("सब ने लाल पेटी उठाई।", "रसोइया ने चाबी ली।", "Security Guard carried box RX-23."):
        assert _explicit_mentions(text, []) == []
    text = "रीना ने चाबी ली।"
    meta = {m["type"]: {"label": m["value"], "type": m["type"]} for m in _explicit_mentions(text, [])}
    assert _infer_relation(text, "person", "device", meta) == "took"
