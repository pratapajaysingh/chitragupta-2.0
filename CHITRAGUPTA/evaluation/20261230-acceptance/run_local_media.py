"""Evaluate the original synthetic clip and an unused speech/no-boom control locally."""
import json
import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from app.agents.acoustic import detect, load_detector
from app.agents.extractor import extract_audio_wav, stream_offsets
from app.agents.speech import transcribe
from scripts.phase3_qa import media_fixture


def run(model_dir):
    started = perf_counter()
    with patch.object(Path, "home", return_value=model_dir):
        detector = load_detector()
    with tempfile.TemporaryDirectory(prefix="chitragupta-labelled-media-") as directory:
        folder = Path(directory)
        original, original_bytes = media_fixture(folder)
        (folder / original).write_bytes(original_bytes)
        voice = folder / "control.wav"
        control = folder / "control.mkv"
        subprocess.run(["espeak-ng", "-v", "en-us", "-s", "140", "-w", str(voice),
                        "Close the west gate."], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "color=green:s=320x240:r=10:d=4", "-i", str(voice),
                        "-filter_complex", "[1:a]adelay=800:all=1,apad[a]",
                        "-map", "0:v", "-map", "[a]", "-t", "4",
                        "-c:v", "ffv1", "-c:a", "pcm_s16le", str(control)], check=True)
        rows = []
        for clip, words, boom_ms in (
            (folder / original, "please open the door", 4500),
            (control, "close the west gate", None),
        ):
            tick = perf_counter()
            isolated = folder / clip.stem
            isolated.mkdir()
            clip = Path(shutil.move(clip, isolated / clip.name))
            wav = extract_audio_wav(clip)
            offset = stream_offsets(clip)["audio"]
            speech = transcribe(wav, str(model_dir / "whisper"))
            with wav.open("rb") as stream:
                acoustic = detect(stream, threshold=.5, detector=detector)
            for segment in [*speech, *acoustic]:
                segment["start_ms"] += offset
                segment["end_ms"] += offset
            explosions = [event for event in acoustic if event["event_type"] == "explosion"]
            explosion_match = any(abs(event["start_ms"] - boom_ms) <= 500 for event in explosions) if boom_ms else False
            rows.append(dict(
                clip=clip.name, expected_phrase=words, expected_boom_onset_ms=boom_ms,
                audio_sha256=hashlib.sha256(wav.read_bytes()).hexdigest(),
                boom_onset_tolerance_ms=500, phrase_matched=any(words in s["transcript"].casefold() for s in speech),
                explosion_matched=explosion_match, predicted_explosions=len(explosions),
                other_acoustic_candidates=len(acoustic) - len(explosions), speech=speech, acoustic=acoustic,
                seconds=round(perf_counter() - tick, 3),
            ))
    if len({row["audio_sha256"] for row in rows}) != len(rows):
        raise RuntimeError("Labelled cases must use distinct audio derivatives")
    expected_booms = sum(row["expected_boom_onset_ms"] is not None for row in rows)
    predicted_booms = sum(row["predicted_explosions"] for row in rows)
    matched_booms = sum(row["explosion_matched"] for row in rows)
    matched_speech = sum(row["phrase_matched"] for row in rows)
    return dict(
        scope="Local pretrained speech and acoustics. Vision and written-to-media reasoning were not evaluated.",
        seconds=round(perf_counter() - started, 3), external_requests=0, provider_tokens=None,
        local_inferences=dict(whisper=len(rows), panns=len(rows)), cases=rows,
        metrics=dict(
            explosion=dict(expected=expected_booms, predicted=predicted_booms, matched=matched_booms,
                           recall=matched_booms / expected_booms,
                           precision=matched_booms / predicted_booms if predicted_booms else None),
            speech_phrase=dict(expected=len(rows), matched=matched_speech, recall=matched_speech / len(rows)),
        ),
    )


if __name__ == "__main__":
    models, output = map(Path, sys.argv[1:])
    output.write_text(json.dumps(run(models.resolve()), indent=2) + "\n", encoding="utf-8")
