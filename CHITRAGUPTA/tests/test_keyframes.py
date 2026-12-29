import asyncio
import base64

import cv2
import numpy as np

from app.agents import extractor


def test_scene_cut_timestamps_and_vision_request(tmp_path, monkeypatch):
    path = tmp_path / "cut.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 5, (64, 48))
    assert writer.isOpened()
    for value in (0, 0, 0, 220, 220, 220):
        writer.write(np.full((48, 64, 3), value, dtype=np.uint8))
    writer.release()
    brightness = []

    async def describe(messages, *, temperature, model):
        assert model == "qwen3-vl:4b"
        uri = messages[0]["content"][1]["image_url"]["url"]
        jpeg = np.frombuffer(base64.b64decode(uri.split(",", 1)[1]), dtype=np.uint8)
        brightness.append(cv2.imdecode(jpeg, cv2.IMREAD_GRAYSCALE).mean())
        return {"text": "Observed scene", "timestamps": ["invented"]}

    monkeypatch.setenv("VISION_MODEL", "qwen3-vl:4b")
    monkeypatch.setattr(extractor.llm_client, "chat_json", describe)
    rows = asyncio.run(extractor.extract_file("EV-0001", "avi", path.read_bytes()))
    assert [r.source_ref for r in rows] == ["frame 0 at 0 ms", "frame 3 at 600 ms"]
    assert [r.timestamps for r in rows] == [["0 ms"], ["600 ms"]]
    assert all(r.file_id == "EV-0001" and r.text == "Observed scene" for r in rows)
    assert brightness[0] < 5 and brightness[1] > 210
