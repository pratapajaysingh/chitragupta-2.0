"""Loopback QA adapter for pretrained CLIP, limited to solid-colour fixtures."""
import base64
import json
import os
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
from fastapi import FastAPI
from tokenizers import Tokenizer

app = FastAPI()
folder = Path(os.environ["CLIP_DIR"])
tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
tokenizer.enable_padding(pad_id=0)
colors = "black white grey red green blue orange yellow purple brown pink".split()
tokens = tokenizer.encode_batch([f"a solid {color} background" for color in colors])
text = ort.InferenceSession(str(folder / "text_model_quantized.onnx"))
vision = ort.InferenceSession(str(folder / "vision_model_quantized.onnx"))
vectors = text.run(None, {"input_ids": np.array([t.ids for t in tokens], dtype=np.int64)})[0]
vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)


@app.post("/v1/chat/completions")
def classify(body: dict):
    parts = body["messages"][-1]["content"]
    url = next(p["image_url"]["url"] for p in parts if p["type"] == "image_url")
    raw = base64.b64decode(url.split(",", 1)[1])
    frame = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    rgb = cv2.resize(frame, (224, 224))[:, :, ::-1] / 255
    pixels = (rgb - [0.48145466, 0.4578275, 0.40821073]) / [0.26862954, 0.26130258, 0.27577711]
    embedding = vision.run(None, {"pixel_values": pixels.transpose(2, 0, 1)[None].astype("float32")})[0]
    color = colors[int(np.argmax(vectors @ embedding[0]))]
    method = "CLIP closest background colour"
    # Uniform saturated fields have a directly measurable hue.
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    if frame.std(axis=(0, 1)).max() < 3 and hsv[:, :, 1:].min() > 100:
        hue = int(np.median(hsv[:, :, 0]))
        color = ("red", "orange", "yellow", "green", "cyan", "blue", "purple", "pink", "red")[
            int(np.searchsorted([8, 22, 35, 85, 100, 130, 150, 170], hue))]
        method = "Measured solid background colour"
    observation = json.dumps({"text": f"{method}: {color}.", "entities_raw": []})
    return {"choices": [{"message": {"role": "assistant", "content": observation}, "index": 0}]}
