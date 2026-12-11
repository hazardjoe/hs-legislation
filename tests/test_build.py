import contextlib
import datetime
import io
import json
import tempfile
import unittest
from pathlib import Path

from legislation import build
from legislation.nz import api

FIXTURES = Path(__file__).parent / "fixtures"
VERSIONS = (FIXTURES / "api-versions-act_public_1990_109.json").read_text(encoding="utf-8")
SEARCH = json.loads((FIXTURES / "api-search-health-and-safety.json").read_text(encoding="utf-8"))
XML = (FIXTURES / "act_public_1990_109-2022-08-30.xml").read_bytes()
KEY = "test-key-5f2c9e"
W1, W2 = "act_public_1990_109", "act_public_1990_110"
T1 = datetime.datetime(2026, 12, 13, 6, 0, 0, tzinfo=datetime.timezone.utc)
T2 = T1 + datetime.timedelta(days=7)


def xml_at(as_at, old=b"", new=b""):
    """The fixture XML with its as-at date moved, and optionally one phrase edited."""
    return XML.replace(b'date.as.at="2022-08-30"', b'date.as.at="%s"' % as_at.encode()).replace(old, new)


def versions_for(work_id, newest=None, status=None):
    """The fixture's versions reply, moved to another work ID or with a newer first version."""
    text = VERSIONS.replace("1990_109", work_id[-8:]).replace(
        "1990/109", work_id[-8:].replace("_", "/")
    )
    data = json.loads(text)
    if newest:
        first = data["results"][0]
        first["version_id"] = first["version_id"].replace("2022-08-30", newest)
    if status:
        data["results"][0]["act_status"] = status
    return data


