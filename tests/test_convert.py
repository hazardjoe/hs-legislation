import re
import unittest
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from legislation.nz import convert

FIXTURE = Path(__file__).parent / "fixtures" / "act_public_1990_109-2022-08-30.xml"

SMALL = b"""<?xml version="1.0" encoding="UTF-8"?>
<regulation date.as.at="2024-05-01">
  <cover><title>Example Regulations 2016</title></cover>
  <body>
    <part><label>1</label><heading>Preliminary</heading>
      <subpart><label>2</label><heading>Duties</heading>
        <prov><label>36A</label><heading>First</heading><prov.body><subprov><label>1</label>
          <para><text>A <emphasis>person</emphasis> must comply with <citation><extref href="X">section 2</extref> of the Act</citation>.</text></para>
        </subprov></prov.body></prov>
      </subpart>
      <prov><label>6AA</label><heading>Second</heading><prov.body><subprov><label/>
        <para><text>Text of 6AA.</text></para></subprov></prov.body></prov>
      <prov><label>36A</label><heading>Duplicate</heading><prov.body><subprov><label/>
        <para><text>Another 36A.</text></para></subprov></prov.body></prov>
      <prov><label>7</label><heading>Gone</heading><prov.body><subprov><label/>
        <para><text>[Repealed]</text></para></subprov></prov.body>
        <notes><history><history-note>Regulation 7: repealed, on 1 May 2024.</history-note></history></notes></prov>
    </part>
  </body>
  <schedule.group>
    <schedule><label>1</label><heading>Forms</heading>
      <schedule.provisions><prov><label>1</label><heading>Form A</heading><prov.body><subprov><label/>
        <para><text>Use form A.</text></para></subprov></prov.body></prov></schedule.provisions>
      <table><tgroup><tbody><row><entry>Item</entry><entry>Fee</entry></row></tbody></tgroup></table>
    </schedule>
  </schedule.group>
</regulation>
"""


def words(text):
    return Counter(re.findall(r"[0-9a-z]+", text.lower()))


class FixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = FIXTURE.read_bytes()
        cls.inst = convert.parse(cls.raw)

    def test_instrument(self):
        self.assertEqual(self.inst.title, "New Zealand Bill of Rights Act 1990")
        self.assertEqual(self.inst.as_at, "2022-08-30")

    def test_section_count(self):
        self.assertEqual(len(self.inst.sections), 31)

    def test_section_3(self):
        s3 = next(s for s in self.inst.sections if s.label == "3")
        self.assertEqual(s3.heading, "Application")
        self.assertEqual(s3.file, "section-3.md")
        self.assertEqual(s3.ref, "s 3")
        self.assertEqual(s3.part, "Part 1 General provisions")
        self.assertIn("\n  (a) by the legislative, executive, or judicial branches", s3.markdown)
        self.assertTrue(s3.markdown.startswith("This Bill of Rights applies only to acts done"))
        self.assertNotIn("()", s3.markdown)

    def test_amendment_notes(self):
        s7a = next(s for s in self.inst.sections if s.label == "7A")
        last = s7a.markdown.splitlines()[-1]
        self.assertTrue(last.startswith("Amendment notes: Section 7A: inserted, on 30 August 2022"))

    def test_no_words_lost(self):
        root = ET.fromstring(self.raw)
        # Block elements sit next to each other with no space between them in the XML.
        for el in root.iter():
            if el.tag in ("label", "text", "para", "entry", "history-note"):
                el.text = " " + (el.text or "")
                el.tail = " " + (el.tail or "")
        provs = {}
        for p in root.iter("prov"):
            provs.setdefault(p.findtext("label").strip(), p)
        for sec in self.inst.sections:
            prov = provs[sec.label]
            xml_text = " ".join(
                "".join(k.itertext()) for k in prov if k.tag not in ("label", "heading")
            )
            expected = words(xml_text)
            if prov.find("notes") is not None:
                expected += words("Amendment notes")
            self.assertEqual(words(sec.markdown), expected, sec.label)

    def test_entity_rejected(self):
        bad = b'<?xml version="1.0"?><!DOCTYPE act [<!ENTITY x "y">]><act>&x;</act>'
        with self.assertRaises(ValueError):
            convert.parse(bad)
        utf16 = ('<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE act [<!ENTITY x "y">]>'
                 '<act>&x;</act>').encode("utf-16")
        with self.assertRaises(ValueError):
            convert.parse(utf16)

    def test_header_and_full(self):
        s3 = next(s for s in self.inst.sections if s.label == "3")
        header = convert.section_header(
            self.inst.title, s3, "2022-08-30", "In force",
            "https://www.legislation.govt.nz/act/public/1990/109/en/2022-08-30/", "2026-12-13",
        )
        self.assertEqual(header.splitlines(), [
            "# New Zealand Bill of Rights Act 1990, s 3 Application",
            "As at 30 August 2022 · In force · Source: "
            "https://www.legislation.govt.nz/act/public/1990/109/en/2022-08-30/ · "
            "Fetched 13 December 2026",
            "Copy of public NZ legislation from the NZ Legislation API. "
            "Not the official version: check legislation.govt.nz.",
        ])
        full = convert.render_full(self.inst, "# Header\n")
        self.assertTrue(full.startswith("# Header\n"))
        self.assertLess(full.index("### s 3 Application"), full.index("### s 4 "))
        for sec in self.inst.sections:
            self.assertIn(sec.markdown, full)


class SmallTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inst = convert.parse(SMALL)
        cls.by_file = {s.file: s for s in cls.inst.sections}

    def test_odd_labels(self):
        self.assertEqual(
            [s.file for s in self.inst.sections],
            ["section-36a.md", "section-6aa.md", "section-36a-2.md", "section-7.md", "schedule-1.md"],
        )
        self.assertEqual(self.by_file["section-36a.md"].ref, "r 36A")
        self.assertEqual(self.by_file["section-36a.md"].part, "Part 1 Preliminary > Subpart 2 Duties")
        self.assertEqual(self.by_file["section-6aa.md"].part, "Part 1 Preliminary")

    def test_inline_markup_kept(self):
        self.assertEqual(
            self.by_file["section-36a.md"].markdown,
            "(1) A person must comply with section 2 of the Act.",
        )

    def test_repealed_kept(self):
        md = self.by_file["section-7.md"].markdown
        self.assertTrue(md.startswith("[Repealed]"))
        self.assertIn("Amendment notes: Regulation 7: repealed, on 1 May 2024.", md)

    def test_schedule(self):
        sch = self.by_file["schedule-1.md"]
        self.assertEqual(sch.label, "Schedule 1")
        self.assertEqual(sch.ref, "Schedule 1")
        self.assertEqual(sch.heading, "Forms")
        self.assertIn("1 Form A", sch.markdown)
        self.assertIn("Use form A.", sch.markdown)
        self.assertIn("Item | Fee", sch.markdown)


    def test_schedule_inside_end(self):
        xml = (b'<act date.as.at="2024-01-01"><cover><title>T</title></cover><body>'
               b'<prov><label>1</label><heading>H</heading><prov.body><subprov><label/><para><text>x</text></para></subprov></prov.body></prov>'
               b'</body><end><schedule.group><schedule><label>2</label><heading>S</heading>'
               b'<para><text>Schedule text.</text></para></schedule></schedule.group></end></act>')
        files = [s.file for s in convert.parse(xml).sections]
        self.assertEqual(files, ["section-1.md", "schedule-2.md"])


if __name__ == "__main__":
    unittest.main()
