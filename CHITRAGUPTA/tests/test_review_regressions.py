"""Regression coverage for custody, report access and investigation recovery."""
import asyncio
import json
from app.agents.report_integrity import digest
import sqlite3
from pathlib import Path

import pytest

from app import db, storage
from app.agents import coordinator, extractor
from app.routers.evidence_router import _remove_files
from app.vault.consumer import process_pending_events
from app.vault.writer import ClaimInput, get_writer


def upload(client, headers, case):
    response = client.post(f"/cases/{case}/evidence", headers=headers,
                           files={"upload": ("rows.csv", b"name,value\nA,1\n", "text/csv")})
    assert response.status_code == 201, response.text
    return response.json()["file_id"]


def test_remove_preserves_history(client, officer_headers, test_db):
    case = client.get("/cases/active", headers=officer_headers).json()["case_id"]
    file = upload(client, officer_headers, case)
    original = storage.stored_path_for(file).read_bytes()
    writer = get_writer()
    process_pending_events(test_db, writer)
    writer.write_claim(case, ClaimInput("CL-0001", file, "row 1", "statement", "A"))
    assert client.delete(f"/cases/{case}/evidence/{file}", headers=officer_headers).is_success
    other = client.post("/cases", json={"name": "Other"}, headers=officer_headers).json()["case_id"]
    assert upload(client, officer_headers, other) != file
    assert storage.stored_path_for(file).read_bytes() == original
    process_pending_events(test_db, writer)
    root = writer.root / case
    assert writer.read(root / "evidence" / f"{file}.md")["status"] == "removed"
    assert writer.read(root / "claims" / "CL-0001.md")["status"] == "stale"


@pytest.mark.parametrize("bulk", [False, True])
def test_audit_failure_rolls_back_removal(client, officer_headers, test_db, bulk):
    case = client.get("/cases/active", headers=officer_headers).json()["case_id"]
    file = upload(client, officer_headers, case)
    test_db.execute("UPDATE evidence_files SET status='failed'")
    test_db.execute("""CREATE TRIGGER fail_audit BEFORE INSERT ON audit_log
                       BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="audit unavailable"):
        _remove_files(test_db, case, "officer", None if bulk else file)
    assert test_db.execute("SELECT file_id FROM evidence_files").fetchone()[0] == file
    assert not test_db.execute("SELECT 1 FROM events WHERE event_type='FILE_REMOVED'").fetchone()


def stored_report(case):
    report = {"case_id": case, "all_claims": []}
    return json.dumps(dict(report, report_hash_sha256=digest(report)))


def test_report_roles(client, officer_headers, test_db):
    case = client.get("/cases/active", headers=officer_headers).json()["case_id"]
    root = f"/cases/{case}"
    report = client.get(root + "/report", headers=officer_headers)
    assert report.status_code == 403
    test_db.execute("""INSERT INTO analysis_runs(run_id,case_id,status,started_at,started_by,result_json)
                       VALUES ('r',?,'completed','now','user',?)""", (case, stored_report(case)))
    for role in ("police", "forensic", "defence", "judge", "prosecutor", "admin"):
        test_db.execute("UPDATE users SET role=? WHERE username='officer_17'", (role,))
        allowed = role in ("judge", "prosecutor", "admin")
        for path in ("/report", "/report/download?format=json", "/analysis/result"):
            response = client.get(root + path, headers=officer_headers)
            assert response.status_code == (200 if allowed else 403), (role, path)
        if not allowed:
            assert client.get(root + "/report/download", headers=officer_headers).status_code == 403


def test_upgrade_preserves_partial_run_and_child_rows(test_env):
    schema = Path(db.__file__).with_name("schema.sql").read_text().replace("'partial',", "").replace("  source_excerpt TEXT,\n", "")
    conn = db.get_connection()
    conn.executescript(schema)
    conn.executescript("""
        INSERT INTO users VALUES ('u','user','hash','admin','now');
        INSERT INTO cases VALUES ('CASE-001','case','u','now');
        INSERT INTO analysis_runs(run_id,case_id,status,started_at,started_by,error_detail,result_json)
          VALUES ('r','CASE-001','failed','now','u','Partial analysis: retry','{}');
        INSERT INTO extractions(run_id,file_id,source_ref,extracted_text,created_at)
          VALUES ('r','EV-0001','page','text','now');
    """)
    conn.execute("UPDATE analysis_runs SET result_json=?", (stored_report("CASE-001"),))
    db.init_db()
    db.init_db()
    assert conn.execute("SELECT status FROM analysis_runs").fetchone()[0] == "partial"
    assert tuple(conn.execute("SELECT run_id, extracted_text, source_excerpt FROM extractions").fetchone()) == ("r", "text", None)
    conn.execute("UPDATE analysis_runs SET error_detail='new wording'")
    assert coordinator.get_analysis_result("CASE-001")["analysis_status"] == "partial"
    conn.close()


def test_image_uses_explicit_vision_model(monkeypatch):
    async def respond(messages, **kwargs):
        assert kwargs["model"] == "test-vision"
        return {"text": "image text"}

    monkeypatch.setenv("VISION_MODEL", "test-vision")
    monkeypatch.setattr(extractor.llm_client, "chat_json", respond)
    result = asyncio.run(extractor._extract_image(b"image", "EV-0001", "png"))
    assert result[0].text == "image text"
