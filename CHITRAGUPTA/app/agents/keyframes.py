"""Select the opening frame and strongest distinct visual changes across a clip."""
import heapq
import math
from dataclasses import dataclass

import cv2


@dataclass
class Keyframe:
    index: int
    ms: int
    jpeg: bytes


def select_keyframes(path):
    cap = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
    opening = None
    strongest = []
    previous = None
    last_time = None
    fps = cap.get(cv2.CAP_PROP_FPS)
    index = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            timestamp = cap.get(cv2.CAP_PROP_POS_MSEC)
            if not math.isfinite(timestamp) or timestamp < 0 or (last_time is not None and timestamp <= last_time):
                if not math.isfinite(fps) or fps <= 0:
                    raise ValueError("No usable video timebase")
                timestamp = (last_time + 1000 / fps) if last_time is not None else 0
            last_time = timestamp
            thumb = cv2.resize(frame, (64, 36), interpolation=cv2.INTER_AREA)
            if previous is None:
                score = 0
            else:
                diff = cv2.absdiff(previous, thumb)
                # Combine global scene changes with localized motion.
                score = max(float(diff.mean()), float((diff.max(axis=2) > 32).mean()) * 255)
            previous = thumb
            if opening is None or (score >= 8 and (len(strongest) < 9 or score > strongest[0][0])):
                ok, jpeg = cv2.imencode(".jpg", frame)
                if not ok:
                    raise ValueError("Cannot encode video frame")
                item = Keyframe(index, round(timestamp), jpeg.tobytes())
                if opening is None:
                    opening = item
                else:
                    # Keep a burst of adjacent motion from consuming the entire budget.
                    adjacent = [entry for entry in strongest if abs(entry[2].ms - item.ms) < 300]
                    if adjacent and max(entry[0] for entry in adjacent) >= score:
                        index += 1
                        continue
                    for old in adjacent:
                        strongest.remove(old)
                    if adjacent:
                        heapq.heapify(strongest)
                    heapq.heappush(strongest, (score, -index, item))
                    if len(strongest) > 9:
                        heapq.heappop(strongest)
            index += 1
    finally:
        cap.release()
    return ([opening] if opening else []) + sorted((entry[2] for entry in strongest), key=lambda f: f.index)
