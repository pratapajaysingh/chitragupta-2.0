import asyncio
import hashlib
from pathlib import Path
import shutil
import subprocess

import pytest

from app.agents import extractor


@pytest.fixture
def video_case(test_db):
    user = test_db.execute("SELECT user_id FROM users WHERE username='officer_17'").fetchone()[0]
    test_db.execute("INSERT INTO cases(case_id,name,created_by,created_at) VALUES(?,?,?,?)",
                    ("CASE-301", "Video intake", user, "2026-01-01"))
    test_db.commit()
    return user


@pytest.mark.parametrize("ext", ["mp4", "avi", "mkv"])
def test_video_analysis_uses_disposable_verified_copy(
        ext, client, test_db, officer_headers, video_case, tmp_path, monkeypatch):
    if not shutil.which("ffmpeg"):
        pytest.skip("requires FFmpeg to generate real video fixtures")
    source = tmp_path / f"camera.{ext}"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    "color=size=32x32:rate=1", "-frames:v", "1", "-c:v", "mpeg4",
                    str(source)], check=True)
    original = source.read_bytes()
    response = client.post("/cases/CASE-301/evidence", headers=officer_headers,
                           files={"upload": (source.name, original)})
    assert response.status_code == 201, response.text
    evidence = response.json()
    assert evidence["sha256"] == hashlib.sha256(original).hexdigest()
    file_id = evidence["file_id"]
    row = test_db.execute("SELECT stored_path,file_type FROM evidence_files WHERE file_id=?",
                          (file_id,)).fetchone()
    assert row["file_type"] == ext
    sealed = Path(row["stored_path"])
    ciphertext = sealed.read_bytes()
    assert ciphertext != original
    copies = []

    def modify_analysis_copy(command, **kwargs):
        path = Path(command[command.index("-i") + 1])
        assert path != sealed and path.suffix == source.suffix
        assert path.read_bytes() == original
        copies.append(path)
        path.write_bytes(b"modified by test analysis")
        raise subprocess.TimeoutExpired(command, 60)

    monkeypatch.setattr(extractor.subprocess, "run", modify_analysis_copy)
    asyncio.run(extractor.run_extraction("CASE-301", file_id, video_case, "test-run"))
    assert len(copies) == 1 and not copies[0].exists()
    assert sealed.read_bytes() == ciphertext
    assert client.get(f"/evidence/{file_id}/verify", headers=officer_headers).json()["status"] == "verified"
    assert client.get(f"/evidence/{file_id}/download", headers=officer_headers).content == original


@pytest.mark.parametrize("name,data", [("x.avi", b"RIFF1234WAVE"), ("x.mkv", b"fake video"),
                                       ("x.mp4", b"MZ disguised executable")])
def test_mismatched_video_quarantined(client, officer_headers, video_case, name, data):
    result = client.post("/cases/CASE-301/evidence", headers=officer_headers,
                         files={"upload": (name, data)})
    assert result.status_code == 422
    assert result.json()["detail"]["status"] == "quarantined"


def test_damaged_mp4_with_valid_signature(client, officer_headers, video_case, test_db):
    data = b"\x00\x00\x00\x18ftypisom" + bytes(60)
    res = client.post("/cases/CASE-301/evidence", headers=officer_headers,
                      files={"upload": ("broken.mp4", data)})
    assert res.status_code == 422
    assert test_db.execute("SELECT status FROM evidence_files WHERE case_id='CASE-301'").fetchone()[0] == "quarantined"


def test_duplicate_video_bytes_in_case(client, officer_headers, video_case, test_db, tmp_path):
    source = tmp_path / "camera.mp4"
    subprocess.run(["ffmpeg","-loglevel","error","-f","lavfi","-i","color=s=32x32:r=5:d=1",
                    "-c:v","mpeg4",str(source)],check=True)
    def upload(name):
        return client.post("/cases/CASE-301/evidence",headers=officer_headers,
                           files={"upload":(name,source.read_bytes())})
    first = upload("camera.mp4")
    assert first.status_code == 201
    retry = upload("renamed.mp4")
    assert retry.status_code == 409 and first.json()["file_id"] in retry.json()["detail"]
    assert test_db.execute("SELECT count(*) FROM evidence_files WHERE case_id='CASE-301'").fetchone()[0] == 1
    assert client.get("/evidence/"+first.json()["file_id"]+"/download",headers=officer_headers).content == source.read_bytes()
