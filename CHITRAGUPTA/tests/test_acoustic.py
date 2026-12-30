import io
import wave
import numpy as np
import pytest
from app.agents.acoustic import detect, LABELS, _load_labels


def make_wav(samples):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((1,2,32000,0,"NONE",""))
        wav.writeframes(bytes(samples*2))
    buf.seek(0)
    return buf


def test_intervals_scores_and_chunk_boundary():
    class Predictor:
        calls = 0
        def inference(self, batch):
            assert batch.shape == (1,320000)
            scores = np.zeros((1,1001,4))
            if self.calls == 0:
                for i in range(4):
                    scores[0, 3*i:3*i+2, i] = [0.6, 0.9]
                scores[0,999:,0] = 0.8
            else:
                scores[0,:,0] = 0.7
            self.calls += 1
            return scores
    events = detect(make_wav(320000+321), detector=(Predictor(), {k:[i] for i,k in enumerate(LABELS)}))
    assert [(e["event_type"],e["start_ms"],e["end_ms"],e["confidence"]) for e in events] == [
        (k,i*30,i*30+20,0.9) for i,k in enumerate(LABELS)] + [("gunfire",9990,10011,0.8)]


def test_pretrained_silence():
    import os
    if not os.environ.get("PANNS_CHECKPOINT"):
        pytest.skip("requires installed pretrained checkpoint")
    assert detect(make_wav(32000)) == []


def test_load_labels_from_configured_path(tmp_path, monkeypatch):
    path = tmp_path / "configured labels.csv"
    path.write_text('index,mid,display_name\n0,/m/test0,Screaming\n1,/m/test1,"Gunshot, gunfire"\n',
                    encoding="utf-8")
    monkeypatch.setenv("PANNS_LABELS_PATH", str(path))
    assert _load_labels() == ["Screaming", "Gunshot, gunfire"]


def test_qa_boom_requires_decay_and_model_support(monkeypatch):
    from scripts import qa_acoustic as qa
    from tempfile import SpooledTemporaryFile

    signal = np.zeros(32000)
    t = np.arange(8000) / 32000
    signal[8000:16000] = .6 * np.sin(2 * np.pi * 250 * t) * np.exp(-8 * t)
    assert qa.boom_onset(signal) == 250
    assert qa.boom_onset(np.zeros_like(signal)) is None
    assert qa.boom_onset(np.ones_like(signal)) is None
    assert qa.boom_onset(np.random.default_rng(5).normal(size=32000)) is None
    with SpooledTemporaryFile() as stream:
        with wave.open(stream, "wb") as wav:
            wav.setparams((1, 2, 32000, 0, "NONE", ""))
            wav.writeframes((signal * 32767).astype("<i2").tobytes())
        monkeypatch.setattr(qa, "detect", lambda *args: [])
        assert qa.calibrated_detect(stream, .5) == []
