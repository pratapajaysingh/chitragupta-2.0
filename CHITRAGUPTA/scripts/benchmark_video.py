"""Run one synthetic extraction benchmark per fresh process. Requires psutil and FFmpeg."""
import argparse
import asyncio
import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import psutil
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.agents import extractor


def benchmark(seconds, size, delay):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder)/"fixture.mkv"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",f"testsrc2=s={size}:r=15:d={seconds}",
            "-f","lavfi","-i",f"sine=duration={seconds}","-c:v","mpeg4","-q:v","4","-c:a","pcm_s16le",str(path)],check=True)
        process = psutil.Process()
        baseline = process.memory_info().rss
        peak = [baseline,baseline]
        stop = threading.Event()
        def sample():
            while not stop.is_set():
                own = process.memory_info().rss
                total = own
                for child in process.children(recursive=True):
                    try:
                        total += child.memory_info().rss
                    except (psutil.NoSuchProcess,psutil.AccessDenied):
                        pass
                peak[0] = max(peak[0],own)
                peak[1] = max(peak[1],total)
                stop.wait(.01)
        thread = threading.Thread(target=sample)
        waits = []
        async def wait():
            start = time.perf_counter()
            await asyncio.sleep(delay)
            waits.append(time.perf_counter()-start)
        async def audio(wav):
            await wait()
            return []
        async def vision(*args,**kwargs):
            await wait()
            return {"text":"Benchmark observation"}
        thread.start()
        try:
            with patch.object(extractor,"acoustic_events",audio), patch.object(extractor.llm_client,"chat_json",vision):
                start = time.perf_counter()
                rows = asyncio.run(extractor.extract_file("EV-0001","mkv",path.read_bytes()))
                elapsed = time.perf_counter()-start
            if any(r.text != "Benchmark observation" for r in rows):
                raise RuntimeError("Benchmark extraction incomplete")
        finally:
            stop.set()
            thread.join()
        return dict(seconds=seconds,size=size,frames=len(rows),model_calls=len(waits),
                    elapsed_s=round(elapsed,3),fixture_wait_s=round(sum(waits),3),
                    local_s=round(elapsed-sum(waits),3),baseline_MiB=round(baseline/2**20,1),
                    peak_app_MiB=round(peak[0]/2**20,1),peak_tree_MiB=round(peak[1]/2**20,1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds",type=int,default=10)
    parser.add_argument("--size",default="1280x720")
    parser.add_argument("--delay",type=float,default=.15)
    print(json.dumps(benchmark(**vars(parser.parse_args()))))