class FakeApi:
    def __init__(self, versions=None, xml=None, fail_json=(), fail_bytes=()):
        self.versions = versions or {W1: versions_for(W1), W2: versions_for(W2)}
        self.xml = xml or {}
        self.fail_json = dict(fail_json)
        self.fail_bytes = dict(fail_bytes)
        self.json_calls = []
        self.bytes_calls = []

    def get_json(self, path, key):
        assert key == KEY
        self.json_calls.append(path)
        for match, status in self.fail_json.items():
            if match in path:
                raise api.FetchError(status)
        if path == api.SEARCH_PATH:
            return SEARCH
        for work_id, data in self.versions.items():
            if path == api.versions_path(work_id):
                return data
        raise api.FetchError(404)

    def get_bytes(self, url, key):
        assert key == KEY
        self.bytes_calls.append(url)
        for match, status in self.fail_bytes.items():
            if match in url:
                raise api.FetchError(status)
        return self.xml.get(url, XML)


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "jurisdictions" / "nz").mkdir(parents=True)
        (self.root / "jurisdictions" / "nz" / "works.json").write_text(json.dumps([
            {"work_id": W1, "title": "Bill of Rights"},
            {"work_id": W2, "title": "Second work"},
        ]))
        self.data = self.root / "data" / "nz"

    def tearDown(self):
        self.tmp.cleanup()

    def run_build(self, fake, now=T1):
        with contextlib.redirect_stdout(io.StringIO()):
            return build.run(self.root, "nz", KEY, get_json=fake.get_json,
                             get_bytes=fake.get_bytes, now=now, sleep=lambda s: None)

    def index(self):
        return json.loads((self.data / "index.json").read_text(encoding="utf-8"))

    def entry(self, work_id):
        return next(i for i in self.index()["works"] if i["work_id"] == work_id)

    def snapshot(self):
        return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def test_first_run_writes_files(self):
        self.assertEqual(self.run_build(FakeApi()), 0)
        idx = self.index()
        self.assertEqual(idx["generated_at"], "2026-12-13T06:00:00Z")
        self.assertEqual(idx["errors"], [])
        self.assertEqual(idx["search"]["total"], SEARCH["total"])
        self.assertIn("Not the official version", idx["notice"])
        e = self.entry(W1)
        self.assertIsNone(e["changes"])
        self.assertIsNone(e["previous_version_id"])
        self.assertEqual(e["latest"]["version_id"], "act_public_1990_109_en_2022-08-30")
        self.assertEqual(len(e["versions"]), 4)
        self.assertEqual(e["files"], {"contents": f"works/{W1}/contents.json",
                                      "full": f"works/{W1}/full.md"})
        work = self.data / "works" / W1
        contents = json.loads((work / "contents.json").read_text(encoding="utf-8"))
        self.assertEqual(contents["version_id"], "act_public_1990_109_en_2022-08-30")
        self.assertEqual(len(contents["sections"]), 31)
        self.assertEqual(len(list(work.glob("*.md"))), 32)
        s3 = (work / "section-3.md").read_text(encoding="utf-8")
        self.assertTrue(s3.startswith("# New Zealand Bill of Rights Act 1990, s 3 Application\n"))
        self.assertIn("Fetched 13 December 2026", s3)
        self.assertTrue((work / "full.md").read_text(encoding="utf-8").startswith(
            "# New Zealand Bill of Rights Act 1990\n"))

    def test_same_version_downloads_nothing(self):
        self.run_build(FakeApi())
        fake = FakeApi()
        before = (self.data / "works" / W1 / "section-3.md").read_bytes()
        self.assertEqual(self.run_build(fake, now=T2), 0)
        self.assertEqual(fake.bytes_calls, [])
        self.assertEqual(self.index()["generated_at"], "2026-12-20T06:00:00Z")
        self.assertEqual((self.data / "works" / W1 / "section-3.md").read_bytes(), before)

    def test_new_version_reports_changes(self):
        self.run_build(FakeApi())
        edited = xml_at("2026-12-01", b"applies only to acts done", b"applies to acts done")
        url = "https://www.legislation.govt.nz/act/public/1990/109/en/latest.xml"
        fake = FakeApi(versions={W1: versions_for(W1, newest="2026-12-01"),
                                 W2: versions_for(W2)}, xml={url: edited})
        self.assertEqual(self.run_build(fake, now=T2), 0)
        e = self.entry(W1)
        self.assertEqual(e["changes"], {"changed": ["3"], "added": [], "removed": []})
        self.assertEqual(e["previous_version_id"], "act_public_1990_109_en_2022-08-30")
        self.assertIn("applies to acts done",
                      (self.data / "works" / W1 / "section-3.md").read_text(encoding="utf-8"))
        # A third run with no new version keeps the changes from the last new version.
        self.run_build(FakeApi(versions={W1: versions_for(W1, newest="2026-12-01"),
                                         W2: versions_for(W2)}, xml={url: edited}))
        self.assertEqual(self.entry(W1)["changes"]["changed"], ["3"])

    def test_one_work_fails_others_update(self):
        self.run_build(FakeApi())
        old_w2 = self.entry(W2)
        w2_files = {p: p.read_bytes() for p in (self.data / "works" / W2).iterdir()}
        url = "https://www.legislation.govt.nz/act/public/1990/109/en/latest.xml"
        fake = FakeApi(versions={W1: versions_for(W1, newest="2026-12-01"),
                                 W2: versions_for(W2)}, fail_json={W2: 429},
                       xml={url: xml_at("2026-12-01")})
        self.assertEqual(self.run_build(fake, now=T2), 1)
        idx = self.index()
        self.assertEqual(idx["errors"], [{"work_id": W2, "error": "HTTP 429"}])
        self.assertEqual(self.entry(W2), old_w2)
        self.assertEqual(self.entry(W1)["latest"]["as_at"], "2026-12-01")
        self.assertEqual({p: p.read_bytes() for p in (self.data / "works" / W2).iterdir()},
                         w2_files)

    def test_failed_download_keeps_files(self):
        self.run_build(FakeApi())
        fake = FakeApi(versions={W1: versions_for(W1, newest="2026-12-01"),
                                 W2: versions_for(W2)}, fail_bytes={"1990/109": 503})
        self.assertEqual(self.run_build(fake, now=T2), 1)
        e = self.entry(W1)
        self.assertEqual(e["latest"]["as_at"], "2022-08-30")
        self.assertEqual(self.index()["errors"], [{"work_id": W1, "error": "HTTP 503"}])

    def test_everything_fails_writes_nothing(self):
        self.run_build(FakeApi())
        before = self.snapshot()
        fake = FakeApi(fail_json={"/works/": 401})
        self.assertEqual(self.run_build(fake, now=T2), 3)
        self.assertEqual(self.snapshot(), before)

    def test_everything_fails_on_first_run_writes_nothing(self):
        self.assertEqual(self.run_build(FakeApi(fail_json={"/works/": 401})), 3)
        self.assertFalse((self.root / "data").exists())

    def test_key_never_written(self):
        self.run_build(FakeApi())
        self.run_build(FakeApi(fail_json={W2: 500}), now=T2)
        for p in self.root.rglob("*"):
            if p.is_file():
                self.assertNotIn(KEY.encode(), p.read_bytes(), p)

    def test_latest_404_falls_back_to_dated(self):
        fake = FakeApi(fail_bytes={"/latest.xml": 404})
        self.assertEqual(self.run_build(fake), 0)
        self.assertIn("https://www.legislation.govt.nz/act/public/1990/109/en/2022-08-30.xml",
                      fake.bytes_calls)
        self.assertEqual(self.entry(W1)["latest"]["version_id"],
                         "act_public_1990_109_en_2022-08-30")
        contents = json.loads((self.data / "works" / W1 / "contents.json").read_text())
        self.assertTrue(contents["source_xml"].endswith("/2022-08-30.xml"))

    def test_html_reply_is_an_error(self):
        page = b"<!DOCTYPE html><html><body>Are you a robot?</body></html>"
        url = "https://www.legislation.govt.nz/act/public/1990/110/en/"
        fake = FakeApi(xml={url + "latest.xml": page, url + "2022-08-30.xml": page})
        self.assertEqual(self.run_build(fake), 1)
        self.assertEqual(self.index()["errors"][0]["work_id"], W2)
        self.assertFalse((self.data / "works" / W2).exists())

    def test_missing_xml_link_is_an_error(self):
        v = versions_for(W2)
        v["results"][0]["formats"] = [f for f in v["results"][0]["formats"] if f["type"] != "xml"]
        fake = FakeApi(versions={W1: versions_for(W1), W2: v})
        self.assertEqual(self.run_build(fake), 1)
        self.assertEqual(self.index()["errors"],
                         [{"work_id": W2, "error": "No XML for this version"}])

    def test_duplicate_labels_reported(self):
        def act(first, as_at="2022-08-30"):
            return (f"<act date.as.at=\"{as_at}\"><cover><title>T</title></cover><body>"
                    f"<prov><label>5</label><heading>A</heading><prov.body><subprov><label/><para><text>{first}</text></para></subprov></prov.body></prov>"
                    "<prov><label>5</label><heading>B</heading><prov.body><subprov><label/><para><text>Second.</text></para></subprov></prov.body></prov>"
                    "</body></act>").encode()
        url = "https://www.legislation.govt.nz/act/public/1990/109/en/latest.xml"
        self.run_build(FakeApi(xml={url: act("First.")}))
        fake = FakeApi(versions={W1: versions_for(W1, newest="2026-12-01"), W2: versions_for(W2)},
                       xml={url: act("First, amended.", "2026-12-01")})
        self.run_build(fake, now=T2)
        self.assertEqual(self.entry(W1)["changes"], {"changed": ["5"], "added": [], "removed": []})

    def test_unexpected_reply_keeps_other_works(self):
        bad = versions_for(W2)
        bad["results"][0]["formats"] = 5
        self.assertEqual(self.run_build(FakeApi(versions={W1: versions_for(W1), W2: bad})), 1)
        self.assertEqual(self.index()["errors"], [{"work_id": W2, "error": "Unexpected error"}])
        self.assertTrue((self.data / "works" / W1 / "section-3.md").exists())

    def test_unexpected_search_reply_keeps_works(self):
        import copy
        bad = copy.deepcopy(SEARCH)
        bad["results"][0]["latest_matching_version"]["formats"] = 5
        fake = FakeApi()
        real = fake.get_json
        fake.get_json = lambda path, key: bad if path == api.SEARCH_PATH else real(path, key)
        self.assertEqual(self.run_build(fake), 1)
        self.assertEqual(self.index()["errors"], [{"work_id": "search", "error": "Unexpected error"}])

    def test_dated_fallback_keeps_version_letter(self):
        base = "https://www.legislation.govt.nz/act/public/1990/109/en/"
        fake = FakeApi(versions={W1: versions_for(W1, newest="2026-12-01B"), W2: versions_for(W2)},
                       fail_bytes={base + "latest.xml": 404},
                       xml={base + "2026-12-01B.xml": xml_at("2026-12-01")})
        self.assertEqual(self.run_build(fake), 0)
        self.assertIn(base + "2026-12-01B.xml", fake.bytes_calls)
        self.assertNotIn(base + "2026-12-01.xml", fake.bytes_calls)

    def test_stale_latest_uses_dated(self):
        self.run_build(FakeApi())
        base = "https://www.legislation.govt.nz/act/public/1990/109/en/"
        fake = FakeApi(versions={W1: versions_for(W1, newest="2026-12-01"), W2: versions_for(W2)},
                       xml={base + "2026-12-01.xml": xml_at("2026-12-01", b"applies only", b"applies")})
        self.assertEqual(self.run_build(fake, now=T2), 0)
        contents = json.loads((self.data / "works" / W1 / "contents.json").read_text())
        self.assertEqual(contents["source_xml"], base + "2026-12-01.xml")
        self.assertEqual(self.entry(W1)["changes"]["changed"], ["3"])

    def test_dated_xml_accepted_whatever_its_date(self):
        base = "https://www.legislation.govt.nz/act/public/1990/109/en/"
        fake = FakeApi(versions={W1: versions_for(W1, newest="2026-12-01"), W2: versions_for(W2)},
                       xml={base + "2026-12-01.xml": xml_at("2026-11-30")})
        self.assertEqual(self.run_build(fake), 0)
        self.assertEqual(self.index()["errors"], [])
        s3 = (self.data / "works" / W1 / "section-3.md").read_text(encoding="utf-8")
        self.assertIn("As at 30 November 2026", s3)
        contents = json.loads((self.data / "works" / W1 / "contents.json").read_text())
        self.assertEqual(contents["as_at"], "2026-11-30")

    def test_dated_server_error_tries_latest(self):
        base = "https://www.legislation.govt.nz/act/public/1990/109/en/"
        fake = FakeApi(versions={W1: versions_for(W1, newest="2026-12-01B"), W2: versions_for(W2)},
                       fail_bytes={"2026-12-01B.xml": 503},
                       xml={base + "latest.xml": xml_at("2026-12-01")})
        self.assertEqual(self.run_build(fake), 0)
        self.assertIn(base + "latest.xml", fake.bytes_calls)

    def test_rate_limit_stops_trying(self):
        fake = FakeApi(versions={W1: versions_for(W1, newest="2026-12-01B"), W2: versions_for(W2)},
                       fail_bytes={"1990/109": 429})
        self.assertEqual(self.run_build(fake), 1)
        self.assertEqual(len([u for u in fake.bytes_calls if "1990/109" in u]), 1)

    def test_lettered_version_tries_dated_first(self):
        base = "https://www.legislation.govt.nz/act/public/1990/109/en/"
        fake = FakeApi(versions={W1: versions_for(W1, newest="2026-12-01B"), W2: versions_for(W2)},
                       xml={base + "2026-12-01B.xml": xml_at("2026-12-01")})
        self.assertEqual(self.run_build(fake), 0)
        w1_calls = [u for u in fake.bytes_calls if "1990/109" in u]
        self.assertEqual(w1_calls, [base + "2026-12-01B.xml"])

    def test_status_change_rewrites_headers(self):
        self.run_build(FakeApi())
        fake = FakeApi(versions={W1: versions_for(W1, status="repealed"), W2: versions_for(W2)})
        self.assertEqual(self.run_build(fake, now=T2), 0)
        s3 = (self.data / "works" / W1 / "section-3.md").read_text(encoding="utf-8")
        self.assertIn(" · Repealed · ", s3)
        self.assertEqual(fake.bytes_calls, [])
        self.assertIn(" · Repealed · ", (self.data / "works" / W1 / "full.md").read_text())
        self.assertIn("applies only to acts done", s3)
        self.assertIsNone(self.entry(W1)["changes"])
        contents = json.loads((self.data / "works" / W1 / "contents.json").read_text())
        self.assertEqual(contents["status"], "Repealed")

    def test_other_jurisdiction_refused(self):
        with self.assertRaises(ValueError):
            build.run(self.root, "au", KEY, now=T1)


class MainTest(unittest.TestCase):
    def test_bad_jurisdiction_exits_2(self):
        self.assertEqual(build.main(["build", "au"]), 2)

    def test_missing_key_exits_1(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(build.main(["build", "nz"]), 1)


if __name__ == "__main__":
    unittest.main()
