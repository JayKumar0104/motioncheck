"""Phase-8 levels lane (phase8/SPEC.md 1, errata P8-E1..E3): multi-level and standoff seats. Own analytic fixtures
only, built here in a temporary folder (never examples/phase8/ or lanes/review8/).

Two-level rig "lv" (mm; lift +Z from 0 to 12; floor 0.2, near-seat 0.5, near-seat floor 0.025, band 0.005):
  pan     floor X[-30,30] Y[-20,20] Z[0,2]; rim pads A X[-20,-10] Y[-5,5] Z[2,10] and B X[-8,-4] Y[-5,5] Z[2,10];
          tower X[10,16] Y[-3,3] Z[2,18]
  cover   lower slab X[-24,0] Y[-8,8] Z[10,12] on both rim pads (level rim, Z 10); web X[-2,0] Y[-8,8] Z[12,18];
          upper slab X[-2,24] Y[-8,8] Z[18,20] on the tower top (level tower, Z 18)
  post    X[26,27] Y[-2,2] Z[2,25], a separate solid 2 mm from the cover (an evaluated other obstacle)
Variants: catch (a column X[-28,-26] Y[-2,2] Z[2,16] fused to the pan with an overhang X[-27,-22] Y[-2,2] Z[15,16]
reaching 2 mm over the lower slab's end: met only for t in (3, 6), both ends clear); slide (the upper slab ends at
X 16, flush with the tower's +X face, and a wall leaning away at 45 deg starts at the tower's top edge: a sliding
patch-boundary contact at the tower level).
Standoff rig "so": a socket X[-5,5] Y[-5,5] Z[0,10] and a block X[-4,4] Y[-4,4] Z[10.005,14] standing 0.005 mm off it
(level headers, offset 10.005, gap 0.005)."""
import json
import math
import os
import shutil
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import build123d as bd  # noqa: E402

from motioncheck import replay, seat  # noqa: E402
from motioncheck.errors import SetupError  # noqa: E402
from motioncheck.project import load_project, run_project  # noqa: E402

_DIR = None
MIN = (bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)
TIMES = {}


def quiet(*_):
    pass


def box(x0, x1, y0, y1, z0, z1):
    return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=MIN).moved(bd.Location((x0, y0, z0)))


def prism_xz(points, y0, y1):
    face = bd.Face(bd.Wire.make_polygon([bd.Vector(x, y0, z) for x, z in points], close=True))
    return bd.Solid.extrude(face, bd.Vector(0, y1 - y0, 0))


def union(parts):
    s = parts[0]
    for p in parts[1:]:
        s = s + p
    return s.clean()


def labelled(shape, label):
    shape.label = label
    return shape


def lv_rig(path, variant):
    pan = [box(-30, 30, -20, 20, 0, 2), box(-20, -10, -5, 5, 2, 10), box(-8, -4, -5, 5, 2, 10),
           box(10, 16, -3, 3, 2, 18)]
    if variant.startswith("lipslide"):  # pad A's top reaches X -21 over a wedge sloping to (X -20, Z 9)
        pan.append(prism_xz([(-21, 10), (-20, 10), (-20, 9)], -5, 5))
    if variant == "lipslide_hook":      # a hook 0.3 mm over the lower slab's top (Z 12): a near-seat violation
        pan += [box(-28, -26, -2, 2, 2, 13.3), box(-27, -22, -2, 2, 12.3, 13.3)]
    if variant == "catch":
        pan += [box(-28, -26, -2, 2, 2, 16), box(-27, -22, -2, 2, 15, 16)]
    if variant == "slide":
        pan.append(prism_xz([(16, 2), (16, 18), (18, 20), (19, 20), (19, 2)], -3, 3))
    if variant == "sleeve":         # a wall 0.25 mm beside the lower slab's end face, all along a 24 mm lift
        pan.append(box(-26, -24.25, -8, 8, 2, 37))
    end = 16 if variant == "slide" else 24
    cparts = [box(-24, 0, -8, 8, 10, 12), box(-2, 0, -8, 8, 12, 18), box(-2, end, -8, 8, 18, 20)]
    if variant.startswith("lipslide"):  # a lip below the slab whose inner face X -21 rests on pad A's top edge
        cparts.append(box(-23, -21, -8, 8, 9.8, 10))
    cover = union(cparts)
    kids = [labelled(union(pan), "pan"), labelled(cover, "cover"), labelled(box(26, 27, -2, 2, 2, 25), "post")]
    comp = bd.Compound(children=kids)
    comp.label = "levels_rig"
    bd.export_step(comp, path, timestamp="2026-01-01T00:00:00")


