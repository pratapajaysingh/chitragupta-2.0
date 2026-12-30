# Acceptance evidence and independent review brief

The work began on `main` at `304154c` with existing edits. The comparison and extraction data came from fictional fixtures committed in an isolated clone. The provider received text from those commits, with media represented by fictional observation descriptions. Local tests generated disposable evidence and used local validation PDFs where enabled. Main was not moved.

## P2 · Ambiguous source clocks

The eight [window labels](labels.json) cover dates after the start, before the start and after the end, meridiems at the first or final clock, a named zone at either endpoint, and a numeric offset at the first clock. The parser recognizes the window with its adjacent scope before deciding whether it can publish clock-only endpoints. The existing window representation cannot carry date, meridiem or zone scope. The new cases therefore expect unknown event time and precision, no range, and no timeline events. The real PDF, CSV and XLSX extraction tests also check exact retained source text and suppression when a legacy claim already has a timestamp. All eight passed locally. Five of these eight received a live extraction response, and all 15 labelled temporal fields for those five matched in the projected context. This exercises the deterministic projection after classification. The three live gaps are listed under P7. Other dates and clock conventions outside the labelled set remain unmeasured. [Focused run](p2.txt)

## P3 · Six-class comparisons

The 12 new [written pairs](labels.json) cover all six classes. Repeated occurrences appear in `repeated-clock` and `repeated-dated`. Source-local identifiers appear in `source-local-person` and `source-local-object`. The controlled validator check exercised all 33 written labels, including the 21 historical ones. The live stage covers the 12 new labels through the batch validator with no candidate screening. Denominators are predicted count for precision and label support for recall. [Controlled run](p2-p3.txt) · [Live responses and assessments](comparison.json)

| Class | Labelled | Validated predictions | Precision | Recall |
|---|---:|---:|---:|---:|
| Direct contradiction | 2 | 2 | 2/2 | 2/2 |
| Apparent conflict | 2 | 2 | 1/2 | 1/2 |
| Open verification question | 2 | 2 | 1/2 | 1/2 |
| Compatible | 2 | 4 | 2/4 | 2/2 |
| Insufficient information | 2 | 0 | undefined | 0/2 |
| Unrelated | 2 | 2 | 2/2 | 2/2 |

All 12 written pairs produced a validated assessment. `container-label` was labelled apparent conflict and returned open verification. `transfer-order` was labelled open verification and returned compatible. The two source-local pairs were labelled insufficient information and returned compatible for the person and apparent conflict for the object. Neither repeated-occurrence label differed. No returned assessment was a false direct contradiction.

### Written-to-media

The four [media labels](labels.json) use three fictional video descriptions and one fictional audio description. This evaluates cross-modal text reasoning and validation. It does not measure recognition from video frames or audio samples. All four raw responses used the artifact's `EV-…` ID as `media_id`. The validator requires the observation's `CL-…` ID, so all four were unevaluated. The archived raw classifications were compatible for `same-scene`, compatible for `sound-origin`, apparent conflict for `view-scope` and insufficient information for `unseen-endpoint`. These were rejected and excluded from the metrics. [Live responses](comparison.json)

| Class | Labelled | Validated predictions | Precision | Recall |
|---|---:|---:|---:|---:|
| Direct contradiction | 0 | 0 | undefined | undefined |
| Apparent conflict | 1 | 0 | undefined | 0/1 |
| Open verification question | 1 | 0 | undefined | 0/1 |
| Compatible | 1 | 0 | undefined | 0/1 |
| Insufficient information | 1 | 0 | undefined | 0/1 |
| Unrelated | 0 | 0 | undefined | undefined |

## P4 and P5 · Two labelled investigations

| Case | P4 lead labels | P5 report labels |
|---|---|---|
| `archive-key-identity` | Credential use and source limitation rank before the missing-key transition. The two dated paraphrases form one lead. | Both missing-key findings precede the routine log. The external case reference has an exact claim, evidence and row citation. The workspace docket gets a case warning. |
| `cold-store-record-recovery` | The grouped missing-tag transition ranks before the overwritten record, which has limited feasibility. The open inspection has a completion lead. The completed count has none. | Both missing-tag findings precede the routine temperature log. Both citations to ARCH-92 appear on one text line. The other external reference and the workspace warning have separate labels. |

P4 compared six ordered lead groups across the two cases, including exact members, priority and feasibility. P5 compared six ordered findings, four external citations and two workspace warnings. Both reports matched their pinned JSON downloads, retained the publication timestamp and reproduced the headings and citations in the text download. The first run had one failed assertion because the test expected a repeated heading for the second ARCH-92 citation. The grouped line contained both citations. The revised assertion checks the whole line, and the rerun passed all six selected tests, including the four older investigation checks. Broader investigations, attribution phrasing and report review by an independent reader remain outside these two cases. [Labels](investigations.json) · [First run](p4-p5.txt) · [Rerun](p4-p5-rerun.txt)

## P7 · One bounded benchmark

| Stage | Requests returned / sent | Labelled outcomes accepted | Prompt tokens | Completion tokens |
|---|---:|---:|---:|---:|
| Written comparison | 4/4 | 12/12 | 1,940 | 2,294 |
| Written-to-media comparison | 4/4 | 0/4 | 1,454 | 1,029 |
| Extraction | 4/4 | 10/13 | 1,767 | 2,058 |

The benchmark capped the combined run at 12 requests and 1,500 completion tokens per request, with 80 seconds per stage and a 30-second request deadline. Comparison, including media, took 51.869 seconds. Extraction took 18.518 seconds. The provider reported 5,161 prompt and 5,381 completion tokens, for 10,542 total. There were no HTTP errors, timeouts or stage deadlines. No failed batch was sent again. The extraction cap withheld `window-meridiem-interior`, `window-zone-interior` and `window-zone-offset`. Their JSON rows show deterministic fallback separately. The four media IDs in P3 were also unevaluated. Each artifact records raw provider replies, the stop state, call status and token counts. [Comparison artifact](comparison.json) · [Extraction artifact](extraction.json)

