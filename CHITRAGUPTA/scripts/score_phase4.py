"""Score the labelled fictional cases from fresh benchmark artifacts."""

import argparse
import json
import re

from pathlib import Path

from scripts.check_phase3 import check

WEIGHTS = {
    "entities": 15,
    "relationships": 20,
    "contradictions": 15,
    "identity": 10,
    "graph usability": 10,
    "reports/citations": 10,
    "multilingual": 5,
    "media": 5,
    "reliability": 5,
    "security/integrity": 5,
}

TEXT_EDGES = {
    "Inventory": [("Mira Das", "RX-23", "carried")],
    "Departure": [("Ravi Sen", "depot", "movement"), ("Ravi Sen", "depot", "located_at")],
    "Names": [("Nila Shah", "Neela Shah", "observed")],
    "Badge": [("AB-41", "Tara Roy", "assigned_to"), ("Isha Das", "AB-41", "carried")],
    "Identifiers": [("Anil Rao", "RX-12", "carried")],
    "Hindi": [("रीना", "लाल पेटी", "took")],
    "Hinglish": [],
    "Dates": [("Uma Roy", "hall", "movement")],
    "Network": [(name + " Sen", "Dev Rao", "observed")
                for name in "Ada Bo Cai Dan Eve Fay Gus Hal Ina Jay Kim Leo".split()],
}


def expected_entities(case):
    entities = {label for edge in TEXT_EDGES[case] for label in edge[:2]}
    return entities | {"Identifiers": {"RX-21"}, "Hinglish": {"Sam", "Jo"}}.get(case, set())


def entity_label(label):
    label = " ".join(label.casefold().split())
    code = re.fullmatch(r"(?:(?:box|crate|badge) )?([a-z]+-\d+)", label)
    return code[1] if code else label


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def score(root, independent):
    checks = {category: [] for category in WEIGHTS}

    def add(category, name, result):
        checks[category].append({"check": name, "pass": result})

    for name in (*TEXT_EDGES, "Media"):
        folder = root / name
        files = {kind: read_json(folder / f"{kind}.json")
                 for kind in ("graph", "flags", "timeline", "analysis-result", "status")}
        graph, flags, timeline, report, status = files.values()
        add("reliability", f"{name}: recorded run completed", (status["status"] == "completed") if status else None)
        complete = all(files.values()) and (folder / "report.txt").is_file()
        inconsistent = check(folder) if complete else ["Missing artifacts"]
        # A partial run can still correctly cite its published evidence.
        if status:
            status_error = f'{status["status"]}: {status["error_detail"]}'
            inconsistent = [issue for issue in inconsistent if issue != status_error]
        add("reports/citations", f"{name}: report, timeline, graph and flag source consistency", not inconsistent)
        if name == "Media":
            add_media(add, report, folder)
            continue

        labels = {row["id"]: entity_label(row["label"]) for row in graph["nodes"]} if graph else {}
        expected = {entity_label(label) for label in expected_entities(name)}
        add("entities", f"{name}: all expected labels appear", expected <= set(labels.values()) if graph else None)
        add("entities", f"{name}: no extra or duplicate entities",
            len(labels) == len(set(labels.values())) and set(labels.values()) <= expected if graph else None)
        directed = {
            (labels.get(edge["source"]), labels.get(edge["target"]), edge["relation"])
            for edge in graph["edges"] if edge.get("directed")
        } if graph else set()
        allowed = {(entity_label(a), entity_label(b), verb) for a, b, verb in TEXT_EDGES[name]}
        if name == "Departure":
            allowed |= {("ravi sen", "depot", "reported_presence")}
        required = allowed - {
            ("ravi sen", "depot", "located_at"), ("ravi sen", "depot", "reported_presence")
        }
        add("relationships", f"{name}: all expected relationships and directions",
            (required <= directed and (name != "Departure" or bool(
                directed & {("ravi sen", "depot", "located_at"), ("ravi sen", "depot", "reported_presence")}
            ))) if graph else None)
        add("relationships", f"{name}: no unsupported or reversed directed relationships",
            directed <= allowed if graph else None)
        active = [f for f in flags["flags"] if f.get("effective_verdict") != "explained_away"] if flags else []
        add("contradictions", f"{name}: expected review disposition",
            (len(active) == 1 and active[0].get("conflict_type") in ("departure", "needs_verification")
             and active[0].get("effective_verdict") in (None, "pending", "needs_verification")
             and len(active[0].get("quotes", [])) == 2
             and all(q.get("text") for q in active[0]["quotes"])
             if name == "Departure" else not active) if flags and status and status["status"] == "completed" else None)
        if name in {"Names", "Identifiers", "Hinglish"}:
            distinct = {"Names": {"nila shah", "neela shah"},
                        "Identifiers": {"rx-12", "rx-21"}, "Hinglish": {"sam", "jo"}}[name]
            add("identity", f"{name}: separate identities",
                distinct <= set(labels.values()) if graph else None)
        if name in {"Hindi", "Hinglish"}:
            add("multilingual", f"{name}: literal labels and correct relationships",
                (expected <= set(labels.values()) and directed == required) if graph else None)
        if name == "Dates":
            expected_times = {"2026-04-01T08:15", "2026-04-02T08:15"}
            add("reports/citations", "Dates: both full timestamps on evidence timeline",
                expected_times <= {event[1] for event in timeline["events"]} if timeline else None)

    for category, names in {
        "graph usability": ("2D selection and labels", "3D selection and labels",
                            "50, 100 and 250 node checks", "narrow viewport and keyboard"),
        "identity": ("same, different and skip persist and export",),
        "reliability": ("temporary read failure recovers or returns incomplete",
                        "interrupted run resumes with checkpoint reuse"),
        "security/integrity": ("role matrix grants and denies as expected", "case switch isolates artifacts",
                               "evidence mismatch detected and audited", "report mismatch blocked",
                               "failed flag audit preserves prior review"),
    }.items():
        for name in names:
            add(category, name, independent.get(name))

    scores = {
        category: WEIGHTS[category] * sum(row["pass"] is True for row in rows) / len(rows)
        for category, rows in checks.items()
    }
    return {"total": round(sum(scores.values()), 2),
            "categories": {category: {"points": round(value, 4), "out_of": WEIGHTS[category],
                                      "checks": checks[category]}
                           for category, value in scores.items()}}


