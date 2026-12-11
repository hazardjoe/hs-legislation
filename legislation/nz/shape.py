"""Reduce NZ Legislation API replies to the fields the data files publish.

Every field is checked: a record with an unexpected ID is dropped, and a link
that isn't https on legislation.govt.nz is replaced with "".
"""

from __future__ import annotations

import datetime
import re
import urllib.parse

WORK_RE = r"^(act|bill|secondary-legislation|amendment-paper)_[a-z-]+_~?\d{4}_~?[0-9A-Za-z-]+$"
_WORK = re.compile(WORK_RE)
# A version ID is the work ID, a language, then the as-at date; a letter can follow
# the date when two versions share one.
_VERSION_DATE = re.compile(r"_(\d{4}-\d{2}-\d{2})[A-Za-z]*\Z")
_VERSION_TAIL = re.compile(r"^[0-9A-Za-z_~-]+$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")

_STATUS_CODE = re.compile(r"[a-z_]{1,40}")
MAX_VERSIONS = 20

SEARCH_TERM = "health and safety"
SEARCH_PAGE = 20

_STATUS_WORDS = {
    "in_force": "In force",
    "not_in_force": "Not yet in force",
    "not_yet_in_force": "Not yet in force",
    "repealed": "Repealed",
    "revoked": "Revoked",
    "expired": "Expired",
    "superseded": "Superseded",
}


def as_at(version_id: str) -> str | None:
    m = _VERSION_DATE.search(version_id or "")
    if not m:
        return None
    try:
        datetime.date.fromisoformat(m.group(1))
    except ValueError:
        return None
    return m.group(1)


def _valid_work(work_id) -> bool:
    return isinstance(work_id, str) and bool(_WORK.fullmatch(work_id))


def _valid_version(work_id: str, version_id) -> bool:
    if not isinstance(version_id, str) or not version_id.startswith(work_id + "_"):
        return False
    return bool(_VERSION_TAIL.fullmatch(version_id))


def _clean_title(title) -> str:
    if not isinstance(title, str):
        return ""
    return _CONTROL.sub("", title).strip()[:300]


def _clean_link(url) -> str:
    if not isinstance(url, str):
        return ""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or parts.username or parts.port:
        return ""
    if host != "legislation.govt.nz" and not host.endswith(".legislation.govt.nz"):
        return ""
    return url


def _links(record: dict) -> dict:
    out = {"html": "", "pdf": "", "xml": ""}
    for f in record.get("formats") or []:
        if isinstance(f, dict) and f.get("type") in out and not out[f["type"]]:
            out[f["type"]] = _clean_link(f.get("url"))
    return out


def _status(record: dict) -> str:
    for field in ("act_status", "instrument_status", "legislation_status"):
        value = record.get(field)
        if value:
            if value in _STATUS_WORDS:
                return _STATUS_WORDS[value]
            # A status this code doesn't know is shown as the API wrote it, if it looks like one.
            if isinstance(value, str) and _STATUS_CODE.fullmatch(value):
                return value.replace("_", " ").capitalize()
            return "Not recorded"
    bill = record.get("bill_status")
    if isinstance(bill, str) and bill:
        return "Bill: " + _clean_title(bill)[:60]
    return "Not recorded"


def shape_versions(work_id: str, api_json: dict) -> dict:
    results = api_json.get("results") or []
    versions = []
    title = ""
    if _valid_work(work_id):
        for r in results:
            if not isinstance(r, dict) or not _valid_version(work_id, r.get("version_id")):
                continue
            if not versions:
                title = _clean_title(r.get("title"))
            versions.append({
                "version_id": r["version_id"],
                "as_at": as_at(r["version_id"]),
                "status": _status(r),
                **_links(r),
            })
            if len(versions) == MAX_VERSIONS:
                break
    total = api_json.get("total")
    return {
        "work_id": work_id,
        "title": title,
        "total_versions": total if isinstance(total, int) else len(results),
        "latest": versions[0] if versions else None,
        "versions": versions,
    }


def shape_search(api_json: dict) -> dict:
    out = []
    for r in api_json.get("results") or []:
        if not isinstance(r, dict) or not _valid_work(r.get("work_id")):
            continue
        work_id = r["work_id"]
        v = r.get("latest_matching_version") or {}
        if not _valid_version(work_id, v.get("version_id")):
            continue
        out.append({
            "work_id": work_id,
            "title": _clean_title(v.get("title") or r.get("title")),
            "type": _clean_title(r.get("legislation_type"))[:40],
            "status": _status(r),
            "latest": {
                "version_id": v["version_id"],
                "as_at": as_at(v["version_id"]),
                "is_latest": v.get("is_latest_version") is not False,
                "html": _links(v)["html"],
            },
        })
    total = api_json.get("total")
    total = total if isinstance(total, int) else len(out)
    return {"term": SEARCH_TERM, "total": total, "partial": total > SEARCH_PAGE, "results": out}
