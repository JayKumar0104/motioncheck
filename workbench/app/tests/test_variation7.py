"""Phase-7 variation lane (phase7/SPEC.md section 2, erratum P7-E1): lift-off height variation of parallel planar
supports. Own analytic fixtures only, built here in a temporary folder (never examples/phase7/ or lanes/review7/).

Rig (mm, seat plane Z = 10, lift +Z; floor 0.2, near-seat 0.5, near-seat floor 0.05, band 0.005):
  pan    floor X[-30,30] Y[-20,20] Z[0,2]; wall (2 thick) up to Z 16 around it (inner faces X +-28, Y +-18);
         pad_a X[-20,-10] Y[-5,5] Z[2,10] with a radius-1.6 bore at (-15, 0) (a support face with a hole);
         pad_b X[10,20] Y[-5,5] Z[2,10]
  plate  X[-24,24] Y[-12,12] Z[10,12] on both pads, a radius-1.5 bore at (-15, 0), and a hanging return
         X[22,24] Y[-12,12] Z[6,10] below the seat plane (2 mm beside pad_b, 4 mm above the floor)
  post   X[-26,-25] Y[-2,2] Z[2,15], a separate solid 1 mm beside the plate (an other obstacle)
Variants: ledge (a block X[21,25] Y[-2,2] Z[2,5.7] fused to the floor, 0.3 mm under the return, under no pad),
cap (a separate solid X[-10,10] Y[-5,5] Z[14.3,15], 0.3 mm above the plate's top after the 2 mm lift),
curved (pad_a's top a cylinder crown, crest Z 10), flush (the return moved to X[20,22]: its inner face lies on pad_b's
side face, an undeclared area contact with the support column), chamfer (pad_b's top edges chamfered 0.5 mm: the
declared face is the flat top, the chamfer ring stays in the rest of the base), chamfer_ledge (chamfer plus the ledge),
flush_cap (flush plus a separate cap X[-10,10] Y[-5,5] Z[12.45,13], 0.45 mm above the plate's top)."""
import json
import math
import os
import random
import shutil
import sys
import tempfile
import time
import unittest
from fractions import Fraction as Q
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import build123d as bd  # noqa: E402

from motioncheck import replay, seat, seat_report, seat_variation as SV  # noqa: E402
from motioncheck.errors import SetupError  # noqa: E402
from motioncheck.project import load_project, run_project  # noqa: E402
from motioncheck.project_types import VariationDef  # noqa: E402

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


def pan(variant):
    parts = [box(-30, 30, -20, 20, 0, 2), box(-30, 30, -20, 20, 2, 16) - box(-28, 28, -18, 18, 2, 16)]
    if variant == "curved":
        crown = bd.Cylinder(5.0, 10.0, rotation=(90, 0, 0)).moved(bd.Location((-15, 0, 5)))
        parts.append(box(-20, -10, -5, 5, 2, 5) + (crown & box(-20, -10, -5, 5, 5, 10)))
    else:
        parts.append(box(-20, -10, -5, 5, 2, 10) - zcyl(1.6, -15, 0, 2, 10))
    pad_b = box(10, 20, -5, 5, 2, 10)
    if variant.startswith("chamfer"):           # pad_b's top edges chamfered 0.5 mm: flat top X[10.5,19.5] Y[-4.5,4.5]
        pad_b = bd.chamfer(pad_b.edges().group_by(bd.Axis.Z)[-1], 0.5)
    parts.append(pad_b)
    if variant in ("ledge", "chamfer_ledge"):
        parts.append(box(21, 25, -2, 2, 2, 5.7))
    shape = parts[0]
    for p in parts[1:]:
        shape = shape + p
    return shape.clean()


def plate(variant="intended"):
    x0 = 20 if variant.startswith("flush") else 22    # flush: the return's inner face lies on pad_b's side face
    return (box(-24, 24, -12, 12, 10, 12) + box(x0, x0 + 2, -12, 12, 6, 10) - zcyl(1.5, -15, 0, 10, 12)).clean()


def labelled(shape, label):
    shape.label = label
    return shape


def make_rig(path, variant="intended"):
    kids = [labelled(pan(variant), "pan"), labelled(plate(variant), "plate"), labelled(box(-26, -25, -2, 2, 2, 15), "post")]
    if variant == "cap":
        kids.append(labelled(box(-10, 10, -5, 5, 14.3, 15), "cap"))
    if variant == "flush_cap":
        kids.append(labelled(box(-10, 10, -5, 5, 12.45, 13), "cap"))
    comp = bd.Compound(children=kids)
    comp.label = "variation_rig"
    bd.export_step(comp, path, timestamp="2026-01-01T00:00:00")
    return path


PROJECT = """
[project]
name = "variation7 {name}"
units = "mm"

[inputs]
a = "{step}"

[parts]
plate = {{ input = "a", select = "plate" }}
pan = {{ input = "a", select = "pan" }}
post = {{ input = "a", select = "post" }}
{parts}
[seats.plate_on_pads]
moving = "plate"
base = "pan"
normal = [0, 0, 1]
basis = "test seat: the plate's underside on the two pad tops"
{variation}
[[seats.plate_on_pads.pair]]
name = "pad_a"
moving_near_mm = {near_a}
base_near_mm = {near_a}
{pair_a}
[[seats.plate_on_pads.pair]]
name = "pad_b"
moving_near_mm = [17, 3, 10]
base_near_mm = [17, 3, 10]
{pair_b}
{extra_pairs}
[[state]]
id = "open"
present = "*"
{states}
[[procedure]]
id = "service"
basis = "test procedure"

[[procedure.operation]]
id = "lift_plate"
state = "open"
kind = "lift_off"
seat = "plate_on_pads"
to_mm = {to}
min_clearance_mm = 0.2
near_seat_mm = 0.5
near_seat_floor_mm = 0.05
obstacles = "*"
basis = "declared test values"
{ops}"""


def variation(start="seated", shared="[-0.3, 0.3]", gap="0.0", source="test_value", extra=""):
    return (f'\n[seats.plate_on_pads.variation]\nstart = "{start}"\nshared_mm = {shared}\nseated_gap_mm = {gap}\n'
            f'source = "{source}"\nbasis = "declared test values: unit-test ranges"\n{extra}')


