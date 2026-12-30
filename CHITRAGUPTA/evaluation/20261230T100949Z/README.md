# Evidence integrity evaluation

Baseline: main at 6584328, plus pre-existing PHASE4.md/HANDOFF.md/sample artifacts. Scores from earlier phases are historical and use different weights.

## Rubric (defined before scoring)

| Dimension | Weight | Required evidence |
|---|---:|---|
| Evidence grounding/provenance | 20 | Correct artifact/excerpt/location, no fabricated support |
| Contradiction reasoning | 20 | Labelled pair precision/recall, scoped rationale |
| Identity integrity | 15 | Labelled alias/unknown entity decisions |
| Temporal reasoning | 15 | Date, range, approximation and event status assertions |
| Report accuracy | 10 | Grounded findings and valid references |
| Investigation leads | 10 | Unresolved question coverage and deduplication |
| Graph correctness/usability | 10 | Edge grounding plus rendered UI inspection |

Score only labelled checks with independently specified outcomes. Report applicable checks, failures and untested checks per case. Do not award untested dimensions points. Unsupported factual assertions, fabricated citations or unjustified identity merges fail acceptance regardless of aggregate score. No new aggregate score is established yet.

## Audit findings

- `app/vault/writer.py:ClaimInput` stores text/time/entities but no layered provenance, epistemic status or qualifiers. The writer serializes the dataclass directly, so extending it is backward compatible with existing YAML notes.
- `app/agents/claims_builder.py:run_claims_builder` truncates source_ref to 200 characters and can truncate non-PDF text; preserve full extraction text and location separately.
- `app/agents/extractor.py:_extract_pdf` defines character offsets in raw `pypdf.PageObject.extract_text()` output, but normalizes whitespace and splits credential assignment/use. An extraction row is not necessarily a verbatim page quote. Preserve this distinction explicitly.
- `app/agents/report.py:_render_report_dict` and `network.py:_build_events` copy selected claim fields, losing any added semantic metadata unless projected explicitly.
- Report `total_contradictions_found` counts dismissed and pending flags. UI calls these flags but text download calls them contradictions found; counts must distinguish candidates from surviving assessments.
- `app/agents/contradiction.py:_validated_pair` gives a relinquishment explanation for every changed possession order, including acquisition. A neutral statement is safer without established chronological ordering.
- `app/agents/findings.py:findings` requests footage/logs without qualifying availability and duplicates requests per claim.
- Current pair classifier returns boolean/flag, caching false without rationale. Six-way assessments require a cache-version change and coordinated persistence, skeptic and display migration; do not relabel historical booleans as semantically confirmed classifications.

## Reproduction

`python -m pytest -q -rs`

`node --test tests/*.cjs`

Use disposable test fixtures; live services, credentials, labelled media and browser dependencies must be recorded separately. Test isolation does not imply live semantic model validation.

## Bounded live semantics evaluation

`python -m scripts.benchmark_semantics --request-timeout 40 --comparison-batch-size 2 --output /tmp/semantic-benchmark.json`

The runner uses the configured text provider and sends only three supplied fictional PDF excerpts and the independently labelled excerpts and pairs in [acceptance_labels.json](../acceptance_labels.json). It caps requests at 12 and output at 1,500 tokens per request. Provider-reported token usage is recorded for completed requests when available. Timeouts and missing classifications are recorded separately. Context precision and recall measure populated fields, and exact matches separately include correct abstentions. Comparison precision measures returned labels, while recall includes all labelled pairs. This small benchmark measures text stages and local PDF extraction. The publication and browser tests cover the full local application path with controlled responses.

Neither the eight excerpt labels nor the six pair labels provide representative calibration. The critical checks in the runner cover false direct-conflict labels and unsupported source attributions on this fixture. Production media recognition, identity resolution across independently labelled investigations and overall rubric acceptance require broader evidence.

## Browser verification

Run `tests/test_dashboard_browser.py` with Playwright, `CHROMIUM` set to Brave or Chromium and `GRAPH_JS` set to the pinned `3d-force-graph@1.73.4` bundle. Tests use fixture API responses and cover 50, 100 and 250 nodes, pointer selection, caption layout, a 390-pixel viewport, graph-layer filters, evidence navigation and Unicode print export.
