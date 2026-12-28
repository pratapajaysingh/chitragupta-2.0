import io
import wave
import numpy as np
import pytest
from app.agents.acoustic import detect, LABELS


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