def so_rig(path, variant):
    z = 10.0 if variant == "touch" else 10.005
    kids = [labelled(box(-5, 5, -5, 5, 0, 10), "socket"), labelled(box(-4, 4, -4, 4, z, 14), "block")]
    comp = bd.Compound(children=kids)
    comp.label = "standoff_rig"
    bd.export_step(comp, path, timestamp="2026-01-01T00:00:00")


LV = """
[project]
name = "levels8 {name}"
units = "mm"

[inputs]
a = "{step}"

[parts]
cover = {{ input = "a", select = "cover" }}
pan = {{ input = "a", select = "pan" }}
post = {{ input = "a", select = "post" }}

[seats.cover_on_pan]
moving = "cover"
base = "pan"
normal = [0, 0, 1]
basis = "test seat: rim pads at Z 10, tower at Z 18"
{variation}
{levels}
{pairs}
[[state]]
id = "open"
present = "*"

[[procedure]]
id = "service"
basis = "test procedure"

[[procedure.operation]]
id = "lift_cover"
state = "open"
kind = "lift_off"
seat = "cover_on_pan"
to_mm = {to_mm}
min_clearance_mm = 0.2
near_seat_mm = 0.5
near_seat_floor_mm = 0.025
obstacles = "*"
basis = "declared test values"
"""

LEVELS2 = """[[seats.cover_on_pan.level]]
name = "rim"
offset_mm = 10.0

[[seats.cover_on_pan.level]]
name = "tower"
offset_mm = 18.0
gap_mm = 0.0
"""

PAIR = """[[seats.cover_on_pan.pair]]
name = "{name}"
{level}moving_near_mm = {p}
base_near_mm = {p}
"""
PAIRS = {"pad_a": ("rim", "[-15, 0, 10]"), "pad_b": ("rim", "[-6, 0, 10]"), "tower": ("tower", "[13, 0, 18]")}

SO = """
[project]
name = "levels8 {name}"
units = "mm"

[inputs]
a = "{step}"

[parts]
block = {{ input = "a", select = "block" }}
socket = {{ input = "a", select = "socket" }}

[seats.block_on_socket]
moving = "block"
base = "socket"
normal = [0, 0, 1]
{variation}
[[seats.block_on_socket.level]]
name = "headers"
offset_mm = 10.005
gap_mm = {gap}

[[seats.block_on_socket.pair]]
name = "pins"
level = "headers"
moving_near_mm = [0, 0, 10.005]
base_near_mm = [0, 0, 10.0]

[[state]]
id = "open"
present = "*"

[[procedure]]
id = "service"

[[procedure.operation]]
id = "lift_block"
state = "open"
kind = "lift_off"
seat = "block_on_socket"
to_mm = 6.0
min_clearance_mm = 0.2
near_seat_mm = 0.5
near_seat_floor_mm = 0.025
obstacles = "*"
basis = "declared test values"
"""

VARIATION = """
[seats.{seat}.variation]
start = "seated"
shared_mm = [-0.1, 0.1]
seated_gap_mm = 0.0
source = "test_value"
basis = "declared test values"
"""


def so2_rig(path, variant):
    """Two sockets (base, two solids) under two strips and a board (moving, three solids): a 0.005 mm standoff at
    Z 10.005 over the socket tops Z 10, the shape a group (phase8/SPEC.md 2) feeds to the seat certificate."""
    kids = [labelled(box(-10, -4, -20, 20, 0, 10), "socket_a"), labelled(box(4, 10, -20, 20, 0, 10), "socket_b"),
            labelled(box(-9, -5, -19, 19, 10.005, 12.6), "strip_a"), labelled(box(5, 9, -19, 19, 10.005, 12.6), "strip_b"),
            labelled(box(-10, 10, -20, 20, 12.6, 13.6), "board")]
    comp = bd.Compound(children=kids)
    comp.label = "multi_standoff_rig"
    bd.export_step(comp, path, timestamp="2026-01-01T00:00:00")


