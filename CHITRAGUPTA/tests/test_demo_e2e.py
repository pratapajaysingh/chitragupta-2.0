"""Synthetic checkpoint 12 demo. Optional DEMO_EXPORT_DIR saves verified artifacts."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import time
import wave

import cv2
import numpy as np
from app.agents import extractor
from app.vault.writer import get_writer
from app.vault.notes import parse_note


def test_witness_and_cctv_final_export(client, officer_headers, judge_headers, tmp_path, monkeypatch):
    def post(path, **kw):
        r = client.post(path, headers=officer_headers, **kw)
        r.raise_for_status()
        return r.json()

    case = post("/cases", json={"name":"Checkpoint 12 - synthetic CCTV and witness (controlled model responses)"})["case_id"]
    root = "/cases/" + case
    clip = tmp_path / "camera.mkv"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=black:s=96x64:r=5:d=0.6",
        "-f","lavfi","-i","color=white:s=96x64:r=5:d=0.6","-itsoffset","0.6","-f","lavfi",
        "-i","sine=frequency=800:sample_rate=32000:duration=0.1","-filter_complex",
        "[0:v][1:v]concat=n=2:v=1:a=0[v]","-map","[v]","-map","2:a","-c:v","ffv1","-c:a","pcm_s16le",str(clip)],check=True)
    video = post(root+"/evidence",files={"upload":(clip.name,clip.read_bytes())})
    testimony = f"{video['file_id']} at 600-700 ms: no disturbances occurred."
    csv = ("witness,statement\nDemo Witness,"+testimony+"\n").encode()
    witness = post(root+"/evidence",files={"upload":("witness.csv",csv)})

    async def acoustic(wav):
        with wave.open(str(wav)) as stream:
            assert stream.getnframes()==3200
        return [dict(event_type="disturbance",start_ms=0,end_ms=100,confidence=.8,model_id="synthetic-audio-fixture")]

    async def models(messages, **kw):
        if kw.get("model") == "qwen3-vl:4b":
            image = base64.b64decode(messages[0]["content"][1]["image_url"]["url"].split(",")[1])
            mean = cv2.imdecode(np.frombuffer(image,np.uint8),cv2.IMREAD_GRAYSCALE).mean()
            return {"text":"Dark frame" if mean < 128 else "Bright frame"}
        if "classify" in str(messages).lower():
            return dict(claim_type="statement",text=testimony,entities=[],when=None,confidence=None)
        if "skeptical forensic reviewer" in str(messages):
            return {"verdict":"explained_away","reasoning":"The synthetic tone does not establish a physical disturbance."}
        return {"conflicts":[]}

    monkeypatch.setattr(extractor,"acoustic_events",acoustic)
    monkeypatch.setenv("VISION_MODEL", "qwen3-vl:4b")
    monkeypatch.setattr(extractor.llm_client,"chat_json",models)
    run = post(root+"/analyze")["run_id"]
    def get(path, headers=officer_headers):
        r=client.get(path,headers=headers)
        r.raise_for_status()
        return r
    deadline=time.monotonic()+60
    while time.monotonic()<deadline:
        status=get(root+"/analysis/status?run_id="+run).json()
        if status["status"] in ("completed","failed"):
            break
        time.sleep(.1)
    assert status["status"]=="completed",status
    report=get(root+"/report/download?format=json", judge_headers).json()
    plain=get(root+"/report/download", judge_headers).text
    state=report["global_case_state"]
    assert state["run_id"]==run and not state["extraction_warnings"]
    assert len(state["flag_ids"])==1 and len(state["claim_ids"])==4
    coverage = report["case_summary"]["comparison_coverage"]["written_media"]
    assert (coverage["total"], coverage["evaluated"], coverage["screened"], coverage["unevaluated"]) == (3, 1, 1, 1)
    assert report["case_summary"]["comparison_classifications"]["apparent_conflict"] == 1
    assert "Written-to-media pairs: 1 assessed, 1 screened out, 1 unevaluated (3 total)." in plain
    vault=get_writer().root/case
    notes=[parse_note(p.read_text(encoding="utf8"))[0] for p in (vault/"claims").glob("*.md")]
    assert any(n["source_file_id"]==witness["file_id"] and testimony in n["text"] for n in notes)
    claims=state["media_claims"]
    assert len(claims)==3
    refs=[]
    for c in claims:
        src=c["source"]
        assert c["source_file_id"]==video["file_id"]
        preview=get(root+f"/media/{run}/{c['claim_id']}/preview").content
        if src["modality"]=="audio":
            assert (src["start_ms"],src["end_ms"])==(600,700)
            ref="audio 600-700 ms"
            expected=subprocess.check_output(["ffmpeg","-v","error","-i",str(clip),"-map","0:a:0","-f","s16le","-"])
            with wave.open(io.BytesIO(preview)) as wav:
                assert wav.getframerate()==32000 and wav.readframes(3200)==expected
        else:
            i=src["frame_index"]
            assert (i,src["start_ms"],c["text"]) in [(0,0,"Dark frame"),(3,600,"Bright frame")]
            ref=f"video frame {i} at {src['start_ms']} ms"
            brightness=cv2.imdecode(np.frombuffer(preview,np.uint8),cv2.IMREAD_GRAYSCALE).mean()
            assert brightness < 5 if i==0 else brightness>240
        assert f"{c['claim_id']} | {video['file_id']} | {ref}" in plain
        refs.append(ref)
    assert len(set(refs))==3
    for item, data in ((video,clip.read_bytes()),(witness,csv)):
        assert get("/evidence/"+item["file_id"]+"/download").content==data
        assert hashlib.sha256(data).hexdigest()==item["sha256"]
    body=dict(report)
    digest=body.pop("report_hash_sha256")
    assert digest==hashlib.sha256(json.dumps(body,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    if directory:=os.getenv("DEMO_EXPORT_DIR"):
        dest=Path(directory)
        dest.mkdir(parents=True,exist_ok=True)
        (dest/"final-report.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf8")
        (dest/"final-report.txt").write_text(plain,encoding="utf8")
        (dest/"camera.mkv").write_bytes(clip.read_bytes())
        (dest/"witness.csv").write_bytes(csv)
