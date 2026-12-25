"""Phase-3 projects (phase3/SPEC.md sections 1-3, 6-7): loading, part resolution, the three
requirement kinds in one project, items and margins, setup errors, the CLI. Synthetic fixtures only
(tests/usb_fixtures and tests/fixtures/pcbfit)."""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests", "usb_fixtures"))

from make_usb_case import make_case  # noqa: E402
from motioncheck.errors import SetupError  # noqa: E402
from motioncheck.project import load_project, run_project  # noqa: E402

PCB = os.path.join(ROOT, "tests", "fixtures", "pcbfit", "nominal.step")

BASE = """
[project]
name = "test project"
units = "mm"

[inputs]
enclosure = "enclosure.step"
plug = "plug.step"
pcb = "{pcb}"

[parts]
plug = {{ input = "plug", select = "usb_plug" }}
boot = {{ input = "plug", select = "usb_plug/boot" }}
receptacle = {{ input = "enclosure", select = "usb_receptacle" }}
wall = {{ input = "enclosure", select = "enclosure_wall" }}
board = {{ input = "pcb", select = "pcb" }}
base = {{ input = "pcb", select = "enclosure_base", many = true }}

[[requirement]]
id = "usb"
kind = "usb_mating"
plug = "plug"
receptacle = "receptacle"
direction = [0, 1, 0]
start_mm = -30.0
seated_at_mm = 0.0
min_clearance_mm = 0.25
obstacles = ["wall", "receptacle"]
basis = "test threshold"

[[requirement]]
id = "mounts"
kind = "pcb_mounting"
board = "board"
mounts = "base"
hole_diameter_range_mm = [2.4, 6.0]
expected_holes = 4
screw_diameter_mm = 3.0
min_radial_clearance_mm = 0.05
max_offset_mm = 0.25
max_angle_deg = 0.5
max_seating_gap_mm = 0.1

[[requirement]]
id = "rec_wall"
kind = "clearance"
parts = "receptacle"
against = "wall"
min_clearance_mm = {rec_wall_min}
"""

_DIR = None


def setUpModule():
    global _DIR
    _DIR = tempfile.mkdtemp(prefix="mc-project-")
    make_case(_DIR)


def write(name, text):
    p = os.path.join(_DIR, name)
    with open(p, "w") as fh:
        fh.write(textwrap.dedent(text))
    return p


def project(extra="", rec_wall_min=0.5, name="p.toml"):
    return write(name, BASE.format(pcb=PCB, rec_wall_min=rec_wall_min) + extra)


def quiet(_):
    pass


class LoadErrors(unittest.TestCase):
    def code(self, text):
        p = write("bad.toml", text)
        with self.assertRaises(SetupError) as cm:
            load_project(p)
        return cm.exception.reason_code

    def test_units_must_be_mm(self):
        self.assertEqual(self.code(BASE.format(pcb=PCB, rec_wall_min=0.5).replace('units = "mm"', 'units = "in"')),
                         "units_not_mm")

    def test_unknown_key(self):
        self.assertEqual(self.code(BASE.format(pcb=PCB, rec_wall_min=0.5).replace(
            "min_clearance_mm = 0.5", "min_clearance = 0.5")), "unknown_key")

    def test_unknown_part(self):
        self.assertEqual(self.code(BASE.format(pcb=PCB, rec_wall_min=0.5).replace(
            'against = "wall"', 'against = "lid"')), "unknown_part")

    def test_duplicate_id(self):
        self.assertEqual(self.code(BASE.format(pcb=PCB, rec_wall_min=0.5).replace('id = "mounts"', 'id = "usb"')),
                         "duplicate_id")

    def test_input_missing(self):
        self.assertEqual(self.code(BASE.format(pcb=PCB, rec_wall_min=0.5).replace("plug.step", "nope.step")),
                         "input_missing")

    def test_usb_start_missing(self):
        self.assertEqual(self.code(BASE.format(pcb=PCB, rec_wall_min=0.5).replace("start_mm = -30.0\n", "")),
                         "usb_start_missing")

    def test_bad_range(self):
        self.assertEqual(self.code(BASE.format(pcb=PCB, rec_wall_min=0.5) + textwrap.dedent("""
            [[tolerance]]
            id = "t"
            kind = "placement"
            parts = ["wall"]
            x_mm = [0.3, -0.3]
            """)), "bad_range")

    def test_position_needs_pcb_requirement(self):
        self.assertEqual(self.code(BASE.format(pcb=PCB, rec_wall_min=0.5) + textwrap.dedent("""
            [[tolerance]]
            id = "t"
            kind = "position"
            of = "mounts"
            zone_diameter_mm = 0.1
            applies_to = ["usb"]
            """)), "tolerance_kind_mismatch")

    def test_input_override_unknown_role(self):
        p = project()
        with self.assertRaises(SetupError) as cm:
            load_project(p, {"lid": "x.step"})
        self.assertEqual(cm.exception.reason_code, "input_missing")


