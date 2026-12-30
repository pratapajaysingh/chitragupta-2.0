# CHITRAGUPTA Phase 4 remediation and verification

**Acceptance remains open.** The historical fresh benchmark scored **95.5/100**. The current **100/100** is a mixed replay of nine archived fictional text outputs and one fresh local synthetic media run. No text went to a provider in this follow-up. The nine text fixtures were not reanalysed. The original independent checks were retained, with the 3D result replaced by the new browser check. All ten export consistency checks passed. The two runs used separate disposable databases, so case IDs can repeat across folders.

## Evidence

- Python produced 277 passes, 2 browser skips and 1 expected failure in 55.13 seconds, without UTC deprecation warnings. All 13 Node tests and the separate 3 acoustic tests passed. Both skipped browser tests passed separately with Playwright and headless Brave. Whitespace validation passed against f31fdd0.
- The regenerated fictional CASE-TEST-001 PDF covers the four required times and passed the local fixed-vocabulary document test alongside 002 and 003. It is a replacement, outside the ten scored fixtures. The original PDF remains unavailable.
- The synthetic media run took 9.71 seconds. Uniform saturated fields were measured by hue before reporting red at 0 ms and blue at 2,000 ms. CLIP remains the fallback for other fields. Whisper captured the labelled phrase at 690 ms.
- Default PANNs at 0.5 still missed the boom. The isolated QA adapter requires a bass-heavy attack with decaying energy and an overlapping PANNs explosion candidate at 0.02. The candidate retained its 4,160–5,120 ms interval and 0.0306 peak. The onset was 340 ms early. Shifting the sound one second produced a 5,120 ms onset. The speech/noise prefix and silence produced no detections. These are calibration checks on related signals. They provide no independent estimate of field accuracy or false alarms. Production thresholds are unchanged.
- Extraction tests cover delayed streams, absent audio, silent audio without video, a simulated codec failure and noisy synthetic speech. Failed audio decoding now yields an extraction warning. Broader codec and noise coverage remains open.
- Printing the dashboard report with 180 Hindi timeline entries yielded nine A4 pages. Extracted text retained the name and all 180 claim IDs. Sidebar, workspace header, agent bar and report controls were excluded.
- The disposable second police account could download another investigator’s evidence. Report access was denied. The download audit now includes the case ID. The expected failure records this assignment gap outside the existing rubric. Define assignment, sharing, privileged access, retention, deletion and legal-hold requirements before changing role-wide permissions or claiming compliance.

## Browser measurements

Headless Brave with software WebGL, 1100 × 800 CSS pixels, pinned 3d-force-graph 1.73.4, local graph data with two links per node. Each real pointer click selected the intended node. No visible captions overlapped or clipped. External resources were intercepted and the pinned graph bundle loaded locally. The historical 2D layout and mobile baseline is in archived-density.json.

| Nodes | 2D layout ms | 3D captions visible by ms | Captions shown | Projected chord crossings | JS heap MB |
|---|---:|---:|---:|---:|---:|
| 50 | 26.3 | 1437 | 28 | 195 | 18.6 |
| 100 | 29.0 | 534 | 35 | 397 | 18.5 |
| 250 | 18.8 | 792 | 15 | 1764 | 30.8 |

Single observations during concurrent tests include browser scrolling and startup. Crossings count proper intersections between projected link endpoints, excluding shared endpoints. Curved links can differ. Heap samples exclude GPU and native allocations.

## Standards

Review against f31fdd0 covered the timeline upgrade, working tree and untracked additions. Four correctness findings concerned stale vault decisions, retained graph controls after an unavailable response, failed publication lookup and reassigned acoustic intervals. The changes project explicit nulls for missing audited fields, detach stale controls, separate failed and empty publication states with retry, and preserve the measured PANNs interval. Two maintainability findings concerned duplicated publication guards and pickup vocabulary. Added a post-download guard and shared the Hindi pickup pattern. Some stale-response checks remain repeated.

## Spec

Five findings concerned publication failure, unaudited decisions, role nouns, replay labelling and assignment scope. The publication and audit regressions now pass. Expanded exclusions cover additional Hindi roles and pronouns plus English job titles. Unknown nouns can still be mistaken for names. Rubric entries now describe recorded runs. The assignment gap and general media accuracy remain open.

Review totals were six standards findings and five specification findings. The most consequential issue on both axes was an unaudited decision overriding the recorded verdict.

## Reproduction

Use disposable database, storage and vault paths, test-only credentials, disabled vault autosync and local model endpoints. Never point these checks at real evidence. From the repository directory, set REPLAY to this extracted archive. Use the app Python environment with local pretrained assets and a Playwright environment with GRAPH_JS set to the pinned bundle and CHROMIUM to the browser executable.

