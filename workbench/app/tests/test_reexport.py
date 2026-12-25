"""Re-export acceptance test (phase4/SPEC.md section 1): motioncheck/reexport.py.

Every STEP file used here is SYNTHETIC. The exports are built at test time, in a temporary folder,
from the box family of tests/fixtures/identity (box_*.step, build123d) and the Fusion-like pair of
tests/fixtures/export (fusion_enclosure[_inch].step): each box export is the
fixture wrapped in one more top-level component (as Fusion does on import, so paths gain the prefix
"Enclosure/") with a header that imitates Autodesk Translation Framework v15.17.0.0. Nothing in
tests/ is written.

Cases: a passing test (same_as, moved, renamed, source round trip and source equivalence); a
converted inch export; and one failure mode per case: wrong exporter, unit mismatch, a solid that
does not round-trip (missing solid; exporter-renamed label), unexpected identity, non-repeatable
result, setup errors.
Run:  bin/py -m unittest tests.test_reexport
"""
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import build123d as bd  # noqa: E402

from motioncheck import reexport  # noqa: E402

IDF = os.path.join(ROOT, "tests", "fixtures", "identity")
EXF = os.path.join(ROOT, "tests", "fixtures", "export")
FUSION = ("FILE_DESCRIPTION(('SYNTHETIC motioncheck fixture - not a vendor export',"
          "'imitates Autodesk Translation Framework v15.17.0.0'),'2;1');\n"
          "FILE_NAME('{name}','2026-12-09T00:00:00',(''),(''),\n"
          "  'ST-DEVELOPER v20.2','Autodesk Translation Framework v15.17.0.0','');")
ONSHAPE = ("FILE_DESCRIPTION(('SYNTHETIC motioncheck fixture - not a vendor export'),'2;1');\n"
           "FILE_NAME('{name}','2026-12-09T00:00:00',(''),(''),\n"
           "  'Onshape','Onshape','');")

PROJECT = """[project]
name = "synthetic box"
units = "mm"

[inputs]
enclosure = "e1.step"

[parts]
liner      = { input = "enclosure", select = "Liner" }
pcb        = { input = "enclosure", select = "PCB" }
receptacle = { input = "enclosure", select = "Receptacle" }
lid        = { input = "enclosure", select = "Lid" }
standoffs  = { input = "enclosure", select = "Standoff", many = true }

[[requirement]]
id = "pcb_to_liner"
kind = "clearance"
parts = "pcb"
against = "liner"
min_clearance_mm = 2.0

[[requirement]]
id = "receptacle_to_lid"
kind = "clearance"
parts = "receptacle"
against = "lid"
min_clearance_mm = 5.0

[[requirement]]
id = "liner_area"
kind = "clearance"
parts = "liner"
against = "*"
min_clearance_mm = 0.5

[[tolerance]]
id = "liner_position"
kind = "placement"
parts = ["liner"]
x_mm = 0.1
"""

INCH_PROJECT = """[project]
name = "Fusion-like enclosure"
units = "mm"

[inputs]
enclosure = "fusion_enclosure_inch.step"

[parts]
receptacle = { input = "enclosure", select = "USB_Receptacle" }
lid        = { input = "enclosure", select = "Lid" }

[[requirement]]
id = "receptacle_to_lid"
kind = "clearance"
parts = "receptacle"
against = "lid"
min_clearance_mm = 5.0
"""

D = None            # temp folder, set in setUpModule


def _walk(n):
    yield n
    for c in getattr(n, "children", ()) or ():
        yield from _walk(c)


def build(name, src, *, header=FUSION, move=None, relabel=None, unit=None):
    """A synthetic re-export of `src`: wrapped in one more component, optionally with one labelled
    node moved or relabelled, a vendor-like header, optionally a different declared length unit."""
    root = bd.import_step(src)
    nodes = list(_walk(root))
    for (label, k), v in (move or {}).items():
        [n for n in nodes if n.label == label][k].move(bd.Location(v))
    for (label, k), new in (relabel or {}).items():
        [n for n in nodes if n.label == label][k].label = new
    top = bd.Compound(children=[root])
    top.label = "Untitled"
    path = os.path.join(D, name)
    bd.export_step(top, path, timestamp="2026-12-09T00:00:00")
    with open(path) as fh:
        text = fh.read()
    text = re.sub(r"FILE_DESCRIPTION\(.*?\);\s*FILE_NAME\(.*?\);", header.format(name=name).replace("\\", "\\\\"),
                  text, count=1, flags=re.S)
    if unit:
        text = text.replace("SI_UNIT(.MILLI.,.METRE.)", f"SI_UNIT(.{unit}.,.METRE.)")
    with open(path, "w") as fh:
        fh.write(text)
    return path


