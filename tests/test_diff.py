import unittest

from legislation import diff


class CompareTest(unittest.TestCase):
    def test_first_load_is_none(self):
        self.assertIsNone(diff.compare(None, {"1": "a"}))

    def test_changed_added_removed(self):
        old = {"1": "one", "2": "two", "3": "three", "4": "four"}
        new = {"1": "one", "3": "three, amended", "2": "two changed", "5": "five", "4A": "new"}
        self.assertEqual(
            diff.compare(old, new),
            {"changed": ["3", "2"], "added": ["5", "4A"], "removed": ["4"]},
        )

    def test_nothing_changed(self):
        same = {"1": "one"}
        self.assertEqual(diff.compare(same, dict(same)), {"changed": [], "added": [], "removed": []})

    def test_whitespace_only_is_not_a_change(self):
        old = {"1": "This Act\n  (a) applies"}
        new = {"1": "This  Act (a)\napplies "}
        self.assertEqual(diff.compare(old, new)["changed"], [])


if __name__ == "__main__":
    unittest.main()