def step(kind, variant):
    p = os.path.join(_DIR, f"{kind}_{variant}.step")
    if not os.path.exists(p):
        {"lv": lv_rig, "so": so_rig, "so2": so2_rig}[kind](p, variant)
    return p


def lv_project(name, variant="base", pairs=("pad_a", "pad_b", "tower"), levels=LEVELS2, variation=False, to_mm=12.0):
    with_levels = levels is not None
    body = "".join(PAIR.format(name=k, p=PAIRS[k][1], level=(f'level = "{PAIRS[k][0]}"\n' if with_levels else ""))
                   + "\n" for k in pairs)
    p = os.path.join(_DIR, f"{name}.toml")
    with open(p, "w") as fh:
        fh.write(LV.format(name=name, step=step("lv", variant), levels=levels or "", pairs=body, to_mm=to_mm,
                           variation=VARIATION.format(seat="cover_on_pan") if variation else ""))
    return p


def so_project(name, gap="0.005", variation=False, variant="base", levels=True):
    p = os.path.join(_DIR, f"{name}.toml")
    text = SO.format(name=name, step=step("so", variant), gap=gap,
                     variation=VARIATION.format(seat="block_on_socket") if variation else "")
    if variant == "touch":
        text = text.replace("10.005", "10.0")
    if not levels:
        text = text.replace('[[seats.block_on_socket.level]]\nname = "headers"\noffset_mm = 10.0\ngap_mm = 0.0\n', "")
        text = text.replace('level = "headers"\n', "")
    with open(p, "w") as fh:
        fh.write(text)
    return p


def run(path):
    t0 = time.time()
    res = run_project(load_project(path), progress=quiet)
    TIMES[os.path.basename(path)] = round(time.time() - t0, 2)
    return res


def op(res, oid=None):
    proc = res["procedures"][0]
    o = proc["operations"][0] if oid is None else next(o for o in proc["operations"] if o["id"] == oid)
    return o.get("requirement") or o


def codes(q, status=None):
    return [r.get("code") for r in q["reasons"] if status is None or r.get("status") == status]


def setUpModule():
    global _DIR
    _DIR = tempfile.mkdtemp(prefix="mc-levels8-")


def tearDownModule():
    shutil.rmtree(_DIR, ignore_errors=True)
    if TIMES:
        sys.stderr.write("\nlevels8 run times (s): " + json.dumps(TIMES) + "\n")


# ---- parsing ------------------------------------------------------------------------------------------

class Parse(unittest.TestCase):
    def setUpProblem(self, text_from, text_to, code):
        p = lv_project("parse_tmp")
        with open(p) as fh:
            s = fh.read()
        self.assertIn(text_from, s)
        with open(p, "w") as fh:
            fh.write(s.replace(text_from, text_to, 1))
        with self.assertRaises(SetupError) as cm:
            load_project(p)
        self.assertEqual(cm.exception.reason_code, code, str(cm.exception))

    def test_duplicate_level(self):
        self.setUpProblem('name = "tower"\noffset_mm = 18.0', 'name = "rim"\noffset_mm = 18.0', "duplicate_id")

    def test_levels_too_close(self):
        self.setUpProblem("offset_mm = 18.0", "offset_mm = 10.0005", "bad_range")

    def test_unknown_level(self):
        self.setUpProblem('level = "tower"', 'level = "towers"', "unknown_level")

    def test_level_without_pair(self):
        p = lv_project("nopair", pairs=("pad_a", "pad_b"))
        with self.assertRaises(SetupError) as cm:
            load_project(p)
        self.assertEqual(cm.exception.reason_code, "bad_range")

    def test_level_key_without_levels(self):
        p = lv_project("nolevels_key", levels=None)
        with open(p) as fh:
            s = fh.read()
        with open(p, "w") as fh:
            fh.write(s.replace('name = "tower"\n', 'name = "tower"\nlevel = "tower"\n'))
        with self.assertRaises(SetupError) as cm:
            load_project(p)
        self.assertEqual(cm.exception.reason_code, "unknown_key")

    def test_small_gap(self):
        self.setUpProblem("gap_mm = 0.0", "gap_mm = 0.00005", "bad_range")

    def test_gap_at_near_seat_floor(self):
        p = so_project("gap_floor", gap="0.02")
        with self.assertRaises(SetupError) as cm:
            load_project(p)
        self.assertEqual(cm.exception.reason_code, "bad_range")

    def test_semantic_hash(self):
        prj = load_project(lv_project("hash_a"))
        sem = seat.semantic_seat(prj, "cover_on_pan")
        self.assertEqual(sem["levels"], [{"name": "rim", "offset_mm": 10.0, "gap_mm": 0.0},
                                         {"name": "tower", "offset_mm": 18.0, "gap_mm": 0.0}])
        self.assertEqual([p["level"] for p in sem["pairs"]], ["rim", "rim", "tower"])
        no = load_project(lv_project("hash_b", levels=None, pairs=("pad_a", "pad_b")))
        sem0 = seat.semantic_seat(no, "cover_on_pan")
        self.assertNotIn("levels", sem0)
        self.assertNotIn("level", sem0["pairs"][0])


