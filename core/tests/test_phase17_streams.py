"""Phase 17 C2 (review rc1): every place the command line names can be reached.

The checker's progress lines were passed on with its own numbers: the lowest distance with four decimals "at stroke 0.5060",
counted from the start of a stroke that ends at 0.50599951. They are gone; a progress line says which pair was measured and
at how many poses. Every distance is in the result, with its station. Here both streams and the JSON of strokes that end
between the checker's steps, run backwards, start at a fraction, or are shorter than one step are read number by number.

Run with the qualified interpreter: <python> -B -m unittest discover -s tests"""
from __future__ import annotations

import json
import re
import sys
import unittest
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_phase17_contents import CommandLine                                        # noqa: E402  (scene and command line)

NUMBER = r"-?\d+(?:\.\d+)?(?:e-?\d+)?"
# a (x 0..10) against wall (x 40..45): the gap is 30 - s. from, to, floor, exit code, by hand (band 0.005, g 0.001, u 1e-5)
STROKES = {
    "ends between two steps": ("0", "29.50599951", 0.5, 3),                          # 0.49400049 is above the FAIL line 0.494
    "ends between two steps, too close": ("0", "29.50600151", 0.5, 1),
    "backwards": ("-29.50599951", "0", 0.5, 0),                                      # moves away: 30 to 59.5
    "starts at a fraction": ("28.70000031", "29.50599951", 0.5, 3),
    "shorter than a step": ("29.5059991", "29.5059995", 0.5, 3),
    "shorter than a step, too close": ("29.5060013", "29.5060017", 0.5, 1),
}


class Streams(CommandLine):
    test_inventory_names_what_is_missing = test_check_and_replay_refuse = None        # tested there

    def test_every_station_named_is_in_the_stroke(self):
        step = self.file("as it is", "stream.step")
        for n, (name, (start, end, floor, code)) in enumerate(STROKES.items()):
            with self.subTest(name):
                p = self.project(step)
                text = p.read_text().replace("from_mm = 0.0", f"from_mm = {start}").replace("to_mm = 60.0", f"to_mm = {end}")
                p.write_text(text.replace("min_clearance_mm = 0.5", f"min_clearance_mm = {floor}"))
                out = self.d / f"stream{n}.json"
                r = self.run_cli("check", p, "--json", out)
                self.assertEqual(r.returncode, code, r.stdout + r.stderr)
                lo, hi = D(start), D(end)
                self.progress(r.stderr, pair=name != "backwards")                  # its pair is clear by its bounding box
                named = [m for pattern in (rf"\bs = ({NUMBER})", rf"bracket \[({NUMBER}), {NUMBER}\]",
                                           rf"bracket \[{NUMBER}, ({NUMBER})\]", rf"at stroke ({NUMBER})")
                         for m in re.findall(pattern, r.stdout + r.stderr)]
                self.assertTrue(named or name == "backwards", r.stdout)
                self.assertEqual([x for x in named if not lo <= D(x) <= hi], [], r.stdout)
                doc = json.loads(out.read_text())
                stations = list(self.stations({k: v for k, v in doc.items() if k != "checker"}))
                self.assertGreater(len(stations), 0)
                self.assertEqual([x for x in stations if not lo <= D(repr(x)) <= hi], [])

    def progress(self, stderr, pair):
        lines = [x for x in stderr.splitlines() if x.lstrip().startswith("...")]
        self.assertEqual(any(" vs " in x for x in lines), pair, stderr)
        for x in lines:
            self.assertNotRegex(x, r"\bmm\b|lowest|stroke \d")
            if " vs " in x:
                self.assertRegex(x, r"\.\.\. \w+ vs \w+: \(\d+ poses, [\d.]+s\) \(measuring; decisions follow the core rule\)$")

    def stations(self, x, key=""):
        """Every number of the core's own record that is a place on the stroke."""
        if isinstance(x, dict):
            for k, v in x.items():
                yield from self.stations(v, k)
        elif isinstance(x, list):
            for v in x:
                yield from self.stations(v, key)
        elif isinstance(x, float) and re.search(r"(^|_)s_mm$|^s_|bracket|stations", key):
            yield x

    def test_the_filter_knows_every_message_of_the_checker(self):
        """Every text of the checker that states a lowest distance, as it is written there."""
        from mccore.cli import progress_text
        root = Path(__file__).resolve().parent.parent / "vendor" / "motioncheck"
        said = {m for f in root.glob("*.py") for m in re.findall(r'f"(lowest [^"]*)"', f.read_text())}
        self.assertGreater(len(said), 3)
        for t in said:
            line = re.sub(r"\{[^}]*\}", "-0.5060", t)
            for tail in ("(2 poses, 0.018s)", ""):
                self.assertEqual(progress_text(f"  jet vs bar: FAIL, {line} {tail}").split(" (measuring")[0].strip(),
                                 f"jet vs bar: {tail}".strip().rstrip(":"))
        for line in ("PASS, 0.4000 mm", "FAIL, -0.0001 mm", "PASS, no distance", "PASS, lowest >= 1.2 mm", "PASS, 1e-05 mm at 41.17 deg"):
            self.assertNotRegex(progress_text(f"  @1:sled vs @1:slab: {line}"), r"\d+\.\d|mm|deg|no distance|PASS|FAIL")
            self.assertIn("@1:sled vs @1:slab", progress_text(f"  @1:sled vs @1:slab: {line}"))


if __name__ == "__main__":
    unittest.main()