def project(name, variant="intended", var=None, pair_a="", pair_b="", to=12.0, states="", ops="", extra_pairs="",
            near_a="[-18, 3, 10]"):
    step = os.path.join(_DIR, f"rig_{variant}.step")
    if not os.path.exists(step):
        make_rig(step, variant)
    parts = 'cap = { input = "a", select = "cap" }\n' if variant in ("cap", "flush_cap") else ""
    p = os.path.join(_DIR, f"{name}.toml")
    with open(p, "w") as fh:
        fh.write(PROJECT.format(name=name, step=step, parts=parts, variation=variation() if var is None else var,
                                pair_a=pair_a, pair_b=pair_b, to=to, states=states, ops=ops, extra_pairs=extra_pairs,
                                near_a=near_a))
    return p


def run(path):
    t0 = time.time()
    res = run_project(load_project(path), progress=quiet)
    TIMES[os.path.basename(path)] = round(time.time() - t0, 2)
    return res


def op(res, oid="lift_plate"):
    proc = res["procedures"][0]
    o = next(o for o in proc["operations"] if o["id"] == oid)
    return o.get("requirement") or o


def check_faces(tc, res, ff, obstacle_solid, normals=None):
    """SPEC7 2.5 / P7-E4 item 3: first_failure.faces in the phase-6 format on the INPUT solids. A touch or gap: each
    face holds its witness point moved back to the input frame (mover by s along +Z, a support column by its delta).
    An overlap: the two faces, so placed, meet (they bound the overlap)."""
    from motioncheck.step_loader import load_step
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt
    fc = ff["faces"]
    tc.assertEqual(set(fc), {"moving", "obstacle"})
    tc.assertEqual(set(fc["moving"]), {"solid", "face_index"})
    tc.assertEqual(fc["moving"]["solid"], "@1:plate")
    tc.assertEqual(fc["obstacle"]["solid"], obstacle_solid)
    tc.assertNotIn("#", fc["obstacle"]["solid"])                     # an input key, not a derived piece
    leaves = {f"@{lf.slot}:{lf.path}": lf for lf in load_step(res["inputs"][0]["file"]).leaves}
    dz_o = ff["delta_mm"][ff["piece"].split(":", 1)[1]] if ff["piece"].startswith("support:") else 0.0
    faces = {side: replay._faces_by_index(leaves[fc[side]["solid"]].shape, [fc[side]["face_index"]])[0]
             for side in ("moving", "obstacle")}
    if normals is not None:                     # the witness lies on an edge: the faces that face each other
        for side, want in zip(("moving", "obstacle"), normals):
            got = seat._plane_of(seat._face(faces[side]))[0]
            tc.assertEqual([round(x, 9) + 0.0 for x in got], want, side)
    if (ff.get("common_volume_mm3") or 0.0) > 1e-3:
        # an overlap: the two faces meet at the failing pose (they bound the overlap)
        from OCP.gp import gp_Trsf, gp_Vec
        from OCP.TopLoc import TopLoc_Location

        def moved(shape, dz):
            t = gp_Trsf()
            t.SetTranslation(gp_Vec(0, 0, dz))
            return shape.Moved(TopLoc_Location(t))
        d = BRepExtrema_DistShapeShape(moved(faces["moving"], ff["s_mm"]), moved(faces["obstacle"], dz_o))
        tc.assertLessEqual(d.Value(), 1e-6, fc)
        return
    for side, pt, dz in (("moving", ff["witness"]["moving_xyz_mm"], ff["s_mm"]),
                         ("obstacle", ff["witness"]["base_xyz_mm"], dz_o)):
        d = BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(gp_Pnt(pt[0], pt[1], pt[2] - dz)).Vertex(),
                                       faces[side])
        tc.assertLessEqual(d.Value(), 3e-6, (side, fc[side]))


def codes(q, status=None):
    return [r.get("code") for r in q["reasons"] if status is None or r.get("status") == status]


def setUpModule():
    global _DIR
    _DIR = tempfile.mkdtemp(prefix="mc-variation7-")


def tearDownModule():
    shutil.rmtree(_DIR, ignore_errors=True)
    if TIMES:
        sys.stderr.write("\nvariation7 run times (s): " + json.dumps(TIMES) + "\n")


# ---- parsing (SPEC7 2.1) -------------------------------------------------------------------------------

