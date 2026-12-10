"""Build data/<jurisdiction>/ from the NZ Legislation API.

Usage: python3 -m legislation.build nz

A work's files are rewritten only when its latest version is new. When one
work fails, its committed files and index entry stay as they were and it is
listed under "errors". When every request fails, nothing is written.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from legislation import diff
from legislation.nz import api, convert, shape

SOURCE = "NZ Legislation API (api.legislation.govt.nz)"


class WorkError(Exception):
    pass


def _dump(data) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _body(md: str) -> str:
    """A section file without its header lines."""
    return md.split("\n\n", 1)[1] if "\n\n" in md else ""


def _section_keys(labels: list) -> list:
    """Unique keys for comparing sections: the label, with " (2)" on a repeated label."""
    seen: dict = {}
    keys = []
    for label in labels:
        n = seen[label] = seen.get(label, 0) + 1
        keys.append(label if n == 1 else f"{label} ({n})")
    return keys


_VERSION_TAIL = re.compile(r"_(\d{4}-\d{2}-\d{2}[A-Za-z]*)\Z")


def _dated_url(url: str, version_id: str) -> str | None:
    """latest.xml's dated twin. Keeps a letter after the date: two versions can share a date."""
    m = _VERSION_TAIL.search(version_id)
    if m and url.endswith("/latest.xml"):
        return url[: -len("latest.xml")] + m.group(1) + ".xml"
    return None


def _download(url: str, latest: dict, key: str, get_bytes, wait):
    """The XML and the URL it came from.

    The dated link names one version exactly, so its XML is accepted as it is. latest.xml
    can lag behind the versions list, so it is accepted only when its as-at date matches.
    When two versions share a date (a letter follows it), the date can't tell them apart,
    so the dated link is tried first.
    """
    dated = _dated_url(url, latest["version_id"])
    urls = [url] if not dated else [dated, url] if dated[-5].isalpha() else [url, dated]
    error = None
    for u in urls:
        try:
            wait()
            data = get_bytes(u, key)
        except api.FetchError as e:
            error = str(e)
            if e.status == 429:
                break
            continue
        try:
            inst = convert.parse(data)
        except (ValueError, ET.ParseError):
            error = "Reply was not legislation XML"
            continue
        if not inst.sections:
            error = "Reply was not legislation XML"
            continue
        if u != dated and inst.as_at and latest["as_at"] and inst.as_at != latest["as_at"]:
            error = "XML is not the listed version"
            continue
        return inst, u
    raise WorkError(error)


def _build_work(work, data_dir, old_entry, key, get_json, get_bytes, wait, fetched):
    """The work's new index entry, and files to write (path: text) or None to keep them."""
    work_id = work["work_id"]
    try:
        wait()
        v = shape.shape_versions(work_id, get_json(api.versions_path(work_id), key))
    except api.FetchError as e:
        raise WorkError(str(e))
    latest = v["latest"]
    if latest is None:
        raise WorkError("No versions returned")

    work_dir = data_dir / "works" / work_id
    old = _load(work_dir / "contents.json")
    title = v["title"] or work["title"]
    entry = {
        "work_id": work_id,
        "title": title,
        "status": latest["status"],
        "total_versions": v["total_versions"],
        "latest": latest,
        "versions": v["versions"],
        "changes": None,
        "previous_version_id": None,
        "files": {"contents": f"works/{work_id}/contents.json", "full": f"works/{work_id}/full.md"},
    }
    same_version = bool(old) and old.get("version_id") == latest["version_id"]
    if same_version and old_entry:
        entry["changes"] = old_entry.get("changes")
        entry["previous_version_id"] = old_entry.get("previous_version_id")
    # Every file's header carries the status and title, so a change to either rewrites them.
    if same_version and old.get("status") == latest["status"] and old.get("title") == title:
        return entry, None
    source = latest["html"] or "https://www.legislation.govt.nz/"
    if same_version:
        kept = _from_committed(work_dir, old)
        if kept:
            files = _render_files(work_id, title, kept, latest, kept.as_at, source,
                                  old.get("source_xml", ""), old.get("fetched_at", fetched))
            return entry, files

    if not latest["xml"]:
        raise WorkError("No XML for this version")
    inst, source_xml = _download(latest["xml"], latest, key, get_bytes, wait)

    old_bodies = None
    if old and not same_version:
        old_secs = old.get("sections", [])
        old_bodies = {}
        for k, s in zip(_section_keys([s.get("label", "") for s in old_secs]), old_secs):
            try:
                old_bodies[k] = _body((work_dir / s["file"]).read_text(encoding="utf-8"))
            except (OSError, KeyError, TypeError, ValueError):
                pass
    new_keys = _section_keys([s.label for s in inst.sections])
    if not same_version:
        entry["changes"] = diff.compare(
            old_bodies, {k: s.markdown for k, s in zip(new_keys, inst.sections)})
        entry["previous_version_id"] = old.get("version_id") if old else None

    # The headers give the date of the text actually fetched.
    as_at = inst.as_at or latest["as_at"]
    return entry, _render_files(work_id, title, inst, latest, as_at, source, source_xml, fetched)


