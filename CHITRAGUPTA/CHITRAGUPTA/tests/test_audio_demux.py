import asyncio
from pathlib import Path
import shutil
import subprocess
import wave

import pytest

from app.agents import extractor


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="requires FFmpeg")
@pytest.mark.parametrize("with_audio", [True, False], ids=["stereo-audio", "no-audio-stream"])
def test_dual_stream_extraction(tmp_path, monkeypatch, with_audio):
    video = tmp_path / "camera.mkv"
    command = ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=s=32x32:r=5"]
    if with_audio:
        command += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                    "-ac", "2", "-c:a", "pcm_s16le"]
    subprocess.run(command + ["-t", "1", "-c:v", "mpeg4", str(video)], check=True)
    observed = []
    demux = extractor.extract_audio_wav

    def inspect_copy(path):
        assert path != video and path.read_bytes() == video.read_bytes()
        wav = demux(path)
        observed.append(path.parent)
        if with_audio:
            with wave.open(str(wav), "rb") as stream:
                assert (stream.getframerate(), stream.getnchannels(), stream.getsampwidth()) == (32000, 1, 2)
                assert stream.getnframes() == 32000
                assert any(stream.readframes(32000))
        else:
            assert wav is None and not (path.parent / "audio.wav").exists()
        return wav

    async def describe_frame(messages, **kwargs):
        assert messages[0]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        return {"text": "Test frame"}

    monkeypatch.setattr(extractor, "extract_audio_wav", inspect_copy)
    async def acoustic_fixture(wav):
        assert with_audio and wav.is_file()
        return [{"model_id": "test", "event_type": "scream", "confidence": 0.8,
                 "start_ms": 10, "end_ms": 80}]
    monkeypatch.setattr(extractor, "acoustic_events", acoustic_fixture)
    monkeypatch.setattr(extractor.llm_client, "chat_json", describe_frame)
    rows = asyncio.run(extractor.extract_file("EV-0001", "mkv", video.read_bytes()))
    assert rows[-1].text == "Test frame"
    assert [r.source_ref for r in rows[:-1]] == (["audio 10-80 ms"] if with_audio else [])
    assert len(observed) == 1 and not observed[0].exists()