class Parse(unittest.TestCase):
    def load_err(self, **kw):
        with self.assertRaises(SetupError) as cm:
            load_project(project("parse_err", **kw))
        return cm.exception

    def test_valid(self):
        prj = load_project(project("parse_ok", var=variation(shared="[-0.3, 0.3]", gap="0.05"),
                                   pair_b='height_mm = [-0.1, 0.1]\ncontact = "allowed"'))
        vd = prj.seats["plate_on_pads"].variation
        self.assertIsInstance(vd, VariationDef)
        self.assertEqual((vd.start, vd.shared_mm, vd.seated_gap_mm, vd.source), ("seated", (-0.3, 0.3), 0.05,
                                                                                 "test_value"))
        self.assertEqual(vd.pairs["pad_a"], {"height_mm": (0.0, 0.0), "contact": "required"})
        self.assertEqual(vd.pairs["pad_b"], {"height_mm": (-0.1, 0.1), "contact": "allowed"})

    def test_defaults(self):
        prj = load_project(project("parse_def", var='\n[seats.plate_on_pads.variation]\nstart = "installed"\n'
                                                   'seated_gap_mm = 0\nbasis = "b"\n'))
        vd = prj.seats["plate_on_pads"].variation
        self.assertEqual((vd.shared_mm, vd.source), ((0.0, 0.0), "test_value"))

    def test_errors(self):
        cases = [
            (dict(var=variation(start="hovering")), "bad_range"),
            (dict(var=variation(shared="[0.3, -0.3]")), "bad_range"),
            (dict(var=variation(shared="[-5.5, 0]")), "bad_range"),
            (dict(var=variation(shared="[0.1]")), "bad_range"),
            (dict(var=variation(gap="-0.1")), "bad_range"),
            (dict(var=variation(source="guess")), "bad_range"),
            (dict(var='\n[seats.plate_on_pads.variation]\nstart = "seated"\nbasis = "b"\n'), "bad_range"),
            (dict(var='\n[seats.plate_on_pads.variation]\nstart = "seated"\nseated_gap_mm = 0\n'), "bad_range"),
            (dict(var=variation(extra="wobble_mm = 1\n")), "unknown_key"),
            (dict(var="", pair_b="height_mm = [0, 0.1]"), "bad_range"),          # needs a variation table
            (dict(var="", pair_b='contact = "allowed"'), "bad_range"),
            (dict(pair_b='contact = "maybe"'), "bad_range"),
            (dict(pair_b="height_mm = [0.2, 0.1]"), "bad_range"),
            (dict(pair_b="height_mm = [0, 6]"), "bad_range"),
            (dict(pair_b="tilt_deg = 1"), "unknown_key"),
        ]
        for kw, code in cases:
            with self.subTest(kw=kw):
                self.assertEqual(self.load_err(**kw).reason_code, code)

    def test_semantic_hash(self):
        def sem(**kw):
            prj = load_project(project("parse_sem", **kw))
            return seat.semantic_seat(prj, "plate_on_pads")
        plain = sem(var="")
        self.assertNotIn("variation", plain)                 # phase-6 seats keep their semantic form
        a = sem(var=variation(shared="[-0.3, 0.3]"))
        self.assertEqual(a["variation"]["shared_mm"], [-0.3, 0.3])
        self.assertEqual({k: v for k, v in a.items() if k != "variation"}, plain)
        for kw in (dict(var=variation(shared="[-0.3, 0.2]")), dict(var=variation(gap="0.01")),
                   dict(var=variation(start="installed")),
                   dict(pair_b="height_mm = [0, 0.1]"), dict(pair_b='contact = "allowed"')):
            with self.subTest(kw=kw):
                self.assertNotEqual(sem(**kw), a)
        # P7-E2 Q1: basis, note and source are descriptive
        self.assertEqual(sem(var=variation().replace("unit-test ranges", "other words")), a)
        self.assertEqual(sem(var=variation(source="measured")), a)
        self.assertEqual(sem(var=variation(extra='note = "a remark"\n')), a)
        self.assertNotIn("source", a["variation"])
        self.assertEqual(set(a["variation"]), {"start", "shared_mm", "seated_gap_mm", "pairs"})

    def test_operation_semantic_sha(self):
        def sha(**kw):
            return op(run(project("parse_sha", **kw)))["semantic_sha256"]
        plain = op(run(project("parse_sha_plain", var="")))
        p6 = seat.semantic_seat(load_project(project("parse_sha_plain", var="")), "plate_on_pads")
        self.assertNotIn("variation", p6)                  # no table: the phase-6 semantic form
        a = sha(var=variation(shared="[0, 0.1]"))
        self.assertNotEqual(a, plain["semantic_sha256"])
        self.assertEqual(sha(var=variation(shared="[0, 0.1]", source="measured")), a)
        self.assertNotEqual(sha(var=variation(shared="[0, 0.2]")), a)


# ---- exact seating arithmetic (SPEC7 2.3) -------------------------------------------------------------

def vd(start="seated", shared=(0.0, 0.0), gap=0.0, pairs=None):
    pairs = pairs or {"a": ((0.0, 0.0), "required"), "b": ((0.0, 0.0), "required")}
    return VariationDef(start=start, shared_mm=shared, seated_gap_mm=gap, source="test_value", basis="b",
                        pairs={k: {"height_mm": h, "contact": c} for k, (h, c) in pairs.items()})


