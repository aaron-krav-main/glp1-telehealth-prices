"""python -m unittest discover tests  (self-contained: the bot rewrites data/)"""
import copy
import datetime as dt
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build  # noqa: E402

BUILT = "2026-12-14"


def fixture(checked=("2026-12-10", "2026-12-12")):
    return {
        "generated_on": BUILT,
        "latest_check": max(checked),
        "providers": [
            {"name": f"P{i}", "review_url": f"https://priceandsource.com/glp-1/p{i}-review/",
             "real_monthly": [{"product": "zepbound", "compounded": False, "usd": 400 + i, "dose": "15 mg",
                               "plan": "monthly", "checked_at": d}]}
            for i, d in enumerate(checked)
        ],
    }


def day(s, n):
    return (dt.date.fromisoformat(s) + dt.timedelta(days=n)).isoformat()


class BuildTest(unittest.TestCase):
    def test_build_date_alone_changes_nothing(self):
        p = fixture()
        moved = copy.deepcopy(p)
        moved["generated_on"] = day(BUILT, 1)
        self.assertEqual(build.tables(p, build.rows(p)), build.tables(moved, build.rows(moved)))
        self.assertEqual(build.comparable(json.dumps(p).encode(), "prices.json"),
                         build.comparable(json.dumps(moved).encode(), "prices.json"))

    def test_a_price_crossing_21_days_changes_the_table(self):
        p = fixture(checked=(day(BUILT, -21), "2026-12-12"))
        moved = copy.deepcopy(p)
        moved["generated_on"] = day(BUILT, 1)
        self.assertNotEqual(build.tables(p, build.rows(p)), build.tables(moved, build.rows(moved)))

    def test_gap_label_only_for_known_notes(self):
        self.assertEqual(build.gap_label({"provider": "Hims", "note": "month-to-month price not published"}),
                         "Not published by Hims")
        self.assertEqual(build.gap_label({"provider": "Hims", "note": "shown only after the medical intake"}),
                         "Shown by Hims only after the medical intake")
        self.assertTrue(build.gap_label({"provider": "Hims", "note": "not published until after intake"})
                        .startswith("No price recorded"))

    def test_unknown_plan_stops_the_run(self):
        p = fixture()
        p["providers"][0]["real_monthly"][0]["plan"] = "month-to-month"
        with self.assertRaises(SystemExit):
            build.rows(p)

    def test_missing_compounded_flag_is_unknown(self):
        self.assertEqual(build.compounded_flag({"compounded": None}, None), "unknown")
        self.assertEqual(build.compounded_flag({}, True), "yes")

    def test_cells_are_escaped(self):
        self.assertEqual(build.esc("a|b\nc"), "a\\|b c")

    def test_other_topics_of_the_site_stay_out(self):
        p = fixture()
        p["providers"][0]["id"], p["providers"][1]["id"] = "p0", "p1"
        p["notes"] = ['"real_monthly": a month.', '"kit_price": a set paid once.', "Not medical advice."]
        p["prices"] = {
            "real:1": {"usd": 400, "kind": "real_monthly", "provider": "p0"},
            "real:2": {"usd": 401, "kind": "real_monthly", "provider": "p1"},
            "kit:1": {"usd": 470, "kind": "kit_price", "provider": "a-veneers-store"},
        }
        kept = json.loads(build.glp1_only(json.dumps(p).encode()))
        self.assertEqual(list(kept["prices"]), ["real:1", "real:2"])
        self.assertEqual(kept["notes"], ['"real_monthly": a month.', "Not medical advice."])
        self.assertEqual(kept["providers"], p["providers"])

    def test_a_feed_with_glp1_only_is_kept_byte_for_byte(self):
        p = fixture()
        p["providers"][0]["id"], p["providers"][1]["id"] = "p0", "p1"
        p["notes"], p["prices"] = ["n\u00e9"], {"real:1": {"usd": 400, "kind": "real_monthly", "provider": "p0"}}
        raw = (json.dumps(p, ensure_ascii=False, indent=2) + "\n").encode()
        self.assertEqual(build.glp1_only(raw), raw)


if __name__ == "__main__":
    unittest.main()
