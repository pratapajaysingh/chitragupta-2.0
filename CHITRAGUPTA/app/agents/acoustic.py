"""Frame-level acoustic event detection on the private model PC."""
import csv
from functools import lru_cache
from importlib import import_module
from importlib.machinery import ModuleSpec
from importlib.util import find_spec, module_from_spec
from pathlib import Path
import os
import sys
import wave

LABELS = {
    "gunfire": ("Gunshot, gunfire", "Machine gun", "Fusillade"),
    "explosion": ("Explosion", "Boom"),
    "scream": ("Screaming",),
    "disturbance": ("Shatter", "Smash, crash", "Thump, thud"),
}
MODEL_ID = "PANNs/Cnn14_DecisionLevelMax_mAP=0.385"


def _load_labels():
    configured = os.getenv("PANNS_LABELS_PATH")
    path = Path(configured).expanduser() if configured else Path.home() / "panns_data/class_labels_indices.csv"
    if not path.is_file():
        raise RuntimeError(f"Missing AudioSet label CSV at {path}. Set PANNS_LABELS_PATH to the official CSV.")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        labels = []
        for index, row in enumerate(csv.DictReader(stream)):
            if row.get("index") != str(index) or not row.get("display_name"):
                raise ValueError(f"Invalid AudioSet label at index {index} in {path}")
            labels.append(row["display_name"])
    if not labels:
        raise ValueError(f"No AudioSet labels in {path}")
    return labels


def _panns_model_class():
    # panns-inference 0.1.1 runs its hard-coded CSV lookup and downloader in
    # __init__.py. The model and its relative utilities only need a package path.
    upstream = find_spec("panns_inference")
    if upstream is None or upstream.submodule_search_locations is None:
        raise ImportError("Install panns-inference from requirements-acoustic.txt")
    package = ModuleSpec("app.agents._panns_model", loader=None, is_package=True)
    package.submodule_search_locations = upstream.submodule_search_locations
    sys.modules.setdefault(package.name, module_from_spec(package))
    return import_module(f"{package.name}.models").Cnn14_DecisionLevelMax


@lru_cache(maxsize=1)
def load_detector():
    checkpoint = Path(os.environ["PANNS_CHECKPOINT"])
    if not checkpoint.is_file() or checkpoint.stat().st_size < 300_000_000:
        raise RuntimeError("Missing or incomplete Cnn14 decision-level checkpoint")
    labels = _load_labels()
    indices = {kind: [labels.index(label) for label in names] for kind, names in LABELS.items()}
    import hashlib
    import torch
    device = os.getenv("PANNS_DEVICE", "cpu")
    network = _panns_model_class()(32000, 1024, 320, 64, 50, 14000, len(labels))
    with checkpoint.open("rb") as stream:
        # The published legacy archive predates weights-only serialization.
        if hashlib.file_digest(stream, "sha256").hexdigest() != "dd3b4043a87d4ec13df8082c0fcfee3fb5084151808e47e060987a95eabdd142":
            raise ValueError("Unrecognized PANNs checkpoint")
        stream.seek(0)
        network.load_state_dict(torch.load(stream, map_location="cpu", weights_only=False)["model"])
    network.to(device).eval()

    class Predictor:
        @torch.inference_mode()
        def inference(self, samples):
            output = network(torch.from_numpy(samples).to(device), None)
            return output["framewise_output"].cpu().numpy()

    return Predictor(), indices


def detect(wav_file, threshold=0.5, detector=None):
    """Group contiguous above-threshold frames; confidence is the peak model score."""
    import numpy as np
    if not 0 < threshold <= 1:
        raise ValueError("threshold must be in (0,1]")
    events, active = [], {}
    with wave.open(wav_file, "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (32000, 1, 2):
            raise ValueError("Expected 32 kHz mono PCM16 WAV")
        model, indices = detector or load_detector()
        offset = 0
        while raw := wav.readframes(320000):
            samples = np.frombuffer(raw, dtype="<i2").astype("float32") / 32768
            length = len(samples)
            frames = (length + 319) // 320
            batch = np.pad(samples, (0, 320000-length))[None, :]
            scores = model.inference(batch)[0][:frames]
            if len(scores) != frames or not np.isfinite(scores).all():
                raise ValueError("Invalid framewise model output")
            for kind, columns in indices.items():
                for i, score in enumerate(scores[:, columns].max(axis=1)):
                    if score < threshold:
                        if kind in active:
                            events.append(active.pop(kind))
                        continue
                    start = offset + i*10
                    event = active.setdefault(kind, dict(event_type=kind, start_ms=start, confidence=0.0, model_id=MODEL_ID))
                    event["end_ms"] = min(start+10, offset+(length+31)//32)
                    event["confidence"] = max(event["confidence"], float(score))
            offset += (length+31)//32
    return sorted(events + list(active.values()), key=lambda e: (e["start_ms"], e["event_type"]))