class Run(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = run_project(load_project(project()), progress=quiet, no_tolerance=True)
        cls.req = {r["id"]: r for r in cls.res["requirements"]}

    def test_shape(self):
        r = self.res
        self.assertEqual(r["kind"], "motioncheck.project_result")
        self.assertEqual([i["role"] for i in r["inputs"]], ["enclosure", "plug", "pcb"])
        self.assertEqual([i["slot"] for i in r["inputs"]], [1, 2, 3])
        self.assertEqual(r["verdict"], {"nominal": "PASS", "tolerance": None, "overall": "PASS"})
        self.assertTrue(all(p["status"] == "matched" for p in r["parts"]))
        for q in r["requirements"]:
            self.assertEqual(len(q["definition_sha256"]), 64)

    def test_usb_items_and_margin(self):
        q = self.req["usb"]
        self.assertEqual(q["verdict"], "PASS")
        it = {i["key"]: i for i in q["items"]}
        shell = it["@2:usb_plug/shell | @1:usb_receptacle"]
        self.assertEqual(shell["kind"], "mating_pair")
        self.assertAlmostEqual(shell["margin_mm"], 0.05, places=4)
        boot = it["@2:usb_plug/boot | @1:enclosure_wall"]
        self.assertEqual(boot["kind"], "pair")
        self.assertAlmostEqual(boot["value_mm"], 0.5, places=4)
        self.assertAlmostEqual(boot["margin_mm"], 0.25, places=4)
        self.assertLessEqual(boot["margin_proved_mm"], boot["margin_mm"])
        self.assertEqual(boot["where"]["plane"][:1], "Y")
        self.assertAlmostEqual(q["margin"]["margin_mm"], 0.05, places=4)
        self.assertEqual(q["margin"]["item"], "@2:usb_plug/shell | @1:usb_receptacle")
        self.assertEqual(q["result"]["mode"], "usb")            # the phase-2 engine result, unchanged

    def test_holes(self):
        q = self.req["mounts"]
        self.assertEqual(q["verdict"], "PASS")
        self.assertEqual(len(q["items"]), 4)
        for it in q["items"]:
            self.assertTrue(it["key"].startswith("hole:"))
            self.assertAlmostEqual(it["margin_mm"], 0.05, places=4)
        h = q["result"]["holes"][0]
        self.assertIn("offset_vector_far_xyz", h)

    def test_static(self):
        q = self.req["rec_wall"]
        self.assertEqual(q["verdict"], "PASS")
        self.assertEqual(q["result"]["kind"], "static_clearance")
        (it,) = q["items"]
        self.assertAlmostEqual(it["margin_mm"], it["value_mm"] - 0.5, places=6)
        self.assertEqual(it["margin_proved_mm"], it["margin_mm"])


class StaticFail(unittest.TestCase):
    def test_below_minimum_has_correction(self):
        res = run_project(load_project(project(rec_wall_min=3.0, name="sf.toml")), progress=quiet, no_tolerance=True)
        q = next(r for r in res["requirements"] if r["id"] == "rec_wall")
        self.assertEqual(q["verdict"], "FAIL")
        self.assertEqual(q["reasons"][0]["code"], "below_minimum")
        (it,) = q["items"]
        self.assertLess(it["margin_mm"], 0)
        self.assertIn("at least", it["correction"])
        self.assertEqual(res["verdict"]["overall"], "FAIL")


class Parts(unittest.TestCase):
    def test_missing_part_blocks_only_its_requirements(self):
        p = write("miss.toml", BASE.format(pcb=PCB, rec_wall_min=0.5).replace(
            'select = "enclosure_wall"', 'select = "enclosure_wall_v2"'))
        res = run_project(load_project(p), progress=quiet, no_tolerance=True)
        part = next(x for x in res["parts"] if x["alias"] == "wall")
        self.assertEqual(part["status"], "missing")
        q = {r["id"]: r for r in res["requirements"]}
        self.assertEqual(q["usb"]["verdict"], "INCONCLUSIVE")
        self.assertEqual(q["usb"]["reasons"][0]["code"], "part_missing")
        self.assertIsNone(q["usb"]["result"])
        self.assertEqual(q["mounts"]["verdict"], "PASS")          # does not use the wall
        self.assertEqual(res["verdict"]["overall"], "INCONCLUSIVE")

    def test_plug_without_receptacle(self):
        p = project(textwrap.dedent("""
            [[tolerance]]
            id = "plug_only"
            kind = "placement"
            parts = ["plug"]
            x_mm = 0.1
            """), name="pwr.toml")
        res = run_project(load_project(p), progress=quiet)
        self.assertEqual(res["verdict"]["overall"], "INCONCLUSIVE")
        self.assertEqual(res["reasons"][0]["code"], "tolerance_plug_without_receptacle")


class Cli(unittest.TestCase):
    def test_check_writes_json_and_exit_code(self):
        p = project(name="cli.toml")
        out = os.path.join(_DIR, "cli.json")
        r = subprocess.run([sys.executable, "-m", "motioncheck", "project", "check", p, "--out", out,
                            "--no-tolerance", "--brief"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(out) as fh:
            self.assertEqual(json.load(fh)["verdict"]["overall"], "PASS")

    def test_setup_error_exit_3_with_json(self):
        p = write("cli_bad.toml", BASE.format(pcb=PCB, rec_wall_min=0.5).replace('units = "mm"', 'units = "m"'))
        out = os.path.join(_DIR, "cli_bad.json")
        r = subprocess.run([sys.executable, "-m", "motioncheck", "project", "check", p, "--out", out],
                           cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        with open(out) as fh:
            self.assertEqual(json.load(fh)["reasons"][0]["code"], "units_not_mm")


if __name__ == "__main__":
    unittest.main()
