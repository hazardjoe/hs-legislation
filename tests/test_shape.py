import json
import unittest
from pathlib import Path

from legislation.nz import api, shape

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class VersionsTest(unittest.TestCase):
    def setUp(self):
        self.raw = load("api-versions-act_public_1990_109.json")
        self.shaped = shape.shape_versions("act_public_1990_109", self.raw)

    def test_versions_latest_is_newest(self):
        latest = self.shaped["latest"]
        self.assertEqual(latest["version_id"], self.raw["results"][0]["version_id"])
        self.assertEqual(latest["as_at"], "2022-08-30")
        self.assertTrue(latest["xml"].rstrip("/").endswith(".xml"))
        self.assertEqual(latest["status"], "In force")
        self.assertEqual(self.shaped["title"], "New Zealand Bill of Rights Act 1990")
        self.assertEqual(self.shaped["total_versions"], 4)

    def test_bad_records_dropped(self):
        raw = load("api-versions-act_public_1990_109.json")
        raw["results"][0]["version_id"] = "evil; rm -rf"
        shaped = shape.shape_versions("act_public_1990_109", raw)
        self.assertEqual(shaped["latest"]["version_id"], raw["results"][1]["version_id"])

    def test_bad_work_id_gives_no_latest(self):
        shaped = shape.shape_versions("evil; rm -rf", self.raw)
        self.assertIsNone(shaped["latest"])
        self.assertIsNone(shape.shape_versions("act_public_1990_109\n", self.raw)["latest"])
        raw = load("api-versions-act_public_1990_109.json")
        raw["results"][0]["version_id"] += "\n"
        newest = shape.shape_versions("act_public_1990_109", raw)["latest"]["version_id"]
        self.assertEqual(newest, raw["results"][1]["version_id"])

    def test_offsite_link_blanked(self):
        raw = load("api-versions-act_public_1990_109.json")
        for f in raw["results"][0]["formats"]:
            if f["type"] == "xml":
                f["url"] = "https://example.com/x.xml"
            if f["type"] == "pdf":
                f["url"] = "http://www.legislation.govt.nz/x.pdf"
            if f["type"] == "html":
                f["url"] = "https://legislation.govt.nz.example.com/x"
        latest = shape.shape_versions("act_public_1990_109", raw)["latest"]
        self.assertEqual(latest["xml"], "")
        self.assertEqual(latest["pdf"], "")
        self.assertEqual(latest["html"], "")

    def test_title_cleaned(self):
        raw = load("api-versions-act_public_1990_109.json")
        raw["results"][0]["title"] = "A\x00B\x1b" + "x" * 400
        title = shape.shape_versions("act_public_1990_109", raw)["title"]
        self.assertTrue(title.startswith("AB"))
        self.assertEqual(len(title), 300)

    def test_versions_list(self):
        versions = self.shaped["versions"]
        self.assertEqual([v["version_id"] for v in versions],
                         [r["version_id"] for r in self.raw["results"]])
        self.assertEqual(versions[0], self.shaped["latest"])
        self.assertEqual(versions[-1]["as_at"], "1990-08-28")
        self.assertEqual(set(versions[0]), {"version_id", "as_at", "status", "html", "pdf", "xml"})

    def test_versions_capped_at_20(self):
        raw = load("api-versions-act_public_1990_109.json")
        first = raw["results"][0]
        raw["results"] = [dict(first, version_id=f"act_public_1990_109_en_2000-01-{d:02d}")
                          for d in range(1, 26)]
        self.assertEqual(len(shape.shape_versions("act_public_1990_109", raw)["versions"]), 20)

    def test_unknown_status_passed_through(self):
        raw = load("api-versions-act_public_1990_109.json")
        raw["results"][0]["act_status"] = "partly_in_force"
        self.assertEqual(shape.shape_versions("act_public_1990_109", raw)["latest"]["status"],
                         "Partly in force")
        raw["results"][0]["act_status"] = "<script>"
        self.assertEqual(shape.shape_versions("act_public_1990_109", raw)["latest"]["status"],
                         "Not recorded")


