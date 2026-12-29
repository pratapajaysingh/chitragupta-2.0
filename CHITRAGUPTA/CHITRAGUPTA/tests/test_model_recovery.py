import asyncio
import subprocess

import httpx
import pytest
from app.agents import extractor
from app.agents.model_recovery import media_request


@pytest.mark.parametrize("scenario", ["slow_success","audio_recovers","audio_down","vision_down"])
def test_private_model_recovery(tmp_path, monkeypatch, scenario):
    video = tmp_path/"cctv.mkv"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=s=64x48:r=5:d=2",
                    "-f","lavfi","-i","sine=duration=2","-c:v","ffv1","-c:a","pcm_s16le",str(video)],check=True)
    monkeypatch.setenv("PANNS_TIMEOUT_SECONDS","0.12")
    monkeypatch.setenv("VISION_TIMEOUT_SECONDS","0.12")
    calls = {"audio":0,"vision":0}
    copies = []

    async def audio(wav):
        copies.append(wav)
        calls["audio"] += 1
        if scenario == "audio_down" or (scenario == "audio_recovers" and calls["audio"] == 1):
            await asyncio.sleep(5)
        await asyncio.sleep(0.02)
        return [dict(event_type="scream",start_ms=12,end_ms=84,confidence=.8,model_id="fixture")]

    async def vision(*args, **kwargs):
        calls["vision"] += 1
        if scenario == "vision_down":
            await asyncio.sleep(5)
        return {"text":"Visible scene"}

    monkeypatch.setattr(extractor,"acoustic_events",audio)
    monkeypatch.setattr(extractor.llm_client,"chat_json",vision)
    rows = asyncio.run(asyncio.wait_for(extractor.extract_file("EV-0001","mkv",video.read_bytes()), 8))
    assert all(not p.exists() for p in copies)
    assert calls["audio"] == (2 if scenario in ("audio_down","audio_recovers") else 1)
    assert sum(r.source_ref=="audio 12-84 ms" for r in rows) == int(scenario != "audio_down")
    assert any(r.text=="Visible scene" for r in rows) == (scenario != "vision_down")
    if scenario == "vision_down":
        assert calls["vision"] == 2 and any("remaining frames skipped" in r.text for r in rows)
    if scenario == "audio_down":
        assert any("Acoustic detection unavailable" in r.text for r in rows)


def test_nonretryable_auth_failure():
    calls = []
    async def reject():
        calls.append(1)
        httpx.Response(403, request=httpx.Request("POST","http://localhost")).raise_for_status()
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(media_request(reject,"VISION_TIMEOUT_SECONDS",1))
    assert len(calls) == 1
