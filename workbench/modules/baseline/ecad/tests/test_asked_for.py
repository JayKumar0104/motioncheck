"""Everything that a project asks for is answered, and at the whole edge of the board: cases in which a check passed because it had not looked (independent review of the repaired rc7). Boards and
enclosures are made here; every expected answer is the difference of two coordinates."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build123d import Box, Compound, Pos, export_step  # noqa: E402
from mcecad import cli  # noqa: E402

BOARD = '''(kicad_pcb (version 20240108) (generator "pcbnew") (general (thickness 1.6))
 (gr_rect (start 0 -10) (end 10 0) (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts")))'''
HEAD = '[inputs]\nboard="b.kicad_pcb"\nenclosure="e.step"\n[registration]\nmethod="explicit"\ntransform={translate=[0,0,0]}\n[checks.perimeter]\nmin_mm=0.25\n'


def box(a, b, name):
    s = Pos(*[(x + y) / 2 for x, y in zip(a, b)]) * Box(*[y - x for x, y in zip(a, b)])
    s.label = name
    return s


class Asked(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        (self.d / "b.kicad_pcb").write_text(BOARD)

    def run_(self, more="", *solids):
        solids = solids or (box((10.3, 2, 1.0), (11, 8, 1.4), "lip"), box((6, 4, 2.5), (8, 6, 4.5), "jack"))
        export_step(Compound(children=list(solids), label="case"), str(self.d / "e.step"))
        (self.d / "p.toml").write_text(HEAD + more + "\n")
        code = cli.main(["check", str(self.d / "p.toml"), "--out", str(self.d / "r.json"), "--quiet"])
        r = json.loads((self.d / "r.json").read_text())
        return code, r, {c["check"]: c["verdict"] for c in r.get("checks", [])}

    def test_the_control(self):
        code, r, _ = self.run_()
        self.assertEqual((code, r["verdict"]), (0, "PASS"))

    def test_a_lip_in_the_outermost_part_of_the_band(self):
        """0.01 mm of a lip beside the board, 0.1 or 0.3 mm away, at either face."""
        for z0, z1 in ((1.59, 2.0), (-0.4, 0.01), (1.581, 2.0), (1.0, 2.0)):
            for gap, want in ((0.1, "FAIL"), (0.3, "PASS")):
                with self.subTest(z=(z0, z1), gap=gap):
                    self.assertEqual(self.run_("", box((10 + gap, 2, z0), (11 + gap, 8, z1), "lip"))[2]["perimeter"], want)

    def test_what_the_board_rests_on_is_not_beside_it(self):
        """A shelf under the edge that is 0.01 mm too high, as an export can have it: the interference check looks at it, and the edge has 0.3 mm to the wall."""
        shelf = box((8, 2, -2), (10.5, 8, 0.01), "shelf")
        wall = box((10.3, 2, 0.5), (11, 8, 3), "wall")
        self.assertEqual(self.run_("", shelf, wall)[2]["perimeter"], "PASS")

    def test_a_thicker_board_comes_beside_more(self):
        """The lip begins 0.15 mm over the board as drawn. With +0.2 mm of thickness it is beside the edge, 0.22 or 0.3 mm away."""
        for gap, want in ((0.22, "INCONCLUSIVE"), (0.3, "PASS")):
            _, r, checks = self.run_("[tolerances]\nboard_thickness_mm=0.2", box((10 + gap, 2, 1.75), (11 + gap, 8, 2.1), "lip"))
            self.assertEqual(checks["perimeter"], want)
            proved = [f["tolerance"]["proved_bound_mm"] for c in r["checks"] for f in c["findings"] if f["id"].startswith("perimeter/") and f.get("tolerance")]
            self.assertTrue(proved)
            self.assertLessEqual(min(proved), gap)

    def test_mounting_and_support_are_answered_without_a_hole(self):
        for more, check, want in (('[checks.mounting]\nscrew_diameter_mm=3\nrequired=["H1"]', "mounting", "INCONCLUSIVE"), ('[checks.mounting]\nscrew_diameter_mm=3\nholes=["H1"]', "mounting", "INCONCLUSIVE"),
                                  ("[checks.support]\nmin_supports=3", "support", "FAIL")):
            code, r, checks = self.run_(more)
            self.assertEqual((checks.get(check), r["verdict"]), (want, want), more)

    def test_names_that_match_nothing(self):
        con = '[[connector]]\nmodule=[{}]\naxis="+x"\nmin_mm=0.05'
        self.assertEqual(self.run_(con.format('"jack"'))[0], 0)
        _, r, checks = self.run_(con.format('"jack","absent"'))
        self.assertEqual((checks["connector_access"], r["verdict"]), ("INCONCLUSIVE",) * 2)
        for more in ('[components.GHOST]\nenvelope=[{kind="box",min=[0,0,0],max=[9,9,9]}]', '[states.open]\nabsent=["absent_lid"]\n[checks.components]\nstate="open"\n[checks.board_interference]\nstate="open"'):
            _, r, _ = self.run_(more)
            self.assertEqual((r["verdict"], r["blocked"]["code"]), ("INCONCLUSIVE", "unknown_name"), more)

    def test_a_name_is_no_number(self):
        """States may be called after an angle or a size."""
        for name in ("cover_90_deg", "lid_s", "gap_2_mm"):
            code, r, _ = self.run_(f'[states.{name}]\nabsent=["lip"]\n[checks.board_interference]\nstate="{name}"')
            self.assertEqual((code, r["status"], r["verdict"]), (0, "ok", "PASS"), name)

    def test_a_module_has_no_footprint_to_turn_with(self):
        code, r, _ = self.run_('[[connector]]\nmodule=["jack"]\naxis="fp:+x"')
        self.assertEqual((code, r["setup_error"]["code"]), (3, "bad_axis"))


if __name__ == "__main__":
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    unittest.main()
