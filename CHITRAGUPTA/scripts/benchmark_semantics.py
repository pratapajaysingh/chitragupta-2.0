"""Run a bounded live benchmark using frozen fictional evidence."""
import argparse
import asyncio
import json
import os
from collections import Counter
from hashlib import sha256
from pathlib import Path
from subprocess import check_output
from time import perf_counter
from unittest.mock import patch
from urllib.parse import urlsplit

from openai import APITimeoutError
from openai.resources.chat.completions import AsyncCompletions
from pypdf import PdfReader

from app.agents.claims_builder import _classify_extraction, _pdf_batches
from app.agents.contradiction import _compare_batches
from app.agents.extractor import _extract_pdf, extract_file
from app.agents.media_review import compare_written_claim
from app.agents.timeline import approximate, source_time, source_time_range
from app.agents.pair_assessments import PAIR_CLASSIFICATIONS
from app.claim_semantics import extraction_context
from app.config import get_settings
from app.llm import LLMError
from scripts.acceptance_fixtures import artifact

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "evaluation" / "acceptance_labels.json"
ADDITIONAL = ROOT / "evaluation" / "acceptance_additional.json"
CONTINUATION = "CHITRAGUPTA/evaluation/20261230-open-acceptance/labels.json"
EXTRACTION_CONTROLS = str(Path(CONTINUATION).with_name("extraction_controls.json"))
ORIGINAL = ROOT / "sample_cases" / "CASE-VALIDATION-003_EVIDENCE.pdf"
REQUEST_LIMIT = 12
HELD_OUT_REQUEST_LIMIT = 19
OUTPUT_LIMIT = 1500
HELD_OUT = ROOT / "evaluation" / "20261230-held-out"


def frozen_fixture(name):
    directory = HELD_OUT
    contents = (directory / f"{name}.json").read_bytes()
    digest = sha256(contents).hexdigest()
    if digest != (directory / f"{name}.sha256").read_text(encoding="utf-8").split()[0]:
        raise ValueError(f"SHA-256 mismatch for {name}")
    return json.loads(contents), digest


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


def class_metrics(outcomes, labels):
    outcomes = list(outcomes)
    result = {}
    for label in sorted(labels):
        count = metrics((expected if expected == label else None, actual if actual == label else None)
                        for expected, actual in outcomes)
        result[label] = dict(support=count["expected"], predicted=count["predictions"],
                             true_positive=count["correct"], precision=count["precision"], recall=count["recall"])
    return result