class SearchTest(unittest.TestCase):
    def setUp(self):
        self.raw = load("api-search-health-and-safety.json")
        self.shaped = shape.shape_search(self.raw)

    def test_search_shape(self):
        self.assertEqual(self.shaped["term"], "health and safety")
        self.assertEqual(self.shaped["total"], self.raw["total"])
        self.assertEqual(self.shaped["partial"], self.raw["total"] > 20)
        self.assertEqual(len(self.shaped["results"]), len(self.raw["results"]))
        for r in self.shaped["results"]:
            self.assertRegex(r["work_id"], shape.WORK_RE)
            self.assertTrue(r["title"])

    def test_search_statuses(self):
        by_id = {r["work_id"]: r for r in self.shaped["results"]}
        self.assertEqual(by_id["act_public_2015_70"]["status"], "In force")
        self.assertEqual(by_id["act_public_2026_38"]["status"], "Not yet in force")
        self.assertEqual(by_id["bill_government_2026_244"]["status"][:6], "Bill: ")
        revoked = by_id["secondary-legislation_pco-drafted_2023_173"]
        self.assertEqual(revoked["status"], "Revoked")

    def test_search_latest(self):
        first = self.shaped["results"][0]
        self.assertEqual(first["latest"]["as_at"], "2026-09-23")
        self.assertIs(first["latest"]["is_latest"], True)
        self.assertTrue(first["latest"]["html"].startswith("https://www.legislation.govt.nz/"))

    def test_bad_search_record_dropped(self):
        raw = load("api-search-health-and-safety.json")
        raw["results"][0]["work_id"] = "evil; rm -rf"
        shaped = shape.shape_search(raw)
        self.assertNotIn("evil; rm -rf", [r["work_id"] for r in shaped["results"]])
        self.assertEqual(len(shaped["results"]), len(raw["results"]) - 1)


class AsAtTest(unittest.TestCase):
    def test_as_at_variants(self):
        self.assertEqual(shape.as_at("act_public_2015_70_en_2025-12-31B"), "2025-12-31")
        self.assertEqual(shape.as_at("act_public_2015_70_en_2025-12-31"), "2025-12-31")
        self.assertEqual(
            shape.as_at("secondary-legislation_pco-drafted_~2016_~13_en_2020-01-02"), "2020-01-02"
        )
        self.assertRegex("secondary-legislation_pco-drafted_~2016_~13", shape.WORK_RE)
        self.assertIsNone(shape.as_at("act_public_2015_70_en"))
        self.assertIsNone(shape.as_at("act_public_2015_70_en_2025-13-45"))


class ApiTest(unittest.TestCase):
    def test_get_bytes_refuses_other_hosts(self):
        for url in (
            "https://example.com/x.xml",
            "http://www.legislation.govt.nz/x.xml",
            "https://www.legislation.govt.nz.evil.com/x.xml",
            "https://user@evil.com/www.legislation.govt.nz/x.xml",
        ):
            with self.assertRaises(api.FetchError) as ctx:
                api.get_bytes(url, "secret-key")
            self.assertEqual(ctx.exception.status, 0)
            self.assertNotIn("secret-key", str(ctx.exception))

    def test_paths(self):
        self.assertEqual(
            api.versions_path("act_public_2015_70"), "/works/act_public_2015_70/versions/?sort=desc"
        )
        self.assertEqual(
            api.SEARCH_PATH,
            "/works/?search_term=health%20and%20safety&search_field=title"
            "&sort_by=most_recently_updated&per_page=20",
        )

    def test_versions_path_refuses_bad_id(self):
        with self.assertRaises(ValueError):
            api.versions_path("../../evil")
        with self.assertRaises(ValueError):
            api.versions_path("act_public_2015_70\n")

    def test_fetch_error_message_is_status_only(self):
        self.assertEqual(str(api.FetchError(429)), "HTTP 429")

    def test_redirect_to_other_host_refused(self):
        import urllib.request
        handler = api._SameHostRedirect()
        req = urllib.request.Request(
            "https://www.legislation.govt.nz/act/x.xml", headers={"X-Api-Key": "k"}
        )
        for target in ("https://evil.com/x.xml", "http://www.legislation.govt.nz/x.xml",
                       "https://www.legislation.govt.nz:8443/x.xml"):
            with self.assertRaises(api.FetchError):
                handler.redirect_request(req, None, 302, "Found", {}, target)
        same = handler.redirect_request(
            req, None, 302, "Found", {}, "https://www.legislation.govt.nz/act/y.xml"
        )
        self.assertEqual(same.full_url, "https://www.legislation.govt.nz/act/y.xml")


if __name__ == "__main__":
    unittest.main()