class Arithmetic(unittest.TestCase):
    def test_seated_gaps(self):
        b = SV.Box(vd(pairs={"a": ((0.0, 0.0), "required"), "b": ((-0.1, 0.1), "required")}, gap=0.15), ["a", "b"])
        self.assertEqual(b.gap_range("a"), (Q(0), Q(1, 10)))
        self.assertEqual(b.gap_range("b"), (Q(0), Q(1, 10)))
        self.assertTrue(b.can_establish("a") and b.can_establish("b"))
        self.assertEqual(b.s0_range(), (Q(0), Q(1, 10)))
        self.assertEqual(b.corner_count(), 2)                     # degenerate ranges count once (P7-E1 Q1)
        c = (Q(0), {"a": Q(0), "b": Q(-1, 10)})
        self.assertEqual((b.s0(c), b.gap(c, "b"), b.established(c)), (Q(0), Q(1, 10), ["a"]))
        self.assertTrue(b.meets(c))

    def test_exact_decimals(self):
        b = SV.Box(vd(shared=(-0.3, 0.3), pairs={"a": ((0.1, 0.2), "required"), "b": ((0.0, 0.0), "allowed")}),
                   ["a", "b"])
        self.assertEqual(b.s0_range(), (Q(-2, 10), Q(5, 10)))         # -0.3 + 0.1, 0.3 + 0.2: exact
        self.assertEqual(b.gap_range("b"), (Q(1, 10), Q(2, 10)))
        self.assertFalse(b.can_establish("b"))                       # 0 < 0.1: pad b never carries first
        self.assertEqual(b.gap_range("a"), (Q(0), Q(0)))

    def test_never_establishes_and_requirement(self):
        b = SV.Box(vd(pairs={"a": ((0.0, 0.0), "required"), "b": ((-0.2, 0.2), "required")}, gap=0.1), ["a", "b"])
        self.assertEqual(b.gap_range("a")[1], Q(2, 10))
        self.assertTrue(b.feasible())
        self.assertEqual(b.gap_range_ok("a"), (Q(0), Q(1, 10)))        # the requirement caps the gap
        self.assertEqual(b.s0_range_ok(), (Q(0), Q(1, 10)))
        self.assertIsNone(b.cfg_s0(Q(15, 100)))
        c = b.cfg_s0(Q(1, 10))
        self.assertTrue(b.meets(c) and b.s0(c) == Q(1, 10))

    def test_installed(self):
        b = SV.Box(vd(start="installed", pairs={"a": ((0.0, 0.0), "required"), "b": ((0.0, 0.05), "required")}),
                   ["a", "b"])
        self.assertEqual(b.s0_range(), (Q(0), Q(0)))
        self.assertEqual(b.gap_range("b"), (Q(-5, 100), Q(0)))
        self.assertTrue(b.can_establish("b"))
        low = SV.Box(vd(start="installed", pairs={"a": ((0.0, 0.0), "required"), "b": ((-0.2, -0.1), "allowed")}),
                     ["a", "b"])
        self.assertFalse(low.can_establish("b"))                     # max delta < 0 (P7-E1 Q6)
        self.assertEqual(low.gap_range("b"), (Q(1, 10), Q(2, 10)))
        req = SV.Box(vd(start="installed", gap=0.05, pairs={"a": ((-0.2, 0.0), "required")}), ["a"])
        self.assertEqual(req.gap_range_ok("a"), (Q(0), Q(5, 100)))

    def test_realize_random(self):
        """Every realizing configuration is in the box, meets the requirement and hits its target exactly; the
        feasible ranges agree with a brute-force rational grid."""
        rnd = random.Random(7)
        grid = [Q(k, 20) for k in range(-6, 7)]
        for trial in range(120):
            start = rnd.choice(["seated", "installed"])
            names = ["a", "b", "c"][:rnd.choice([1, 2, 3])]
            pairs = {}
            for k in names:
                lo, hi = sorted(rnd.sample(grid, 2))
                pairs[k] = ((float(lo), float(hi)), rnd.choice(["required", "required", "allowed"]))
            sl, sh = sorted(rnd.sample(grid, 2))
            b = SV.Box(vd(start=start, shared=(float(sl), float(sh)), gap=float(rnd.choice(grid[6:])), pairs=pairs),
                       names)
            pts = [(s, dict(zip(names, es))) for s in [x for x in grid if b.sl <= x <= b.sh]
                   for es in __import__("itertools").product(*[[x for x in grid if b.l[k] <= x <= b.h[k]]
                                                              for k in names])]
            ok = [c for c in pts if b.meets(c)]
            if not ok:
                continue
            self.assertTrue(b.feasible())
            r = b.s0_range_ok()
            self.assertLessEqual(r[0], min(b.s0(c) for c in ok))
            self.assertGreaterEqual(r[1], max(b.s0(c) for c in ok))
            for target in (r[0], r[1], (r[0] + r[1]) / 2):
                c = b.cfg_s0(target)
                self.assertIsNotNone(c, (trial, target))
                self.assertTrue(b.in_box(c) and b.meets(c) and b.s0(c) == target)
            for j in names:
                g = b.gap_range_ok(j)
                self.assertLessEqual(g[0], min(b.gap(c, j) for c in ok))
                self.assertGreaterEqual(g[1], max(b.gap(c, j) for c in ok))
                for target in (g[0], g[1], (g[0] + g[1]) / 2):
                    c = b.cfg_gap(j, target)
                    self.assertIsNotNone(c, (trial, j, target, start, pairs))
                    self.assertTrue(b.in_box(c) and b.meets(c) and b.gap(c, j) == target)
            u = b.realize_u(names[0], 0.3, 0, 1.0)
            if u is not None:
                c, s0, t = u
                self.assertEqual(b.gap(c, names[0]) + t, Q("0.3"))
                self.assertTrue(0 <= t <= 1)


# ---- the certificate on analytic geometry ---------------------------------------------------------------

