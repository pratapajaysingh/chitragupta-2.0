"""Run against a fresh disposable loopback server. Requires reportlab and FFmpeg."""

import argparse
import io
import json
import subprocess
import time
from pathlib import Path

import httpx
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from scripts.seed_users import DEMO_PASSWORD


def pdf(text):
    output = io.BytesIO()
    canvas = Canvas(output, invariant=True)
    if "।" in text:
        canvas.setFont("Hindi", 12)
    for index, line in enumerate(text.splitlines()):
        canvas.drawString(36, 740 - index * 24, line)
    canvas.save()
    return output.getvalue()


def fixtures(root, included):
    rows = [
        line.split("|")[1:3]
        for line in Path("PHASE3.md").read_text().splitlines()
        if line.startswith("|")
    ][2:12]
    for name, text in rows[:8]:
        if name in included:
            yield name, [(name + ".pdf", pdf(text))]
    if "Media" in included:
        yield "Media", [media_fixture(root)]
    if "Network" in included:
        yield network_fixture()


def media_fixture(root):
    clip = root / "noise.mkv"
    voice = root / "voice.wav"
    subprocess.run(["espeak-ng", "-v", "en-us", "-s", "135", "-w", str(voice),
                    "Please open the door."], check=True)
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=red:s=320x240:r=10:d=2[a];color=blue:s=320x240:r=10:d=5[b];[a][b]concat",
            "-i",
            str(voice),
            "-f",
            "lavfi",
            "-i",
            "anoisesrc=color=pink:seed=42:d=6.5:amplitude=0.025",
            "-f", "lavfi", "-i", "anoisesrc=color=white:seed=9:d=1.5",
            "-filter_complex",
            "[1:a]adelay=500:all=1[s];[3:a]lowpass=f=450,volume=3,"
            "afade=t=out:d=1.5:curve=exp,adelay=4000:all=1[b];"
            "[2:a][s][b]amix=inputs=3:normalize=0,adelay=500:all=1[mix]",
            "-map", "0:v", "-map", "[mix]",
            "-c:v",
            "ffv1",
            "-c:a",
            "pcm_s16le",
            str(clip),
        ],
        check=True,
    )
    return clip.name, clip.read_bytes()


def network_fixture():
    names = [
        "Ada",
        "Bo",
        "Cai",
        "Dan",
        "Eve",
        "Fay",
        "Gus",
        "Hal",
        "Ina",
        "Jay",
        "Kim",
        "Leo",
    ]
    return (
        "Network",
        [
            (
                f"log{i}.pdf",
                pdf(
                    "\n".join(
                        f"{names[j]} Sen saw Dev Rao at 14:{j:02d}."
                        for j in range(i, i + 6)
                    )
                ),
            )
            for i in (0, 6)
        ],
    )


def analyze(client, case, dest):
    start = time.monotonic()
    run = client.post(case + "/analyze").raise_for_status().json()["run_id"]
    progress = []
    while time.monotonic() - start < 960:
        status = (
            client.get(case + "/analysis/status", params={"run_id": run})
            .raise_for_status()
            .json()
        )
        step = (status["status"], status.get("progress_detail"))
        if not progress or progress[-1][1:] != step:
            progress.append((round(time.monotonic() - start, 2), *step))
        if status["completed_at"]:
            break
        time.sleep(0.5)
    status["progress"] = progress
    status["elapsed"] = round(time.monotonic() - start, 2)
    (dest / "status.json").write_text(json.dumps(status, indent=2))
    print(dest.name, case, status["status"], status["elapsed"], flush=True)
    for route in ("graph", "timeline", "flags", "identity/questions", "analysis/result", "report/download"):
        response = client.get(case + "/" + route)
        filename = (
            route.replace("/", "-") + ".json"
            if route != "report/download"
            else "report.txt"
        )
        if not response.is_success:
            filename = route.replace("/", "-") + "-error.json"
        (dest / filename).write_bytes(response.content)
        if not response.is_success:
            print(route, response.status_code, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--port", type=int, default=8155)
    parser.add_argument("--font", required=True)
    parser.add_argument("--pharmacy", type=Path)
    cases = parser.add_mutually_exclusive_group()
    cases.add_argument("--only", action="append", default=[], metavar="CASE")
    cases.add_argument("--exclude", action="append", default=[], metavar="CASE")
    args = parser.parse_args()
    pdfmetrics.registerFont(TTFont("Hindi", args.font))
    args.output.mkdir(parents=True)
    with httpx.Client(
        base_url=f"http://127.0.0.1:{args.port}", timeout=60, trust_env=False
    ) as client:
        login = client.post(
            "/auth/login", data={"username": "admin_1", "password": DEMO_PASSWORD}
        )
        client.headers["Authorization"] = (
            "Bearer " + login.raise_for_status().json()["access_token"]
        )
        if client.get("/cases").raise_for_status().json():
            raise RuntimeError("Use a fresh isolated QA database")
        from scripts.score_phase4 import TEXT_EDGES

        available = set(TEXT_EDGES) | {"Media"}
        if args.pharmacy:
            available.add("Pharmacy")
        unknown = (set(args.only) | set(args.exclude)) - available
        if unknown:
            parser.error("unknown cases " + ", ".join(sorted(unknown)))
        included = (set(args.only) or available) - set(args.exclude)
        cases = list(fixtures(args.output, included))
        if "Pharmacy" in included:
            cases.append(("Pharmacy", [("pharmacy.pdf", args.pharmacy.read_bytes())]))
        for name, files in cases:
            dest = args.output / name
            dest.mkdir()
            case = (
                "/cases/"
                + client.post("/cases", json={"name": name})
                .raise_for_status()
                .json()["case_id"]
            )
            for filename, data in files:
                client.post(
                    case + "/evidence", files={"upload": (filename, data)}
                ).raise_for_status()
            analyze(client, case, dest)
            if name == "Pharmacy":
                resume = args.output / "Resume"
                resume.mkdir()
                analyze(client, case, resume)


if __name__ == "__main__":
    main()
