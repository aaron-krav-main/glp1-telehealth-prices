"""python -m unittest discover tests"""
import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build  # noqa: E402

PRICES = json.loads((Path(__file__).resolve().parent.parent / "data/prices.json").read_text())


class BuildTest(unittest.TestCase):
    def test_build_date_alone_changes_no_table(self):
        moved = copy.deepcopy(PRICES)
        moved["generated_on"] = "2026-12-15"
        self.assertEqual(build.tables(PRICES, build.rows(PRICES)), build.tables(moved, build.rows(moved)))
        self.assertEqual(build.comparable(json.dumps(PRICES).encode(), "prices.json"),
                         build.comparable(json.dumps(moved).encode(), "prices.json"))

    def test_gap_label_follows_the_note(self):
        row = {"provider": "Hims", "note": "shown after the medical intake"}
        self.assertEqual(build.gap_label(row), "Shown by Hims only after the medical intake")
        self.assertEqual(build.gap_label({"provider": "Hims", "note": "month-to-month price not published"}),
                         "Not published by Hims")
        self.assertTrue(build.gap_label({"provider": "Hims", "note": "page blocked"}).startswith("No price recorded"))

    def test_missing_compounded_flag_is_unknown(self):
        self.assertEqual(build.compounded_flag({"compounded": None}, None), "unknown")
        self.assertEqual(build.compounded_flag({}, True), "yes")

    def test_cells_are_escaped(self):
        self.assertEqual(build.esc("a|b\nc"), "a\\|b c")


if __name__ == "__main__":
    unittest.main()
