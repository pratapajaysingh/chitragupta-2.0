# Chitragupta project handoff

## Reviewed acceptance continuation · 30 December 2026

Final regression: **366 Python passed, one acoustic skip, one expected case-assignment failure, three passing Node files, and three passing Brave checks**. The optional pretrained acoustic suite passed separately.

Overall production acceptance remains open. The work starts from `304154c` and retains the existing pipeline, benchmark and browser harness. The [implementation ledger](IMPLEMENTATION_PROGRESS.md) tracks the phase decisions. Reproduction commands, per-class metrics, counts, provider usage and exact incomplete stages are in the [acceptance evidence](evaluation/20261230-acceptance/README.md).

- Source validation now retains exact CSV statement fields and XLSX statement cells as well as pypdf offsets. Literal windows take precedence over model timestamps, ambiguous range scopes stay unknown, and a witness’s non-observation does not deny an occurrence. Independently authored local coverage spans 15 extraction cases in four languages and 21 six-class comparison pairs.
- Two additional investigations passed the local lead and report export regressions. The tests verify objective ranking, paraphrase grouping, incomplete sequences, unavailable records, full citations and explicit external case references. The pinned Brave harness passed dense 3D, responsive source navigation and print.
- Independent review caught a confirmed different-date location pair being left as a pending conflict. The guard now recognizes separately dated point observations as compatible while keeping uncertain clocks and missing dates open. Review also corrected the original third-person Hindi observation label in fixture version 2. Its archived live result was rescored without issuing a provider request.
- The configured provider returned 15 of 21 comparison assessments and 13 matched the reference labels. It returned 12 of 23 synthetic extraction contexts and one of three original PDF categories. The stage deadlines and case IDs remain in the benchmark JSON. The standard pretrained PANNs run missed the single labelled boom. Faster Whisper matched both phrases. Live vision, written-to-media accuracy, remaining labelled outcomes and the existing case-assignment access gap remain open.

The reviewed runs are the files ending in `-reviewed.json` in `evaluation/20261230-acceptance/`. The other live artifacts document earlier bounded attempts. The rubric has no numerical acceptance thresholds. No aggregate pass score was assigned.

## Acceptance increment · 30 December 2026

Extracted observation fields now require a quoted clause and original PDF support where available. The pipeline preserves supported multilingual clock windows, keeps temporal and identity assumptions visible during comparison, and turns open media questions into pending leads. Reports rank leads by a selected investigation objective, cite described sources separately from supplied files and distinguish external case references. The network has separate event, dispute review and entity filters, with evidence navigation in 2D and 3D.

The pinned production 3D renderer passed local Brave checks, including dense graphs and narrow-viewport evidence navigation. Independent review findings were addressed and rechecked. Live evaluation matched five of six comparison labels in one run, with later provider timeouts and mixed context results. Completion of the wider acceptance rubric remains open. See [IMPLEMENTATION_PROGRESS.md](IMPLEMENTATION_PROGRESS.md).

## Phase 3 continuation · 30 December 2026

Published reports account for assessed, screened and unevaluated written and written-to-media pairs. Structured media assessments retain citations and conditions. Deterministic media findings and model classifications remain separate from review verdicts. Explicit playback windows now screen the relevant frames and segments in supported CSV rows as well as plain statements.

The full local regression run recorded 318 passes, 3 skips and 1 expected failure. The offline Brave replay confirmed that the dashboard and published JSON showed matching coverage, and verified 2D graph keyboard selection. Comparison calibration, temporal and identity refinements, live-provider validation, and production 3D remain open. See [IMPLEMENTATION_PROGRESS.md](IMPLEMENTATION_PROGRESS.md).

## Phase 2 continuation · 30 December 2026

Claims now record described sources only when supported attribution wording identifies them. Retained PDF excerpts provide a second check when available. Explicit PDF clock windows keep their literal endpoints and any approximation in timeline context. Automated media descriptions retain their unverified status.