def add_media(add, report, folder):
    state = report.get("global_case_state", {}) if report else {}
    claims = state.get("media_claims", [])
    frames = [c for c in claims if c["source"]["modality"] == "video"]
    audio = [c for c in claims if c["source"]["modality"] == "audio"]
    for color, start in (("red", 0), ("blue", 2000)):
        add("media", f"Media: {color} frame at {start} ms",
            any(c["event_type"] == "visual_observation" and c["source"]["start_ms"] == start
                and re.search(rf"\b(?:background colour:|background is) {color}\b", c["text"], re.I)
                for c in frames) if report else None)
    add("media", "Media: complete speech phrase and onset within 500 ms",
        any(c["event_type"] == "speech_transcript" and abs(c["source"]["start_ms"] - 1000) <= 500
            and "please open the door" in c["text"].casefold() for c in audio) if report else None)
    add("media", "Media: explosion-class event onset within 500 ms",
        any(c["event_type"] == "explosion" and abs(c["source"]["start_ms"] - 4500) <= 500
            for c in audio) if report else None)
    export = folder / "report.txt"
    if not report or not export.is_file():
        add("media", "Media: cited elapsed playback without attribution", None)
        return
    text = export.read_text(encoding="utf-8")
    add("media", "Media: cited elapsed playback without attribution",
        bool(claims) and "elapsed playback time" in text and all(
            c["claim_id"] in text and c["source_file_id"] in text and
            not re.search(r"\b(?:identified as|caused by|speaker is)\b", c["text"], re.I)
            for c in claims
        ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--independent", type=Path,
                        help="JSON object recording independent pass/fail/null checks documented in PHASE4.md")
    args = parser.parse_args()
    if args.independent and not args.independent.is_file():
        parser.error("independent check results file does not exist")
    result = score(args.root, read_json(args.independent) if args.independent else {})
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
