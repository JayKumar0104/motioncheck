"""Phase-6 seat lane (phase6/SPEC.md section 2): planar seat binding, the continuous lift-off certificate, its
output, witnesses and replay, and seat_moved. Own analytic fixtures only, built here in a temporary folder (never
examples/phase6/ or lanes/review6/).

Rig (mm, seat plane Z = 10, lift +Z from 0 to 20; floor 0.2, near-seat 0.5, near-seat floor 0.025, band 0.005):
  pan      floor X[-30,30] Y[-20,20] Z[0,2]; outer wall (2 thick) up to Z 25 around it (inner faces X +-28, Y +-18);
           pad_1 X[-20,-10] Y[-5,5] Z[2,10] with a radius-1.60 bore at (-15, 0); pad_2 X[10,20] Y[-5,5] Z[2,10]
  plate    X[-24,24] Y[-12,12] Z[10,12] resting on both pads, a radius-1.55 bore at (-15, 0) (its edge is 0.05 mm
           inside the pad bore: the nearest non-seat pair, a separated pair, like the edge of a screw hole beside a standoff), and a
           hanging return X[22,24] Y[-12,12] Z[6,10] below the seat plane (2 mm from pad_2, 4 mm above the floor)
  post     X[-26,-25] Y[-2,2] Z[2,15], a separate solid 1 mm beside the plate (an evaluated other obstacle)
  bracket  X[32,36] Y[-2,2] Z[0,30], outside the wall (an obstacle proven clear by its bounding box)
Variants: raised (pad_2 top Z 10.1), rib (X[23,28] Y[-2,2] Z[17,18] fused to the wall, over the plate's edge),
curved (pad_1 top a cylinder crown, axis along Y, crest Z 10), split (pad_1 as two pads 0.2 apart, no bore),
extra (an undeclared third pad X[-3,3] Y[-3,3] up to Z 10), lean (the plate ends at X 20, flush with pad_2's
edge, and a wall leaning away from it at 45 deg starts at that edge), flush (the same plate end against a vertical
fence X[20,22] Y[-5,5] up to Z 10.25), grown (pad_1 X[-21,-10]: the seat face area changes, nothing else),
knife (a knife-edge rib, apex Z 10 along Y 0 between the pads), ledge (X[22,28] Y[-2,2] Z[12.3,12.6] on the wall, 0.3 mm over the plate's edge), straddle (the plate ends at Y 5, flush with pad_2's +Y side, and that side face also hangs down to Z 7 as a lip
over X[-6,6]: one planar face crossing the seat plane, touching pad_2's top along its rim)."""
import contextlib
import io
import json
import math
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import build123d as bd  # noqa: E402

from motioncheck import engine, replay, seat, seat_report  # noqa: E402
from motioncheck import project as P  # noqa: E402
from motioncheck.project import load_project, run_project  # noqa: E402

_DIR = None
MIN = (bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)
TIMES = {}


def quiet(*_):
    pass


# ---- fixtures ---------------------------------------------------------------------------------------

def box(x0, x1, y0, y1, z0, z1):
    return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=MIN).moved(bd.Location((x0, y0, z0)))