def write_test(name, exports, *, source=None, project="project.toml", exporter="Autodesk Translation Framework"):
    lines = ["[test]", f'name = "{name}"', f'exporter = "{exporter}"', f'project = "{project}"', 'role = "enclosure"']
    if source:
        lines.append(f'source = "{source}"')
    for e in exports:
        lines += ["", "[[export]]", f'id = "{e[0]}"', f'file = "{e[1]}"']
        if len(e) > 2:
            lines.append(e[2])
    path = os.path.join(D, f"{name}.reexport.toml")
    with open(path, "w") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


_cache = {}


def run(path, **kw):
    if path not in _cache:
        _cache[path] = reexport.run_test(path, **kw)
    return _cache[path]


def check(res, cid):
    return next(c for c in res["checks"] if c["id"] == cid)


def row(res, cid, export):
    return next(r for r in check(res, cid)["evidence"]["exports"] if r["export"] == export)


def setUpModule():
    global D
    D = tempfile.mkdtemp(prefix="mc-reexport-test-")
    base = os.path.join(IDF, "box_base.step")
    shutil.copy(base, os.path.join(D, "source.step"))
    with open(os.path.join(D, "project.toml"), "w") as fh:
        fh.write(PROJECT)
    build("e1.step", base)
    build("e2.step", base)
    build("rev2.step", os.path.join(IDF, "box_moved.step"))                 # Liner +0.5 Z
    build("rev3.step", os.path.join(IDF, "box_renamed.step"))               # Liner -> Port_insert
    build("onshape_e2.step", base, header=ONSHAPE)
    build("cm_e2.step", base, unit="CENTI")                                 # declares cm, coordinates in mm
    build("post_lost.step", os.path.join(IDF, "box_post_lost.step"))        # H4_post gone
    build("dup_e1.step", base, relabel={("Standoff", 1): "Standoff (2)"})   # Fusion-style duplicate rename
    build("order_e2.step", os.path.join(IDF, "box_standoff_order.step"))
    build("clip_e2.step", base, move={("Liner_clip", 0): (-0.4, 0, 0)})     # an un-aliased obstacle moved
    for f in ("fusion_enclosure.step", "fusion_enclosure_inch.step"):
        shutil.copy(os.path.join(EXF, f), os.path.join(D, f))
    with open(os.path.join(D, "inch_project.toml"), "w") as fh:
        fh.write(INCH_PROJECT)


def tearDownModule():
    shutil.rmtree(D, ignore_errors=True)


class Passing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = write_test("box_pass", [
            ("e1", "e1.step"), ("e2", "e2.step", 'same_as = "e1"'),
            ("rev2", "rev2.step", 'change = { part = "liner", kind = "moved", by_mm = [0, 0, 0.5] }'),
            ("rev3", "rev3.step", 'change = { part = "liner", kind = "renamed", to = "Port_insert" }')],
            source="source.step")
        cls.out = os.path.join(D, "box_pass.R.json")
        with contextlib.redirect_stdout(io.StringIO()):
            cls.code = reexport.main([cls.path, "--out", cls.out, "--quiet"])
        with open(cls.out) as fh:
            cls.res = json.load(fh)

    def test_verdict_and_exit(self):
        self.assertEqual(self.code, 0, self.res["summary"]["lines"])
        self.assertEqual(self.res["verdict"], "pass")
        self.assertEqual(self.res["failing_checks"], [])
        self.assertEqual([c["status"] for c in self.res["checks"]], ["pass"] * 6)
        self.assertEqual(self.res["kind"], "motioncheck.reexport_result")

    def test_exporters_exercised(self):
        ex = self.res["exporters_exercised"]
        self.assertEqual(len(ex), 1)
        self.assertEqual(ex[0]["originating_system"], "Autodesk Translation Framework v15.17.0.0")
        self.assertEqual(ex[0]["preprocessor_version"], "ST-DEVELOPER v20.2")
        self.assertIn("AP214", ex[0]["schema"])               # the header string, then the friendly name
        self.assertTrue(ex[0]["schema"].startswith("AUTOMOTIVE_DESIGN"))
        self.assertEqual(len(ex[0]["files"]), 4)

    def test_round_trip_maps_the_prefix(self):
        rt = row(self.res, "X3", "e1")["round_trip"]
        self.assertEqual(rt["prefixes"], {"Enclosure": 12})
        self.assertEqual(rt["mapping"]["Sub/Standoff[2]"], "Enclosure/Sub/Standoff[2]")
        self.assertEqual(rt["status_counts"], {"ok": 12})
        self.assertLessEqual(rt["max_bbox_dev_mm"], 1e-6)
        # the changed part is exempt in change exports, and listed
        self.assertEqual(row(self.res, "X3", "rev2")["round_trip"]["skipped_source"], ["Liner"])
        self.assertEqual(row(self.res, "X3", "rev3")["round_trip"]["skipped_export"], ["Enclosure/Port_insert"])

    def test_identity(self):
        a = row(self.res, "X4", "rev2")["aliases"]
        self.assertEqual(a["liner"]["identity"], "moved")
        self.assertEqual(a["liner"]["centroid_delta_mm"], [0.0, 0.0, 0.5])
        self.assertTrue(all(v["identity"] == "unchanged" for k, v in a.items() if k != "liner"))
        r3 = row(self.res, "X4", "rev3")["aliases"]["liner"]
        self.assertEqual(r3["status"], "missing")
        self.assertEqual(r3["renamed_to"]["path"], "Enclosure/Port_insert")
        self.assertTrue(r3["renamed_to"]["same_place"])

    def test_repeatable_and_change_scope(self):
        r = row(self.res, "X5", "rev2")
        self.assertEqual(sorted(r["requirements_using_changed_part"]), ["liner_area", "pcb_to_liner"])
        self.assertIn("receptacle_to_lid", r["max_diff_mm"])
        self.assertEqual(row(self.res, "X5", "e2")["comparison"]["changes_outside_allowed"], [])

    def test_source_equivalence_keys_items_through_the_mapping(self):
        x6 = check(self.res, "X6")
        self.assertEqual(x6["status"], "pass")
        self.assertEqual(x6["evidence"]["unmapped_item_tokens"], [])

    def test_lock_is_never_written_next_to_the_test(self):
        self.assertEqual([f for f in os.listdir(D) if f.endswith(".lock.json")], [])