The full local regression run passed 316 tests with 3 skips and 1 expected failure. The final timeline label edit passed 59 focused tests. The supplied-PDF suite passed 8 tests and all 3 Node test files passed. Browser screenshots and live-provider benchmark results predate this increment or remain pending. See [IMPLEMENTATION_PROGRESS.md](IMPLEMENTATION_PROGRESS.md) for scope and remaining acceptance work.

## Evidence-context foundation · 30 December 2026

The current implementation ledger is [IMPLEMENTATION_PROGRESS.md](IMPLEMENTATION_PROGRESS.md); read it first when resuming. New work starts at `6584328`. The broader evidence-integrity plan remains unfinished and earlier benchmark scores do not establish its acceptance.

Added conservative `ClaimInput.context` persisted in existing YAML notes. `app/claim_semantics.py` supplies explicit unknown defaults for legacy claims, retains extraction text separately from its source location, and labels normalized or transformed PDF rows as non-verbatim. PDF offsets refer to zero-based half-open Unicode positions in raw pypdf page text. Report, graph events, claims API and timeline details expose context; event contexts use their own event time. Publication refresh compares context before projecting current review decisions. File integrity wording no longer implies factual verification. Candidate flags are separate from surviving reviewed flags; six-way semantic classification and evaluated-pair counts remain to implement.

Validation: 277 Python passes, 6 dependency/configuration skips and 1 pre-existing expected access-control failure before final review refinements; focused new tests and Node checks passed. Supplied-PDF deterministic tests passed 8/8. Sandbox TestClient login hangs, while the same isolated test passes outside sandbox. See ledger for final reruns and review findings. No fresh model benchmark, 95/100 claim, or new UI screenshots yet.

Resume with remaining Phase 2 semantics (source-backed field population, verbatim excerpts, metadata accounting and media integration), then six-way comparison persistence; retain unknown defaults and do not equate stored candidates with evaluated pairs. Preserve all prior uncommitted artifacts and historical handoff below.


## Current status · 30 December 2026

**Acceptance remains open.** The [local verification report](PHASE4.md) and [replay evidence](Phase4-local-replay.zip) supersede the earlier status below. The original fresh benchmark was 95.5/100. Replaying the nine archived text cases and running one fresh local media case yielded 100/100. No external provider was used. The replacement CASE-TEST-001 passed local validation outside the rubric.

First-publication pinning, failed lookup recovery, graph invalidation, audited flag projection, real-browser 3D selection and long Unicode printing now have regression coverage. The suite recorded 277 Python passes, two browser tests run separately, one expected access-control failure, 13 Node passes and three acoustic passes.

Before acceptance, resolve unassigned investigator access to evidence and agree on retention and legal requirements. Validate production media accuracy on independent labelled cases. The low-confidence boom was recovered only by the QA adapter. Keep unfamiliar role nouns under review. Preserve working-tree changes and keep all evidence local unless separately authorized.

## Earlier handoff

Updated 2026-12-30. This note captures the state after the report and graph improvement work in this workspace.

## Project at a glance

Chitragupta is a FastAPI and SQLite application for evidence intake, cryptographic custody, investigation workflows, timeline and contradiction review, entity/network analysis, and report export. It stores case material in a vault-style filesystem and serves a browser dashboard.

- `app/` contains the FastAPI service, agents, persistence, evidence custody, and routers.
- `app/agents/coordinator.py` runs the investigation stages. `extractor.py`, `claims_builder.py`, `contradiction.py`, `identity.py`, `network.py`, and `report.py` implement key analysis stages.
- `app/agents/snapshot.py` and `checkpoints.py` scope analysis to published runs and cache validated stage outputs.
- `app/routers/` exposes case, evidence, identity, graph, timeline, and report APIs.
- `app/static/bridge.js` connects the static dashboard to the API. `frontend/dashboard.html` defines the dashboard and its graph renderers.
- `vault/` contains case notes and analysis outputs. `vault_template/` contains starter vault assets.
- `tests/` contains Python and Node tests.
- `sample_cases/` contains fictional evidence and sample reports used for review and validation.
- `README.md` documents setup, run, and investigation recovery.

