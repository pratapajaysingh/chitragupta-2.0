"""Display missing names explicitly, including the previous automatic seed value."""
_RETIRED_SEED_NAME = "Case FIR-2026/0417 · Mule account ring"
MISSING_NAME = "Case name unavailable"


def display_name(value):
    name = (value or "").strip()
    return name if name and name != _RETIRED_SEED_NAME else MISSING_NAME
