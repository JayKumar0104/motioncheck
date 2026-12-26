"""The findings of the outside review of the lowering, the claim and the overlap sentence: each with its case, real designs where one is needed."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from motioncheck import enough, project, scope, words
from workbench.tests.test_known_issues import GAP, PLAY, Scene
from workbench.tests.test_phase17_prove import box

HERE = Path(__file__).parent


class Lowered(Scene):
    """`qualify` as the bare command line uses it."""

    def setUp(self):
        super().setUp()
        old = words._watching, dict(words._solids), dict(words._typed)
        words._watching = True
        words._solids.clear()
        words._typed.clear()

        def back():
            words._watching = old[0]
            for now, was in ((words._solids, old[1]), (words._typed, old[2])):
                now.clear()
                now.update(was)
        self.addCleanup(back)

    def curved(self, r, *names):
        for i in r["inputs"]:
            words._solids[i["sha256"]] = {n: n in names for n in ("p", "v", "w")}
        return r

    def test_1_a_part_verdict_that_passed(self):
        """0.32 - 0.3 = +0.02 as drawn; the part may stand 0.05 nearer: -0.03, a FAIL. The drawing's PASS rests on a curved part: the head names no PASS that is not the checker's word."""
        r = self.curved(self.result({"p": box(0, 0, 0, 9, 9, 5), "w": box(0, 0, 5.32, 9, 9, 5)}, GAP.format('"w"', 0.3) + PLAY.format("w", "z_mm", 0.05)), "w")
        self.assertEqual((r["verdict"]["nominal"], r["verdict"]["overall"]), ("PASS", "FAIL"))
        words.qualify(r)
        self.assertEqual((r["verdict"]["nominal"], r["verdict"]["overall"], r["verdict"]["checker_nominal"]), ("INCONCLUSIVE", "FAIL", "PASS"))
        for x in (r["summary"]["headline"], r["summary"]["lines"][0]):
            self.assertIn("nominal INCONCLUSIVE", x)
            self.assertFalse(words.promises(x), x)

    def test_1_a_check_that_had_no_answer(self):
        """The same with a tolerance half that the checker left open: the check was INCONCLUSIVE already, and its drawn half still said PASS and proven."""
        r = self.curved(self.result({"p": box(0, 0, 0, 9, 9, 5), "w": box(0, 0, 5.32, 9, 9, 5)}, GAP.format('"w"', 0.3) + PLAY.format("w", "z_mm", 0.01)), "w")
        q = r["requirements"][0]
        q["tolerance"]["verdict"] = q["overall"] = r["verdict"]["tolerance"] = r["verdict"]["overall"] = "INCONCLUSIVE"
        r["summary"]["headline"] = r["summary"]["lines"][0] = "p: INCONCLUSIVE (nominal PASS, within tolerance INCONCLUSIVE)"
        self.assertTrue(any(words.promises(x) for x in r["summary"]["lines"]))
        words.qualify(r)
        self.assertEqual([x for x in r["summary"]["lines"] + q["summary"]["lines"] if words.promises(x)], [])
        self.assertEqual([x["id"] for x in r["not_proven"]["checks"]], ["gap"])

    def test_2_progress(self):
        words._solids.update({"a": {"Body": True, "ring": True}, "b": {"Body": False, "plate": False, "block": False}})
        seen = []
        say = words.progress(seen.append)
        for x in ("    @1:Body vs @2:Body: PASS, 1.0 mm", "    lift_off: clear segment plate vs block: PASS, proven >= 0.5 mm", "    lift_off: near-seat [0, 1]: PASS, proven >= 0.5 mm"):
            say(x)
        self.assertNotIn("PASS", seen[0])                                       # a flat part of the same name in another file hides no curved one
        self.assertEqual(seen[1], "    lift_off: clear segment plate vs block: PASS, proven >= 0.5 mm")
        self.assertNotRegex(seen[2], "PASS|proven")                           # nobody knows whose line it is: neither a PASS nor a doubt is said
        self.assertIn("follows below", seen[2])

    def test_4_a_file_that_an_earlier_version_lowered(self):
        r = self.curved(self.result({"p": box(0, 0, 0, 9, 9, 5), "w": box(0, 0, 6, 9, 9, 5)}, GAP.format('"w"', 0.3)), "w")
        line = next(x for x in r["requirements"][0]["summary"]["lines"] if "proven >=" in x)
        r["not_proven"] = {"why": "x", "checks": [{"id": "gap", "verdict": "INCONCLUSIVE", "checker_verdict": "PASS", "parts": ["w"]}]}
        for d in (r["requirements"][0], r["verdict"]):
            d.update(overall="INCONCLUSIVE")
        words._solids.clear()                                                      # (its STEP files need not be there any more)
        words.qualify(r)
        self.assertNotIn(line, r["requirements"][0]["summary"]["lines"])
        self.assertEqual([x for x in r["summary"]["lines"][1:] if words.promises(x) and "gap (" not in x], [])

    def test_5_the_same_name_in_a_procedure(self):
        lines = ["procedure svc: PASS", "  gap (clearance, state closed): PASS", "    limiting: a / b: margin +0.7 mm; proven >= +0.7 mm"]
        for low, stays in (({"gap"}, True), ({"svc/gap"}, False)):
            sm = {"lines": list(lines)}
            words._their_lines(sm, low, "svc")
            self.assertEqual(sm["lines"] == lines, stays, low)

    def test_6_small_words(self):
        self.assertFalse(words.promises("it must pass the boss"))
        reason = "guaranteed by the vendor, must PASS the drop test"
        r = self.curved(self.result({"p": box(0, 0, 0, 9, 9, 5), "w": box(0, 0, 6, 9, 9, 5)}, GAP.format('"w"', 0.3).replace('"own"', f'"{reason}"')), "w")
        q = r["requirements"][0]
        q["summary"]["lines"].append(f"requirement 0.3 mm: {reason}")
        words.qualify(r)
        self.assertEqual(q["summary"]["lines"][-1], f"requirement 0.3 mm: {reason}")
        self.assertIn(f"basis: {reason}", [x.strip() for x in r["summary"]["lines"]])

    def test_6_what_is_named_is_there(self):
        """A sentence that says "stands beside this, under the name checker_X": there is a checker_X, with the checker's own words."""
        odd = "all of it is PASS here"
        x = {"notes": [odd, "fine"], "n": odd}
        words._last_words(x, lambda _x: True)
        sm = {"lines": ["gap (clearance): PASS", "  " + odd]}
        words._their_lines(sm, {"gap"})
        for d in (x, sm):
            for v in [y for v in d.values() for y in (v if isinstance(v, list) else [v])]:
                m = re.search(r"under the name (checker_\w+)", v)
                if m:
                    self.assertIn(odd, json.dumps(d[m[1]]))
        self.assertIn("checker_notes", json.dumps(x["notes"]))
        self.assertIn("checker_lines", json.dumps(sm["lines"]))


