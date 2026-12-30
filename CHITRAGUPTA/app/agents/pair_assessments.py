"""Outcome categories and coverage for claim comparisons."""

from collections import Counter

PAIR_CLASSIFICATIONS = frozenset({
    "direct_contradiction", "apparent_conflict", "open_verification_question",
    "compatible", "insufficient_information", "unrelated",
})
PAIR_FLAG_CLASSES = frozenset({
    "direct_contradiction", "apparent_conflict", "open_verification_question",
})


def comparison_coverage(total, screened, assessments):
    methods = Counter(item["method"] for item in assessments if item["basis"] != "legacy_response")
    evaluated = sum(methods.values())
    screened_count = sum(screened.values())
    return {
        "total": total,
        "evaluated": evaluated,
        "screened": screened_count,
        "unevaluated": total - screened_count - evaluated,
        "screened_reasons": dict(screened),
        "assessment_methods": dict(methods),
    }