## Work completed in this session

The user asked for generic report and graph improvements after reviewing a two-page fictional evidence case. The fixes were implemented as general evidence-driven behavior, not rules keyed to that case's names, IDs, or times.

### Report and timeline

- Added reusable report findings and verification tasks in `app/agents/findings.py`.
- Preserved source limitations, negative statements, and citations with claim ID, evidence ID, and page/source reference.
- Improved plain-text report output with a findings and limitations section, a claim index, cited contradiction claims, and better verification tasks.
- Marked approximate times in the timeline and improved event labels for schedule and dispatch statements.
- Kept `None` confidence values out of report text.
- Reports now check the stored report hash and project current, investigator-reviewed identity decisions onto a fresh report only when the underlying claims, evidence, and flags still match. The original published digest is retained as `original_report_hash`.
- Updated the report hash heading to say “Structured report hash.” The newer projected report has a new digest, while the original digest remains recorded.

### Graph and identity

- Added conservative entity recovery and graph display typing in `app/agents/evidence_graph.py` for locations, access credentials, objects, vehicles, clothing, identifiers, and per-claim unidentified people or observed objects.
- Added explicit relation extraction for source-backed object labels, locations, movement, wearing, observation, badge access, carrying, and movement toward vehicles.
- Kept uncertain object-to-identifier links visibly uncertain. Investigator identity decisions still take precedence and unconfirmed identity is not silently merged.
- Added a claim-level overlay for surviving contradictions and pending checks, joined to the claims' involved entities. Resolved or dismissed flags are handled through a shared effective-verdict function.
- Replaced the graph's falsely conclusive identity-check message with wording that says unresolved similar references can remain.
- Updated 2D graph layout, directed arrows, edge labels, relation filtering and node detail/source inspection. Co-occurrence edges start hidden.
- Updated 3D graph data to retain relationship properties, label nodes, fit the camera, and place visible captions.
- Kept graph edge metadata bundled per edge rather than scattered across parallel arrays.

## Files changed for the requested work

- `app/agents/contradiction.py`
- `app/agents/evidence_graph.py` (new)
- `app/agents/findings.py` (new)
- `app/agents/identity.py`
- `app/agents/network.py`
- `app/agents/report.py`
- `app/agents/timeline.py`
- `app/routers/agent_router.py`
- `app/static/bridge.js`
- `app/static/identity-review.js`
- `frontend/dashboard.html`
- `tests/graph.test.cjs`
- `tests/test_evidence_projection.py` (new)

## Validation already performed

- A full default Python run completed with **209 passed, 4 skipped**. One skip requires an installed acoustic checkpoint. Three skips require `VALIDATION_PDFS`.
- The two supplied validation PDFs were then tested with `VALIDATION_PDFS=sample_cases`: **2 passed**.
- The Python suite was run before the last small standards-review cleanup (shared verdict and witness-phrase helpers, bundled frontend edge properties, and graph-label collision handling). After those final edits, the five evidence-projection tests and all three Node test files passed. Run the full Python suite again before merging.
- `git diff --check` passed after the latest code edits.
- The 2D graph was rendered in an isolated headless Firefox fixture and visually inspected. The graph showed disputed and pending claim pairs, but dense cases still have some crowded relation labels and edges.
- The generated replay files are in `/home/agrim/.codex/visualizations/2026/12/29/01a2c305-fddd-7dd0-b9dc-1f49d3742b82/graph-preview.png` and `replayed-report.txt`. They are review artifacts outside the repository.
- Code review used the requested Matt Pocock `code-review` skill. There was no project spec, per the user's direction. The first standards review raised four judgment-call findings, then confirmed all four were resolved. No documented standards violations were found.