class SharedShift(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = run(project("shared"))
        cls.q = op(cls.res)
        cls.r = cls.q["result"]
        cls.v = cls.r["variation"]

    def test_pass_and_output(self):
        self.assertEqual(self.q["verdict"], "PASS", self.r["reasons"])
        self.assertEqual(self.r["verdict"], "PASS")
        v = self.v
        self.assertEqual(v["label"], "modeled ranges: declared test values, not measured")
        self.assertEqual(v["model"], "parallel planar supports, height error along n (phase7/SPEC.md 2.2)")
        self.assertEqual((v["start"], v["shared_mm"], v["box_corners"]), ("seated", [-0.3, 0.3], 2))
        self.assertEqual(v["s_range_mm"], [-0.3, 12.3])
        self.assertEqual([p["name"] for p in v["pairs"]], ["pad_a", "pad_b"])
        self.assertIsNone(v["first_failure"])
        self.assertIsNone(v["first_unproved"])
        self.assertTrue(v["claims"] and "height-variation box" in v["claims"][0])
        self.assertIn("ranges are test values (declared, not measured)", v["not_claimed"])
        self.assertIn("tilt", v["not_claimed"])
        self.assertEqual(self.r["claims"], v["claims"])
        json.dumps(self.q)

    def test_seating_report(self):
        st = self.v["seating"]
        self.assertEqual((st["status"], st["requirement_mm"], st["s0_range_mm"]), ("met", 0.0, [-0.3, 0.3]))
        self.assertEqual([p["gap_range_mm"] for p in st["pairs"]], [[0.0, 0.0], [0.0, 0.0]])
        self.assertTrue(all(p["can_establish"] for p in st["pairs"]))
        self.assertEqual(len(st["corners"]), 2)
        self.assertEqual(st["nominal"]["in_range"], True)
        self.assertEqual(st["nominal"]["established_by"], ["pad_a", "pad_b"])

    def test_split(self):
        sp = self.v["split"]
        self.assertTrue(sp["verified"])
        cols = {c["pair"]: c for c in sp["columns"]}
        self.assertAlmostEqual(cols["pad_a"]["volume_mm3"], (100 - math.pi * 1.6 ** 2) * 10, places=3)
        self.assertAlmostEqual(cols["pad_b"]["volume_mm3"], 1000.0, places=3)
        self.assertAlmostEqual(sp["rest_volume_mm3"] + sum(c["volume_mm3"] for c in sp["columns"]),
                               sp["base_volume_mm3"], places=3)
        self.assertEqual(sp["prism_depth_mm"], 11.0)

    def test_proofs(self):
        P_ = self.v["proofs"]
        self.assertEqual([(e["piece"], e["status"]) for e in P_["supports"]],
                         [("support:pad_a", "PASS"), ("support:pad_b", "PASS")])
        self.assertEqual(P_["supports"][0]["u_range_mm"], [0.0, 12.0])
        self.assertEqual(P_["base_rest"]["status"], "PASS")
        self.assertEqual(P_["base_rest"]["s_range_mm"], [-0.3, 12.3])
        oth = {e["piece"]: e for e in P_["others"]}
        self.assertEqual(oth["other:@1:post"]["status"], "PASS")
        self.assertGreaterEqual(oth["other:@1:post"]["certified_lower_bound_mm"], 0.205)
        self.assertEqual(self.v["continuity"]["status"], "PASS")

    def test_phase6_blocks_nominal(self):
        self.assertEqual(self.r["nominal"]["in_range"], True)
        self.assertEqual(self.r["nominal"]["verdict"], "PASS")
        for k in ("seat", "seated", "separation", "near_seat", "clear_segment", "others", "limiting"):
            self.assertIn(k, self.r)
        items = {it["kind"]: it for it in self.q["items"]}
        self.assertIn("seat_variation", items)
        self.assertEqual(items["seat_variation"]["status"], "PASS")
        self.assertIsNotNone(items["seat_variation"]["margin_proved_mm"])

    def test_report(self):
        html = seat_report.render_lift_off(self.res["procedures"][0]["operations"][0])
        self.assertIn('data-mc-panel="lift-off-variation"', html)
        self.assertIn("modeled ranges: declared test values, not measured", html)
        self.assertIn("support:pad_a", html)
        evil = json.loads(json.dumps(self.q))
        evil["result"]["variation"]["pairs"][0]["name"] = "<script>x</script>"
        evil["result"]["variation"]["seating"]["pairs"][0]["name"] = "<script>x</script>"
        self.assertNotIn("<script>x", seat_report.render_lift_off(evil))
        lines = self.res["procedures"][0]["summary"]["lines"]
        self.assertTrue(any(ln.strip().startswith("variation (modeled ranges") for ln in lines), lines)
        from motioncheck.project_report import format_project_text, render_project
        self.assertIn("seating met", format_project_text(self.res))
        self.assertIn("lift-off-variation", render_project(self.res))


class OnePad(unittest.TestCase):
    def test_within_requirement(self):
        q = op(run(project("onepad", var=variation(shared="[0, 0]", gap="0.15", source="measured"),
                           pair_b="height_mm = [-0.1, 0.1]")))
        v = q["result"]["variation"]
        self.assertEqual(q["verdict"], "PASS", q["reasons"])
        self.assertEqual((v["source"], v["label"]), ("measured", "modeled ranges: measured"))
        self.assertNotIn("ranges are test values (declared, not measured)", v["not_claimed"])
        st = v["seating"]
        self.assertEqual([p["gap_range_mm"] for p in st["pairs"]], [[0.0, 0.1], [0.0, 0.1]])
        self.assertEqual(st["s0_range_mm"], [0.0, 0.1])
        corners = {tuple(c["configuration"]["pairs"].values()): c for c in st["corners"]}
        self.assertEqual(corners[(0.0, 0.1)]["established_by"], ["pad_b"])
        self.assertEqual(corners[(0.0, -0.1)]["established_by"], ["pad_a"])
        self.assertEqual(corners[(0.0, -0.1)]["gaps_mm"], {"pad_a": 0.0, "pad_b": 0.1})

    def test_needs_tilt(self):
        q = op(run(project("tilt", var=variation(shared="[0, 0]", gap="0.1"), pair_b="height_mm = [-0.2, 0.2]")))
        v = q["result"]["variation"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertEqual(sorted(set(codes(q))), ["seating_requirement_unmet"])
        self.assertEqual(v["seating"]["status"], "unmet")
        self.assertEqual([e["status"] for e in v["proofs"]["supports"]], ["PASS", "PASS"])   # P7-E1 Q8: still run
        self.assertEqual(v["proofs"]["base_rest"]["status"], "PASS")
        fu = v["first_unproved"]
        self.assertEqual((fu["code"], fu["piece"]), ("seating_requirement_unmet", "seating"))
        self.assertAlmostEqual(fu["gap_mm"], 0.2)
        self.assertIsNone(v["first_failure"])


class Ledge(unittest.TestCase):
    """The part rests on a ledge (rest of the base) before reaching the pads when they print short."""

    @classmethod
    def setUpClass(cls):
        cls.res = run(project("ledge", "ledge", var=variation(shared="[-0.5, 0.1]")))
        cls.q = op(cls.res)
        cls.v = cls.q["result"]["variation"]

    def test_fail_undeclared_contact(self):
        self.assertEqual(self.q["verdict"], "FAIL")
        ff = self.v["first_failure"]
        self.assertEqual((ff["kind"], ff["piece"], ff["s_mm"], ff["t_mm"]), ("undeclared_contact", "base_rest", -0.5, 0.0))
        self.assertEqual(ff["configuration"], {"shared_mm": -0.5, "pairs": {"pad_a": 0.0, "pad_b": 0.0}})
        self.assertAlmostEqual(ff["first_touch_s_mm"], -0.3, places=5)
        self.assertAlmostEqual(ff["covers"]["shared_mm"][1], -0.3, places=5)
        self.assertIn("rests on undeclared geometry", ff["message"])
        self.assertAlmostEqual(ff["common_volume_mm3"], 8 * 0.2, places=4)           # 2 x 4 under the return
        self.assertEqual(self.v["proofs"]["base_rest"]["status"], "FAIL")
        self.assertEqual([e["status"] for e in self.v["proofs"]["supports"]], ["PASS", "PASS"])
        self.assertEqual(self.q["result"]["nominal"]["verdict"], "PASS")       # the nominal configuration is clear
        self.assertNotIn("variation_unsupported", codes(self.q))                # away from every support face
        check_faces(self, self.res, ff, "@1:pan")
        self.assertTrue(self.q["record"]["gate"]["verified_failure"])

    def test_witness_replays(self):
        ff = self.v["first_failure"]
        w = next(w for w in self.q["witnesses"] if w["id"] == ff["witness_id"])
        self.assertEqual(w["variation"]["piece"], "base_rest")
        self.assertEqual(w["obstacle"]["solids"], ["@1:pan#base_rest"])
        self.assertEqual(w["pose"]["mover_translation_mm"], [0.0, 0.0, -0.5])
        rep = replay.replay(self.res, base_dir=_DIR)
        self.assertEqual(rep["exit"], 0, [x.get("message") for x in rep["witnesses"]])
        bad = json.loads(json.dumps(self.res))
        wb = next(x for x in op(bad)["witnesses"] if x["id"] == ff["witness_id"])
        wb["variation"]["configuration"]["shared_mm"] = 0.1
        wb["pose"]["mover_translation_mm"] = [0.0, 0.0, 0.1]
        self.assertEqual(replay.replay(bad, witness_ids=[ff["witness_id"]], base_dir=_DIR)["exit"], 1)


class SupportEdge(unittest.TestCase):
    """P7-E2 Q5: geometry adjoining a support face's edge stays in the rest of the base under the rigid-column model."""

    def test_chamfered_pad_is_not_a_fail(self):
        res = run(project("chamfer", "chamfer", var=variation(shared="[-0.2, 0.2]")))
        q = op(res)
        v = q["result"]["variation"]
        self.assertEqual(q["result"]["nominal"]["verdict"], "PASS", q["result"]["nominal"]["reasons"])   # patch boundary
        self.assertEqual(q["verdict"], "INCONCLUSIVE", v["first_failure"])
        self.assertIsNone(v["first_failure"])
        self.assertEqual(codes(q, "FAIL"), [])
        self.assertIn("variation_unsupported", codes(q))
        msg = next(r["message"] for r in q["reasons"] if r["code"] == "variation_unsupported")
        self.assertIn("geometry adjoining support pad_b's edge is outside its column; the rigid-column model does not "
                      "move it", msg)
        self.assertEqual(v["proofs"]["base_rest"]["status"], "INCONCLUSIVE")
        self.assertEqual([e["status"] for e in v["proofs"]["supports"]], ["PASS", "PASS"])
        self.assertTrue(v["split"]["verified"])
        cols = {c["pair"]: c for c in v["split"]["columns"]}
        self.assertAlmostEqual(cols["pad_b"]["volume_mm3"], 81 * 10, places=3)    # the flat top's prism, Z 0..10

    def test_chamfer_edge_touch(self):
        q = op(run(project("chamfer_touch", "chamfer", var=variation(shared="[0, 0.2]"))))   # touches, never overlaps
        self.assertEqual(q["verdict"], "INCONCLUSIVE", q["result"]["variation"]["first_failure"])
        self.assertEqual(codes(q, "FAIL"), [])
        self.assertIn("variation_unsupported", codes(q))

    def test_ledge_beside_a_chamfered_pad_still_fails(self):
        res = run(project("chamfer_ledge", "chamfer_ledge", var=variation(shared="[-0.5, 0.1]")))
        q = op(res)
        ff = q["result"]["variation"]["first_failure"]
        self.assertEqual(q["verdict"], "FAIL")
        self.assertEqual((ff["kind"], ff["piece"], ff["s_mm"]), ("undeclared_contact", "base_rest", -0.5))
        rep = replay.replay(res, witness_ids=[ff["witness_id"]], base_dir=_DIR)
        self.assertEqual(rep["exit"], 0, rep["witnesses"])


class Cap(unittest.TestCase):
    def test_collision_only_within_range(self):
        nominal = op(run(project("cap_nominal", "cap", var="", to=2.0)))
        self.assertEqual(nominal["verdict"], "PASS", nominal["reasons"])
        self.assertNotIn("variation", nominal["result"])
        res = run(project("cap_shift", "cap", var=variation(shared="[-0.1, 0.2]"), to=2.0))
        q = op(res)
        v = q["result"]["variation"]
        self.assertEqual(q["verdict"], "FAIL")
        ff = v["first_failure"]
        self.assertEqual((ff["piece"], ff["kind"]), ("other:@1:cap", "below_minimum"))
        self.assertAlmostEqual(ff["s_mm"], 2.105, delta=0.003)            # 14.3 - (12 + s) < 0.2 - 0.005
        self.assertAlmostEqual(ff["s0_mm"], 0.2)
        self.assertLess(ff["distance_mm"], 0.195)
        check_faces(self, res, ff, "@1:cap", normals=([0.0, 0.0, 1.0], [0.0, 0.0, -1.0]))
        rep = replay.replay(res, witness_ids=[ff["witness_id"]], base_dir=_DIR)
        self.assertEqual(rep["exit"], 0, rep["witnesses"])

    def test_violation_only_beyond_requirement_is_not_fail(self):
        """pad_b up to 0.4 tall: the cap is reached only when pad_b establishes 0.105 mm or more above pad_a, which
        the seating requirement (0.1 mm) excludes: INCONCLUSIVE, never FAIL (SPEC7 2.4)."""
        q = op(run(project("cap_unmet", "cap", var=variation(shared="[0, 0]", gap="0.1"), to=2.0,
                           pair_b="height_mm = [0, 0.4]")))
        v = q["result"]["variation"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE", v["first_failure"])
        self.assertIsNone(v["first_failure"])
        self.assertIn("seating_requirement_unmet", codes(q))
        cap = next(e for e in v["proofs"]["others"] if e["piece"] == "other:@1:cap")
        self.assertEqual(cap["status"], "INCONCLUSIVE")
        self.assertTrue(any(u["code"] == "seating_requirement_unmet" for u in cap["unproved"]))


class Installed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = run(project("installed", var=variation(start="installed", shared="[0, 0]"),
                              pair_b="height_mm = [0, 0.05]"))
        cls.q = op(cls.res)
        cls.v = cls.q["result"]["variation"]

    def test_penetration(self):
        self.assertEqual(self.q["verdict"], "FAIL")
        ff = self.v["first_failure"]
        self.assertEqual((ff["kind"], ff["piece"], ff["u_mm"]), ("seat_penetration", "support:pad_b", -0.05))
        self.assertEqual(ff["configuration"]["pairs"], {"pad_a": 0.0, "pad_b": 0.05})
        check_faces(self, self.res, ff, "@1:pan")
        self.assertAlmostEqual(ff["common_volume_mm3"], 100 * 0.05, places=4)
        self.assertEqual(ff["bracket_mm"][0], -0.05)
        self.assertAlmostEqual(ff["bracket_mm"][1], 0.0, delta=0.003)
        st = self.v["seating"]
        self.assertEqual(st["s0_range_mm"], [0.0, 0.0])
        self.assertEqual(st["pairs"][1]["gap_range_mm"], [-0.05, 0.0])
        self.assertTrue(st["pairs"][1]["can_establish"])
        self.assertEqual(self.v["proofs"]["supports"][0]["status"], "PASS")

    def test_replay(self):
        rep = replay.replay(self.res, base_dir=_DIR)
        self.assertEqual(rep["exit"], 0, [x.get("message") for x in rep["witnesses"]])
        w = next(x for x in self.q["witnesses"] if x.get("variation"))
        self.assertEqual(w["pose"]["obstacle_translation_mm"], [0.0, 0.0, 0.05])
        self.assertEqual(sorted(w["variation"]["column_faces"]), ["pad_a", "pad_b"])
        self.assertEqual(w["variation"]["piece"], "support:pad_b")
        self.assertEqual(w["obstacle"]["solids"], ["@1:pan#support:pad_b"])


class ColumnContact(unittest.TestCase):
    def test_undeclared_contact_with_a_column(self):
        res = run(project("flush", "flush", var=variation(shared="[-0.1, 0.1]")))
        q = op(res)
        v = q["result"]["variation"]
        self.assertEqual(q["verdict"], "FAIL")
        ff = v["first_failure"]
        self.assertEqual((ff["kind"], ff["piece"], ff["u_mm"], ff["t_mm"]), ("undeclared_contact", "support:pad_b", 0.0,
                                                                              0.0))
        self.assertEqual(q["result"]["nominal"]["verdict"], "FAIL")         # the nominal sees it too
        check_faces(self, res, ff, "@1:pan")
        w = next(x for x in q["witnesses"] if x["id"] == ff["witness_id"])
        self.assertTrue(w["obstacle"]["faces"])                              # a face of the derived column
        self.assertEqual(w["obstacle"]["solids"], ["@1:pan#support:pad_b"])
        rep = replay.replay(res, base_dir=_DIR)
        self.assertEqual(rep["exit"], 0, [x.get("message") for x in rep["witnesses"]])


class FirstAcrossPieces(unittest.TestCase):
    def test_smallest_realized_lift(self):
        """P7-E2 Q8: the cap is first violated at s = 0.255 (realized t = 0.255); the lowered pad_b's flush side
        contact at u = 0.5 is realized at t = 0. Across pieces the smallest t* comes first."""
        res = run(project("order", "flush_cap", var=variation(shared="[0, 0]"), to=2.0,
                          pair_b='height_mm = [-0.5, -0.5]\ncontact = "allowed"'))
        q = op(res)
        v = q["result"]["variation"]
        self.assertEqual(q["verdict"], "FAIL")
        ff = v["first_failure"]
        self.assertEqual((ff["piece"], ff["kind"], ff["u_mm"], ff["t_mm"]), ("support:pad_b", "undeclared_contact", 0.5,
                                                                              0.0))
        cap = next(e for e in v["proofs"]["others"] if e["piece"] == "other:@1:cap")
        self.assertEqual(cap["status"], "FAIL")
        self.assertEqual(len([w for w in q["witnesses"] if w.get("variation")]), 2)
        rep = replay.replay(res, base_dir=_DIR)
        self.assertEqual(rep["exit"], 0, [x.get("message") for x in rep["witnesses"]])


class Budget(unittest.TestCase):
    def test_spent_budget_is_never_pass(self):
        from motioncheck.project_types import ToleranceBudget
        res = run_project(load_project(project("budget")), progress=quiet,
                          budget=ToleranceBudget(max_seconds_per_requirement=1e-9))
        q = op(res)
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("search_limit", codes(q))


class NeverEstablishes(unittest.TestCase):
    def test_lowered_allowed_support(self):
        """pad_b allowed, always 0.02-0.03 mm below pad_a: its column runs from u = 0.02; the declared pair and its
        rim separate like the seat and are exempt from the near-seat floor, so this is not a failure."""
        q = op(run(project("lowered", var=variation(shared="[0, 0]"), pair_b='height_mm = [-0.03, -0.02]\n'
                                                                              'contact = "allowed"')))
        v = q["result"]["variation"]
        self.assertEqual(q["verdict"], "PASS", v["reasons"])
        sb = v["proofs"]["supports"][1]
        self.assertFalse(sb["can_establish"])
        self.assertEqual(sb["lift_from_u_mm"], 0.02)
        self.assertEqual(sb["near_seat"]["interval_mm"], [0.02, 0.52])
        self.assertEqual(q["result"]["nominal"]["in_range"], False)
        self.assertEqual(q["result"]["near_seat"]["note"], "nominal configuration out of the declared range")
        self.assertEqual([it["kind"] for it in q["items"]], ["seat_variation"])

    def test_lowered_support_with_side_contact(self):
        """The same lowered pad_b with the return flush against its side: only the declared pair is exempt; the side
        contact is found from u = 0.02 and realized at the determined pose (t = 0) of a configuration in range."""
        res = run(project("lowered_flush", "flush", var=variation(shared="[0, 0]"),
                          pair_b='height_mm = [-0.03, -0.02]\ncontact = "allowed"'))
        q = op(res)
        v = q["result"]["variation"]
        self.assertEqual(q["verdict"], "FAIL")
        ff = v["first_failure"]
        self.assertEqual((ff["piece"], ff["kind"], ff["u_mm"], ff["t_mm"]), ("support:pad_b", "undeclared_contact", 0.02,
                                                                              0.0))
        self.assertAlmostEqual(ff["configuration"]["pairs"]["pad_b"], -0.02)
        rep = replay.replay(res, witness_ids=[ff["witness_id"]], base_dir=_DIR)
        self.assertEqual(rep["exit"], 0, rep["witnesses"])


class Unsupported(unittest.TestCase):
    def test_overlapping_prisms(self):
        q = op(run(project("overlap", extra_pairs='[[seats.plate_on_pads.pair]]\nname = "pad_b2"\n'
                                                  'moving_near_mm = [12, -3, 10]\nbase_near_mm = [12, -3, 10]\n')))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("variation_unsupported", codes(q))
        self.assertEqual(codes(q, "FAIL"), [])

    def test_curved_pad(self):
        q = op(run(project("curved", "curved", near_a="[-15, 3, 10]")))
        v = q["result"]["variation"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("seat_unsupported", codes(q))
        self.assertFalse(v["evaluated"])
        self.assertEqual(v["first_unproved"]["piece"], "precondition")

    def test_kernel_failure_split(self):
        with mock.patch.object(replay, "variation_pieces", side_effect=RuntimeError("injected")):
            q = op(run(project("kernel_split")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("kernel_failure", codes(q))
        self.assertFalse(q["result"]["variation"]["evaluated"])

    def test_unverified_split(self):
        real = replay.variation_pieces

        def lossy(base, prisms):            # the rest of the base loses a solid: the volume sum does not close
            out = real(base, prisms)
            out["per_base"][0]["rest"].pop()
            out["rest"].pop()
            return out
        with mock.patch.object(replay, "variation_pieces", side_effect=lossy):
            q = op(run(project("kernel_vol")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("kernel_failure", codes(q))
        self.assertFalse(q["result"]["variation"]["split"]["verified"])


class Transitions(unittest.TestCase):
    STATES = ('\n[[state]]\nid = "plate_off"\nfrom = "open"\nremove = ["plate"]\n'
              'checked_by = { plate = {chain} }\ncleared = { plate = "escape" }\n')
    PROBE = ('\n[[procedure.operation]]\nid = "probe"\nstate = "plate_off"\nkind = "clearance"\nparts = ["post"]\n'
             'against = ["pan"]\nmin_clearance_mm = 0.1\n')

    def trans(self, name, var, chain='"lift_plate"', ops=""):
        res = run(project(name, var=var, to=10.4, states=self.STATES.replace("{chain}", chain), ops=self.PROBE + ops))
        return next(t for t in res["procedures"][0]["transitions"] if t["key"] == "plate_off/plate"), res

    def test_lowest_end_pose(self):
        # the return's underside (Z 6) ends at 16.4 + s_lo; the wall top is Z 16, floor 0.2
        t, _ = self.trans("escape_nominal", variation(shared="[0, 0.3]"))
        self.assertEqual(t["credit"], "granted", t["evidence"])
        seg = t["checks"]["segments"][0]
        self.assertEqual(seg["variation_end"]["end"], "lowest")
        t, _ = self.trans("escape_low", variation(shared="[-0.3, 0]"))
        self.assertEqual(t["credit"], "incomplete")
        self.assertIn("transition_destination_unreached", t["codes"])
        self.assertAlmostEqual(t["checks"]["destination"]["end_translation_mm"][2], 10.1)

    def test_conservative_escape(self):
        """P7-E2 Q3: (min(s_lo, min_j g_min_j) + T) n against the whole nominal base. Here s_lo = 0.1 > g_min = 0: the
        conservative end is T = 10.15 (the return 0.15 mm above the wall top, floor 0.2), not s_lo + T = 10.25."""
        res = run(project("escape_cons", var=variation(shared="[0.1, 0.2]"), to=10.15,
                          states=self.STATES.replace("{chain}", '"lift_plate"'), ops=self.PROBE))
        t = next(t for t in res["procedures"][0]["transitions"] if t["key"] == "plate_off/plate")
        ve = t["checks"]["segments"][0]["variation_end"]
        self.assertEqual((ve["end"], ve["rule"]), ("lowest", "conservative"))
        self.assertEqual((ve["s_lo_mm"], ve["g_min_mm"], ve["offset_mm"]), (0.1, {"pad_a": 0.0, "pad_b": 0.0}, 10.15))
        self.assertAlmostEqual(t["checks"]["destination"]["end_translation_mm"][2], 10.15)
        self.assertIn("transition_destination_unreached", t["codes"])
        self.assertEqual(t["credit"], "incomplete")
        far, rec = SV.escape_end(load_project(project("escape_inst", var=variation(start="installed", shared="[0, 0]"),
                                                      pair_b="height_mm = [0, 0.05]")).seats["plate_on_pads"].variation, 10)
        self.assertAlmostEqual(far, 9.95)                  # installed: a column raised 0.05 mm

    def test_unsupported_seat_uses_the_nominal_end(self):
        res = run(project("escape_curved", "curved", near_a="[-15, 3, 10]", to=10.4,
                          states=self.STATES.replace("{chain}", '"lift_plate"'), ops=self.PROBE))
        t = next(t for t in res["procedures"][0]["transitions"] if t["key"] == "plate_off/plate")
        self.assertEqual(t["checks"]["segments"][0]["variation_end"]["end"], "nominal")
        self.assertEqual(t["checks"]["segments"][0]["variation_end"]["rule"], "nominal")
        self.assertAlmostEqual(t["checks"]["destination"]["end_translation_mm"][2], 10.4)
        self.assertEqual(t["credit"], "unresolved")

    def test_not_last_segment(self):
        mv = ('\n[[procedure.operation]]\nid = "slide"\nstate = "open"\nkind = "move"\nmoving = "plate"\n'
              'direction = [0, 0, 1]\nfrom_mm = 10.4\nto_mm = 11\nmin_clearance_mm = 0.2\nobstacles = "*"\n')
        t, _ = self.trans("not_last", variation(shared="[0, 0]"), chain='["lift_plate", "slide"]', ops=mv)
        self.assertIn("transition_gap", t["codes"])
        self.assertIn("must be the last segment of its chain", t["evidence"])
        self.assertEqual(t["checks"]["continuity"]["variation_not_last"], ["lift_plate"])
        self.assertNotEqual(t["credit"], "granted")


class NoVariationUnchanged(unittest.TestCase):
    def test_phase6_result_keys(self):
        q = op(run(project("plain", var="")))
        r = q["result"]
        self.assertEqual(q["verdict"], "PASS", r["reasons"])
        self.assertNotIn("variation", r)
        self.assertNotIn("nominal", r)
        self.assertNotIn("lift_off:variation", [it["key"] for it in q["items"]])
        self.assertTrue(all(not w.get("variation") for w in q["witnesses"]))


if __name__ == "__main__":
    unittest.main()