```bash
VALIDATION_PDFS="$PWD/sample_cases" REPLAY_PDF="$PWD/sample_cases/CASE-VALIDATION-002_EVIDENCE.pdf" python -m pytest -q -rs tests
node --test tests/*.cjs
python -m scripts.check_phase3 "$REPLAY/cases"
python -m scripts.score_phase4 "$REPLAY/cases" --independent "$REPLAY/independent-checks.json"
git diff --check f31fdd0
```

For fresh synthetic media use scripts.qa_vision:app and scripts.qa_acoustic:create_app with Uvicorn's --factory option on the latter only. Use loopback addresses, a local Whisper checkpoint and MEDIA_LOCAL_REVIEW=0 to exercise the local adapters. Run scripts.phase3_qa with --only Media on a newly seeded disposable server. Keep the ordinary app.acoustic_service:app for default-threshold validation.

## Historical fresh benchmark and original findings

The ten-case benchmark scored **95.5/100** on the published weights. The project is **not ready**. The local vision probe mislabelled the opening frame, PANNs missed the labelled acoustic event, and the browser check did not establish reliable 3D selection.

## Changes

1. Verified stored reports before using them, including empty and partial reports. Case views return an explicit incomplete status when published notes cannot be read or are missing.
2. Made investigator and pipeline Skeptic decisions commit with their audit records in SQLite. The vault copy refreshes after commit and retries on a later app read if mirroring failed. An altered flag cannot inherit an audited decision for another claim pair.
3. Bound timeline, flags, graph, and report projections to one verified publication. The dashboard pins the publication for the initial load and after analysis finishes. A saved flag review refreshes affected views. Effective decisions remain separate from the Skeptic verdict.
4. Consolidated relationship visibility across both graph renderers. Evidence filters update the selected node’s details. Shared movement vocabulary covers place recovery, graph links, and departure review. The rules preserve literal labels, explicit dates and offsets, and keep questions, denials and hypothetical actions from creating positive links.
5. Separated the explicit vision model from the default text model. The offline media case ran through the synthesized noise, speech, colour cut, and boom fixture using local pretrained services.
6. Strengthened benchmark checks against published claim IDs, exact source quotes, graph and dispute edges, dated timeline entries, and report digests. Scoring records individual pass, fail, and untested checks.

## Benchmark

Nine generated fictional PDF cases used the configured NVIDIA fallback model `nvidia/nemotron-3.5-lightning-30b-a3b` as their only text model. The user authorized this destination and payload. The media case ran in a separate fresh database through local Whisper, CLIP and PANNs services. The vision adapter probes colour labels only. This run does not establish general CCTV interpretation accuracy. No existing PDFs or media were sent to NVIDIA.

A preceding fresh run scored 91.06/100 after the provider returned the Hindi object without its named subject. The fix uses the literal subject and complete object phrase of a direct pickup clause in the evidence and leaves pronouns and common roles unresolved. The omission artifacts are included separately. The recovery rule is a bounded heuristic. An unfamiliar Devanagari role noun can still become a person label and should be reviewed.

All ten cases began with an empty cache. The case ID can repeat across the two disposable databases. Use the run IDs in each case’s `status.json` to identify publications. Elapsed time covers analysis submission through the completed status observed by the runner. The timeout/recovery result comes from a separate simulated-provider regression using the local fictional pharmacy PDF.

| Case | Seconds | Result |
|---|---:|---|
| Inventory | 3.56 | Actor and carrying link recovered. No theft inference. |
| Departure | 2.55 | Movement and presence cited. Same-minute transition sent for review. |
| Names | 1.53 | Nila and Neela remained distinct. |
| Badge | 4.06 | Assignment and carrying directed correctly. |
| Identifiers | 4.06 | RX-12 and RX-21 remained separate. Denial created no carrying edge. |
| Hindi | 2.04 | Original script and directed pickup retained. |
| Hinglish | 1.54 | Negated observation produced no directed link. |
| Dates | 4.08 | Both full dates preserved. No false conflict. |
| Media | 9.12 | Correct noisy speech and blue frame. Red mislabelled and acoustic event missed. |
| Network | 24.33 | 13 nodes, 12 directed observations, two source files. |

| Category | Points | Available |
|---|---:|---:|
| Entities | 15.00 | 15 |
| Relationships | 20.00 | 20 |
| Contradictions | 15.00 | 15 |
| Identity | 10.00 | 10 |
| Graph usability | 7.50 | 10 |
| Reports/citations | 10.00 | 10 |
| Multilingual | 5.00 | 5 |
| Media | 3.00 | 5 |
| Reliability | 5.00 | 5 |
| Security/integrity | 5.00 | 5 |

