"""Loopback synthetic-clip calibration. Never use these candidates as forensic conclusions."""
import wave

import numpy as np

from app.agents.acoustic import detect


def boom_onset(samples):
    """Find a sudden bass-heavy attack followed by a sustained exponential decay."""
    width = 1600  # 50 ms at 32 kHz
    blocks = samples[:len(samples) // width * width].reshape(-1, width)
    rms = np.sqrt(np.mean(blocks ** 2, axis=1))
    for i in range(2, len(blocks) - 4):
        if rms[i] < max(.08, 5 * max(rms[i-2:i])):
            continue
        envelope = rms[i:i+5]
        if not (np.all(np.diff(envelope) < 0) and .05 < envelope[-1] / envelope[0] < .5):
            continue
        power = abs(np.fft.rfft(blocks[i:i+3] * np.hanning(width))) ** 2
        if np.all(power[:, :31].sum(axis=1) > .8 * power.sum(axis=1)):
            return i * 50


def calibrated_detect(stream, threshold):
    events = detect(stream, threshold)
    stream.seek(0)
    with wave.open(stream, "rb") as audio:
        samples = np.frombuffer(audio.readframes(audio.getnframes()), '<i2') / 32768
    onset = boom_onset(samples)
    if onset is None or any(e['event_type'] == 'explosion' for e in events):
        return events
    stream.seek(0)
    for candidate in detect(stream, .02):
        if (candidate['event_type'] == 'explosion'
                and candidate['start_ms'] <= onset + 250 and onset < candidate['end_ms']):
            events.append(dict(candidate,
                               model_id=candidate['model_id'] + '+QA-bass-envelope'))
            break
    return sorted(events, key=lambda e: e['start_ms'])


def create_app():
    from app.acoustic_service import create_app as service
    return service(calibrated_detect)
