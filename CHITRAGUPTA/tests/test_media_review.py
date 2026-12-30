import asyncio
import json

from app.agents import contradiction, skeptic, media_review
from app.vault.writer import VaultWriter, ClaimInput
from app.vault.notes import parse_note


def test_witness_audio_and_fir_video_investigation_and_review(test_db, monkeypatch):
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
    assert state["comparison_coverage"]["written_media"] == {
        "total": 6, "evaluated": 2, "screened": 4, "unevaluated": 0,
        "screened_reasons": {"different_artifact": 3, "outside_playback_window": 1},
        "assessment_methods": {"media_rule": 2},
    }
    assert {a["classification"] for a in state["pair_assessments"]} == {"apparent_conflict"}
    verdicts = asyncio.run(skeptic.run_skeptic_review(case,state))
    assert set(verdicts.values()) == {"explained_away","survived"}
    stored = {}
    for fid in state["flag_ids"]:
        note,_ = parse_note((writer.root/case/"flags"/(fid+".md")).read_text(encoding="utf8"))
        stored[note["claim_a"],note["claim_b"]] = note["skeptic_verdict"]
    assert stored == {("CL-0003","CL-0001"):"explained_away",("CL-0004","CL-0002"):"survived"}


def test_media_assessments_validate_quotes_and_distinguish_missing_results(monkeypatch):
    document = dict(claim_id="CL-0001", source_file_id="EV-0001", source_ref="page 1",
                    text="Near 600 ms, I saw two people in the aisle.")
    media = [
        dict(claim_id=f"CL-{i:04}", source_file_id="EV-0002", text=f"{i} people visible",
             event_type="visual_observation", source=dict(modality="video", start_ms=600, frame_index=i))
        for i in range(2, 7)
    ]
    response = [
        dict(media_id=frame["claim_id"], written_quote="two people", media_quote=frame["text"],
             anchor_quote="600 ms", explanation="Counts concern the same reported time.",
             classification="direct_contradiction", conditions="The aisle must be the same.",
             resolution="Compare camera placement.")
        for frame in media[:4]
    ]
    response[0]["classification"] = "compatible"
    response[1]["media_quote"] = "invented observation"
    response.append(dict(response[2]))  # Duplicate item leaves that pair unresolved.

    async def model(*args, **kwargs):
        return {"assessments": response}

    monkeypatch.setattr(media_review.llm, "chat_json", model)
    assessed, unavailable = [], []
    flags = asyncio.run(media_review.compare_written_claim(document, media, unavailable, assessments=assessed))
    assert unavailable == [document["claim_id"]]
    assert [(item["claim_b"], item["classification"]) for item in assessed] == [
        ("CL-0002", "compatible"), ("CL-0005", "apparent_conflict"),
    ]
    flag, = flags
    assert flag["claim_b"] == "CL-0005"
    assert flag["assessment"]["conditions"] == (
        "The aisle must be the same. Review the cited segment to verify the automated observation.")


def test_missing_reviewer_leaves_media_pending(monkeypatch):
    async def offline(*args, **kwargs):
        raise skeptic.llm_client.LLMNotConfiguredError()
    monkeypatch.setattr(skeptic.llm_client,"chat_json",offline)
    monkeypatch.setattr(skeptic,"_load_claim_text",lambda *args:"test claim")
    assert asyncio.run(skeptic._review_flag("CASE-001",{"flag_id":"FLAG-0001"},{"confidence":.81})) == "pending"


def test_open_media_question_is_a_pending_verification_flag(monkeypatch):
    document = dict(claim_id="CL-0001", source_file_id="EV-0001", source_ref="page 1",
                    text="I could not tell who entered the aisle at 600 ms.")
    frame = dict(claim_id="CL-0002", source_file_id="EV-0002", text="A person enters the aisle",
                 event_type="visual_observation", source=dict(modality="video", start_ms=600, frame_index=2))

    async def model(*args, **kwargs):
        return {"assessments": [dict(media_id=frame["claim_id"], written_quote="who entered the aisle",
                                     media_quote=frame["text"], anchor_quote="the aisle at 600 ms",
                                     explanation="Identity is unresolved.", classification="open_verification_question",
                                     conditions="", resolution="Compare a better angle.")]}

    monkeypatch.setattr(media_review.llm, "chat_json", model)
    flag, = asyncio.run(media_review.compare_written_claim(document, [frame], []))
    assert flag["conflict_type"] == "needs_verification"
    flag["flag_id"] = "FLAG-0001"
    monkeypatch.setattr(skeptic, "_load_claim_text", lambda *args: "original claim")
    assert asyncio.run(skeptic._review_flag("CASE-001", flag, frame)) == "pending"


def test_media_response_id_binds_to_each_observation_in_the_same_artifact(monkeypatch):
    document = dict(claim_id="CL-0010", source_file_id="EV-0080", source_ref="page 1",
                    text="A trolley was near the door.")
    frames = [
        dict(claim_id=f"CL-{index:04}", source_file_id="EV-0081",
             text=f"A trolley is visible in frame {index}", event_type="visual_observation",
             source=dict(modality="video", start_ms=600, frame_index=index))
        for index in (11, 12, 13)
    ]

    async def model(messages, **kwargs):
        observations = json.loads(messages[1]["content"])["observations"]
        assert [row["media_id"] for row in observations] == [frame["claim_id"] for frame in frames]
        assert {row["source_file_id"] for row in observations} == {"EV-0081"}
        replies = [
            dict(media_id=row["media_id"], classification="compatible", written_quote="A trolley",
                 media_quote=row["text"], explanation="A trolley is visible.", conditions="", resolution="")
            for row in reversed(observations)
        ]
        replies[0]["media_id"] = "EV-0081"
        return {"assessments": replies}

    monkeypatch.setattr(media_review.llm, "chat_json", model)
    assessments, unavailable = [], []
    asyncio.run(media_review.compare_written_claim(document, frames, unavailable, assessments=assessments))
    assert [row["claim_b"] for row in assessments] == ["CL-0011", "CL-0012"]
    assert unavailable == ["CL-0010"]
