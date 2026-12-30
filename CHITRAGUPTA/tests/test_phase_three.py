"""Disposable vault sharing violations and seeded-role review checks."""

from pathlib import Path

import pytest

from app.vault.writer import VaultWriter


def create(client, headers):
    return client.post(
        "/cases", headers=headers, json={"name": "Fictional review"}
    ).json()["case_id"]


@pytest.mark.parametrize(
    "folder,kind", [("claims", "claim"), ("entities/person", "entity")]
)
def test_review_lock(client, officer_headers, monkeypatch, folder, kind):
    case = create(client, officer_headers)
    writer = VaultWriter.get_writer()
    path = writer.root / case / folder / "note.md"
    writer.save(
        path,
        {
            "type": kind,
            "case_id": case,
            "claim_id": "CL-0001",
            "text": "A door opened.",
            "entities": [],
            "key": "PERSON-ana",
            "name": "Ana",
            "entity_type": "person",
        },
    )
    url = f"/cases/{case}/identity/questions"
    read = Path.read_text
    attempts = 0

    def locked(self, *args, **kwargs):
        nonlocal attempts
        if self == path:
            attempts += 1
            if attempts != 3:
                raise PermissionError(str(path))
        return read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", locked)
    assert client.get(url, headers=officer_headers).status_code == 200
    assert attempts == 3
    response = client.get(url, headers=officer_headers)
    assert attempts == 6 and response.status_code == 503
    assert "incomplete" in response.json()["detail"] and str(path) not in response.text
    assert response.headers["retry-after"] == "1"
    assert (
        client.get(f"/cases/{case}/graph", headers=officer_headers).status_code == 503
    )


def test_seeded_roles(
    client, test_db, officer_headers, forensic_headers, admin_headers, judge_headers
):
    case, other = (create(client, officer_headers) for _ in range(2))
    base = "/cases/" + case
    evidence = client.post(
        base + "/evidence",
        headers=officer_headers,
        files={"upload": ("log.csv", b"id\n1\n")},
    )
    download = "/evidence/" + evidence.json()["file_id"] + "/download"
    writer = VaultWriter.get_writer()
    flag = writer.root / case / "flags/FLAG-0001.md"
    writer.save(
        flag,
        {
            "type": "flag",
            "case_id": case,
            "flag_id": "FLAG-0001",
            "description": "Door time",
        },
    )
    review = "/flags/FLAG-0001/review"
    body = {"decision": "confirmed", "comment": "Checked original"}
    assert (
        client.post(
            "/cases/" + other + review, headers=officer_headers, json=body
        ).status_code
        == 404
    )
    assert (
        client.post(base + review, headers=officer_headers, json={}).status_code == 422
    )
    for headers, investigator, reports in [
        (judge_headers, False, True),
        (officer_headers, True, False),
        (forensic_headers, True, False),
        (admin_headers, True, True),
    ]:
        assert client.get(base + "/evidence", headers=headers).status_code == 200
        if not investigator:
            denied = client.post(
                base + "/evidence",
                headers=headers,
                files={"upload": ("new.csv", b"id\n2")},
            )
            assert denied.status_code == 403
        assert client.get(download, headers=headers).content == b"id\n1\n"
        assert client.get(base + "/report/download", headers=headers).status_code == (
            200 if reports else 403
        )
        result = client.post(base + review, headers=headers, json=body)
        assert result.status_code == (200 if investigator else 403)
    assert (
        test_db.execute(
            "SELECT count(*) FROM audit_log WHERE action='flag_review'"
        ).fetchone()[0]
        == 3
    )
    assert "Door time" in flag.read_text().split("---\n")[-1]


def test_failed_first_analysis_has_no_export(client, test_db, admin_headers):
    case = create(client, admin_headers)
    test_db.execute(
        """INSERT INTO analysis_runs(run_id,case_id,status,started_at,started_by)
                       VALUES ('first',?,'failed','now','user')""",
        (case,),
    )
    for route in ("report", "report/download"):
        response = client.get(f"/cases/{case}/{route}", headers=admin_headers)
        assert response.status_code == 409
        assert "incomplete" in response.json()["detail"]


def test_provider_indices_are_unambiguous(monkeypatch):
    import asyncio

    from app.agents import claims_builder

    async def reply(messages, **kwargs):
        assert "रीना" in messages[-1]["content"]
        return {
            "items": [
                {"input": 0, "entities": [{"type": "person", "value": "रीना"}]},
                {"index": 1, "input": 0, "entities": []},
                {"input": True, "entities": []},
            ]
        }

    monkeypatch.setattr(claims_builder.llm_client, "chat_json", reply)
    monkeypatch.setenv("LLM_MAX_RETRIES", "0")
    rows = [
        {
            "file_type": "pdf",
            "file_id": "F",
            "source_ref": str(i),
            "extracted_text": text,
        }
        for i, text in enumerate(["रीना आई।", "A door opened."])
    ]
    cache = asyncio.run(claims_builder._pdf_batches(rows))
    assert cache["F", "0", "रीना आई।"]["entities"][0]["value"] == "रीना"
    assert "analysis_error" in cache["F", "1", "A door opened."]