## Honest current assessment

The prior reviewer estimated the updated report at 91/100 and the graph at 85/100. These are subjective scores for the sample replay, not benchmark results. The report meets the requested 90-point target in that assessment. The graph does not yet meet it. Do not claim both exceed 90 without further testing and a fresh honest review.

The report and graph are evidence-focused, but entity recovery is still conservative and dependent on literal wording. Relationship extraction does not cover every construction or language. The 2D graph is improved but can still become dense. The 3D view was updated in code but was not verified in a real browser with the external graph library loaded. A fresh end-to-end model run was not performed.

## Remaining work

1. Rerun `python -m pytest -q -rs` after the last edits. Also rerun `VALIDATION_PDFS=sample_cases python -m pytest -q tests/test_validation_documents.py -k 'CASE-VALIDATION'`.
2. Start Chitragupta and verify the report API and download output for a real case, especially that report projection refuses mismatched evidence and that reviewed flag decisions affect both report and graph consistently.
3. Check 3D graph rendering in a browser with the actual graph dependency loaded. Verify label placement, filtering, selection, and directed links.
4. Improve graph readability for larger cases. Current layout routes edges around nodes but dense cases can still overlap edge captions. Consider a collapsible claim layer, cluster-aware layout, or edge-label-on-selection behavior, then rerun visual tests.
5. Add broader generic fixtures for different relationship wording, multiple unidentified people, ambiguous object labels, multilingual statements, repeated case IDs, and reviewed conflict states.
6. Decide whether `sample_cases/` belongs in version control. The directory was already untracked when this work began. `.gitignore` was also already modified before this work and should be reviewed separately.
7. Review all changes and commit them if desired. No commit was created. The current `HEAD` observed during the work was `cec6d40b0d88cee245b68d8b7e3321a44cbaa703`.

## Suggested next commands

```bash
python -m pytest -q -rs
VALIDATION_PDFS=sample_cases python -m pytest -q tests/test_validation_documents.py -k 'CASE-VALIDATION'
node --test tests/*.cjs
git diff --check
git status --short
```

## Operational notes

Use the README setup instructions. The usual local server command is `uvicorn app.main:app --reload --port 8000`. Seed users are demo-only and their documented default password must be changed before real use. Set model endpoint and credentials through the local `.env` configuration. Avoid putting real case data into sample fixtures or committing it unintentionally.

## User intent and constraints

The user wanted generic fixes to improve the court report and graph, asked for an honest assessment, and explicitly requested the code-review skill at the end. They then requested a handoff file containing project context, completed work, and remaining work. Keep that honesty around the graph score and verification gaps in future handoffs.

## Phase 4 update · 30 December 2026

The ten-case benchmark scored **95.5/100**. All ten analyses completed and all ten export consistency checks passed. The inventory actor and carrying link, same-minute departure review, and separate dated timeline entries were verified. Project readiness remains open. The pretrained vision probe mislabelled the red opening frame, PANNs missed the labelled boom, and the browser run did not establish reliable 3D selection.

Phase 4 added audited SQLite flag decisions with recoverable vault mirroring, consistent published-run selection across dashboard views, and regressions for source review, movement scope, negation, timestamps, and benchmark citations. The selected changes preserve the existing timeline upgrade and working-tree edits. The independent Standards and Specification review was against `f31fdd0` and included untracked files.

Verification completed with **269 Python passes**, 1 skipped and 1 deselected, **11 Node passes**, and **2 acoustic test passes** in the separate pretrained environment. The original CASE-TEST-001 PDF was unavailable. Validation PDFs 002 and 003 ran locally.

See `PHASE4.md` in the repository for scores, remaining gaps, and reproduction details. The Codex outputs include `Phase4-evidence.zip` with case IDs, run IDs, timings, reports, browser replays, and the check ledger.
