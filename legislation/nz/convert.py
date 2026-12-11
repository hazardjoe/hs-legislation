"""Convert NZ Legislation XML to Markdown, one file per section or schedule.

Every word inside a section's XML reaches its Markdown: elements this module
doesn't know are rendered as plain lines, never dropped.
"""

from __future__ import annotations

import datetime
import re
import xml.etree.ElementTree as ET
from xml.parsers import expat
from dataclasses import dataclass, field

NOTICE = (
    "Copy of public NZ legislation from the NZ Legislation API. "
    "Not the official version: check legislation.govt.nz."
)

_LABELLED = {"subprov", "label-para"}
_INLINE = {
    "citation", "extref", "intref", "emphasis", "def-term", "insertwords", "deletewords",
    "leg-title", "sup", "sub", "b", "i", "u", "ref", "link", "inline-font",
}
# Front matter and headings that aren't sections; part-level notes are dropped with them.
# "end" is walked: some instruments put their schedules there.
_SKIP = {"cover", "contents", "front", "notes", "crosshead", "label", "heading"}


@dataclass
class Section:
    label: str  # unique within the instrument: "3", "36A" or "Schedule 1"
    heading: str
    part: str
    file: str
    markdown: str
    ref: str = ""  # how the section is cited: "s 3", "r 5" or "Schedule 1"


@dataclass
class Instrument:
    title: str
    as_at: str
    sections: list = field(default_factory=list)


def _collapse(text: str | None) -> str:
    return " ".join((text or "").split())


def _text(e) -> str:
    return _collapse("".join(e.itertext())) if e is not None else ""


def _render(e, depth: int) -> list:
    """Lines of (indent level, text) for one element."""
    tag = e.tag
    if tag == "notes":
        notes = [_text(n) for n in e.iter("history-note")] or [_text(e)]
        joined = "; ".join(n for n in notes if n)
        return [(depth, "Amendment notes: " + joined)] if joined else []
    if tag == "row":
        return [(depth, " | ".join(_text(c) for c in e))]
    if tag in _LABELLED:
        label = e.find("label")
        out = _render_children(e, depth, skip=(label,))
        prefix = f"({_text(label)}) " if _text(label) else ""
        if out:
            out[0] = (depth, prefix + out[0][1])
        elif prefix:
            out = [(depth, prefix.strip())]
        return out
    if tag == "prov":
        title = _collapse(f"{_text(e.find('label'))} {_text(e.find('heading'))}")
        head = [(depth, title)] if title else []
        return head + _render_children(e, depth, skip=(e.find("label"), e.find("heading")))
    if tag == "text" or all(k.tag in _INLINE for k in e):
        t = _text(e)
        return [(depth, t)] if t else []
    out = [(depth, _collapse(e.text))] if _collapse(e.text) else []
    return out + _render_children(e, depth)


def _render_children(e, depth: int, skip=()) -> list:
    out = []
    for k in e:
        if any(k is s for s in skip):
            continue
        out += _render(k, depth + 1 if k.tag == "label-para" else depth)
        if _collapse(k.tail):
            out.append((depth, _collapse(k.tail)))
    return out


def _markdown(lines: list) -> str:
    return "\n".join("  " * d + t for d, t in lines)


def _slug(label: str) -> str:
    return re.sub(r"[^0-9a-z]", "-", label.lower()) or "x"


def _refuse_entities(*_args):
    raise ValueError("XML declares entities")


def parse(xml: bytes) -> Instrument:
    if b"<!entity" in xml.lower():
        raise ValueError("XML declares entities")
    # The byte check misses other encodings such as UTF-16, so expat reads it once first
    # and stops at any entity declaration.
    check = expat.ParserCreate()
    check.EntityDeclHandler = _refuse_entities
    try:
        check.Parse(xml, True)
    except expat.ExpatError:
        raise ValueError("XML could not be read") from None
    root = ET.fromstring(xml)
    letter = "s" if root.tag == "act" else "r"
    inst = Instrument(title=_text(root.find("cover/title")), as_at=root.get("date.as.at", ""))
    used: dict = {}

    def add(label, heading, part, stem, ref, lines):
        n = used[stem] = used.get(stem, 0) + 1
        file = f"{stem}.md" if n == 1 else f"{stem}-{n}.md"
        inst.sections.append(Section(label, heading, part, file, _markdown(lines), ref))

    def walk(e, path):
        for k in e:
            if k.tag == "prov":
                label = _text(k.find("label"))
                body = _render_children(k, 0, skip=(k.find("label"), k.find("heading")))
                add(label, _text(k.find("heading")), " > ".join(path),
                    "section-" + _slug(label), f"{letter} {label}", body)
            elif k.tag == "schedule":
                number = _text(k.find("label"))
                label = f"Schedule {number}".strip()
                body = _render_children(k, 0, skip=(k.find("label"), k.find("heading")))
                add(label, _text(k.find("heading")), "", "schedule-" + _slug(number), label, body)
            elif k.tag in ("part", "subpart"):
                name = _collapse(f"{k.tag.capitalize()} {_text(k.find('label'))} "
                                 f"{_text(k.find('heading'))}")
                walk(k, path + [name])
            elif k.tag not in _SKIP:
                walk(k, path)

    walk(root, [])
    return inst


def words_date(iso: str) -> str:
    try:
        d = datetime.date.fromisoformat(iso[:10])
    except ValueError:
        return iso
    return f"{d.day} {d.strftime('%B')} {d.year}"


def section_header(work_title: str, sec: Section, as_at: str, status: str,
                   source: str, fetched: str) -> str:
    return (
        f"# {work_title}, {sec.ref} {sec.heading}\n"
        f"As at {words_date(as_at)} · {status} · Source: {source} · "
        f"Fetched {words_date(fetched)}\n"
        f"{NOTICE}\n"
    )


def render_full(inst: Instrument, header: str) -> str:
    out = [header]
    part = None
    for sec in inst.sections:
        if sec.part and sec.part != part:
            out.append(f"## {sec.part}\n")
        part = sec.part
        out.append(f"### {sec.ref} {sec.heading}\n\n{sec.markdown}\n")
    return "\n".join(out)