def test_reviewed_identity_exports_and_report_integrity(client, test_db, admin_headers):
    import json

    from app.agents.report import _digest
    from app.vault.writer import ClaimInput, EntityRef

    case = create(client, admin_headers)
    base = f"/cases/{case}"
    upload = client.post(
        base + "/evidence",
        headers=admin_headers,
        files={"upload": ("names.csv", b"name\nAlia\nAlia Das\n")},
    )
    file_id = upload.json()["file_id"]
    from app.vault.consumer import run_vault_sync

    run_vault_sync()
    writer = VaultWriter.get_writer()
    for i, name in enumerate(("Alia", "Alia Das"), start=1):
        writer.write_claim(
            case,
            ClaimInput(
                f"CL-{i:04}",
                file_id,
                f"row {i}",
                "statement",
                f"{name} arrived.",
                entities=(EntityRef("person", name),),
            ),
        )

    saved = client.get(base + "/report", headers=admin_headers).json()
    assert len(saved["all_claims"]) == 2
    test_db.execute(
        """INSERT INTO analysis_runs(run_id,case_id,status,started_at,started_by,result_json)
                      VALUES ('demo',?,'completed','now','user',?)""",
        (case, json.dumps(saved)),
    )
    decisions = base + "/identity/decisions"
    for answer in ("same", "different", "skip"):
        body = {
            "entity_a": "PERSON-alia",
            "entity_b": "PERSON-alia-das",
            "decision": answer,
        }
        assert (
            client.post(decisions, headers=admin_headers, json=body).status_code == 200
        )
        current = client.get(decisions, headers=admin_headers).json()["decisions"]
        assert current[0]["decision"] == ("skipped" if answer == "skip" else answer)
        export = client.get(
            base + "/report/download?format=json", headers=admin_headers
        ).json()
        assert export["original_report_hash"] == saved["report_hash_sha256"]
        assert export.pop("report_hash_sha256") == _digest(export)
        keys = {key for claim in export["all_claims"] for key in claim["entities"]}
        assert len(keys) == (1 if answer == "same" else 2)
    saved["all_claims"][0]["text"] = "Changed copy"
    test_db.execute(
        "UPDATE analysis_runs SET result_json=? WHERE run_id='demo'",
        (json.dumps(saved),),
    )
    res = client.get(base + "/report/download", headers=admin_headers)
    assert res.status_code >= 400 and "hash mismatch" in res.text


def test_multilingual_literal_mentions():
    from app.agents.claims_builder import _explicit_mentions, _source_entities
    from app.agents.network import _infer_relation

    text = "Asha ne Kartik ko nahin dekha."
    people = _explicit_mentions(text, [])
    assert [p["value"] for p in people] == ["Asha", "Kartik"]
    meta = {p["value"]: {"label": p["value"], "type": p["type"]} for p in people}
    assert _infer_relation(text, "Asha", "Kartik", meta) == "mentioned_together"
    assert not _explicit_mentions("Us ne Tum ko dekha.", [])
    subject = [{"type": "person", "value": "दीपा"}]
    assert (
        _explicit_mentions("दीपा ने नीली किताब उठाई।", subject)[1]["value"]
        == "नीली किताब"
    )
    assert _explicit_mentions("दीपा ने नीली किताब उठाई होगी।", subject) == subject
    assert _source_entities(
        [{"type": "badge", "value": "ZX-42"}], "Issued badge ZX-42."
    ) == [{"type": "device", "value": "ZX-42"}]
    assert (
        _source_entities([{"type": "badge", "value": "ZX-42"}], "Issued badge ZX-24.")
        is None
    )


def test_location_and_alias_preserve_source_action():
    from app.agents.claims_builder import _explicit_mentions
    from app.agents.network import _build_graph, _restore_mentions

    actor = [{"type": "person", "value": "Zara Lee"}]
    assert (
        _explicit_mentions("Zara Lee exited the west gate at 08:00.", actor)[1]["value"]
        == "west gate"
    )
    assert _explicit_mentions("Zara Lee left the box.", actor) == actor
    people = [
        {"key": "PERSON-zara-lee", "name": "Zara Lee", "entity_type": "person"},
        {"key": "DEVICE-kx-92", "name": "KX-92", "entity_type": "device"},
    ]
    claims = [
        {"claim_id": "first", "text": "Card KX-92 was issued.", "entities": []},
        {
            "claim_id": "second",
            "text": "Zara Lee carried card KX-92.",
            "entities": [e["key"] for e in people],
        },
    ]
    _restore_mentions(claims, people)
    _, edges, _ = _build_graph(claims, people)
    assert any(
        e["relation"] == "carried" and e["source"] == "PERSON-zara-lee" for e in edges
    )


def test_second_investigator_case_scope(client, test_db, officer_headers, login):
    """Characterize current role-wide access separately from assignment policy."""
    test_db.execute(
        "INSERT INTO users SELECT 'second', 'second', password_hash, role, created_at "
        "FROM users WHERE username='officer_17'"
    )
    test_db.commit()
    second = login("second")
    case, other = create(client, officer_headers), create(client, second)
    base = f"/cases/{case}"
    file_id = client.post(base + "/evidence", headers=officer_headers,
                          files={"upload": ("entry.csv", b"id\n17\n")}).json()["file_id"]
    assert client.get(f"/cases/{other}/evidence", headers=second).json() == []
    assert client.get(base + "/report", headers=second).status_code == 403
    assert client.get(base + "/report/download", headers=second).status_code == 403
    # No assignment table exists. Record the current exposure and require case attribution.
    response = client.get(f"/evidence/{file_id}/download", headers=second)
    if response.status_code in (403, 404):
        return
    assert response.content == b"id\n17\n"
    assert test_db.execute(
        "SELECT case_id FROM audit_log WHERE user_id='second' AND action='download' AND file_id=?",
        (file_id,),
    ).fetchone()[0] == case
    pytest.xfail("Second police account can download another investigator's evidence without assignment")