# ---- two levels ---------------------------------------------------------------------------------------

class TwoLevels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = run(lv_project("two_levels"))
        cls.q = op(cls.res)
        cls.r = cls.q["result"]

    def test_pass(self):
        self.assertEqual(self.q["verdict"], "PASS", self.r["reasons"])
        self.assertEqual(self.r["reasons"], [])
        c = self.r["claims"][0]
        self.assertIn("levels rim at 10 mm: 2 pairs; tower at 18 mm: 1 pair", c)
        self.assertIn("except the declared seat, patch-boundary and standoff pairs", c)
        self.assertEqual(self.r["reverse"]["status"], "PASS")

    def test_levels_record(self):
        s = self.r["seat"]
        self.assertEqual(s["allowance"], "granted")
        self.assertEqual(s["plane_offset_mm"], 10.0)
        lv = {x["name"]: x for x in s["levels"]}
        self.assertEqual(lv["rim"]["status"], "seated")
        self.assertEqual(lv["rim"]["pairs"], ["pad_a", "pad_b"])
        self.assertEqual(lv["tower"]["measured_moving_offset_mm"], 18.0)
        self.assertEqual(lv["tower"]["measured_base_offset_mm"], 18.0)
        self.assertEqual([p["level"] for p in s["pairs"]], ["rim", "rim", "tower"])
        b = self.q["record"]["binding"]["current"]["context"]["seat"]
        self.assertTrue(all("level" in e for e in b))

    def test_pieces(self):
        sep = self.r["separation"]
        self.assertEqual(sep["planes_mm"], [10.0, 18.0])
        pp = {(tuple(p["moving"]), tuple(p["base"])): p for p in sep["piece_pairs"]}
        self.assertTrue(pp[(("@1:cover", 1), ("@1:pan", 0))]["separated"])
        self.assertTrue(pp[(("@1:cover", 2), ("@1:pan", 1))]["separated"])
        self.assertFalse(pp[(("@1:cover", 1), ("@1:pan", 1))]["separated"])
        self.assertTrue(sep["split_ok"])
        self.assertEqual(self.r["search_budget"]["max_evals"], seat.LEVELS_MAX_EVALS)

    def test_witnesses_replay(self):
        q = self.q
        self.assertTrue(q["witnesses"])
        for w in q["witnesses"]:
            self.assertNotIn("error", w, w)
        rep = replay.replay(self.res, base_dir=_DIR)
        self.assertEqual(rep["summary"]["disagree"], 0, rep)
        self.assertEqual(rep["summary"]["not_replayable"], 0, rep)


class MissingPair(unittest.TestCase):
    def test_pair_omitted_at_a_level(self):
        q = op(run(lv_project("pad_b_omitted", pairs=("pad_a", "tower"))))
        self.assertEqual(q["verdict"], "FAIL")
        self.assertEqual(q["result"]["first_failure"]["kind"], "undeclared_contact")
        und = [c for c in q["result"]["seated"]["contacts"] if c["class"] == "undeclared"]
        self.assertTrue(any("area contact" in (c.get("why") or "") for c in und))

    def test_level_omitted(self):
        lv = LEVELS2.split("[[seats.cover_on_pan.level]]\n")[1]
        q = op(run(lv_project("tower_level_only", pairs=("tower",), levels=LEVELS2.replace(
            "[[seats.cover_on_pan.level]]\n" + lv, ""))))
        self.assertEqual(q["verdict"], "FAIL")
        self.assertIn("undeclared_contact", codes(q, "FAIL"))
        self.assertEqual([x["name"] for x in q["result"]["seat"]["levels"]], ["tower"])


