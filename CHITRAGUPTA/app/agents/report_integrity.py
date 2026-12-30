"""Validate a stored report before projecting it into any case view."""
import hashlib
import json


class InvalidReport(ValueError):
    pass


def digest(report):
    body = json.dumps(report, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def verify(report, case_id, run_id=None):
    if not isinstance(report, dict) or report.get("case_id") != case_id:
        raise InvalidReport("Stored report case mismatch")
    state = report.get("global_case_state", {})
    if (not isinstance(state, dict) or state.get("case_id", case_id) != case_id
            or (run_id is not None and state.get("run_id", run_id) != run_id)):
        raise InvalidReport("Stored report case or run mismatch")
    original = report.copy()
    expected = original.pop("report_hash_sha256", None)
    if expected != digest(original):
        raise InvalidReport("Stored report hash mismatch")
    return report


def decode(payload, case_id, run_id):
    try:
        report = json.loads(payload)
    except (ValueError, TypeError) as exc:
        raise InvalidReport("Unreadable stored report") from exc
    return verify(report, case_id, run_id)
