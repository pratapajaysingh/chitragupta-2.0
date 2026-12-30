"""The benchmark rejects incomplete citations and mismatched published views."""

import json

import pytest

from app.agents.report_integrity import digest
from scripts.check_phase3 import check
from scripts.score_phase4 import score


@pytest.mark.parametrize("bad_artifact", ["missing_quotes", "other_run", "missing_overlay_quote", "wrong_overlay_quote", "unpublished_overlay_quote"])
def test_validation_rejects_unverifiable_departure(tmp_path, bad_artifact):
    folder = tmp_path / "Departure"
    folder.mkdir()
    case, run = "CASE-001", "the-published-run"
    status = dict(case_id=case, run_id=run, status="completed", error_detail=None)
    first = dict(claim_id="CL-0001", source_ref="page 1", source_file_id="EV-0001",
                 text="Ravi Sen left the depot at 10:15.")
    second = dict(first, claim_id="CL-0002", text="Ravi Sen was inside the depot at 10:15.")
    report = dict(case_id=case, all_claims=[first, second], evidence_inventory=[{"file_id": "EV-0001"}],
                  global_case_state={"run_id": run, "claim_ids": [first["claim_id"], second["claim_id"]],
                                     "evidence_file_ids": ["EV-0001"]})
    report["report_hash_sha256"] = digest(report)

    views = {
        "status": status,
        "analysis-result": report,
        "graph": dict(case_id=case, run_id="other" if bad_artifact == "other_run" else run,
                      nodes=[], edges=[], disputes={"edges":
                          [{"source": "CLAIM-CL-0001", "target": "PERSON-ravi-sen", "directed": True,
                            "claims": ["CL-0999"] if bad_artifact == "unpublished_overlay_quote" else ["CL-0001"],
                            "quotes": {"wrong_overlay_quote": [second],
                                       "unpublished_overlay_quote": [{"claim_id": "CL-0999"}]}.get(bad_artifact, [])}]
                          if bad_artifact.endswith("overlay_quote") else []}),
        "timeline": dict(case_id=case, run_id=run, events=[], event_sources=[]),
        "flags": dict(case_id=case, run_id=run, flags=[
            dict(claim_a="CL-0001", claim_b="CL-0002", conflict_type="needs_verification",
                 effective_verdict=None, quotes=[] if bad_artifact == "missing_quotes" else [first, second])
        ]),
    }
    for name, view in views.items():
        (folder / f"{name}.json").write_text(json.dumps(view))
    (folder / "report.txt").write_text(
        f"{case}\n{report['report_hash_sha256']}\n"
        f"[CL-0001 | EV-0001 | page 1] {first['text']}\n"
        f"[CL-0002 | EV-0001 | page 1] {second['text']}"
    )

    expected = {"missing_quotes": "Unpublished or mismatched flag source",
                "other_run": "Run identifier mismatch",
                "missing_overlay_quote": "Directed relationship without quote",
                "wrong_overlay_quote": "Directed relationship quote disagrees with its claim references",
                "unpublished_overlay_quote": "Quote mismatch CL-0999"}
    assert check(folder) == [expected[bad_artifact]]
    if bad_artifact == "missing_quotes":
        assert score(tmp_path, {})["categories"]["contradictions"]["checks"][1]["pass"] is False
