# Chitragupta acceptance continuation

The starting commit was `304154cd69dbdeb272a59fc611c9950419308a54` on `main` with existing working-tree edits. This directory contains fresh evidence for the continuation. The [existing weighted rubric](../20261230T100949Z/README.md) gives required evidence and critical failure conditions. It supplies no numeric pass thresholds for precision, recall, minimum coverage, or aggregate score. The samples are small conceptual checks, so no aggregate acceptance score is assigned.

## Local evidence

- P2 uses 15 independently written context labels covering PDF, CSV and XLSX in English, Spanish, French and Hindi. Tests generate real evidence files, verify PDF offsets against pypdf text and compare structured excerpts against decoded fields and exact worksheet cells. Controlled classifier responses exercise grounding, abstention, polarity scope, explicit qualifiers and comparison with literal windows. A real upload and analysis run exercises persisted claim and timeline context and the report export.
- P3 exercises all 21 labels through normal batch response validation with controlled responses, including six classes and paired changes. Adversarial tests separately submit model replies that overstate contradictions. The tests exercise repeated clocks, missing and differing dates, approximate clocks, local identities, unidentified roles and same-minute transitions. The live results below measure provider performance.
- P4 and P5 exercise two additional labelled investigations. The API and export checks cover objective-specific priority, grouped dated paraphrases, open versus completed sequences, material ordering, explicit record loss, citations, source attribution, external case references and matching output from a pinned publication. A separate test publishes from raw CSV/XLSX uploads.
- P6 reruns the existing Brave harness with the pinned production 3D library. It covers dense graph interaction at 50, 100 and 250 nodes, a narrow viewport with source navigation, and Unicode print output.

The independent fixture is [acceptance_additional.json](../acceptance_additional.json). Controlled responses establish deterministic projection and guard behavior. Live validation measures the combination of provider output and production validation.

## Final regression results

The full Python run completed with **366 passed, one skipped and one expected failure in 79.22 seconds**. The skip requires the optional pretrained acoustic checkpoint. The expected failure is the existing per-investigator case-assignment gap. The optional acoustic suite separately completed **three passes in 3.43 seconds** with the installed checkpoint. The dedicated Brave harness completed **three passes in 16.03 seconds**, including a nine-page print. All three Node test files and `git diff --check` passed. Outputs are in [python.txt](python.txt), [browser.txt](browser.txt) and [node.txt](node.txt).

## Reproduction

Run from the project directory. The configured local QA installation supplied Playwright, the pinned 3D bundle and the pretrained media assets. The Python API and browser harness used disposable fixtures outside the filesystem/network sandbox after an isolated in-sandbox API test exceeded a 12-second deadline.

```bash
timeout 180s env PYTHONPATH="$PWD/.qa-PQM8Sg0v/deps" \
  CHROMIUM=/usr/bin/brave-browser GRAPH_JS=/tmp/phase4graph.js \
  VALIDATION_PDFS="$PWD/sample_cases" \
  REPLAY_PDF="$PWD/sample_cases/CASE-VALIDATION-002_EVIDENCE.pdf" \
  python -m pytest -q -rs --tb=short tests
node --test tests/*.cjs
git diff --check
python -m json.tool evaluation/acceptance_additional.json >/dev/null
```

The [existing text runner](../../scripts/benchmark_semantics.py) uses the configured endpoint and model (`integrate.api.nvidia.com`, `qwen/qwen4-35b-a3b`). Each process is capped at 12 requests and 1,500 completion tokens per request. Separating extraction and comparison runs prevents an extraction timeout from opening the comparison circuit. The original extraction stage selects three supplied fictional PDF excerpts and eight original synthetic labels. The additional extraction stage uses 15 fictional labelled rows. The live comparison stages exercise the validator on six original and 15 new pairs without the production candidate-screening filters, so unrelated and unidentified pairs can be scored. No deterministic result substitutes for a missing live result.

The initial runs used 25-second request and 65-second stage limits with two pairs per comparison request. The first retry and the reviewed runs used 35-second request and 75-second stage limits with one pair per comparison request. Run the reviewed command once for each `cohort` (`original`, `additional`) and `stage` (`comparison`, `extraction`).

```bash
python -m scripts.benchmark_semantics --stage "$stage" --cohort "$cohort" \
  --request-timeout 35 --stage-timeout 75 --comparison-batch-size 1 \
  --output "evaluation/20261230-acceptance/$cohort-$stage-reviewed.json"
```

