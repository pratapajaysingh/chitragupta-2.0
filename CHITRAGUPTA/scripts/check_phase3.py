"""Check the consistency of saved phase3_qa outputs, independently of live state."""

import hashlib
import json
import sys
from pathlib import Path


def check(folder):
    def read(name):
        return json.loads((folder / (name + ".json")).read_text(encoding="utf8"))

    status = read("status")
    issues = []
    if status["status"] != "completed":
        issues.append(status["status"] + ": " + str(status["error_detail"]))
    if (
        not (folder / "analysis-result.json").exists()
        or not (folder / "report.txt").exists()
    ):
        return issues + ["No complete set of exports"]
    report = read("analysis-result")
    graph = read("graph")
    flags = read("flags")
    timeline = read("timeline")
    text = (folder / "report.txt").read_text(encoding="utf8")
    case = status["case_id"]
    if (
        any(item.get("case_id") != case for item in (report, graph, flags, timeline))
        or case not in text
    ):
        issues.append("Case identifier mismatch")
    state = report["global_case_state"]
    run_id = status["run_id"]
    if state["run_id"] != run_id or any(view.get("run_id") != run_id for view in (graph, flags, timeline)):
        issues.append("Run identifier mismatch")
    digest = report.pop("report_hash_sha256", None)
    payload = json.dumps(report, sort_keys=True, ensure_ascii=False).encode()
    if hashlib.sha256(payload).hexdigest() != digest:
        issues.append("Structured report hash mismatch")
    if not digest or digest not in text:
        issues.append("Text export does not cite the published report digest")
    claims = {c["claim_id"]: c for c in report["all_claims"]}
    files = {e["file_id"] for e in report["evidence_inventory"]}
    if set(claims) != set(state["claim_ids"]) or files != set(
        state["evidence_file_ids"]
    ):
        issues.append("Published inventory mismatch")
    normalized_text = " ".join(text.split())
    for claim_id, claim in claims.items():
        citation = " | ".join([claim_id, claim["source_file_id"], claim["source_ref"]])
        quote = " ".join(f"[{citation}] {claim['text']}".split())
        if claim["source_file_id"] not in files or quote not in normalized_text:
            issues.append("Missing citation " + claim_id)
    overlays = graph.get("disputes", {}).get("edges", [])
    checked_edges = [edge for edge in graph["edges"] if edge.get("directed")] + overlays
    for e in checked_edges:
        if not e.get("quotes"):
            issues.append("Directed relationship without quote")
        quotes = e.get("quotes", [])
        if quotes and {q.get("claim_id") for q in quotes} != set(e.get("claims", [])):
            issues.append("Directed relationship quote disagrees with its claim references")
        for quote in quotes:
            source = claims.get(quote["claim_id"])
            if source is None or any(
                quote.get(k) != source.get(k)
                for k in ("text", "source_ref", "source_file_id")
            ):
                issues.append("Quote mismatch " + quote["claim_id"])
    for flag in flags["flags"]:
        expected = [flag["claim_a"], flag["claim_b"]]
        quotes = flag.get("quotes", [])
        if (len(quotes) != 2 or any(
            cid not in claims or any(quote.get(k) != claims[cid].get(k)
                                    for k in ("text", "source_ref", "source_file_id", "claim_id"))
            for cid, quote in zip(expected, quotes)
        )):
            issues.append("Unpublished or mismatched flag source")
    sources = timeline.get("event_sources", [])
    if len(sources) != len(timeline["events"]):
        issues.append("Timeline event metadata mismatch")
    for row, source in zip(timeline["events"], sources):
        if row[3] in ("audit", "system"):
            continue
        claim = claims.get(source.get("claim_id"), {}) if source else {}
        if (not claim or claim.get("source_file_id") != row[3] or row[3] not in files
                or claim.get("source_ref") != source.get("source_ref")
                or " ".join(claim["text"].split()) != " ".join(source.get("text", "").split())):
            issues.append("Unpublished or mismatched timeline source")
    return issues


if __name__ == "__main__":
    root = Path(sys.argv[1])
    rows = {p.parent.name: check(p.parent) for p in sorted(root.glob("*/status.json"))}
    print(json.dumps(rows, indent=2, ensure_ascii=False))
    sys.exit(
        1
        if len(rows.keys() - {"Pharmacy", "Resume"}) != 10 or any(rows.values())
        else 0
    )