class UnresolvedLevel(unittest.TestCase):
    def test_missing_face_at_a_level(self):
        p = lv_project("tower_face_missing")
        with open(p) as fh:
            s = fh.read()
        with open(p, "w") as fh:
            fh.write(s.replace("[13, 0, 18]", "[13, 0, 25]"))
        q = op(run(p))
        r = q["result"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE", q["reasons"])
        self.assertIn("seat_face_missing", codes(q))
        self.assertNotIn("FAIL", [x["status"] for x in q["reasons"]])
        lv = {x["name"]: x for x in r["seat"]["levels"]}
        self.assertEqual(lv["tower"]["status"], "unresolved")
        self.assertEqual(lv["rim"]["status"], "seated")
        self.assertTrue(any(c["class"] == "unbound" for c in r["seated"]["contacts"]))


class InteriorCollision(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = run(lv_project("catch", "catch"))
        cls.q = op(cls.res)
        cls.r = cls.q["result"]

    def test_fail_mid_stroke(self):
        self.assertEqual(self.q["verdict"], "FAIL")
        ff = self.r["first_failure"]
        self.assertEqual(ff["stage"], "clear_segment")
        self.assertEqual(ff["kind"], "below_minimum")
        # the overhang's underside Z 15 is 3 mm above the slab top Z 12: d = 3 - t, below 0.195 from t = 2.805
        self.assertTrue(2.805 - 1e-6 <= ff["t_mm"] <= 2.805 + 0.003, ff)
        self.assertGreater(ff["interval_mm"][1], 5.9)
        self.assertEqual(self.r["seated"]["status"], "PASS")
        self.assertIsNotNone(ff.get("faces"))

    def test_witness_on_pieces(self):
        rep = replay.replay(self.res, base_dir=_DIR)
        self.assertEqual((rep["summary"]["disagree"], rep["summary"]["not_replayable"]), (0, 0), rep)
        w = next(w for w in self.q["witnesses"] if w["kind"] == "first_failure")
        self.assertIn("seat_plane", w)
        self.assertTrue(str((w["mover"].get("clips") or {}).get("@1:cover", {}).get("solid", "")).startswith("slab:"))
        self.assertTrue(w["expected"]["holds"], w)


class SlidingRegion(unittest.TestCase):
    """phase8/SPEC.md P8-E6 1: a lip slides along pad A's top edge for t in [0, 0.2] (a patch-boundary line contact,
    not separated); its bottom edge converges on the wedge below that edge, (0.2 - t)/sqrt(2) apart, and leaves it at
    t = 0.2. In the piece pair that holds the sliding contact this is INCONCLUSIVE seat_unsupported, never FAIL."""

    def test_lip_slide_inconclusive(self):
        q = op(run(lv_project("lipslide", "lipslide")))
        r = q["result"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE", q["reasons"])
        self.assertEqual(sorted(set(codes(q))), ["seat_unsupported"])
        self.assertIsNone(r["first_failure"])
        sl = [x for x in r["reasons"] if x.get("sliding")]
        self.assertTrue(sl, r["reasons"])
        x = sl[0]
        self.assertEqual((x["stage"], x["status"]), ("near_seat", "INCONCLUSIVE"))
        self.assertTrue(0.15 < x["interval"][0] < 0.2 and 0.2 <= x["interval"][1] < 0.3, x["interval"])
        self.assertIsNotNone(x.get("faces"))
        self.assertTrue(r["near_seat"].get("sliding_findings"))
        self.assertEqual(r["near_seat"]["violations"], [])

    def test_violation_elsewhere_still_fails(self):
        q = op(run(lv_project("lipslide_hook", "lipslide_hook")))
        r = q["result"]
        self.assertEqual(q["verdict"], "FAIL", q["reasons"])
        ff = r["first_failure"]
        self.assertEqual((ff["kind"], ff["stage"]), ("below_near_seat_floor", "near_seat"))
        # the hook 0.3 mm over the slab top: below 0.02 from t = 0.28
        self.assertTrue(0.28 - 1e-6 <= ff["t_mm"] <= 0.283, ff)
        self.assertTrue(any(x.get("sliding") for x in r["reasons"]))      # the slide itself stays INCONCLUSIVE


class OperationClaims(unittest.TestCase):
    """phase8/SPEC.md P8-E6 2 (procedure.py, lead): on the 1.5 path the operation's claims and not_claimed carry the
    result's own; a one-level gap-0 seat keeps the phase-6 operation claim text."""

    @staticmethod
    def opr(res):
        return res["procedures"][0]["operations"][0]

    def test_two_levels(self):
        o = self.opr(run(lv_project("claims_two")))
        self.assertEqual(o["overall"], "PASS")
        c = " ".join(o["claims"])
        self.assertIn("levels rim at 10 mm: 2 pairs; tower at 18 mm: 1 pair", c)
        self.assertIn("except the declared seat, patch-boundary and standoff pairs", c)

    def test_standoff(self):
        o = self.opr(run(so_project("claims_standoff")))
        self.assertEqual(o["overall"], "PASS")
        c = " ".join(o["claims"])
        self.assertIn("levels headers at 10.005 mm (standoff 0.005 mm): 1 pair", c)
        self.assertIn("except the declared seat, patch-boundary and standoff pairs", c)
        self.assertTrue(any("support through unmodeled features at level headers" in x for x in o["not_claimed"]),
                        o["not_claimed"])

    def test_one_level_keeps_phase6_text(self):
        a = self.opr(run(so_project("claims_touch_levels", gap="0.0", variant="touch")))
        b = self.opr(run(so_project("claims_touch_phase6", gap="0.0", variant="touch", levels=False)))
        self.assertEqual(a["overall"], "PASS")
        self.assertEqual(a["claims"], b["claims"])
        self.assertEqual(a["not_claimed"], b["not_claimed"])
        self.assertFalse(any("except the declared seat" in x for x in a["claims"]))


class Sliding(unittest.TestCase):
    def test_sliding_contact_at_a_level(self):
        q = op(run(lv_project("slide", "slide")))
        r = q["result"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE", q["reasons"])
        self.assertEqual(sorted(set(codes(q))), ["seat_unsupported"])
        sl = [c for c in r["seated"]["contacts"] if c.get("sliding")]
        self.assertTrue(sl)
        self.assertTrue(all(c["class"] == "patch_boundary" and c["separated"] is False for c in sl))


class SearchBudget(unittest.TestCase):
    """1.5 (i): a 0.250 mm sliding gap along a 24 mm lift (the hood's limiting stretch, in miniature). The phase-6
    budget (300 poses) cannot prove it on the whole solids; the multi-level certificate proves it on the
    non-separated piece pairs with LEVELS_MAX_EVALS, the proof rules unchanged."""

    def test_sleeve_proved_with_budget(self):
        q = op(run(lv_project("sleeve", "sleeve", to_mm=24.0)))
        r = q["result"]
        self.assertEqual(q["verdict"], "PASS", r["reasons"])
        cs = r["clear_segment"]
        self.assertGreater(max(p["poses"] for p in cs["pairs"]), 0)
        self.assertGreaterEqual(cs["certified_lower_bound_mm"], 0.205)
        self.assertAlmostEqual(cs["closest"]["distance_mm"], 0.25, places=6)

    def test_sleeve_cut_short_reports_faces(self):
        from unittest import mock
        with mock.patch.object(seat, "LEVELS_MAX_EVALS", 30):
            q = op(run(lv_project("sleeve_short", "sleeve", to_mm=24.0)))
        r = q["result"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        unp = ("search_limit", "coverage_gap")
        self.assertTrue(set(codes(q)) & set(unp), codes(q))
        fu = r["first_unproved"]
        self.assertIn(fu["code"], unp)
        self.assertIsNotNone(fu.get("faces"))
        self.assertGreaterEqual(fu.get("evaluations"), 30)
        rs = next(x for x in r["reasons"] if x["code"] in unp)
        self.assertIsNotNone(rs.get("faces"))
        self.assertIn("evaluations", rs)

    def test_phase6_budget_cannot(self):
        # the same geometry, no levels (several planes: seat_unsupported); the phase-6 clear segment on whole solids
        q = op(run(lv_project("sleeve_phase6", "sleeve", to_mm=24.0, levels=None, pairs=("pad_a", "pad_b", "tower"))))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("seat_unsupported", codes(q))
        self.assertTrue({"search_limit", "coverage_gap"} & set(codes(q)), codes(q))
        cs = q["result"]["clear_segment"]
        self.assertEqual(cs["status"], "INCONCLUSIVE")
        self.assertEqual(cs["pairs"][0]["poses"], 340)              # the phase-6 budget, spent
        self.assertNotIn("faces", q["result"]["first_unproved"])


# ---- standoff -----------------------------------------------------------------------------------------

class Standoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.q = op(run(so_project("standoff")))
        cls.r = cls.q["result"]

    def test_pass(self):
        self.assertEqual(self.q["verdict"], "PASS", self.r["reasons"])
        self.assertIn("standoff", self.r["claims"][0])
        self.assertTrue(any("unmodeled features at level headers" in x for x in self.r["not_claimed"]))
        self.assertIn("note", self.r["near_seat"])        # proved by separation (P8-E3 8)

    def test_seat_record(self):
        s = self.r["seat"]
        lv = s["levels"][0]
        self.assertEqual(lv["status"], "seated")
        self.assertEqual(lv["gap_mm"], 0.005)
        self.assertAlmostEqual(lv["measured_base_offset_mm"], 10.0, places=9)
        p = s["pairs"][0]
        self.assertAlmostEqual(p["distance_mm"], 0.005, places=9)
        self.assertAlmostEqual(p["contact_area_mm2"], 64.0, places=6)     # P8-E3 4: the translated overlap

    def test_standoff_pairs(self):
        st = self.r["seated"]
        self.assertTrue(st["standoff_pairs"])
        self.assertEqual(st["standoff_unclassified"], [])
        self.assertTrue(all(e["separated"] for e in st["standoff_pairs"]))
        self.assertTrue(all(e["checked_moving"] >= 1 for e in st["standoff_pairs"]))

    def test_gap_mismatch_not_seated(self):
        q = op(run(so_project("standoff_gap_mismatch", gap="0.01")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE", q["reasons"])
        self.assertIn("seat_not_seated", codes(q))
        self.assertNotIn("FAIL", [r["status"] for r in q["reasons"]])
        self.assertEqual(q["result"]["seat"]["levels"][0]["status"], "not_seated")
        self.assertTrue(q["result"]["seated"]["standoff_pairs"])


SO2 = """
[project]
name = "levels8 multi-solid standoff"
units = "mm"

[inputs]
a = "{step}"

[parts]
pico = {{ input = "a", select = ["strip_a", "strip_b", "board"], many = true }}
sockets = {{ input = "a", select = ["socket_a", "socket_b"], many = true }}

[seats.pico_in_sockets]
moving = "pico"
base = "sockets"
normal = [0, 0, 1]

[[seats.pico_in_sockets.level]]
name = "headers"
offset_mm = 10.005
gap_mm = 0.005

[[seats.pico_in_sockets.pair]]
name = "strip_a"
level = "headers"
moving_near_mm = [-7, 0, 10.005]
base_near_mm = [-7, 0, 10.0]

[[seats.pico_in_sockets.pair]]
name = "strip_b"
level = "headers"
moving_near_mm = [7, 0, 10.005]
base_near_mm = [7, 0, 10.0]

[[state]]
id = "open"
present = "*"

[[procedure]]
id = "service"

[[procedure.operation]]
id = "lift_pico"
state = "open"
kind = "lift_off"
seat = "pico_in_sockets"
to_mm = 6.0
min_clearance_mm = 0.2
near_seat_mm = 0.5
near_seat_floor_mm = 0.025
obstacles = "*"
basis = "declared test values"
"""


class MultiSolidStandoff(unittest.TestCase):
    """The seat certificate on unions of solids (what a group feeds it). The seat parser's one-solid rule is the
    groups lane's to relax; this test only lifts it while parsing, so the certificate runs on 3 + 2 solids."""

    def test_union_standoff_pass(self):
        from unittest import mock
        orig = seat.parse_seats

        def lenient(d, prj, **kw):
            saved = {a: p.many for a, p in prj.parts.items()}
            try:
                for p in prj.parts.values():
                    p.many = False
                return orig(d, prj, **kw)
            finally:
                for a, m in saved.items():
                    prj.parts[a].many = m
        p = os.path.join(_DIR, "so2.toml")
        with open(p, "w") as fh:
            fh.write(SO2.format(step=step("so2", "base")))
        from motioncheck import project as P
        keys = dict(P.ALIAS_KEYS["lift_off"], moving=False, base=False)
        with mock.patch.object(seat, "parse_seats", lenient), mock.patch.dict(P.ALIAS_KEYS, {"lift_off": keys}):
            q = op(run(p))
        r = q["result"]
        self.assertEqual(q["verdict"], "PASS", r["reasons"])
        self.assertEqual(len(r["solids"]["moving"]), 3)
        self.assertEqual(len(r["solids"]["base"]), 2)
        st = r["seated"]
        self.assertGreaterEqual(len(st["standoff_pairs"]), 8)
        self.assertEqual(st["standoff_unclassified"], [])
        self.assertTrue(all(abs(e["distance_mm"] - 0.005) < 1e-9 for e in st["standoff_pairs"]))
        self.assertEqual({x["status"] for x in r["seat"]["levels"]}, {"seated"})


# ---- 1.6: variation with levels ------------------------------------------------------------------------

class VariationUnsupported(unittest.TestCase):
    def test_variation_with_levels(self):
        q = op(run(lv_project("var_levels", variation=True)))
        r = q["result"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertEqual(codes(q)[0], "variation_unsupported")
        self.assertEqual(r["near_seat"]["status"], "not_run")
        self.assertIsNone(r["first_failure"])
        self.assertEqual(q.get("witnesses") or [], [])
        self.assertEqual(r["seat"]["levels"][0]["status"], "seated")

    def test_variation_with_standoff(self):
        q = op(run(so_project("var_standoff", variation=True)))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertEqual(codes(q)[0], "variation_unsupported")
        self.assertIn("standoff", q["reasons"][0]["message"])


# ---- one level at gap 0 = the phase-6 declaration ------------------------------------------------------

def _numbers(x, path=""):
    """Every numeric leaf of a result (P8-E3 3), timing fields left out."""
    out = {}
    if isinstance(x, dict):
        for k, v in x.items():
            if k in ("seconds",) or k == "levels":
                continue
            out.update(_numbers(v, f"{path}/{k}"))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            out.update(_numbers(v, f"{path}[{i}]"))
    elif isinstance(x, (int, float)) and not isinstance(x, bool):
        out[path] = x
    return out


class OneLevelEquivalence(unittest.TestCase):
    def test_one_level_gap0_is_phase6(self):
        lv1 = '[[seats.cover_on_pan.level]]\nname = "rim"\noffset_mm = 10.0\n'
        a = op(run(lv_project("rim_only_levels", pairs=("pad_a", "pad_b"), levels=lv1)))
        b = op(run(lv_project("rim_only_phase6", pairs=("pad_a", "pad_b"), levels=None)))
        ra, rb = a["result"], b["result"]
        self.assertEqual(a["verdict"], b["verdict"])
        self.assertEqual([(r["code"], r["status"]) for r in ra["reasons"]],
                         [(r["code"], r["status"]) for r in rb["reasons"]])
        self.assertEqual(_numbers(ra), _numbers(rb))
        self.assertIn("levels", ra["seat"])
        self.assertNotIn("levels", rb["seat"])
        self.assertEqual(ra["coverage"]["poses_evaluated"], rb["coverage"]["poses_evaluated"])

    def test_one_level_gap0_pass_is_phase6(self):
        a = op(run(so_project("touch_levels", gap="0.0", variant="touch")))
        b = op(run(so_project("touch_phase6", gap="0.0", variant="touch", levels=False)))
        self.assertEqual(a["verdict"], "PASS", a["reasons"])
        self.assertEqual(b["verdict"], "PASS", b["reasons"])
        self.assertNotIn("levels", b["result"]["seat"])
        self.assertEqual(_numbers(a["result"]), _numbers(b["result"]))
        self.assertEqual(a["result"]["claims"], b["result"]["claims"])


if __name__ == "__main__":
    unittest.main()