def _from_committed(work_dir: Path, old: dict):
    """The committed copy as an Instrument, or None if any file can't be read."""
    sections = []
    try:
        for s in old["sections"]:
            body = _body((work_dir / s["file"]).read_text(encoding="utf-8")).rstrip("\n")
            sections.append(convert.Section(s["label"], s["heading"], s["part"], s["file"],
                                            body, s.get("ref", "")))
    except (OSError, KeyError, TypeError, ValueError):
        return None
    return convert.Instrument(title=old.get("title", ""), as_at=old.get("as_at", ""),
                              sections=sections)


def _render_files(work_id, title, inst, latest, as_at, source, source_xml, fetched) -> dict:
    files = {}
    for s in inst.sections:
        header = convert.section_header(title, s, as_at, latest["status"], source, fetched)
        files[s.file] = header + "\n" + s.markdown + "\n"
    full_header = (
        f"# {title}\n"
        f"As at {convert.words_date(as_at)} · {latest['status']} · Source: {source} · "
        f"Fetched {convert.words_date(fetched)}\n"
        f"{convert.NOTICE}\n"
    )
    files["full.md"] = convert.render_full(inst, full_header)
    files["contents.json"] = _dump({
        "work_id": work_id,
        "title": title,
        "version_id": latest["version_id"],
        "as_at": as_at,
        "status": latest["status"],
        "source_xml": source_xml,
        "fetched_at": fetched,
        "sections": [
            {"label": s.label, "ref": s.ref, "heading": s.heading, "part": s.part, "file": s.file}
            for s in inst.sections
        ],
    })
    return files


def run(root: Path, jurisdiction: str, key: str, get_json=api.get_json, get_bytes=api.get_bytes,
        now: datetime.datetime | None = None, sleep=time.sleep) -> int:
    """Returns the number of failed requests: works plus the search."""
    if jurisdiction != "nz":
        raise ValueError(f"unknown jurisdiction: {jurisdiction}")
    now = now or datetime.datetime.now(datetime.timezone.utc)
    fetched = now.strftime("%Y-%m-%d")
    data_dir = root / "data" / jurisdiction
    works = json.loads((root / "jurisdictions" / jurisdiction / "works.json").read_text(encoding="utf-8"))
    old_index = _load(data_dir / "index.json") or {}
    old_entries = {e.get("work_id"): e for e in old_index.get("works", [])}

    first = [True]

    def wait():
        if not first[0]:
            sleep(1)
        first[0] = False

    entries, errors, writes = [], [], {}
    for work in works:
        work_id = work["work_id"]
        old_entry = old_entries.get(work_id)
        try:
            entry, files = _build_work(work, data_dir, old_entry, key, get_json, get_bytes,
                                       wait, fetched)
        except Exception as e:
            # Any other exception's text could quote the reply, so it isn't recorded.
            message = (str(e) or "Unknown error") if isinstance(e, WorkError) else "Unexpected error"
            errors.append({"work_id": work_id, "error": message})
            entries.append(old_entry or {
                "work_id": work_id, "title": work["title"], "status": None,
                "total_versions": None, "latest": None, "versions": [], "changes": None,
                "previous_version_id": None, "files": None,
            })
            print(f"ERROR {work_id}: {errors[-1]['error']}")
            continue
        entries.append(entry)
        if files is not None:
            writes[work_id] = files
        print(f"OK    {work_id}: {entry['latest']['version_id']}"
              + (" (new)" if files is not None else ""))

    try:
        wait()
        search = shape.shape_search(get_json(api.SEARCH_PATH, key))
    except Exception as e:
        message = str(e) if isinstance(e, api.FetchError) else "Unexpected error"
        errors.append({"work_id": "search", "error": message})
        search = old_index.get("search")
        print(f"ERROR search: {message}")

    if len(errors) == len(works) + 1:
        print("Every request failed; nothing written.")
        return len(errors)

    for work_id, files in writes.items():
        work_dir = data_dir / "works" / work_id
        work_dir.mkdir(parents=True, exist_ok=True)
        for old_md in work_dir.glob("*.md"):
            old_md.unlink()
        for name, text in files.items():
            (work_dir / name).write_text(text, encoding="utf-8")

    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "index.json").write_text(_dump({
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "notice": convert.NOTICE,
        "source": SOURCE,
        "works": entries,
        "search": search,
        "errors": errors,
    }), encoding="utf-8")
    return len(errors)


def main(argv: list) -> int:
    if len(argv) != 2 or argv[1] != "nz":
        print("usage: python3 -m legislation.build nz", file=sys.stderr)
        return 2
    key = os.environ.get("NZ_LEGISLATION_API_KEY", "")
    if not key:
        print("NZ_LEGISLATION_API_KEY is not set", file=sys.stderr)
        return 1
    root = Path(__file__).resolve().parents[1]
    works = len(json.loads((root / "jurisdictions" / "nz" / "works.json").read_text()))
    failed = run(root, "nz", key)
    return 1 if failed == works + 1 else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
