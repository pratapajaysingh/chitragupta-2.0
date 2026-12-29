import asyncio
import hashlib
import json
import subprocess

from app.agents import coordinator, extractor
from app.vault.notes import parse_note
from app.vault.writer import get_writer


def test_delayed_audio_and_visible_cut_share_time_keep_distinct_sources(
        client, test_db, officer_headers, judge_headers, tmp_path, monkeypatch):
    user = test_db.execute("SELECT user_id FROM users WHERE username='officer_17'").fetchone()[0]
    case = "CASE-707"
    test_db.execute("INSERT INTO cases(case_id,name,created_by,created_at) VALUES(?,?,?,?)",
                    (case, "alignment", user, "2026-01-01"))
    test_db.commit()
    clip = tmp_path / "delayed.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "color=black:s=64x48:r=5:d=0.6", "-f", "lavfi", "-i",
                    "color=white:s=64x48:r=5:d=0.6", "-itsoffset", "0.6", "-f", "lavfi",
                    "-i", "sine=duration=0.5:sample_rate=32000", "-filter_complex",
                    "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-map", "2:a",
                    "-c:v", "ffv1", "-c:a", "pcm_s16le", str(clip)], check=True)
    result = client.post(f"/cases/{case}/evidence", headers=officer_headers,
                         files={"upload": (clip.name, clip.read_bytes())})
    assert result.status_code == 201

    async def audio(wav):
        return [dict(event_type="scream", start_ms=0, end_ms=100, confidence=0.82, model_id="panns-test")]

    async def vision(messages, **kwargs):
        return {"text": "Empty scene. No visible person."}

    monkeypatch.setattr(extractor, "acoustic_events", audio)
    monkeypatch.setattr(extractor.llm_client, "chat_json", vision)
    run = coordinator._create_run(test_db, case, user)
    endpoint = f"/cases/{case}/media"
    assert client.get(endpoint+"/findings",headers=officer_headers).json()["status"] == "pending"
    asyncio.run(coordinator._run_pipeline(case, run, user))
    report = coordinator.get_analysis_result(case, run)
    state = report["global_case_state"]
    assert state["run_id"] == run
    claims = state["media_claims"]
    assert [c["source"]["start_ms"] for c in claims] == [0, 600, 600]
    sound, = state["audio_claims"]
    frame = state["video_claims"][-1]
    assert sound["event_type"] == "scream" and len(state["audio_claims"]) == 1
    assert all(c["text"] == "Empty scene. No visible person." and c["source"]["modality"] == "video"
               for c in state["video_claims"])
    assert sound["source"]["end_ms"] == 700 and sound["confidence"] == 0.82
    assert frame["source"]["frame_index"] == 3 and frame["confidence"] is None
    assert sound["claim_id"] != frame["claim_id"]
    for claim, ref in [(sound, "audio 600-700 ms"), (frame, "video frame 3 at 600 ms")]:
        path = get_writer().root / case / "claims" / (claim["claim_id"]+".md")
        note, _ = parse_note(path.read_text(encoding="utf8"))
        assert note["source_ref"] == ref and note["source_file_id"] == result.json()["file_id"]
    digest = report.pop("report_hash_sha256")
    assert hashlib.sha256(json.dumps(report, sort_keys=True, ensure_ascii=False).encode()).hexdigest() == digest
    findings = client.get(endpoint+"/findings",headers=officer_headers).json()
    assert findings["status"] == "completed" and len(findings["findings"]) == 3
    sound_url = f"{endpoint}/{run}/{sound['claim_id']}"
    audio_response = client.get(sound_url+"/preview",headers=officer_headers)
    import io
    import wave
    with wave.open(io.BytesIO(audio_response.content)) as wav:
        assert wav.getframerate() == 32000 and wav.getnframes() == 3200
        assert any(wav.readframes(3200))
    frame_response = client.get(f"{endpoint}/{run}/{frame['claim_id']}/preview",headers=officer_headers)
    import cv2
    import numpy as np
    assert cv2.imdecode(np.frombuffer(frame_response.content,dtype=np.uint8),cv2.IMREAD_GRAYSCALE).mean() > 230
    body = {"decision":"confirmed","comment":"Checked source segment"}
    assert client.post(sound_url+"/review",headers=judge_headers,json=body).status_code == 403
    assert client.post(sound_url+"/review",headers=officer_headers,json=body).status_code == 200
    latest = client.get(endpoint+"/findings",headers=officer_headers).json()
    review = next(f for f in latest["findings"] if f["claim_id"] == sound["claim_id"])["review"]
    assert (review["decision"],review["comment"],review["reviewer"]) == ("confirmed",body["comment"],user)
    assert client.get(sound_url.replace(case,"CASE-999")+"/preview",headers=officer_headers).status_code == 404
    assert client.get(sound_url+"/preview").status_code == 401
    assert client.get("/static/media-findings.js").status_code == 200
    assert 'id="media-findings"' in client.get("/dashboard.html").text