class Claims(unittest.TestCase):
    def test_3_the_base_is_none_of_the_others(self):
        """What a part lifts from, slides on or turns about touches it: the claim has a clause of its own for it, and never says that it keeps the floor over the whole way."""
        occ = lambda *more: {"record": {"occurrences": [{"role": "moving", "solids": ["@1:lid"]}, {"role": "base", "solids": ["@1:tray"]}, *more]}}  # noqa: E731
        text = ">= 0.3 mm to the base over [1, 6] and to every other present solid over [0, 6]"
        there = ["@1:lid", "@1:tray", "@1:wall", "@1:beam"]
        q = occ({"role": "obstacles", "solids": ["@1:wall"]}, {"role": "exclude", "solids": ["@1:beam"]})
        for s in (scope.of(q, there), scope.view(q, there)):
            self.assertEqual(s["against"], ["@1:tray", "@1:wall"])
            self.assertEqual(scope.claim(text, s), ">= 0.3 mm to the base over [1, 6] and to every other solid that this check was made against (wall; not checked: beam, left out in the check) over [0, 6]")
        alone = scope.claim(text, scope.of(occ({"role": "obstacles", "solids": []}), there))
        self.assertIn("(none but the base; not checked: wall and beam, left out in the check)", alone)


class Overlaps(Scene):
    def test_7_each_check_has_its_own_amount(self):
        """Two cubes 4e-7 apart, 0.4 asked twice, with a band of 0.05 and of 0.005: 0.4 + 0.05 and 0.4 + 0.005 and a hair. The checker's sentence is the same for both."""
        r = self.result({"p": box(0, 0, 0, 3, 3, 3), "w": box(3.0000004, 0, 0, 3, 3, 3)},
                        GAP.format('"w"', 0.4) + "band_mm = 0.05\n" + GAP.format('"w"', 0.4).replace('"gap"', '"two"') + "band_mm = 0.005\n")
        a, b = r["requirements"]
        self.assertEqual(a["items"][0]["correction"], b["items"][0]["correction"])
        whole = enough.told("\n".join(r["summary"]["lines"]), r)
        enough.tell(r)
        self.assertIn("at least 0.451 mm", a["items"][0]["correction"])
        self.assertIn("at least 0.406 mm", b["items"][0]["correction"])
        self.assertNotIn("0.406", whole)                                         # one text for both: what is enough for both
        lines = "\n".join(r["summary"]["lines"])                                  # each check has its own lines there, and in them its own amount (review before publication, 10)
        self.assertEqual([("0.451" in x, "0.406" in x) for x in lines.split("two (clearance)")], [(True, False), (False, True)])

    def test_7_an_overlap_is_not_called_a_touch(self):
        said = "p and w overlap: separate them by the overlap plus 0.4 mm; section near (3.00, 1.50, 1.50)"
        q = lambda i, vol: {"id": i, "kind": "clearance", "items": [{"key": "k", "parts": ["@1:p", "@1:w"], "status": "FAIL", "value_mm": 0.0, "correction": said}],  # noqa: E731
                            "result": {"requirement": {"band_mm": 0.005}, "pairs": [{"a": "@1:p", "b": "@1:w", "min_distance_mm": 0.0, "distance_mm": 0.0, "common_volume_mm3": vol, "overlap_volume_mm3": vol}]}}
        r = {"requirements": [q("touch", 0.0), q("share", 9.0)], "summary": {"lines": ["change: " + said]}}
        one = [enough._overlaps().of(x["result"], ["@1:p", "@1:w"], 0.0) for x in r["requirements"]]
        self.assertEqual(one, [False, True])
        enough.tell(r)
        self.assertIn("touch", r["requirements"][0]["items"][0]["correction"])
        self.assertEqual(r["requirements"][1]["items"][0]["correction"], said)
        self.assertNotIn("0.0001 mm apart: move", r["summary"]["lines"][0])


if __name__ == "__main__":
    unittest.main()