def zcyl(r, x, y, z0, z1):
    return bd.Cylinder(r, z1 - z0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(
        bd.Location((x, y, z0)))


def prism_xz(points, y0, y1):
    """Extrude a polygon given in the XZ plane (x, z) along +Y from y0 to y1."""
    face = bd.Face(bd.Wire.make_polygon([bd.Vector(x, y0, z) for x, z in points], close=True))
    return bd.Solid.extrude(face, bd.Vector(0, y1 - y0, 0))


def prism_yz(points, x0, x1):
    """Extrude a polygon given in the YZ plane (y, z) along +X from x0 to x1."""
    face = bd.Face(bd.Wire.make_polygon([bd.Vector(x0, y, z) for y, z in points], close=True))
    return bd.Solid.extrude(face, bd.Vector(x1 - x0, 0, 0))


def pan(variant):
    parts = [box(-30, 30, -20, 20, 0, 2), box(-30, 30, -20, 20, 2, 25) - box(-28, 28, -18, 18, 2, 25)]
    if variant == "curved":
        crown = bd.Cylinder(5.0, 10.0, rotation=(90, 0, 0)).moved(bd.Location((-15, 0, 5)))
        parts.append(box(-20, -10, -5, 5, 2, 5) + (crown & box(-20, -10, -5, 5, 5, 10)))
    elif variant == "split":
        parts += [box(-20, -15.1, -5, 5, 2, 10), box(-14.9, -10, -5, 5, 2, 10)]
    elif variant == "grown":
        parts.append(box(-21, -10, -5, 5, 2, 10) - zcyl(1.6, -15, 0, 2, 10))
    else:
        parts.append(box(-20, -10, -5, 5, 2, 10) - zcyl(1.6, -15, 0, 2, 10))
    parts.append(box(10, 20, -5, 5, 2, 10.1 if variant == "raised" else 10))
    if variant == "rib":
        parts.append(box(23, 28, -2, 2, 17, 18))
    if variant == "extra":
        parts.append(box(-3, 3, -3, 3, 2, 10))
    if variant == "lean":
        parts.append(prism_xz([(20, 2), (20, 10), (22, 12), (23, 12), (23, 2)], -5, 5))
    if variant == "flush":
        parts.append(box(20, 22, -5, 5, 2, 10.25))
    if variant == "knife":
        parts.append(prism_xz([(-10, 2), (-10, 10), (10, 10), (10, 2)], -0.5, 0.5)
                     & prism_yz([(-1, 2), (0, 10), (1, 2)], -10, 10))
    if variant == "ledge":
        parts.append(box(22, 28, -2, 2, 12.3, 12.6))
    shape = parts[0]
    for p in parts[1:]:
        shape = shape + p
    return shape.clean()


def plate(variant):
    if variant == "straddle":
        # the +Y side face (Y = 5, flush with pad_2's +Y side) rests on the seat plane over pad_2 and hangs down to
        # Z 7 as a lip over X[-6, 6], 4 mm from either pad: one planar face crossing the seat plane
        body = box(-24, 24, -12, 5, 10, 12) + box(-6, 6, 3, 5, 7, 10)
        return (body - zcyl(1.55, -15, 0, 10, 12)).clean()
    if variant in ("lean", "flush"):
        return (box(-24, 20, -12, 12, 10, 12) - zcyl(1.55, -15, 0, 10, 12)).clean()
    return (box(-24, 24, -12, 12, 10, 12) + box(22, 24, -12, 12, 6, 10) - zcyl(1.55, -15, 0, 10, 12)).clean()


def labelled(shape, label):
    shape.label = label
    return shape


def make_rig(path, variant="intended"):
    kids = [labelled(pan(variant), "pan"), labelled(plate(variant), "plate"), labelled(box(-26, -25, -2, 2, 2, 15), "post"),
            labelled(box(32, 36, -2, 2, 0, 30), "bracket")]
    comp = bd.Compound(children=kids)
    comp.label = "seat_rig"
    bd.export_step(comp, path, timestamp="2026-01-01T00:00:00")
    return path


PROJECT = """
[project]
name = "seat6 {name}"
units = "mm"

[inputs]
a = "{step}"

[parts]
plate = {{ input = "a", select = "plate" }}
pan = {{ input = "a", select = "pan" }}
post = {{ input = "a", select = "post" }}
bracket = {{ input = "a", select = "bracket" }}

[seats.plate_on_pads]
moving = "plate"
base = "pan"
normal = [0, 0, 1]
basis = "test seat: the plate's underside on the two pad tops"

[[seats.plate_on_pads.pair]]
name = "pad_1"
moving_near_mm = {near1}
base_near_mm = {near1}

[[seats.plate_on_pads.pair]]
name = "pad_2"
moving_near_mm = [17, 3, 10]
base_near_mm = [17, 3, 10]

[[state]]
id = "open"
present = "*"

[[procedure]]
id = "service"
basis = "test procedure"

[[procedure.operation]]
id = "lift_plate"
state = "open"
kind = "lift_off"
seat = "plate_on_pads"
to_mm = 20.0
min_clearance_mm = 0.2
near_seat_mm = 0.5
near_seat_floor_mm = 0.025
obstacles = "*"
{extra}basis = "declared test values"
"""


def project(name, variant="intended", near1="[-17, 3, 10]", extra=""):
    step = os.path.join(_DIR, f"rig_{variant}.step")
    if not os.path.exists(step):
        make_rig(step, variant)
    p = os.path.join(_DIR, f"{name}.toml")
    with open(p, "w") as fh:
        fh.write(PROJECT.format(name=name, step=step, near1=near1, extra=extra))
    return p


def run(path, inputs=None):
    t0 = time.time()
    res = run_project(load_project(path, inputs), progress=quiet)
    TIMES[os.path.basename(path)] = round(time.time() - t0, 2)
    return res


def op(res, oid="lift_plate"):
    proc = res["procedures"][0]
    o = next(o for o in proc["operations"] if o["id"] == oid)
    return o.get("requirement") or o


def codes(q, status=None):
    return [r.get("code") for r in q["reasons"] if status is None or r.get("status") == status]


def cli(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        code = P.main(list(argv))
    return code, buf.getvalue()


def setUpModule():
    global _DIR
    _DIR = tempfile.mkdtemp(prefix="mc-seat6-")


def tearDownModule():
    shutil.rmtree(_DIR, ignore_errors=True)
    if TIMES:
        sys.stderr.write("\nseat6 run times (s): " + json.dumps(TIMES) + "\n")


# ---- tests ------------------------------------------------------------------------------------------

class Intended(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = project("intended")
        cls.res = run(cls.p)
        cls.q = op(cls.res)
        cls.r = cls.q["result"]

    def test_pass_and_claims(self):
        self.assertEqual(self.r["verdict"], "PASS", self.r["reasons"])
        self.assertEqual(self.q["verdict"], "PASS")
        self.assertEqual(self.q["overall"], "PASS")
        self.assertEqual(self.r["reasons"], [])
        self.assertIn("contact only through the declared faces at t = 0", self.r["claims"][0])
        self.assertEqual(self.r["reverse"]["status"], "PASS")
        self.assertIn("screw withdrawal", self.r["not_claimed"])
        self.assertEqual(self.r["end_pose"], {"t_mm": 20.0, "translation_mm": [0.0, 0.0, 20.0]})
        self.assertIsNone(self.r["first_failure"])
        self.assertIsNone(self.r["first_unproved"])

    def test_seat_binding(self):
        s = self.r["seat"]
        self.assertEqual(s["allowance"], "granted")
        self.assertEqual(s["plane_offset_mm"], 10.0)
        self.assertEqual([p["status"] for p in s["pairs"]], ["seated", "seated"])
        p1 = s["pairs"][0]
        self.assertEqual((p1["moving_face"]["solid"], p1["base_face"]["solid"]), ("@1:plate", "@1:pan"))
        self.assertEqual(p1["moving_face"]["surface"], "plane")
        self.assertAlmostEqual(p1["contact_area_mm2"], 100 - math.pi * 1.6 ** 2, places=3)
        self.assertAlmostEqual(s["pairs"][1]["contact_area_mm2"], 100.0, places=4)
        self.assertEqual(p1["moving_face"]["face_index"], s["pairs"][1]["moving_face"]["face_index"])  # one underside
        b = self.q["record"]["binding"]["current"]["context"]["seat"]
        self.assertEqual(len(b), 4)
        self.assertEqual({(e["pair"], e["side"]) for e in b},
                         {("pad_1", "moving"), ("pad_1", "base"), ("pad_2", "moving"), ("pad_2", "base")})
        self.assertTrue(all(set(e) == {"pair", "side", "status", "solid", "plane_offset_mm", "normal", "area_mm2"}
                            for e in b))

    def test_seated_pose(self):
        st = self.r["seated"]
        self.assertTrue(st["boolean_ok"])
        self.assertLessEqual(st["common_volume_mm3"], 1e-3)
        classes = {c["class"] for c in st["contacts"]}
        self.assertEqual(classes, {"seat", "patch_boundary"})
        self.assertEqual(sum(c["class"] == "seat" for c in st["contacts"]), 2)
        self.assertTrue(all(c["separated"] for c in st["contacts"]))
        # the nearest non-seat pair: the plate bore edge 0.05 mm inside the pad bore (a separated pair)
        self.assertAlmostEqual(st["min_local_gap_mm"], 0.05, places=6)
        self.assertTrue(st["limiting_local_pair"]["separated"])

    def test_separation_and_near_seat(self):
        sep = self.r["separation"]
        self.assertEqual(sep["plane_offset_mm"], 10.0)
        self.assertGreater(sep["moving_faces"]["counts"][0], 0)
        self.assertGreater(sep["moving_faces"]["counts"][1], 0)          # the return hangs below the seat plane
        self.assertTrue(sep["split_ok"])
        sp = {x["solid"]: x for x in sep["solids_split"]}
        self.assertAlmostEqual(sp["@1:plate"]["below_mm3"], 2 * 24 * 4, places=4)      # the return, Z 6..10
        self.assertTrue(all(x["ok"] for x in sep["solids_split"]))
        ns = self.r["near_seat"]
        self.assertEqual(ns["status"], "PASS")
        self.assertTrue(all("pieces" in x or "note" in x for x in ns["searches"]))
        self.assertGreaterEqual(ns["certified_lower_bound_mm"], 0.025 + 0.005)
        self.assertAlmostEqual(ns["closest"]["distance_mm"], 0.05, places=5)
        cs = self.r["clear_segment"]
        self.assertEqual((cs["status"], cs["interval_mm"]), ("PASS", [0.5, 20.0]))
        self.assertGreaterEqual(cs["certified_lower_bound_mm"], 0.205)

    def test_others_and_items(self):
        oth = {e["obstacle"]: e for e in self.r["others"]}
        self.assertEqual(set(oth), {"@1:post", "@1:bracket"})
        self.assertEqual(oth["@1:post"]["status"], "PASS")
        self.assertAlmostEqual(oth["@1:post"]["closest"]["distance_mm"], 1.0, places=5)
        self.assertIn("pruned_bound_mm", oth["@1:bracket"])
        items = {it["kind"]: it for it in self.q["items"]}
        self.assertEqual(set(items), {"pair", "pruned_obstacles", "seat_pair"})
        sp = items["seat_pair"]
        self.assertEqual((sp["status"], sp["requirement_mm"], sp["parts"]), ("PASS", 0.025, ["@1:plate", "@1:pan"]))
        self.assertAlmostEqual(sp["value_mm"], 0.05, places=5)
        self.assertAlmostEqual(sp["margin_mm"], 0.025, places=5)
        self.assertIsNotNone(sp["margin_proved_mm"])
        self.assertIsNotNone(self.q["margin"]["margin_proved_mm"])
        lim = self.r["limiting"]
        self.assertEqual(lim["criterion"], "near_seat_floor")
        self.assertAlmostEqual(lim["worst_observed_mm"], 0.05, places=5)

    def test_output_keys(self):
        self.assertTrue({"kind", "verdict", "reasons", "seat", "path", "seated", "separation", "near_seat",
                         "clear_segment", "others", "first_failure", "first_unproved", "limiting", "reverse",
                         "end_pose", "witnesses"} <= set(self.r))
        self.assertEqual(self.r["path"]["from_mm"], 0.0)
        self.assertEqual(self.r["path"]["direction"], [0.0, 0.0, 1.0])
        json.dumps(self.q)                                          # the whole output is JSON

    def test_witnesses_replay(self):
        ws = self.q["witnesses"]
        kinds = {w["kind"] for w in ws}
        self.assertTrue({"seated_volume", "seat_contact", "local_gap", "limiting"} <= kinds, kinds)
        self.assertTrue(all(w.get("family") == "lift_off" and not w.get("error") for w in ws), ws)
        self.assertEqual(sorted(self.r["witnesses"]), sorted(w["id"] for w in ws))
        out = os.path.join(_DIR, "intended.json")
        with open(out, "w") as fh:
            json.dump(self.res, fh)
        rep = replay.replay(self.res, base_dir=_DIR)
        self.assertEqual(rep["exit"], 0, [r.get("message") for r in rep["witnesses"]])
        self.assertEqual(rep["summary"]["agree"], len(ws))
        # a tampered witness disagrees
        bad = json.loads(json.dumps(self.res))
        w = op(bad)["witnesses"][0]
        w["expected"]["distance_mm"] += 1e-4
        rep2 = replay.replay(bad, witness_ids=[w["id"]], base_dir=_DIR)
        self.assertEqual(rep2["exit"], 1)

    def test_report_panel(self):
        html = seat_report.render_lift_off(self.q)
        self.assertIn('data-mc-panel="lift-off"', html)
        self.assertIn("pad_1", html)
        self.assertIn("near-seat", html.lower())
        evil = json.loads(json.dumps(self.q))
        evil["result"]["seat"]["pairs"][0]["name"] = "<script>x</script>"
        self.assertNotIn("<script>x", seat_report.render_lift_off(evil))


class RaisedPad(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = run(project("raised", "raised"))
        cls.q = op(cls.res)
        cls.r = cls.q["result"]

    def test_fail_seat_penetration_at_zero(self):
        self.assertEqual(self.q["verdict"], "FAIL")
        ff = self.r["first_failure"]
        self.assertEqual((ff["kind"], ff["t_mm"]), ("seat_penetration", 0.0))
        self.assertEqual(ff["bracket_mm"][0], 0.0)
        self.assertAlmostEqual(ff["bracket_mm"][1], 0.1, delta=0.003)
        self.assertAlmostEqual(ff["interval_mm"][1], 0.1, delta=0.003)
        self.assertAlmostEqual(ff["common_volume_mm3"], 100 * 0.1, delta=0.01)      # pad_2 area x 0.1 mm
        self.assertEqual(ff["pair"], ["@1:plate", "@1:pan"])
        pen = self.r["seated"]["penetration"]
        self.assertTrue(pen["faces"]["pairs"])
        self.assertIn("seat_penetration", codes(self.q, "FAIL"))
        self.assertNotIn("undeclared_contact", codes(self.q))

    def test_pair_not_seated_and_allowance_withheld(self):
        s = self.r["seat"]
        self.assertEqual([p["status"] for p in s["pairs"]], ["seated", "not_seated"])
        self.assertAlmostEqual(s["pairs"][1]["offset_mm"], 0.1, places=6)
        self.assertEqual(s["allowance"], "withheld")
        self.assertIn("seat_not_seated", s["withheld_because"])
        sp = next(it for it in self.q["items"] if it["kind"] == "seat_pair")
        self.assertEqual((sp["status"], sp["parts"]), ("FAIL", ["@1:plate", "@1:pan"]))
        self.assertTrue(self.q["record"]["gate"]["verified_failure"])

    def test_penetration_witness_replays(self):
        ws = {w["kind"]: w for w in self.q["witnesses"]}
        self.assertEqual(ws["seated_volume"]["expected"]["claim"], "penetration")
        self.assertTrue(ws["seated_volume"]["expected"]["holds"])
        rep = replay.replay(self.res, base_dir=_DIR)
        self.assertEqual(rep["exit"], 0, [r.get("message") for r in rep["witnesses"]])


class Rib(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = run(project("rib", "rib"))
        cls.q = op(cls.res)
        cls.r = cls.q["result"]

    def test_fail_interior_first_violation(self):
        self.assertEqual(self.q["verdict"], "FAIL")
        ff = self.r["first_failure"]
        self.assertEqual(ff["stage"], "clear_segment")
        self.assertIn(ff["kind"], ("below_minimum", "interference"))
        # the plate top (Z 12 + t) comes within 0.2 mm of the rib underside (Z 17) at t = 4.8
        self.assertAlmostEqual(ff["t_mm"], 4.8, delta=0.01)
        self.assertLess(ff["bracket_mm"][0], ff["t_mm"] + 1e-9)
        self.assertGreater(ff["t_mm"], 0.5)
        self.assertLess(ff["interval_mm"][1], 20.0)
        self.assertEqual(ff["pair"], ["@1:plate", "@1:pan"])
        self.assertEqual(self.r["seated"]["status"], "PASS")
        self.assertEqual(self.r["near_seat"]["status"], "PASS")
        self.assertEqual(self.r["clear_segment"]["status"], "FAIL")
        rep = replay.replay(self.res, witness_ids=[ff["witness_id"]], base_dir=_DIR)
        self.assertEqual(rep["exit"], 0, rep["witnesses"])
        self.assertTrue(rep["witnesses"][0]["replayed"]["holds"])


class Ledge(unittest.TestCase):
    """A ledge on the wall 0.3 mm above the plate's top, over its edge: the near-seat search (above moving faces
    against non-below base faces) finds the first violation in the lift direction at t = 0.28 (0.3 - 0.025 + band)."""

    @classmethod
    def setUpClass(cls):
        cls.res = run(project("ledge", "ledge"))
        cls.q = op(cls.res)
        cls.r = cls.q["result"]

    def test_near_seat_first_failure(self):
        self.assertEqual(self.q["verdict"], "FAIL")
        ff = self.r["first_failure"]
        self.assertEqual((ff["kind"], ff["stage"]), ("below_near_seat_floor", "near_seat"))
        self.assertAlmostEqual(ff["t_mm"], 0.28, delta=0.003)
        self.assertLessEqual(ff["start_bracket_mm"][0], 0.28 + 1e-9)
        self.assertEqual(ff["faces"]["moving"]["solid"], "@1:plate")
        self.assertEqual(ff["faces"]["base"]["solid"], "@1:pan")
        self.assertEqual(self.r["seated"]["status"], "PASS")
        self.assertIn("below_near_seat_floor", codes(self.q, "FAIL"))

    def test_face_witness_replays(self):
        ff = self.r["first_failure"]
        w = next(w for w in self.q["witnesses"] if w["id"] == ff["witness_id"])
        # SPEC6 P6-E2: found on the pieces above the seat plane (M+ against B+), so the witness clips both solids
        self.assertEqual(w["mover"]["clips"], {"@1:plate": {"solid": "above"}})
        self.assertEqual(w["obstacle"]["clips"], {"@1:pan": {"solid": "above"}})
        self.assertEqual(w["seat_plane"]["plane_offset_mm"], 10.0)
        self.assertTrue(w["expected"]["holds"])
        rep = replay.replay(self.res, base_dir=_DIR)
        self.assertEqual(rep["exit"], 0, [x.get("message") for x in rep["witnesses"]])


class Unsupported(unittest.TestCase):
    def test_curved_pad(self):
        q = op(run(project("curved", "curved")))
        r = q["result"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("seat_unsupported", codes(q))
        self.assertEqual(codes(q, "FAIL"), [])
        bf = r["seat"]["pairs"][0]["base_face"]
        self.assertEqual((bf["status"], bf["surface"]), ("unsupported", "cylinder"))
        self.assertEqual(r["seat"]["allowance"], "withheld")
        self.assertIsNone(r["first_failure"])
        self.assertEqual((r["first_unproved"]["interval_mm"], r["first_unproved"]["code"]),
                         ([0.0, 0.0], "seat_unsupported"))
        self.assertTrue(any(c["class"] == "unbound" for c in r["seated"]["contacts"]))      # SPEC6 P6-E3
        self.assertEqual(r["reverse"]["status"], "INCONCLUSIVE")
        self.assertEqual(r["claims"], [])

    def test_tilted_direction(self):
        q = op(run(project("tilted", extra="direction = [0, 0.1, 1]\n")))
        r = q["result"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertEqual(codes(q), ["seat_unsupported"])
        self.assertEqual((r["near_seat"]["status"], r["clear_segment"]["status"]), ("not_run", "not_run"))
        self.assertEqual(r["first_unproved"]["interval_mm"], [0.0, 20.0])
        self.assertEqual(r["others"], [])
        rd = r["path"]["requested_direction"]
        self.assertAlmostEqual(rd[1] / rd[2], 0.1, places=9)

    def test_parallel_direction_is_accepted(self):
        q = op(run(project("parallel", extra="direction = [0, 0, 2]\n")))
        self.assertEqual(q["verdict"], "PASS", q["reasons"])

    def test_ambiguous_face(self):
        q = op(run(project("ambiguous", "split", near1="[-15, 3, 10]")))
        r = q["result"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("seat_face_ambiguous", codes(q))
        self.assertEqual(codes(q, "FAIL"), [])
        bf = r["seat"]["pairs"][0]["base_face"]
        self.assertEqual(bf["status"], "ambiguous")
        unb = [c for c in r["seated"]["contacts"] if c["class"] == "unbound"]
        self.assertTrue(unb)                                   # the split pads touch the plate: not a FAIL (P6-E3)
        self.assertEqual(len(bf["candidates"]), 2)

    def test_missing_face(self):
        q = op(run(project("missing", near1="[-17, 3, 11]")))     # inside the plate: no pan face within 0.5 mm
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("seat_face_missing", codes(q))

    def test_lean_wall_sliding_contact(self):
        q = op(run(project("lean", "lean")))
        r = q["result"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE", q["reasons"])
        self.assertEqual(sorted(set(codes(q))), ["seat_unsupported"])
        sl = [c for c in r["seated"]["contacts"] if c.get("sliding")]
        self.assertTrue(sl)
        self.assertTrue(all(c["class"] == "patch_boundary" and c["separated"] is False for c in sl))
        self.assertTrue(r["near_seat"]["excluded_pairs"])
        self.assertEqual(r["clear_segment"]["status"], "PASS")


class StraddlingFace(unittest.TestCase):
    """A moving face that crosses the seat plane and touches a declared base face at the seat boundary: split by the
    seat plane, its part above is separated from the pad (PASS); face-level classification alone would call it
    sliding (a side wall on towers)."""

    def test_split_face_passes(self):
        q = op(run(project("straddle", "straddle")))
        r = q["result"]
        self.assertEqual(q["verdict"], "PASS", q["reasons"])
        sep = r["separation"]
        self.assertGreaterEqual(sep["moving_faces"]["counts"][1], 1)          # at least the side face is split
        split = [c for c in r["seated"]["contacts"] if c.get("split")]
        self.assertTrue(split)
        self.assertTrue(all(c["separated"] and not c.get("sliding") for c in split))
        self.assertEqual(r["near_seat"]["excluded_pairs"], [])
        rep = replay.replay(run_project(load_project(project("straddle2", "straddle")), progress=quiet),
                            base_dir=_DIR)
        self.assertEqual(rep["exit"], 0, [w.get("message") for w in rep["witnesses"]])


class SeatPlaneClip(unittest.TestCase):
    def test_replay_clips_cover_the_face(self):
        from motioncheck.step_loader import load_step
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        step = os.path.join(_DIR, "rig_straddle.step")
        if not os.path.exists(step):
            make_rig(step, "straddle")
        lf = next(x for x in load_step(step).leaves if x.path == "plate")
        faces = seat._faces_of(lf)
        side = next(f for f in faces if f.plane and abs(f.plane[0][1] - 1) < 1e-9)       # the Y = 5 side face
        plane = {"normal": [0, 0, 1], "plane_offset_mm": 10.0, "centre_mm": [0, 0, 10], "half_size_mm": 100.0}

        def area(sh):
            g = GProp_GProps()
            BRepGProp.SurfaceProperties_s(sh, g)
            return g.Mass()
        parts = {c: replay.lift_off_shape(["@1:plate"], {"@1:plate": [side.idx]}, lambda k: lf.shape, None,
                                          {"@1:plate": {str(side.idx): c}}, plane) for c in ("above", "below")}
        self.assertAlmostEqual(area(parts["above"]) + area(parts["below"]), area(side.face), places=6)
        self.assertAlmostEqual(area(parts["below"]), 12 * 3, places=6)                   # the lip, Z 7..10
        self.assertGreaterEqual(-engine.support(parts["above"], (0, 0, -1))[0], 10.0 - 1e-6)
        self.assertLessEqual(engine.support(parts["below"], (0, 0, 1))[0], 10.0 + 1e-6)


class KnifeEdge(unittest.TestCase):
    """A knife-edge rib between the pads (apex Z 10 along Y = 0, X[-10,10]) touches the plate along a line whose end
    points lie on the two declared pads: the extremal points alone would call it patch_boundary; the section shows a
    contact off the declared faces, so contact only through them is not certified (INCONCLUSIVE, never PASS)."""

    def test_line_contact_off_the_patches(self):
        q = op(run(project("knife", "knife")))
        r = q["result"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE", q["reasons"])
        self.assertIn("seat_unsupported", codes(q))
        self.assertEqual(codes(q, "FAIL"), [])
        offp = [c for c in r["seated"]["contacts"] if c.get("off_patch_xyz_mm")]
        self.assertTrue(offp)
        self.assertTrue(all(abs(c["off_patch_xyz_mm"][2] - 10.0) < 1e-6 and -10 < c["off_patch_xyz_mm"][0] < 10
                            for c in offp))


class UndeclaredContact(unittest.TestCase):
    def test_extra_pad(self):
        q = op(run(project("extra", "extra")))
        r = q["result"]
        self.assertEqual(q["verdict"], "FAIL")
        ff = r["first_failure"]
        self.assertEqual((ff["kind"], ff["t_mm"]), ("undeclared_contact", 0.0))
        und = [c for c in r["seated"]["contacts"] if c["class"] == "undeclared"]
        area = [c for c in und if c["area_mm2"]]
        self.assertEqual(len(area), 1)                       # the third pad's top, plus its rim (side faces)
        self.assertAlmostEqual(area[0]["area_mm2"], 36.0, places=4)
        self.assertEqual(len(und), 5)
        self.assertEqual(r["seat"]["allowance"], "granted")
        self.assertTrue(any(w["kind"] == "undeclared_contact" for w in q["witnesses"]))

    def test_flush_vertical_wall(self):
        q = op(run(project("flush", "flush")))
        self.assertEqual(q["verdict"], "FAIL")
        self.assertEqual(q["result"]["first_failure"]["kind"], "undeclared_contact")


class KernelFailure(unittest.TestCase):
    def test_boolean_failure_is_never_pass(self):
        with mock.patch.object(engine, "_common_volume", return_value=None):
            q = op(run(project("kernel_bool")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("kernel_failure", codes(q))
        self.assertFalse(q["result"]["seated"]["boolean_ok"])

    def test_split_failure_is_never_pass(self):
        # SPEC6 P6-E2: a failed seat-plane split is INCONCLUSIVE kernel_failure
        with mock.patch.object(replay, "lift_off_clip_solid", side_effect=RuntimeError("injected")):
            q = op(run(project("kernel_split")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("kernel_failure", codes(q))
        self.assertFalse(q["result"]["separation"]["split_ok"])
        self.assertEqual(q["result"]["near_seat"]["status"], "INCONCLUSIVE")

    def test_distance_failure_is_never_pass(self):
        with mock.patch.object(engine, "_distance", return_value=None):
            q = op(run(project("kernel_dist")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("kernel_failure", codes(q))
        self.assertNotEqual(q["overall"], "PASS")


class Budget(unittest.TestCase):
    def test_spent_time_budget_is_never_pass(self):
        from motioncheck.project_types import ToleranceBudget
        res = run_project(load_project(project("budget")), progress=quiet,
                          budget=ToleranceBudget(max_seconds_per_requirement=1e-9))
        q = op(res)
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("search_limit", codes(q))
        self.assertEqual(q["result"]["first_unproved"]["code"], "search_limit")


class SeatMoved(unittest.TestCase):
    def test_seat_moved_blocks_until_accepted(self):
        p = project("moved")
        self.assertEqual(cli("pin", p)[0], 0)
        with open(os.path.join(_DIR, "moved.lock.json")) as fh:
            lock = json.load(fh)
        b = lock["bindings"]["service/lift_plate"]["context"]["seat"]
        self.assertEqual(len(b), 4)
        q = op(run(p))
        self.assertEqual(q["verdict"], "PASS", q["reasons"])
        grown = make_rig(os.path.join(_DIR, "rig_grown.step"), "grown")
        q2 = op(run(p, {"a": grown}))
        self.assertEqual(q2["result"]["verdict"], "PASS")                 # the geometry itself still passes
        self.assertEqual(q2["verdict"], "INCONCLUSIVE")
        sm = [r for r in q2["reasons"] if r.get("code") == "seat_moved"]
        self.assertEqual([(r["pair"], r["side"]) for r in sm], [("pad_1", "base")])
        self.assertIn("--accept-binding", sm[0]["next_step"])
        self.assertAlmostEqual(sm[0]["area_delta_mm2"], 10.0, places=3)
        ch = [c for c in q2["record"]["binding"]["changes"] if c["kind"] == "seat_moved"]
        self.assertEqual(len(ch), 1)
        # accepting the binding (phase-5 1.4/1.5) clears it
        self.assertEqual(cli("rebind", p, "--accept-binding", "service/lift_plate", "--input", f"a={grown}",
                             "--reason", "pad_1 widened on purpose", "--confirm")[0], 0)
        q3 = op(run(p, {"a": grown}))
        self.assertNotIn("seat_moved", codes(q3))
        self.assertEqual(q3["verdict"], "PASS", q3["reasons"])

    def test_diff_bindings_seat_rules(self):
        def b(off=10.0, area=100.0, solid="@1:pan", status="resolved"):
            return {"context": {"seat": [{"pair": "p", "side": "base", "status": status, "solid": solid,
                                          "plane_offset_mm": off, "normal": [0, 0, 1], "area_mm2": area}]}}
        same = P.diff_bindings(b(), b(10.00005, 100.0009))
        self.assertEqual([c for c in same if c["kind"] == "seat_moved"], [])
        for cur in (b(10.0002), b(area=100.002), b(solid="@1:other"), b(status="ambiguous")):
            self.assertEqual([c["kind"] for c in P.diff_bindings(b(), cur)], ["seat_moved"])
        self.assertEqual(P.diff_bindings({"roles": {}}, {"roles": {}}), [])      # phase-5 bindings unchanged


if __name__ == "__main__":
    unittest.main()
