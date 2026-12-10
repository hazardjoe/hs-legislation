"""Compare the sections of two versions of one instrument."""

from __future__ import annotations


def _norm(text: str) -> str:
    return " ".join(text.split())


def compare(old: dict | None, new: dict) -> dict | None:
    """old and new map section label to body text. None for old means a first load."""
    if old is None:
        return None
    return {
        "changed": [k for k in new if k in old and _norm(new[k]) != _norm(old[k])],
        "added": [k for k in new if k not in old],
        "removed": [k for k in old if k not in new],
    }