The [local media run](local-media.json) uses native Faster Whisper and standard PANNs at 0.5 on the previously labelled clip and a new speech-only control. Audio derivatives have distinct SHA-256 digests. Both phrases matched, the labelled boom at 4,500 ms was missed, and the control produced no acoustic candidates. Runtime was 6.226 seconds with two Whisper and two PANNs inferences and zero external requests. Explosion precision is undefined with zero predictions and recall is 0/1. The speech measure is a phrase hit rate of 2/2. This does not evaluate production vision or written-to-media comparisons. No compatible live vision model was configured.

```bash
PANNS_CHECKPOINT="$PWD/.qa-PQM8Sg0v/small.pth" PYTHONPATH="$PWD" OMP_NUM_THREADS=2 \
  timeout 95s .qa-PQM8Sg0v/env314/bin/python \
  evaluation/20261230-acceptance/run_local_media.py .qa-PQM8Sg0v \
  evaluation/20261230-acceptance/local-media.json
```

## Reviewed comparison results

| Cohort | Completed / labelled | Correct | Runtime | Requests completed / sent | Provider tokens |
|---|---:|---:|---:|---:|---:|
| [Original](original-comparison-reviewed.json) | 6/6 | 5 | 39.326 s | 6/6 | 2,882 |
| [Additional](additional-comparison-reviewed.json) | 9/15 | 8 | 75.006 s | 9/11 | 4,577 |

| Class | Labelled | Returned | Correct | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| Direct contradiction | 4 | 3 | 3 | 3/3 | 3/4 |
| Apparent conflict | 3 | 2 | 2 | 2/2 | 2/3 |
| Open verification question | 3 | 3 | 2 | 2/3 | 2/3 |
| Compatible | 5 | 6 | 5 | 5/6 | 5/5 |
| Insufficient information | 4 | 1 | 1 | 1/1 | 1/4 |
| Unrelated | 2 | 0 | 0 | undefined | 0/2 |

Combined comparison precision was 13/15 and recall was 13/21, with six cases unevaluated. The original unrelated pair was classified as compatible. The additional unidentified-person pair was classified as open verification, with an explicit warning that the identity link was unresolved. No returned pair created a false direct contradiction. The additional comparison stage hit its 75-second deadline, cancelling two in-flight calls and leaving four further pairs unsent. Per-case outcomes and provider usage are in the JSON files.

## Reviewed extraction results

| Cohort | Live-completed cases | Exact context fields | Populated-field precision / recall | Runtime | Requests completed / sent | Provider tokens |
|---|---|---:|---|---:|---:|---:|
| [Original](original-extraction-reviewed.json) | 1/3 supplied PDF excerpts plus 5/8 synthetic contexts | 22/25 | 11/14 and 11/13 | 75.006 s | 4/7 | 2,805 |
| [Additional](additional-extraction-reviewed.json) | 7/15 contexts | 32/33 | 20/21 and 20/21 | 75.006 s | 5/7 | 3,435 |

All three supplied PDF excerpt offsets matched the pypdf text, including the two excerpts without a provider classification. The deadline hit non-PDF extraction in both runs. The original run also records a 35-second request timeout in PDF classification. Across the reviewed extraction and comparison runs, 24 of 31 started requests returned and reported 13,699 tokens. Stage durations sum to 264.344 seconds. Timed-out responses have no token accounting. Per-case records retain separate live and fallback outcomes.

| Extraction category, both cohorts | Labelled | Returned | Correct | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| Incident assertion | 11 | 5 | 5 | 5/5 | 5/11 |
| Source qualification | 10 | 7 | 5 | 5/7 | 5/10 |
| Context | 1 | 0 | 0 | undefined | 0/1 |
| Administrative | 0 | 0 | 0 | undefined | undefined |
| Document metadata | 0 | 0 | 0 | undefined | undefined |

Two attributed incident statements were classified as source qualifications. Independent review corrected the original synthetic Hindi reference label from firsthand to reported observation in fixture version 2. The archived provider output and original score above retain version 1. [Rescoring the unchanged response](original-extraction-rescored.json) against version 2 gives 23/25 exact fields, 12/14 precision and 12/13 recall for the original synthetic contexts, with zero additional requests. The independently authored new Hindi label also expects a reported observation and the reviewed extraction returned it. The final regression refinement preserved the full Hindi observation clause as a literal cue. The cue is outside the live score fields and the change preserves the scored category, polarity and observation type.

The earlier live attempts use unsuffixed or `-final` filenames, including the partial extraction run that exposed the overly broad qualifier and the missed Hindi observation. They are diagnostic history. The combination of incomplete provider coverage, unresolved accuracy differences and the local acoustic miss leaves live acceptance open.
