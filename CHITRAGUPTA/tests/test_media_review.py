import asyncio
import json

from app.agents import contradiction, skeptic, media_review
from app.vault.writer import VaultWriter, ClaimInput
from app.vault.notes import parse_note


def test_witness_audio_and_fir_video_investigation_and_review(test_env, monkeypatch):
    case, run = "CASE-808", "run-8"
    writer = VaultWriter.get_writer()
    for i in range(1,5):
        writer.sync_evidence_note(dict(file_id=f"EV-{i:04}",case_id=case,status="verified",
            original_filename=["camera.mkv","second.mkv","witness.pdf","FIR.pdf"][i-1],
            ledger_entry_no=i, sha256="a"*64, file_type="mkv" if i<3 else "pdf"))
    observations = [
        dict(claim_id="CL-0001", source_file_id="EV-0001", event_type="scream",
             source=dict(modality="audio",start_ms=600,end_ms=700),confidence=.82,text="Possible scream"),
        dict(claim_id="CL-0002", source_file_id="EV-0002", event_type="visual_observation",
             source=dict(modality="video",start_ms=600,frame_index=3),confidence=None,text="Exactly 3 people visible.")]
    for m in observations:
        writer.write_claim(case, ClaimInput(m["claim_id"], m["source_file_id"], "clip",
            m["source"]["modality"]+"_event", m["text"]))
    docs = [
        ("CL-0003","EV-0003","witness p1","statement","EV-0001 at 500-800 ms: no screams occurred."),
        ("CL-0004","EV-0004","FIR p2","document_text","EV-0002 at 600 ms: exactly 2 people visible."),
        ("CL-0005","EV-0003","witness p2","statement","EV-0001 at 900-950 ms: no screams occurred.")]
    for args in docs:
        writer.write_claim(case, ClaimInput(*args))
    state = dict(case_id=case,run_id=run,media_claims=observations,
                 claim_ids=[m["claim_id"] for m in observations]+[d[0] for d in docs])
    async def model(messages, **kwargs):
        if messages[0]["content"].startswith("Review witness"):
            payload = json.loads(messages[1]["content"])
            assert payload["written_claim"]["claim_id"] == "CL-0005"
            return {"conflicts":[]}
        prompt = messages[1]["content"]
        if "CL-0003" in prompt:
            assert "audio 600-700 ms" in prompt and '"confidence": 0.82' in prompt
            return {"verdict":"explained_away","reasoning":"Acoustic ambiguity"}
        assert "FIR p2" in prompt and "video frame 3 at 600 ms" in prompt
        return {"verdict":"survived","reasoning":"Same visible frame"}
    monkeypatch.setattr(media_review.llm,"chat_json",model)
    state["flag_ids"] = asyncio.run(contradiction.run_contradiction_check(case,run,state))
    assert len(state["flag_ids"]) == 2
    verdicts = asyncio.run(skeptic.run_skeptic_review(case,state))
    assert set(verdicts.values()) == {"explained_away","survived"}
    stored = {}
    for fid in state["flag_ids"]:
        note,_ = parse_note((writer.root/case/"flags"/(fid+".md")).read_text(encoding="utf8"))
        stored[note["claim_a"],note["claim_b"]] = note["skeptic_verdict"]
    assert stored == {("CL-0003","CL-0001"):"explained_away",("CL-0004","CL-0002"):"survived"}


def test_missing_reviewer_leaves_media_pending(monkeypatch):
    async def offline(*args, **kwargs):
        raise skeptic.llm_client.LLMNotConfiguredError()
    monkeypatch.setattr(skeptic.llm_client,"chat_json",offline)
    monkeypatch.setattr(skeptic,"_load_claim_text",lambda *args:"test claim")
    assert asyncio.run(skeptic._review_flag("CASE-001",{"flag_id":"FLAG-0001"},{"confidence":.81})) == "pending"