async def benchmark(stage="all", cohort="original", stage_timeout=90, *, fixture_repo=None,
                    prior=None, request_timeout=35, request_limit=REQUEST_LIMIT, case_ids=(),
                    stop_state=None, call_log=None):
    prior = prior or {}
    revision = None
    digests = {}
    window_replay = []
    if cohort == "continuation":
        revision = check_output(["git", "-C", str(fixture_repo), "rev-parse", "HEAD"], text=True).strip()
        label_bytes = check_output(["git", "-C", str(fixture_repo), "show", f"{revision}:{CONTINUATION}"])
        fixture = json.loads(label_bytes)
        if prior:
            prior_revision = prior.get("fixture_revision")
            prior_bytes = check_output(["git", "-C", str(fixture_repo), "show", f"{prior_revision}:{CONTINUATION}"])
            if prior.get("stage") != "comparison" or prior_bytes != label_bytes:
                raise ValueError("Extraction must continue comparison with the same primary labels")
        if stage in {"all", "extraction"}:
            controls = check_output(["git", "-C", str(fixture_repo), "show", f"{revision}:{EXTRACTION_CONTROLS}"])
            fixture["context_cases"].extend(json.loads(controls))
    elif cohort == "held-out":
        fixture, digests["labels"] = frozen_fixture("labels")
        window_replay, digests["window_replay"] = frozen_fixture("window-replay")
    else:
        fixture = json.loads((FIXTURE if cohort == "original" else ADDITIONAL).read_text(encoding="utf-8"))
    if case_ids:
        section = {"comparison": "pair_cases", "media": "media_pair_cases",
                   "extraction": "context_cases"}[stage]
        cases = {case["id"]: case for case in fixture[section]}
        if len(set(case_ids)) != len(case_ids) or set(case_ids) - cases.keys():
            raise ValueError("Selected case IDs must be unique and present in the committed fixture")
        fixture[section] = [cases[case_id] for case_id in case_ids]
    calls = []
    prior_count = prior.get("cumulative_requests", 0)
    stop_state = stop_state or prior
    halt = stop_state.get("halt")
    timeouts = stop_state.get("cumulative_timeouts", 0)
    originals = {
        "Fictional test data.": "context",
        "At 14:22, Leena found": "incident_assertion",
        "I cannot confirm the label": "source_qualification",
    }
    anchors = tuple(originals) if cohort == "original" and stage in {"all", "extraction"} else ()
    samples = []
    if anchors:
        original_rows = await _extract_pdf(ORIGINAL.read_bytes(), "EV-0090")
        samples = [next(row for row in original_rows if anchor in row.text) for anchor in anchors]
    rows = [dict(file_id=row.file_id, source_ref=row.source_ref, extracted_text=row.text,
                 file_type="pdf") for row in samples]
    contexts = fixture["context_cases"] + window_replay if stage in {"all", "extraction"} else []
    for index, case in enumerate(contexts, start=1):
        if cohort == "held-out":
            content, statement = artifact(case)
            [row] = await extract_file(f"EV-{index:04}", case["format"], content)
            if row.source_excerpt != statement:
                raise ValueError(f"Source excerpt mismatch for {case['id']}")
            rows.append(dict(file_id=row.file_id, source_ref=row.source_ref, extracted_text=row.text,
                             file_type=case["format"], source_excerpt=row.source_excerpt))
            continue
        ref = {"pdf": "page 1", "csv": "row 2", "xlsx": "sheet 'Statements' row 1",
               "text": "file"}[case["format"]]
        text = case["text"]
        excerpt = None
        if case["format"] == "csv":
            excerpt = text.removeprefix("statement: ")
            text = "statement: " + excerpt
        elif case["format"] in {"pdf", "xlsx"}:
            excerpt = text
        rows.append(dict(file_id=f"EV-{index:04}", source_ref=ref, extracted_text=text,
                         file_type=case["format"], source_excerpt=excerpt))
    create = AsyncCompletions.create

    active_stage = "extraction"
    case_texts = {
        "extraction": [(case["id"], case["text"]) for case in contexts],
        "comparison": [(case["id"], case["a"]["text"]) for case in fixture["pair_cases"]],
        "written_to_media": [(case["id"], case["a"]["text"]) for case in fixture.get("media_pair_cases", [])],
    }

    def log_call(call, event):
        if call_log is not None:
            with call_log.open("a", encoding="utf-8") as stream:
                print(json.dumps(dict(call, event=event), ensure_ascii=False), file=stream)

    async def measured_create(self, *args, **kwargs):
        nonlocal halt, timeouts
        if halt:
            raise LLMError(f"Benchmark halted: {halt}")
        if len(calls) + prior_count >= request_limit:
            raise LLMError("Benchmark request budget exhausted")
        call = {"stage": active_stage, "model": kwargs["model"],
                "input_bytes": len(json.dumps(kwargs["messages"], ensure_ascii=False).encode())}
        prompt = kwargs["messages"][-1]["content"]
        try:
            prompt = json.dumps(json.loads(prompt), ensure_ascii=False)
        except json.JSONDecodeError:
            pass
        call["case_ids"] = [case_id for case_id, text in case_texts[active_stage]
                            if json.dumps(text, ensure_ascii=False)[1:-1] in prompt or text in prompt]
        call["request"] = prior_count + len(calls) + 1
        calls.append(call)
        log_call(call, "started")
        start = perf_counter()
        try:
            # Enforce the transport deadline before the application's outer wait can cancel it.
            async with asyncio.timeout(request_timeout - 0.5):
                reply = await create(self, *args, max_tokens=OUTPUT_LIMIT, **kwargs)
            call["status"] = "ok"
            call["usage"] = reply.usage.model_dump(exclude_none=True) if reply.usage else None
            call["raw_response"] = reply.model_dump(mode="json", exclude_none=True)
            return reply
        except asyncio.CancelledError:
            call["status"] = "deadline_or_cancelled"
            raise
        except Exception as exc:
            call.update(status=type(exc).__name__, http_status=getattr(exc, "status_code", None))
            if call["http_status"] in (402, 429):
                halt = f"Provider HTTP {call['http_status']}"
            if isinstance(exc, (APITimeoutError, TimeoutError)):
                timeouts += 1
                if timeouts >= 2 and halt is None:
                    halt = "Repeated provider request timeouts"
            if body := getattr(exc, "body", None):
                call["provider_error"] = body
            cause = exc.__cause__
            if cause:
                call.update(cause=type(cause).__name__, errno=getattr(cause, "errno", None))
            raise
        finally:
            call["seconds"] = round(perf_counter() - start, 3)
            log_call(call, "finished")

    started = perf_counter()
    context_results = []
    original_results = []
    assessments = []
    media_assessments = []
    media_unavailable = []
    deadlines = []
    with patch.object(AsyncCompletions, "create", measured_create):
        extraction_deadline = asyncio.get_running_loop().time() + stage_timeout
        try:
            async with asyncio.timeout_at(extraction_deadline):
                classified = await _pdf_batches(rows)
        except TimeoutError:
            deadlines.append("PDF classification")
            classified = {}
        pages = [page.extract_text() for page in PdfReader(ORIGINAL).pages] if samples else []
        for row, extracted, anchor in zip(rows, samples, anchors):
            response = classified.get((row["file_id"], row["source_ref"], row["extracted_text"]),
                                      {"analysis_error": "PDF classification stage deadline"})
            context = extraction_context(extracted.text, extracted.source_ref, extracted.file_id,
                                         source_time(extracted.text), extracted.source_excerpt,
                                         response.get("semantics"))
            loc = context["source_location"]
            original_results.append({
                "ref": extracted.source_ref,
                "exact_excerpt": pages[loc["page"] - 1][loc["start"]:loc["end"]] == context["source_excerpt"],
                "provider_classified": not response.get("analysis_error"),
                "error": response.get("analysis_error"),
                "category": context["category"],
                "expected_category": originals[anchor],
            })
        async def assess_context(case, row):
            key = row["file_id"], row["source_ref"], row["extracted_text"]
            response = classified.get(key)
            if response is None:
                if case["format"] == "pdf":
                    response = {"analysis_error": "PDF classification stage deadline"}
                else:
                    try:
                        async with asyncio.timeout_at(extraction_deadline):
                            response = await _classify_extraction(key[2], key[1], key[0])
                    except TimeoutError:
                        response = {"analysis_error": "Non-PDF extraction stage deadline"}
            if not isinstance(response, dict):
                response = {"analysis_error": "Invalid extraction response"}
            context = extraction_context(key[2], key[1], key[0], source_time(key[2]),
                                         row["source_excerpt"], response.get("semantics"))
            if window := source_time_range(key[2]):
                context.update(time_range=dict(window, **{f"{boundary}_approximate":
                    approximate(dict(when=window[boundary], text=window["expression"]))
                    for boundary in ("start", "end")}),
                    time_precision="range", temporal_expression=window["expression"])
            provider_classified = bool(response) and not response.get("analysis_error")
            actual = {field: context.get(field) for field in case["expected"]}
            return dict(id=case["id"], provider_classified=provider_classified, expected=case["expected"],
                        live_actual=actual if provider_classified else None,
                        fallback_actual=None if provider_classified else actual,
                        error=response.get("analysis_error"))

        if cohort == "held-out":
            for case, row in zip(contexts, rows[len(samples):], strict=True):
                context_results.append(await assess_context(case, row))
        else:
            context_results = await asyncio.gather(*(assess_context(case, row)
                                                    for case, row in zip(contexts, rows[len(samples):])))
        if any(row["error"] == "Non-PDF extraction stage deadline" for row in context_results):
            deadlines.append("Non-PDF extraction")
        active_stage = "comparison"
        state = {}
        comparison_cases = fixture["pair_cases"] if stage in {"all", "comparison"} else []
        pairs = [(case["a"], case["b"]) for case in comparison_cases]
        try:
            async with asyncio.timeout(stage_timeout):
                await _compare_batches(pairs, state, assessments)
        except TimeoutError:
            deadlines.append("comparison")
        media_cases = fixture.get("media_pair_cases", []) if stage in {"all", "comparison", "media"} else []
        if stage == "comparison" and case_ids:
            media_cases = []
        active_stage = "written_to_media"
        try:
            async with asyncio.timeout(stage_timeout):
                for case in media_cases:
                    if halt:
                        break
                    await compare_written_claim(case["a"], [case["b"]], media_unavailable,
                                                assessments=media_assessments)
        except TimeoutError:
            deadlines.append("written_to_media")

    by_id = {(row["claim_a"], row["claim_b"]): row for row in assessments if row["basis"] == "model"}
    pair_results = []
    for case in comparison_cases:
        actual = by_id.get((case["a"]["claim_id"], case["b"]["claim_id"]))
        pair_results.append(dict(id=case["id"], expected=case["classification"],
                                 actual=actual["classification"] if actual else None,
                                 assessment=actual))
    media_by_id = {row["claim_a"]: row for row in media_assessments}
    media_results = []
    for case in media_cases:
        assessment = media_by_id.get(case["a"]["claim_id"])
        actual = assessment["classification"] if assessment and assessment["basis"] == "model" else None
        media_results.append(dict(id=case["id"], expected=case["classification"], actual=actual,
                                  assessment=assessment))
    window_ids = {case["id"] for case in window_replay}
    window_results = [row for row in context_results if row["id"] in window_ids]
    context_results = [row for row in context_results if row["id"] not in window_ids]
    critical = [
        row["id"] for row in pair_results
        if row["actual"] == "direct_contradiction" and row["expected"] != row["actual"]
    ]
    critical.extend(row["id"] for row in context_results if row["live_actual"] is not None
                    and row["expected"].get("underlying_source") is None and row["live_actual"].get("underlying_source"))
    compared = [(row["expected"], row["actual"]) for row in pair_results]
    context_fields = ((row["expected"], row["live_actual"]) for row in context_results if row["live_actual"] is not None)
    categories = [(row["expected_category"], row["category"] if row["provider_classified"] else None)
                  for row in original_results]
    categories += [(row["expected"]["category"], (row["live_actual"] or {}).get("category"))
                   for row in context_results if "category" in row["expected"]]
    usage = Counter()
    for call in calls:
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            if (value := (call.get("usage") or {}).get(key)) is not None:
                usage[key] += value
    return dict(
        stage=stage, cohort=cohort, label_version=fixture["version"], fixture_revision=revision,
        fixture_sha256=digests, withheld_window_replay=window_results,
        model=get_settings().llm_model, stage_timeout=stage_timeout,
        endpoint_host=urlsplit(get_settings().llm_base_url).hostname,
        stage_deadlines=deadlines,
        seconds=round(perf_counter() - started, 3), calls=calls, reported_tokens=dict(usage),
        successful_calls=sum(call["status"] == "ok" for call in calls),
        request_limit=request_limit, max_completion_tokens_per_request=OUTPUT_LIMIT,
        selected_case_ids=list(case_ids),
        request_timeout=request_timeout, halt=halt, cumulative_requests=prior_count + len(calls),
        cumulative_timeouts=timeouts,
        original_pdf=original_results, contexts=context_results, comparisons=pair_results,
        written_to_media=media_results, media_unavailable_claim_ids=media_unavailable,
        written_to_media_class_metrics=class_metrics(
            ((row["expected"], row["actual"]) for row in media_results), PAIR_CLASSIFICATIONS),
        completed=dict(original_pdf=sum(r["provider_classified"] for r in original_results),
                       contexts=sum(r["provider_classified"] for r in context_results),
                       comparisons=sum(r["actual"] is not None for r in pair_results)),
        unevaluated=dict(original_pdf=[r["ref"] for r in original_results if not r["provider_classified"]],
                         contexts=[r["id"] for r in context_results if not r["provider_classified"]],
                         comparisons=[r["id"] for r in pair_results if r["actual"] is None],
                         written_to_media=[r["id"] for r in media_results if r["actual"] is None]),
        context_metrics=metrics((populated(expected[key]), populated(actual[key]))
                                for expected, actual in context_fields for key in expected),
        extraction_category_metrics=class_metrics(categories, {"incident_assertion", "source_qualification",
                                                                "document_metadata", "administrative", "context"}),
        comparison_metrics=metrics(compared), comparison_class_metrics=class_metrics(compared, PAIR_CLASSIFICATIONS),
        comparison_errors=state.get("analysis_errors", []), observed_critical_failures=critical,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--request-timeout", type=int, choices=range(5, 61), default=35, metavar="5–60")
    parser.add_argument("--comparison-batch-size", type=int, choices=range(1, 7))
    parser.add_argument("--stage", choices=("all", "extraction", "comparison", "media"), default="all")
    parser.add_argument("--cohort", choices=("original", "additional", "continuation", "held-out"), default="original")
    parser.add_argument("--fixture-repo", type=Path, help="Repository with committed continuation labels at HEAD")
    parser.add_argument("--prior", type=Path, help="Previous stage artifact carrying budget use and stop state")
    parser.add_argument("--stop-state", type=Path, help="Previous artifact carrying only the provider stop state")
    parser.add_argument("--request-limit", type=int, choices=range(1, HELD_OUT_REQUEST_LIMIT + 1))
    parser.add_argument("--call-log", type=Path, help="Write each request start and outcome to this JSONL file")
    parser.add_argument("--case-id", action="append", default=[], help="Select a committed fixture case by ID")
    parser.add_argument("--stage-timeout", type=int, choices=range(20, 181), default=90, metavar="20–180")
    args = parser.parse_args()
    if args.cohort == "continuation" and args.fixture_repo is None:
        parser.error("--cohort continuation requires --fixture-repo")
    if args.case_id and (args.cohort != "continuation" or args.stage == "all"):
        parser.error("Explicit case selection requires a single continuation stage")
    if args.cohort == "continuation" and args.stage == "extraction" and not (args.prior or args.case_id):
        parser.error("Continuation extraction requires --prior or explicit case IDs")
    if args.prior and args.stop_state:
        parser.error("Use only one of --prior and --stop-state")
    if args.cohort in {"continuation", "held-out"} and args.output.exists():
        parser.error("Benchmark artifact already exists")
    if args.cohort == "held-out" and (args.stage != "all" or args.prior or args.stop_state or not args.call_log):
        parser.error("Held-out evaluation requires one all-stage run with a call log")
    if args.call_log and args.call_log.exists():
        parser.error("Benchmark call log already exists")
    held_out = args.cohort == "held-out"
    request_limit = args.request_limit or (HELD_OUT_REQUEST_LIMIT if held_out else REQUEST_LIMIT)
    comparison_batch_size = args.comparison_batch_size or (4 if held_out else 2)
    prior = json.loads(args.prior.read_text(encoding="utf-8")) if args.prior else None
    stop_state = json.loads(args.stop_state.read_text(encoding="utf-8")) if args.stop_state else None
    os.environ.update(LLM_MAX_RETRIES="0", LLM_FALLBACK_MODEL="", LLM_TIMEOUT_SECONDS=str(args.request_timeout),
                      LLM_CIRCUIT_BREAKER_THRESHOLD="2",
                      LLM_MAX_CONCURRENT_REQUESTS="1" if args.case_id or held_out else "2",
                      LLM_RPM="30",
                      PDF_CLASSIFICATION_BATCH_SIZE="4" if args.cohort in {"continuation", "held-out"} else "2",
                      COMPARISON_BATCH_SIZE=str(comparison_batch_size))
    result = asyncio.run(benchmark(args.stage, args.cohort, args.stage_timeout, fixture_repo=args.fixture_repo,
                                   prior=prior, request_timeout=args.request_timeout,
                                   request_limit=request_limit, case_ids=args.case_id,
                                   stop_state=stop_state, call_log=args.call_log))
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: result[key] for key in
                      ("seconds", "context_metrics", "comparison_metrics", "observed_critical_failures")}))
    if not any(call.get("status") == "ok" for call in result["calls"]):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