class Units(unittest.TestCase):
    def test_converted_inch_export_passes_units(self):
        p = write_test("inch", [("e1", "fusion_enclosure_inch.step")], source="fusion_enclosure.step",
                       project="inch_project.toml")
        res = run(p)
        self.assertEqual(res["verdict"], "pass", res["summary"]["lines"])
        r = row(res, "X2", "e1")
        self.assertEqual(r["unit_declared"], "inch")
        self.assertIn("converted", r["unit"])
        self.assertLessEqual(r["extents_dev_mm"], 1e-3)

    def test_unit_mismatch_fails_x2(self):
        p = write_test("cm", [("e1", "e1.step"), ("e2", "cm_e2.step", 'same_as = "e1"')], source="source.step")
        res = run(p, no_tolerance=True)
        self.assertEqual(res["verdict"], "fail")
        self.assertIn("X2", res["failing_checks"])
        r = row(res, "X2", "e2")
        self.assertFalse(r["ok"])
        self.assertEqual(r["unit_declared"], "centimetre")
        self.assertIn("extents differ", r["why"])
        self.assertTrue(row(res, "X2", "e1")["ok"])


class Failures(unittest.TestCase):
    def test_wrong_exporter(self):
        p = write_test("wrong_exporter", [("e1", "e1.step"), ("e2", "onshape_e2.step", 'same_as = "e1"')])
        res = run(p, no_tolerance=True)
        self.assertEqual(res["failing_checks"], ["X1"])
        r = row(res, "X1", "e2")
        self.assertFalse(r["ok"])
        self.assertEqual(r["originating_system"], "Onshape")
        self.assertEqual(len(res["exporters_exercised"]), 2)
        self.assertEqual(check(res, "X6")["status"], "not_applicable")

    def test_missing_solid_does_not_round_trip(self):
        p = write_test("post_lost", [("e1", "post_lost.step")], source="source.step")
        res = run(p, no_tolerance=True)
        self.assertIn("X3", res["failing_checks"])
        failed = row(res, "X3", "e1")["round_trip"]["failed"]
        self.assertEqual([(f["source_path"], f["status"]) for f in failed], [("H4_post", "no_same_label")])

    def test_exporter_renamed_label_does_not_round_trip(self):
        # Fusion keeps one of several equal component names and suffixes the others " (n)" (P4-E1):
        # same geometry, different label -> X3 fails; X6 still keys the items through the geometry
        p = write_test("dup", [("e1", "dup_e1.step")], source="source.step")
        res = run(p, no_tolerance=True)
        self.assertEqual(res["failing_checks"], ["X3"])
        rt = row(res, "X3", "e1")["round_trip"]
        self.assertEqual(rt["status_counts"], {"ok": 11, "label_changed": 1})
        f = rt["failed"][0]
        self.assertEqual((f["source_path"], f["export_path"], f["status"]),
                         ("Sub/Standoff[2]", "Enclosure/Sub/Standoff__2_", "label_changed"))
        self.assertEqual(check(res, "X6")["status"], "pass")

    def test_unexpected_identity(self):
        p = write_test("identity", [
            ("e1", "e1.step"), ("e2", "order_e2.step", 'same_as = "e1"'),
            ("rev2", "rev2.step", 'change = { part = "liner", kind = "moved", by_mm = [0, 0, 1.0] }')])
        res = run(p, no_tolerance=True)
        self.assertIn("X4", res["failing_checks"])
        e2 = row(res, "X4", "e2")
        self.assertFalse(e2["ok"])
        self.assertEqual(e2["aliases"]["standoffs"]["identity"], "match_changed")
        r2 = row(res, "X4", "rev2")
        self.assertFalse(r2["ok"])
        self.assertAlmostEqual(r2["aliases"]["liner"]["delta_error_mm"], 0.5, places=6)

    def test_non_repeatable_result(self):
        # an un-aliased obstacle (Liner_clip) moved in a same_as export: identities all unchanged,
        # but the result of liner_area (against "*") changes
        p = write_test("repeat", [("e1", "e1.step"), ("e2", "clip_e2.step", 'same_as = "e1"')])
        res = run(p, no_tolerance=True)
        self.assertEqual(res["failing_checks"], ["X5"])
        r = row(res, "X5", "e2")
        self.assertTrue(any("liner_area" in w and "Liner_clip" in w for w in r["why"]), r["why"])
        self.assertTrue(row(res, "X4", "e2")["ok"])


