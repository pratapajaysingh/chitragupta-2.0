# CHITRAGUPTA Phase 4 remediation and verification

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
