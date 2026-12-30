"""Run a bounded live benchmark using only checked-in fictional evidence."""
import argparse
import asyncio
import json
import os
from collections import Counter
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from openai.resources.chat.completions import AsyncCompletions
from pypdf import PdfReader

from app.agents.claims_builder import _classify_extraction, _pdf_batches
from app.agents.contradiction import _compare_batches
from app.agents.extractor import _extract_pdf
from app.agents.timeline import source_time
from app.claim_semantics import extraction_context

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "evaluation" / "acceptance_labels.json"
ORIGINAL = ROOT / "sample_cases" / "CASE-VALIDATION-003_EVIDENCE.pdf"
REQUEST_LIMIT = 12
OUTPUT_LIMIT = 1500


def metrics(outcomes):
    counts = Counter()
    for expected, actual in outcomes:
        counts["checks"] += 1
        if expected is not None:
            counts["expected"] += 1
        if actual is not None:
            counts["predictions"] += 1
            if actual == expected:
                counts["correct"] += 1
        if actual == expected:
            counts["exact_matches"] += 1
    return dict(checks=counts["checks"], exact_matches=counts["exact_matches"], correct=counts["correct"],
                expected=counts["expected"], predictions=counts["predictions"],
                precision=counts["correct"] / counts["predictions"] if counts["predictions"] else None,
                recall=counts["correct"] / counts["expected"] if counts["expected"] else None)


def populated(value):
    return value if value not in (None, [], "unknown", "unclassified") else None


async def benchmark():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    calls = []
    original_rows = await _extract_pdf(ORIGINAL.read_bytes(), "EV-0090")
    originals = {
        "Fictional test data.": "context",
        "At 14:22, Leena found": "incident_assertion",
        "I cannot confirm the label": "source_qualification",
    }
    anchors = tuple(originals)
    samples = [next(row for row in original_rows if anchor in row.text) for anchor in anchors]
    rows = [dict(file_id=row.file_id, source_ref=row.source_ref, extracted_text=row.text,
                 file_type="pdf") for row in samples]
    contexts = fixture["context_cases"]
    for index, case in enumerate(contexts, start=1):
        ref = {"pdf": "page 1", "csv": "row 2", "text": "file"}[case["format"]]
        rows.append(dict(file_id=f"EV-{index:04}", source_ref=ref, extracted_text=case["text"],
                         file_type=case["format"]))
    create = AsyncCompletions.create

    async def measured_create(self, *args, **kwargs):
        if len(calls) >= REQUEST_LIMIT:
            raise RuntimeError("Benchmark request budget exhausted")
        call = {"input_bytes": len(json.dumps(kwargs["messages"], ensure_ascii=False).encode())}
        calls.append(call)
        start = perf_counter()
        try:
            reply = await create(self, *args, max_tokens=OUTPUT_LIMIT, **kwargs)
            call["status"] = "ok"
            call["usage"] = reply.usage.model_dump(exclude_none=True) if reply.usage else None
            return reply
        except asyncio.CancelledError:
            call["status"] = "deadline_or_cancelled"
            raise
        except Exception as exc:
            call.update(status=type(exc).__name__, http_status=getattr(exc, "status_code", None))
            raise
        finally:
            call["seconds"] = round(perf_counter() - start, 3)

    started = perf_counter()
    context_results = []
    original_results = []
    assessments = []
    with patch.object(AsyncCompletions, "create", measured_create):
        classified = await _pdf_batches(rows)
        pages = [page.extract_text() for page in PdfReader(ORIGINAL).pages]
        for row, extracted, anchor in zip(rows, samples, anchors):
            response = classified[(row["file_id"], row["source_ref"], row["extracted_text"])]
            context = extraction_context(extracted.text, extracted.source_ref, extracted.file_id,
                                         source_time(extracted.text), extracted.source_excerpt,
                                         response.get("semantics"))
            loc = context["source_location"]
            original_results.append({
                "ref": extracted.source_ref,
                "exact_excerpt": pages[loc["page"] - 1][loc["start"]:loc["end"]] == context["source_excerpt"],
                "provider_classified": not response.get("analysis_error"),
                "category": context["category"],
                "expected_category": originals[anchor],
            })
        for case, row in zip(contexts, rows[len(samples):]):
            key = row["file_id"], row["source_ref"], row["extracted_text"]
            response = classified.get(key)
            if response is None:
                response = await _classify_extraction(key[2], key[1], key[0])
            context = extraction_context(key[2], key[1], key[0], source_time(key[2]),
                                         key[2] if case["format"] == "pdf" else None, response.get("semantics"))
            context_results.append(dict(
                id=case["id"], provider_classified=not response.get("analysis_error"),
                expected=case["expected"], actual={field: context[field] for field in case["expected"]},
            ))

        state = {}
        pairs = [(case["a"], case["b"]) for case in fixture["pair_cases"]]
        await _compare_batches(pairs, state, assessments)

    by_id = {(row["claim_a"], row["claim_b"]): row for row in assessments if row["basis"] == "model"}
    pair_results = []
    for case in fixture["pair_cases"]:
        actual = by_id.get((case["a"]["claim_id"], case["b"]["claim_id"]))
        pair_results.append(dict(id=case["id"], expected=case["classification"],
                                 actual=actual["classification"] if actual else None))
    critical = [
        row["id"] for row in pair_results
        if row["actual"] == "direct_contradiction" and row["expected"] != row["actual"]
    ]
    critical.extend(row["id"] for row in context_results
                    if row["expected"]["underlying_source"] is None and row["actual"]["underlying_source"])
    return dict(
        seconds=round(perf_counter() - started, 3), calls=calls,
        successful_calls=sum(call["status"] == "ok" for call in calls),
        request_limit=REQUEST_LIMIT, max_completion_tokens_per_request=OUTPUT_LIMIT,
        original_pdf=original_results, contexts=context_results, comparisons=pair_results,
        context_metrics=metrics((populated(row["expected"][key]), populated(row["actual"][key]))
                                for row in context_results for key in row["expected"]),
        comparison_metrics=metrics((row["expected"], row["actual"]) for row in pair_results),
        comparison_errors=state.get("analysis_errors", []), observed_critical_failures=critical,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--request-timeout", type=int, choices=range(5, 61), default=35, metavar="5–60")
    args = parser.parse_args()
    os.environ.update(LLM_MAX_RETRIES="0", LLM_FALLBACK_MODEL="", LLM_TIMEOUT_SECONDS=str(args.request_timeout),
                      LLM_CIRCUIT_BREAKER_THRESHOLD="2", LLM_MAX_CONCURRENT_REQUESTS="2", LLM_RPM="30",
                      PDF_CLASSIFICATION_BATCH_SIZE="2")
    result = asyncio.run(benchmark())
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: result[key] for key in
                      ("seconds", "context_metrics", "comparison_metrics", "observed_critical_failures")}))
    if not any(call.get("status") == "ok" for call in result["calls"]):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
