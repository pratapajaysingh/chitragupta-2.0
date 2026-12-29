"""Optional offline transcription. No remote downloads or speaker identification."""
from functools import lru_cache
from pathlib import Path
import wave


@lru_cache(maxsize=1)
def _model(path):
    from faster_whisper import WhisperModel
    return WhisperModel(path, device="cpu", compute_type="int8", local_files_only=True)


def transcribe(wav, model_path):
    if not Path(model_path).is_dir():
        raise ValueError("WHISPER_MODEL_PATH must point to a local checkpoint")
    with wave.open(str(wav), "rb") as audio:
        duration = round(1000 * audio.getnframes() / audio.getframerate())
    segments, info = _model(model_path).transcribe(
        str(wav), vad_filter=True, condition_on_previous_text=False, beam_size=3)
    rows = []
    for segment in segments:
        start = max(0, round(segment.start * 1000))
        end = min(duration, round(segment.end * 1000))
        text = segment.text.strip()
        if text and end > start:
            rows.append(dict(start_ms=start, end_ms=end, event_type="speech_transcript",
                             transcript=text, language=info.language, confidence=None,
                             model_id="faster-whisper/" + Path(model_path).name))
    return rows


def aligned_frames(claims):
    """Same file only. Align by elapsed time, never infer a speaker or cause."""
    from bisect import bisect_left
    frames = {}
    for c in claims:
        if c["source"]["modality"] == "video":
            frames.setdefault(c["source_file_id"], []).append((c["source"]["start_ms"], c["claim_id"]))
    for rows in frames.values():
        rows.sort()
    matches = []
    for c in claims:
        src = c["source"]
        if src["modality"] != "audio":
            continue
        rows = frames.get(c["source_file_id"], [])
        start = bisect_left(rows, (src["start_ms"],))
        stop = bisect_left(rows, (src["end_ms"],))
        if start < stop:
            matches.append(dict(file_id=c["source_file_id"], audio=c["claim_id"],
                                frames=[key for _,key in rows[start:stop]]))
    return matches
