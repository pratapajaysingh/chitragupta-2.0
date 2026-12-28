import pytest
from pydantic import ValidationError
from app.agents.case_state import MediaClaim, build_case_state_graph


def observation(modality, number, ms):
    source = {"modality": modality, "start_ms": ms}
    source.update({"end_ms": ms+200} if modality == "audio" else {"frame_index": 18})
    return dict(case_id="CASE-001", source_file_id="EV-0001", claim_id=f"CL-{number:04}",
                source=source, event_type="impulse" if modality == "audio" else "motion",
                text="Test observation", confidence=0.7, model_id="fixture")


def batch():
    return dict(case_id="CASE-001", run_id="run-1", verified_file_ids=["EV-0001"],
                audio_claims=[observation("audio", 1, 900)], video_claims=[observation("video", 2, 700)])


def test_merge_keeps_independent_observations_and_original_offsets():
    graph = build_case_state_graph()
    state = batch()
    state["audio_claims"] *= 2
    result = graph.invoke(state)
    claims = result["media_claims"]
    assert [c["claim_id"] for c in claims] == ["CL-0002", "CL-0001"]
    assert graph.invoke(result)["media_claims"] == claims
    audio = MediaClaim.model_validate(claims[1]).to_vault_input()
    assert (audio.source_ref, audio.when, audio.claim_type) == ("audio 900-1100 ms", None, "audio_event")


@pytest.mark.parametrize("field,value", [("case_id","CASE-002"), ("source_file_id","EV-0002"),
                                         ("confidence",1.1), ("source",{"modality":"audio","start_ms":12,"end_ms":10})])
def test_invalid_claim(field,value):
    state = batch()
    state["audio_claims"][0][field] = value
    with pytest.raises(ValidationError):
        build_case_state_graph().invoke(state)


def test_conflicting_id():
    state = batch()
    state["video_claims"][0]["claim_id"] = "CL-0001"
    with pytest.raises(ValueError, match="conflicting claim ID"):
        build_case_state_graph().invoke(state)


def test_silent_clip():
    state = batch()
    state["audio_claims"] = []
    assert build_case_state_graph().invoke(state)["media_claims"][0]["source"]["modality"] == "video"