| Extraction class | Labelled controls | Predicted on controls | Precision | Recall |
|---|---:|---:|---:|---:|
| Administrative | 1 | 1 | 1/1 | 1/1 |
| Context | 1 | 1 | 1/1 | 1/1 |
| Document metadata | 1 | 1 | 1/1 | 1/1 |
| Incident assertion | 1 | 1 | 1/1 | 1/1 |
| Source qualification | 1 | 1 | 1/1 | 1/1 |

All five [category controls](extraction_controls.json) matched. Together with the five returned window labels, the measured fields matched 20 of 20. Category controls have one example each. The benchmark provides no evidence of category accuracy on unseen investigation material or of live vision and acoustic recognition.

## P8 · What to review independently

- Review the [clock parser](../../app/agents/timeline.py) and [regressions](../../tests/test_acceptance_labels.py) for false range matches and cases where a legacy timestamp would otherwise reintroduce an event. Check that dates and zones on ordinary single timestamps are unaffected.
- Read the P3 labels before looking at provider responses. Review the two source-local mismatches and whether the labels for approximate scope and missing linkage distinguish apparent conflict from open verification consistently. Verify the media ID rejection against each raw reply and the production validator.
- Use the P4 and P5 labels to review both ranked lead lists and report outputs independently. Verify that grouping is restricted to the intended dated occurrence and that the repeated external citation stays attached to each claim.
- Reconcile the P7 call records with the coverage and token totals. Check that missing replies, rejected media IDs and deterministic fallbacks are excluded from validated live results. Compare the snapshot blobs against the repository fixture files.

### Reproduction

`$fixture_repo` is the isolated local clone with comparison commit `ffbed57041492e0a21f6ae7c60a2cdf825965a62` and extraction commit `66183f9724dd1dd7dff27508a87b1d18cc8471e9`. Their input blobs are `a1d19de009a44510059edeb8d06b80e03d6dc132` for `labels.json` and `ee5e7ab719d08ce435a08701a105594081e45f96` for `extraction_controls.json`. To recreate the fixture snapshots in another isolated clone, commit the corresponding JSON files there and use the same unchanged main label blob for both stages. The live commands below document the measured run. Reproducing them would send another live batch and require a new budget.

```bash
out=evaluation/20261230-open-acceptance
fixture_repo=/tmp/chitragupta-labels.ZYawoq
timeout 180s python -m scripts.benchmark_semantics --stage comparison --cohort continuation \
  --fixture-repo "$fixture_repo" --request-timeout 30 --stage-timeout 80 --comparison-batch-size 3 \
  --output "$out/comparison.json"
timeout 100s python -m scripts.benchmark_semantics --stage extraction --cohort continuation \
  --fixture-repo "$fixture_repo" --prior "$out/comparison.json" --request-timeout 30 --stage-timeout 80 \
  --output "$out/extraction.json"
```

### Regression commands and results

| Command scope | Result |
|---|---|
| Full Python with the live provider disabled, local PDFs and Brave enabled | 376 passed, 1 optional acoustic skip, 1 expected case-assignment failure, 78.06 s. [Log](python.txt) |
| Node | 3 passing file subtests, 241.5 ms. [Log](node.txt) |
| Dedicated Brave with pinned renderer | 3 passed, 14.39 s. These also ran in the full Python suite. [Log](browser.txt) |
| Optional pretrained acoustic | First attempt 2 passed and 1 failed because the AudioSet labels were outside the default lookup path. Rerun 3 passed with the installed local asset and two pytest plugin rewrite warnings. [First log](acoustic.txt) · [Rerun](acoustic-rerun.txt) |

The expected failure is the existing per-investigator case-assignment gap. The second police account can download evidence without assignment. The optional acoustic rerun loaded the existing test checkpoint against the QA labels before calling pytest.

```bash
timeout 220s env LLM_BASE_URL= PYTHONPATH="$PWD/.qa-PQM8Sg0v/deps" \
  CHROMIUM=/usr/bin/brave-browser GRAPH_JS=/tmp/phase4graph.js VALIDATION_PDFS="$PWD/sample_cases" \
  REPLAY_PDF="$PWD/sample_cases/CASE-VALIDATION-002_EVIDENCE.pdf" python -m pytest -q -rs --tb=short tests
node --test tests/*.cjs
timeout 60s env LLM_BASE_URL= PYTHONPATH="$PWD/.qa-PQM8Sg0v/deps" \
  CHROMIUM=/usr/bin/brave-browser GRAPH_JS=/tmp/phase4graph.js \
  python -m pytest -q -rs --tb=short tests/test_dashboard_browser.py
timeout 50s env LLM_BASE_URL= PYTHONPATH="$PWD" PANNS_CHECKPOINT="$PWD/.qa-PQM8Sg0v/small.pth" \
  OMP_NUM_THREADS=2 .qa-PQM8Sg0v/env314/bin/python - <<'PY'
from pathlib import Path
from unittest.mock import patch
import pytest
from app.agents.acoustic import load_detector

with patch.object(Path, "home", return_value=Path(".qa-PQM8Sg0v").resolve()):
    load_detector()
raise SystemExit(pytest.main(["-q", "-rs", "--tb=short", "tests/test_acoustic.py"]))
PY
git diff --check
```

The requested local checks passed. Broader P2 and P7 coverage, P3 model calibration and media ID binding, independent review of this increment, and case-assignment enforcement remain open.