class SetupErrors(unittest.TestCase):
    def test_same_as_must_name_the_reference(self):
        p = write_test("bad1", [("e1", "e1.step"), ("e2", "e2.step", 'same_as = "e1"'),
                                ("e3", "e2.step", 'same_as = "e2"')])
        out = os.path.join(D, "bad1.R.json")
        with contextlib.redirect_stdout(io.StringIO()):          # the setup-error text is expected; keep logs clean
            self.assertEqual(reexport.main([p, "--out", out, "--quiet"]), 3)
        with open(out) as fh:
            res = json.load(fh)
        self.assertEqual(res["verdict"], "setup_error")
        self.assertIn("same_as must name the reference", res["reasons"][0]["message"])

    def test_change_part_must_be_an_alias(self):
        p = write_test("bad2", [("e1", "e1.step"),
                                ("rev2", "rev2.step", 'change = { part = "Liner", kind = "moved", by_mm = [0, 0, 1] }')])
        res = reexport.run_test(p)
        self.assertEqual(res["verdict"], "setup_error")
        self.assertIn("not a part alias", res["reasons"][0]["message"])

    def test_missing_export_file(self):
        p = write_test("bad3", [("e1", "e1.step"), ("e2", "nope.step", 'same_as = "e1"')])
        res = reexport.run_test(p)
        self.assertEqual(res["verdict"], "setup_error")
        self.assertEqual(res["reasons"][0]["code"], "input_missing")


class RoundTripUnit(unittest.TestCase):
    """round_trip() on hand-made solid records (no geometry)."""

    @staticmethod
    def s(path, label, box, vol=1.0):
        return {"path": path, "label": label, "bbox_mm": box, "volume_mm3": vol}

    def test_one_to_one_and_extra(self):
        b = (0, 0, 0, 1, 1, 1)
        src = [self.s("A", "A", b), self.s("B", "A", b)]                   # two equal solids, same label
        exp = [self.s("P/A", "A", b), self.s("P/X", "X", (5, 5, 5, 6, 6, 6))]
        rt = reexport.round_trip(src, exp)
        self.assertFalse(rt["ok"])
        self.assertEqual(sorted(r["status"] for r in rt["failed"]), ["shared_match", "shared_match"])
        self.assertEqual(rt["extra_export_solids"], ["P/X"])

    def test_limits(self):
        b = (0, 0, 0, 10, 10, 10)
        src = [self.s("A", "A", b, 1000.0)]
        near = (0.019, 0, 0, 10, 10, 10)
        self.assertTrue(reexport.round_trip(src, [self.s("P/A", "A", near, 1000.09)])["ok"])
        self.assertFalse(reexport.round_trip(src, [self.s("P/A", "A", (0.021, 0, 0, 10, 10, 10), 1000.0)])["ok"])
        self.assertFalse(reexport.round_trip(src, [self.s("P/A", "A", b, 1000.11)])["ok"])


if __name__ == "__main__":
    unittest.main()