The score assigns each category its documented weight times the applicable checklist pass rate. Missing evidence earns no points. Graph usability uses independent browser checks, identity persistence uses an independent API test, and reliability and integrity use the fresh runs plus the targeted regressions below. The 3D selection and label check receives zero credit. The media case received three of five points for the blue frame, intelligible transcription within the tolerance, and playback citations without attribution.

## Independent verification

- `tests/test_phase_three.py` exercised the sharing-violation retry and incomplete response, role matrix, and persisted same, different, and skip decisions through report export.
- `tests/test_investigation_recovery.py` replayed simulated provider outages and verified checkpoint reuse and evidence-tamper detection. `tests/test_api.py` and `tests/test_frontend_integration.py` checked custody audit records and case isolation. `tests/test_review_fixes.py` exercised failed audit writes, vault-mirror recovery, pinned publications, and rejection of an altered report or flag.
- The browser rendered 50, 100, and 250-node fixtures with two outgoing links per node. The three 2D fixture layouts showed no node-label overlap or SVG clipping. The 390 CSS pixel viewport and 2D keyboard selection passed. The pinned 3D library rendered in a real browser. Caption suppression in dense views and the 3D pointer selection check remain open.
- The local Whisper transcript was “Please open the door.” starting at 690 ms against a labelled 1,000 ms onset. CLIP labelled the 2,000 ms frame blue and the 0 ms red frame white. PANNs returned no explosion-class event within the 500 ms tolerance of the synthetic boom. Model completion alone did not earn accuracy credit.
- Browser print replay produced a 3-page Hindi preview and a 4-page Network preview. Extracted PDF text retained the original-script names and citation lines. Print layouts still include dashboard chrome.

Python **269 passed**, 1 skipped, 1 deselected, 171 warnings (54.20s). The separate pretrained acoustic verification passed **2 tests**. Node passed **11 tests**. All ten export consistency checks passed. Git diff whitespace validation passed.

The original `CASE-TEST-001_EVIDENCE.pdf` is missing. The two available validation PDFs ran. The CASE-TEST-001 CSV folder is a different fixture. Python still emits deprecation warnings for UTC timestamp helpers.

## Independent review against f31fdd0

The Matt Pocock Code Review skill used separate Standards and Specification reviewers. Both checked the working-tree changes and untracked files as well as `8c84209` (the timeline upgrade). The supplied handoff, repository Phase 3 sheet, and prior review findings served as the specification because the local repository had no tracker reference.

- **Standards.** Addressed mixed run selection, duplicate graph visibility rules, inconsistent movement patterns, text-only QA’s accidental media dependency, and citation checks that accepted empty or unrelated quotes. Aligned generated entity IDs and checkpoint fingerprints while preserving the pre-existing working-tree fixes.
- **Specification.** Addressed unaudited decisions, missing-note failures, stale flag views, incorrect directions from denied or conditional claims, and false departure conflicts across different places or clock offsets. Verified final fixtures against labelled outcomes. Media errors and 3D interaction are outstanding. A dashboard opened before its first publication has no run ID to pin. If the first run publishes during that initial refresh, the separate requests can still straddle publication. The test role matrix establishes the currently documented role-based behavior. It does not establish per-investigator case assignment or legal acceptance.

## Reproduction

Use disposable paths for `DB_PATH`, `STORAGE_DIR`, and `VAULT_DIR`, random test-only keys, and `VAULT_AUTOSYNC=0`. Seed users only into the disposable database. Generate the PDF fixtures with ReportLab and a Devanagari-capable TTF. The media fixture additionally uses FFmpeg and eSpeak NG. Use `--exclude Media` for a provider run and `--only Media` in the isolated local model environment. Use an approved provider before sending any actual evidence.

```bash
VALIDATION_PDFS="$PWD/sample_cases" REPLAY_PDF="$PWD/sample_cases/CASE-VALIDATION-002_EVIDENCE.pdf" \
  python -m pytest -q -rs tests -k 'not CASE-TEST-001'
node --test tests/*.cjs
python -m scripts.check_phase3 /path/to/combined-cases
python -m scripts.score_phase4 /path/to/combined-cases --independent /path/to/independent-checks.json
git diff --check f31fdd0
```

The evidence archive contains the ten case outputs, rubric and independent check records, and browser replays. The replay screenshots and print previews use API artifacts from the preceding verification pass. The final scored outputs are under cases/. The separately seeded browser database is disposable.
