"""Phase-10 geometry lane (phase10/SPEC.md, erratum P10-E1): rotation about one fixed axis. Own synthetic fixtures only,
built here in a temporary folder from tests/swing10_rigs.py (never examples/phase10/ or lanes/review10/). Every floor,
stroke and dimension is a declared test value; the rig geometry is described in swing10_rigs.py.

Rig D (a door on an integral pin, moving inside): PASS with limiting faces and angle; an interior collision (FAIL at an
interior angle, endpoints measured clear here by exact distances) and its repair (PASS, fail_to_pass); declaration
controls (no interface, the axis point off, an oversized / eccentric / loose pin); knuckle ends touching, undeclared and
declared as a thrust plane; the STEP_A K7 tangent ledge and a half-cylinder bore (P10-E1 1, 7, 12); strokes from 20 deg,
negative; tolerances; binding (hinge_moved); posed states (credit, exposure, shortened swing, pose_unresolved, presence,
replay of state rotations). Rig F (the door's bore on a fixed pin of its own, moving outside, base group). Rig W (a lever,
full turns). Unit checks of the geometry helpers (swept boxes, the M2 table, the rotational search)."""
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import swing10_rigs as R  # noqa: E402

from motioncheck import project as P  # noqa: E402
from motioncheck import replay, swing  # noqa: E402
from motioncheck.errors import SetupError  # noqa: E402
from motioncheck.project import load_project, run_project  # noqa: E402
from motioncheck.step_loader import load_step  # noqa: E402

_DIR = None
TIMES = {}
SEARCHES = {}
_CACHE = {}

LEDGE = """
[[hinges.door_hinge.interface]]
name = "lower_bore"
kind = "cylinder"
moving_near_mm = [-2, 0, 2]
base_near_mm = [-2, 0, 2]

[[hinges.door_hinge.interface]]
name = "upper_bore"
kind = "cylinder"
moving_near_mm = [-2, 0, 8]
base_near_mm = [-2, 0, 8]
"""
HALF1 = """
[[hinges.door_hinge.interface]]
name = "half_a"
kind = "cylinder"
moving_near_mm = [0, 2, 5]
base_near_mm = [0, 2, 5]
"""
HALF2 = HALF1 + """
[[hinges.door_hinge.interface]]
name = "half_b"
kind = "cylinder"
moving_near_mm = [0, -2, 5]
base_near_mm = [0, -2, 5]
"""
CLEAR_OPEN = """
[[procedure.operation]]
id = "door_open_clear"
state = "door_open"
kind = "clearance"
parts = "door"
against = "*"
min_clearance_mm = 0.2
required = false
"""


def quiet(*_):
    pass


def step(kind, v="base"):
    p = os.path.join(_DIR, f"{kind}_{v}.step")
    if not os.path.exists(p):
        {"door": R.door_rig, "fixed": R.fixed_pin_rig, "lever": R.lever_rig}[kind](p, v)
    return p


def door(name, v="base", **kw):
    return R.door_project(_DIR, name, step("door", v), **kw)


def run(path, inputs=None):
    key = (path, json.dumps(inputs, sort_keys=True))
    if key in _CACHE:
        return _CACHE[key]
    t0 = time.time()
    res = run_project(load_project(path, inputs), progress=quiet)
    TIMES[os.path.basename(path) + (f" {inputs}" if inputs else "")] = round(time.time() - t0, 2)
    for o in res.get("procedures", [{}])[0].get("operations", []):
        r = (o.get("requirement") or {}).get("result") or {}
        if r.get("kind") == "swing":
            SEARCHES[os.path.basename(path) + "/" + o["id"]] = [
                {k: s.get(k) for k in ("search", "poses", "distance_queries", "channels")}
                for s in (r.get("search_budget") or {}).get("searches") or [] if s.get("poses")]
    _CACHE[key] = res
    return res


def op(res, oid=None):
    proc = res["procedures"][0]
    o = proc["operations"][0] if oid is None else next(o for o in proc["operations"] if o["id"] == oid)
    return o.get("requirement") or o


def codes(q, status=None):
    return [r.get("code") for r in q["reasons"] if status is None or r.get("status") == status]


def cli(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        code = P.main(list(argv))
    return code, buf.getvalue()


def replay_all(res):
    return replay.replay(json.loads(json.dumps(res, default=str)), base_dir=_DIR)


def door_leaves(path):
    asm = load_step(path)
    by = {lf.path.split("/")[-1].split("[")[0]: lf for lf in asm.leaves}
    return by


def setUpModule():
    global _DIR
    _DIR = tempfile.mkdtemp(prefix="mc-swing10-")


def tearDownModule():
    shutil.rmtree(_DIR, ignore_errors=True)
    if TIMES:
        sys.stderr.write("\nswing10 run times (s): " + json.dumps(TIMES) + "\n")
        sys.stderr.write("swing10 evaluated searches: " + json.dumps(SEARCHES) + "\n")


# ---- parsing (phase10/SPEC.md 1.1, 2, 6.1; P10-E1 10) -----------------------------------------------------------

class Parse(unittest.TestCase):
    def problem(self, code, name="parse_tmp", **kw):
        p = door(name, **kw)
        with self.assertRaises(SetupError) as cm:
            load_project(p)
        self.assertEqual(cm.exception.reason_code, code, str(cm.exception))
        return str(cm.exception)

    def test_hinge_keys(self):
        self.problem("unknown_key", replace=[('basis = "test hinge', 'colour = "red"\nbasis = "test hinge')])
        self.problem("bad_range", replace=[("axis_direction = [0, 0, 1]", "axis_direction = [0, 0, 0]")])
        self.problem("bad_range", replace=[("axis_point_mm = [0, 0, 0]\n", "")])
        self.problem("duplicate_id", interfaces=R.PIN_IFACE + R.PIN_IFACE)
        self.problem("bad_range", interfaces=R.PIN_IFACE.replace('kind = "cylinder"', 'kind = "cone"'))
        self.problem("unknown_key", interfaces=R.PIN_IFACE.replace('kind = "cylinder"', 'kind = "cylinder"\ncolour = 1'))

    def test_swing_keys(self):
        self.problem("bad_range", from_deg=10.0, to_deg=10.0)
        self.problem("bad_range", from_deg=-10.0, to_deg=355.0)
        self.problem("unknown_key", replace=[("kind = \"swing\"", "kind = \"swing\"\ndirection = [0, 0, 1]")])
        self.problem("unknown_key", replace=[("kind = \"swing\"", "kind = \"swing\"\nto_mm = 1.0")])
        self.problem("bad_range", replace=[('hinge = "door_hinge"\nfrom_deg', 'hinge = "nope"\nfrom_deg')])
        self.problem("bad_range", replace=[('obstacles = "*"\nbasis = "declared', 'obstacles = ["door"]\nbasis = "declared')])

    def test_pose_rules(self):
        st = R.OPEN_STATE.format(angle=105.0)
        self.problem("bad_range", extra_states=st.replace("angle_deg = 105.0", "angle_deg = 0.0"))
        self.problem("bad_range", extra_states=st.replace("angle_deg = 105.0", "angle_deg = 400.0"))
        self.problem("bad_range", extra_states=st.replace(", angle_deg = 105.0", ""))
        self.problem("bad_range", extra_states=st.replace('hinge = "door_hinge"', 'hinge = "nope"'))
        self.problem("bad_range", extra_states=st.replace("pose = { door", "pose = { frame"))
        self.problem("bad_range", extra_states='\n[[state]]\nid = "x"\npresent = "*"\n'
                                               'pose = { door = { hinge = "door_hinge", angle_deg = 5 } }\n')
        self.problem("bad_range", extra_states=st + 'cleared = { door = "escape" }\n')
        self.problem("bad_range", extra_states=st.replace('checked_by = { door = "swing_door" }',
                                                          'remove = ["door"]\nchecked_by = { door = "swing_door" }'))
        twice = st + st.replace('id = "door_open"', 'id = "door_more"').replace('from = "closed"', 'from = "door_open"')
        self.problem("bad_range", extra_states=twice)
        later = st + '\n[[state]]\nid = "gone"\nfrom = "door_open"\nremove = ["door"]\nassumed = { door = "x" }\n'
        self.problem("bad_range", extra_states=later)

    def test_posed_roles(self):
        st = R.OPEN_STATE.format(angle=105.0)
        mv = ('\n[[procedure.operation]]\nid = "pull_door"\nstate = "door_open"\nkind = "move"\nmoving = "door"\n'
              'direction = [0, 1, 0]\nfrom_mm = 0\nto_mm = 1\nmin_clearance_mm = 0.1\n')
        self.problem("bad_range", extra_states=st, extra_ops=mv)
        dat = ('\n[datums.door_face]\nkind = "plane"\npart = "door"\nfeature = "plane"\nnormal = [0, 1, 0]\n'
               'near_mm = [60, 1.5, 25]\n')
        ta = R.REACH.format(state="door_open", required="").replace('target = "screw_head"', 'target = "door_face"')
        self.problem("bad_range", extra_states=st, extra_ops=ta,
                     replace=[("[datums.screw_axis]", dat.strip() + "\n\n[datums.screw_axis]")])

    def test_checked_by_kinds(self):
        st = R.OPEN_STATE.format(angle=105.0)
        mv = ('\n[[procedure.operation]]\nid = "slide_door"\nstate = "closed"\nkind = "move"\nmoving = "door"\n'
              'direction = [0, 1, 0]\nfrom_mm = 0\nto_mm = 1\nmin_clearance_mm = 0.1\nrequired = false\n')
        self.problem("transition_unaccounted", extra_states=st.replace('"swing_door"', '"slide_door"'),
                     extra_ops=mv + CLEAR_OPEN)
        rm = ('\n[[state]]\nid = "no_screw"\nfrom = "closed"\nremove = ["screw"]\n'
              'checked_by = { screw = "swing_door" }\n')
        self.problem("transition_unaccounted", extra_states=rm, extra_ops=CLEAR_OPEN.replace("door_open", "no_screw"))

    def test_old_messages_unchanged(self):
        """SPEC 0: hinges, swing and pose are listed only when [hinges] is declared."""
        p = os.path.join(_DIR, "old.toml")
        base = ('[project]\nname = "old"\nunits = "mm"\n\n[inputs]\na = "' + step("door") + '"\n\n[parts]\n'
                'b = { input = "a", select = "frame" }\n')
        for extra, frag in (('\n[hinge]\nx = 1\n', "(known: ['compare', 'datums', 'envelopes', 'inputs', 'parts', "
                                                    "'procedure', 'project', 'requirement', 'seats', 'state', "
                                                    "'tolerance'])"),
                            ('\n[[state]]\nid = "s"\npresent = "*"\npose = 1\n\n[[procedure]]\nid = "p"\n\n'
                             '[[procedure.operation]]\nid = "o"\nstate = "s"\nkind = "clearance"\nparts = "b"\n'
                             'min_clearance_mm = 1\n',
                             "(known: ['actions', 'add', 'after', 'assumed', 'basis', 'checked_by', 'cleared', 'from', 'id', "
                             "'note', 'present', 'remove'])"),
                            ('\n[[state]]\nid = "s"\npresent = "*"\n\n[[procedure]]\nid = "p"\n\n[[procedure.operation]]\n'
                             'id = "o"\nstate = "s"\nkind = "twist"\nmin_clearance_mm = 1\n',
                             "kind must be one of tool_approach, move, clearance, lift_off (got 'twist')")):
            with open(p, "w") as fh:
                fh.write(base + extra)
            with self.assertRaises(SetupError) as cm:
                load_project(p)
            self.assertIn(frag, str(cm.exception))
        with open(p, "w") as fh:
            fh.write(base + '\n[[state]]\nid = "s"\npresent = "*"\n\n[[procedure]]\nid = "p"\n\n[[procedure.operation]]\n'
                            'id = "o"\nstate = "s"\nkind = "swing"\nhinge = "h"\nto_deg = 5\nmin_clearance_mm = 1\n')
        with self.assertRaises(SetupError) as cm:
            load_project(p)
        self.assertEqual(cm.exception.reason_code, "bad_range")


# ---- geometry helpers ---------------------------------------------------------------------------------------------

class Helpers(unittest.TestCase):
    def test_swept_box_is_exact_and_contains_the_sweep(self):
        ax = swing.Axis([1.0, -2.0, 0.5], [0.3, 0.2, 0.9])
        lim = (3.0, 1.0, -1.0, 7.0, 4.0, 2.0)
        for lo, hi in ((0.0, 37.0), (-80.0, 200.0), (10.0, 10.0), (0.0, 360.0)):
            sb = swing.swept_box(ax, lim, lo, hi)
            pts = []
            for k in range(361):
                th = lo + (hi - lo) * k / 360.0
                for c in swing._corners(lim):
                    pts.append(ax.turn_point(list(c), th))
            for i in range(3):
                self.assertLessEqual(sb[i], min(p[i] for p in pts) + 1e-9)
                self.assertGreaterEqual(sb[i + 3], max(p[i] for p in pts) - 1e-9)
                self.assertAlmostEqual(sb[i], min(p[i] for p in pts), delta=1e-3 + (hi - lo) * 0.0)
                self.assertAlmostEqual(sb[i + 3], max(p[i] for p in pts), delta=1e-3)

    def test_box_rho_min_is_a_lower_bound(self):
        ax = swing.Axis([0, 0, 0], [0, 0, 1])
        self.assertAlmostEqual(swing._box_rho_min(ax, (3, -1, 0, 5, 1, 1)), 3.0, places=6)
        self.assertEqual(swing._box_rho_min(ax, (-1, -1, 0, 1, 1, 1)), 0.0)
        self.assertAlmostEqual(swing._box_rho_min(ax, (3, 4, 0, 5, 6, 1)), 5.0, places=6)

    def test_tangent_ledge_is_not_contained(self):
        """STEP_A A1 / K7 (P10-E1 1): the exact intersection of a flat tangent to the separator includes the interior
        tangent line, which is not on the declared bores' closure; the edge-only reading would class it G."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
        from OCP.gp import gp_Pnt
        ax = swing.Axis([0, 0, 0], [0, 0, 1])
        poly = BRepBuilderAPI_MakePolygon(gp_Pnt(2, -3, 10), gp_Pnt(2, 3, 10), gp_Pnt(2, 3, 15), gp_Pnt(2, -3, 15), True)
        ledge = BRepBuilderAPI_MakeFace(poly.Wire()).Face()
        st, pieces = swing.face_band(swing._Sep(ax, "cylinder", 2.0), ledge, "min")
        self.assertEqual(st, "ok")
        lines = [p for p in pieces if not isinstance(p, list)]
        self.assertTrue(any(abs(swing._length(p) - 5.0) < 1e-9 for p in lines), pieces)
        D = swing._compound([ax.cylinder_face(2.0, 0, 10), ax.cylinder_face(2.0, 15, 25)])
        self.assertFalse(swing.contained_in(pieces, D))
        pts = [p for p in pieces if isinstance(p, list)]
        self.assertTrue(pts and swing.contained_in(pts, D))     # the edge touch points alone would be contained

    def test_conic_extrema_off_axis_circle(self):
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
        from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt
        ax = swing.Axis([0, 0, 0], [0, 0, 1])
        e = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(3, 0, 0), gp_Dir(0, 0, 1)), 1.0)).Edge()
        cn = swing._conic(ax, BRepAdaptor_Curve(e))
        _, lo, hi = swing._conic_extrema(ax, cn)
        self.assertAlmostEqual(lo, 2.0, places=9)
        self.assertAlmostEqual(hi, 4.0, places=9)
        self.assertAlmostEqual(swing.edge_rho_ub(ax, e), 4.0, places=9)
        kind, data = swing._edge_band(swing._Sep(ax, "cylinder", 4.0), e, "max")
        self.assertEqual(kind, "points")
        self.assertAlmostEqual(data[0][0], 4.0, places=6)


# ---- rig D --------------------------------------------------------------------------------------------------------

class Door(unittest.TestCase):
    def test_pass_with_limiting_and_replay(self):
        res = run(door("base"))
        q = op(res)
        r = q["result"]
        self.assertEqual(q["verdict"], "PASS", q["reasons"])
        self.assertEqual(r["hinge"]["axis"]["source"], "measured")
        self.assertEqual(r["hinge"]["interfaces"][0]["status"], "seated")
        self.assertEqual(r["hinge"]["interfaces"][0]["contact_possible_deg"], [0.0, 105.0])
        self.assertEqual(r["hinge"]["separators"][0]["moving_side"], "inside")
        lim = r["limiting"]
        self.assertAlmostEqual(lim["worst_observed_mm"], 0.3, places=6)      # the constant knuckle-end gap
        self.assertTrue(0.0 <= lim["at_deg"] <= 105.0)
        self.assertGreaterEqual(lim["proved_bound_mm"], 0.205)
        for s in r["search_budget"]["searches"]:
            self.assertLessEqual(s["poses"], 1200)
        self.assertTrue(r["travel_bounds"])
        self.assertEqual(r["reverse"]["status"], "PASS")
        self.assertTrue(r["claims"] and "√(2R·1e-6)" in r["claims"][0])
        self.assertTrue(r["summary"]["headline"].startswith("swing_door PASS"))
        self.assertEqual(replay_all(res)["exit"], 0)
        self.assertIn('data-mc-panel="swing"', __import__("motioncheck.swing_report", fromlist=["x"]).render_swing(
            res["procedures"][0]["operations"][0]))

    def test_interior_collision_and_repair(self):
        res = run(door("bump", "bump"))
        q = op(res)
        self.assertEqual(q["verdict"], "FAIL")
        ff = q["result"]["first_failure"]
        self.assertTrue(40.0 < ff["angle_deg"] < 50.0, ff)
        self.assertLessEqual(ff["bracket_deg"][1] - ff["bracket_deg"][0], 0.001 + 1e-9)
        self.assertTrue(ff["bracket_deg"][0] <= ff["angle_deg"] <= ff["bracket_deg"][1] + 1e-9)
        self.assertLessEqual(ff["stretch_bracket_deg"][0], ff["interval_deg"][0])
        self.assertEqual(ff["stage"], "non_separated")
        self.assertIsNotNone(ff["faces"]["moving"]["face_index"])
        self.assertIsNotNone(ff["faces"]["base"]["face_index"])
        self.assertAlmostEqual(ff["pose"]["rotations"][0]["angle_deg"], ff["angle_deg"], places=6)
        self.assertIn("interference", codes(q, "FAIL"))
        self.assertTrue(q["result"]["summary"]["headline"].startswith("swing_door FAIL: door f"))
        self.assertEqual(replay_all(res)["exit"], 0)
        # independent check: both endpoint poses clear of the frame (exact distance, not the checker)
        lv = door_leaves(step("door", "bump"))
        ax = swing.Axis([0, 0, 0], [0, 0, 1])
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        body = BRepAlgoAPI_Cut(lv["door"].shape, ax.cylinder_solid(2.0001, -5, 50)).Shape()   # the door less its pin
        for th in (0.0, 105.0):
            d = BRepExtrema_DistShapeShape(ax.turn(body, th), lv["frame"].shape)
            d.Perform()
            self.assertGreaterEqual(d.Value(), 0.2, th)
        q2 = op(run(door("repaired", "repaired")))
        self.assertEqual(q2["verdict"], "PASS", q2["reasons"])

    def test_recorded_before_and_after(self):
        p = door("fix")
        bump, rep = step("door", "bump"), step("door", "repaired")
        self.assertEqual(cli("pin", p)[0], 0)
        a, b = os.path.join(_DIR, "fix_bump.json"), os.path.join(_DIR, "fix_rep.json")
        self.assertEqual(cli("check", p, "--input", f"a={bump}", "--out", a)[0], 1)
        self.assertEqual(cli("check", p, "--input", f"a={rep}", "--out", b)[0], 0)
        from motioncheck.compare import compare
        with open(a) as fa, open(b) as fb:
            cmp = compare(json.load(fa), json.load(fb))
        self.assertEqual((len(cmp["summary"]["fail_to_pass"]), cmp["summary"]["verified_fixes"]), (1, 0), json.dumps(cmp["summary"], default=str)[:800])

    def test_no_interface_fails_at_start(self):
        q = op(run(door("noif", interfaces="")))
        r = q["result"]
        self.assertEqual(q["verdict"], "FAIL")
        self.assertEqual(r["hinge"]["axis"]["source"], "declared")
        self.assertEqual(r["hinge"]["separators"], [])
        self.assertEqual(r["hinge"]["allowance"], "granted")
        self.assertEqual(r["first_failure"]["angle_deg"], 0.0)
        self.assertIn(r["first_failure"]["kind"], ("below_minimum", "interference"))

    def test_declared_axis_off(self):
        q = op(run(door("axisoff", axis_point="[0.6, 0, 0]")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("hinge_not_coaxial", codes(q))
        self.assertEqual(q["result"]["split"]["status"], "not_run")
        self.assertEqual(q["result"]["hinge"]["axis"]["source"], "measured")

    def test_declared_direction_off(self):
        q = op(run(door("diroff", replace=[("axis_direction = [0, 0, 1]", "axis_direction = [0, 0.001, 1]")])))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("hinge_not_coaxial", codes(q))

    def test_no_measured_axis(self):
        """P10-E1 4: the base cylinder face does not resolve: only (a) at the CAD pose runs."""
        q = op(run(door("noaxis", interfaces=R.PIN_IFACE.replace("base_near_mm = [-2, 0, 5]",
                                                                 "base_near_mm = [-2, 0, 30]"))))
        r = q["result"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("hinge_face_missing", codes(q))
        self.assertIsNone(r["hinge"]["axis"])
        self.assertEqual(r["start"]["status"], "PASS")
        self.assertEqual(r["split"]["status"], "not_run")
        self.assertEqual(r["others"], [])

    def test_wrong_surface_type_stops_b_to_d(self):
        q = op(run(door("wrongtype", interfaces=R.PIN_IFACE + R.THRUST_IFACE.replace('kind = "plane"',
                                                                                     'kind = "cylinder"'))))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("hinge_unsupported", codes(q))
        self.assertEqual(q["result"]["split"]["status"], "not_run")

    def test_pin_exactness(self):
        """P10-E1 5: seated within 1e-4 but crossing the separator beyond 1e-6."""
        q = op(run(door("pinover", "pin_over")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE", q["reasons"])
        self.assertIn("hinge_not_seated", codes(q))
        sep = q["result"]["hinge"]["separators"][0]
        self.assertFalse(sep["exact"])
        self.assertAlmostEqual(sep["depth_mm"], 3e-6, delta=2e-7)
        q = op(run(door("pinbig", "pin_big")))
        self.assertEqual(q["verdict"], "FAIL")
        self.assertEqual(q["result"]["first_failure"]["kind"], "hinge_penetration")
        q = op(run(door("ecc", "ecc")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE", q["reasons"])
        self.assertIn("hinge_not_seated", codes(q))
        sep = q["result"]["hinge"]["separators"][0]             # the integral pin 1e-5 off: max rho R + e (M1.3)
        self.assertFalse(sep["exact"])
        self.assertAlmostEqual(sep["depth_mm"], 1e-5, delta=2e-7)

    def test_loose_pin_not_seated_unbound(self):
        q = op(run(door("loose", "loose")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE", q["reasons"])
        self.assertEqual(q["result"]["hinge"]["interfaces"][0]["status"], "not_seated")
        self.assertAlmostEqual(q["result"]["hinge"]["interfaces"][0]["gap_mm"], 0.002, places=9)
        self.assertEqual(q["result"]["hinge"]["allowance"], "withheld")
        self.assertTrue(any(r.get("unbound") for r in q["reasons"]))

    def test_knuckle_ends_touching(self):
        q = op(run(door("touch", "touch")))
        self.assertEqual(q["verdict"], "FAIL")
        q2 = op(run(door("thrust", "touch", interfaces=R.PIN_IFACE + R.THRUST_IFACE)))
        self.assertEqual(q2["verdict"], "PASS", q2["reasons"])
        kinds = sorted(s["kind"] for s in q2["result"]["hinge"]["separators"])
        self.assertEqual(kinds, ["cylinder", "plane"])

    def test_tangent_ledge_regression(self):
        """P10-E1 1 / 12 (A1, K7): a flat tangent to the pin between two declared bore segments must not PASS."""
        res = run(door("ledge", "ledge", interfaces=LEDGE))
        q = op(res)
        self.assertNotEqual(q["verdict"], "PASS")
        self.assertEqual(q["verdict"], "FAIL")
        self.assertIn("undeclared_contact", codes(q, "FAIL"))
        # P10-E3 1: the probe witness carries the probe point pair and both faces, and replay re-measures it
        ff = q["result"]["first_failure"]
        self.assertIsNotNone(ff["faces"]["moving"]["face_index"])
        self.assertIsNotNone(ff["faces"]["base"]["face_index"])
        w = next(w for w in q["witnesses"] if w.get("kind") == "first_failure")
        self.assertEqual(w["probe"]["side"], "base")
        self.assertTrue(w["probe"]["declared"])
        ep = w["expected"]["probe"]
        self.assertTrue(ep["holds"])
        self.assertLessEqual(ep["to_own_part_mm"], 1e-6)
        self.assertGreater(ep["to_declared_closure_mm"], 1e-6)
        self.assertLessEqual(ep["to_other_side_mm"], 1e-4)
        rep = replay_all(res)
        self.assertEqual(rep["exit"], 0)
        row = next(r for r in rep["witnesses"] if r["id"] == w["id"])
        self.assertEqual(row["status"], "agree")
        self.assertTrue(row["replayed"]["probe"]["holds"])

    def test_half_bore(self):
        """P10-E1 7 / 12 (A5): a bore split into two half-cylinder faces; one declared FAILs, both PASS."""
        q = op(run(door("half1", "halfbore", interfaces=HALF1)))
        self.assertEqual(q["verdict"], "FAIL")
        r = next(r for r in q["reasons"] if r.get("code") == "undeclared_contact")
        self.assertIn("second interface", r.get("next_step") or "")
        q2 = op(run(door("half2", "halfbore", interfaces=HALF2)))
        self.assertEqual(q2["verdict"], "PASS", q2["reasons"])

    def test_strokes(self):
        q = op(run(door("from20", from_deg=20.0)))
        self.assertEqual(q["verdict"], "PASS", q["reasons"])
        self.assertEqual(q["result"]["start"]["angle_deg"], 20.0)
        neg = run(door("closing", from_deg=105.0, to_deg=0.0))
        qn = op(neg)
        self.assertEqual(qn["verdict"], "PASS", qn["reasons"])
        self.assertEqual(replay_all(neg)["exit"], 0)
        qb = op(run(door("bump_closing", "bump", from_deg=105.0, to_deg=0.0)))
        ff = qb["result"]["first_failure"]
        self.assertEqual(qb["verdict"], "FAIL")
        self.assertTrue(48.0 < ff["angle_deg"] < 56.0, ff)              # first in traversal: the stretch's hi end
        self.assertAlmostEqual(ff["angle_deg"], ff["interval_deg"][1], places=6)
        self.assertTrue(ff["bracket_deg"][0] - 1e-9 <= ff["angle_deg"] <= ff["bracket_deg"][1] + 1e-3)
        self.assertLessEqual(ff["interval_deg"][0], ff["interval_deg"][1])

    def test_tolerance_unsupported(self):
        tol = ('\n[[tolerance]]\nid = "door_wobble"\nkind = "placement"\nparts = ["door"]\nx_mm = 0.1\n'
               'basis = "test value"\n')
        q = op(run(door("tol", extra_ops=tol)))
        self.assertEqual(q["verdict"], "PASS")
        self.assertEqual(q["tolerance"]["reasons"][0]["code"], "tolerance_unsupported")
        self.assertEqual(q["overall"], "INCONCLUSIVE")

    def test_hinge_moved_blocks_until_accepted(self):
        p = door("moved")
        self.assertEqual(cli("pin", p)[0], 0)
        with open(os.path.join(_DIR, "moved.lock.json")) as fh:
            lock = json.load(fh)
        self.assertEqual(len(lock["bindings"]["service/swing_door"]["context"]["hinge"]), 2)
        self.assertEqual(op(run(p))["verdict"], "PASS")
        q = op(run(p, {"a": step("door", "loose")}))
        hm = [r for r in q["reasons"] if r.get("code") == "hinge_moved"]
        self.assertEqual([(r["interface"], r["side"]) for r in hm], [("pin_in_bore", "moving")])
        self.assertNotEqual(q["verdict"], "PASS")
        loose = step("door", "loose")
        self.assertEqual(cli("rebind", p, "--accept-binding", "service/swing_door", "--input", f"a={loose}",
                             "--reason", "pin changed on purpose", "--confirm")[0], 0)
        _CACHE.clear()
        q3 = op(run(p, {"a": loose}))
        self.assertNotIn("hinge_moved", codes(q3))

    def test_axis_line_rule(self):
        a = {"axis_point_mm": [0, 0, 0], "axis_direction": [0, 0, 1]}
        self.assertLess(swing.axis_lines_differ(a, {"axis_point_mm": [5e-5, 0, 3], "axis_direction": [0, 0, 1]},
                                                [0, 10]), 1e-4)
        self.assertGreater(swing.axis_lines_differ(a, {"axis_point_mm": [0, 0, 0], "axis_direction": [2e-5, 0, 1]},
                                                   [0, 10]), 1e-4)
        ch = P.diff_bindings({"context": {"hinge": [dict(a, interface="i", side="base", status="resolved",
                                                         solid="@1:f", radius_mm=2.0, z_extent_mm=[0, 10],
                                                         area_mm2=10.0)]}},
                             {"context": {"hinge": [dict(a, interface="i", side="base", status="resolved",
                                                         solid="@1:f", radius_mm=2.0002, z_extent_mm=[0, 10],
                                                         area_mm2=10.0)]}})
        self.assertEqual([c["kind"] for c in ch], ["hinge_moved"])


# ---- rig F and rig W ------------------------------------------------------------------------------------------------

class FixedPin(unittest.TestCase):
    def test_bore_on_fixed_pin_group_base(self):
        res = run(R.fixed_pin_project(_DIR, "fixed", step("fixed")))
        q = op(res)
        r = q["result"]
        self.assertEqual(q["verdict"], "PASS", q["reasons"])
        self.assertEqual(r["hinge"]["separators"][0]["moving_side"], "outside")
        self.assertEqual(r["hinge"]["separators"][0]["radius_mm"], 1.5)
        self.assertEqual(r["group"]["base"]["group"], "frame")
        self.assertAlmostEqual(r["limiting"]["worst_observed_mm"], 0.4, places=6)
        self.assertEqual(replay_all(res)["exit"], 0)

    def test_eccentric_bore_exactness(self):
        """P10-E4 D1: a moving bore 1e-5 / 5e-5 off the measured axis (within the 1e-4 coaxial tolerance) is not exact:
        its true min rho about L is R - e (BRepExtrema alone returned R + e)."""
        q = op(run(R.fixed_pin_project(_DIR, "fixed_ecc_tiny", step("fixed", "bore_ecc_tiny"))))
        h = q["result"]["hinge"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE", q["reasons"])
        self.assertIn("hinge_not_seated", codes(q))
        self.assertFalse(h["separators"][0]["exact"])
        self.assertAlmostEqual(h["separators"][0]["depth_mm"], 1e-5, delta=2e-7)
        self.assertEqual(h["allowance"], "withheld")
        self.assertEqual(q["result"]["split"]["status"], "not_run")
        self.assertLessEqual(q["result"]["start"]["common_volume_mm3"], 1e-3)
        q = op(run(R.fixed_pin_project(_DIR, "fixed_ecc_fail", step("fixed", "bore_ecc_fail"))))
        h = q["result"]["hinge"]
        self.assertEqual(q["verdict"], "FAIL")
        self.assertEqual(q["result"]["first_failure"]["kind"], "hinge_penetration")
        self.assertFalse(h["separators"][0]["exact"])
        self.assertAlmostEqual(h["separators"][0]["depth_mm"], 5e-5, delta=2e-7)
        self.assertGreater(q["result"]["start"]["common_volume_mm3"], 1e-3)

    def test_min_rho_of_an_eccentric_cylinder(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
        from OCP.TopAbs import TopAbs_FACE
        from OCP.TopExp import TopExp_Explorer
        ax = swing.Axis([0, 0, 0], [0, 0, 1])
        for e in (0.0, 1e-5, 1e-3, 0.1):
            f = TopExp_Explorer(BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(e, 0, 0), gp_Dir(0, 0, 1)), 2.0, 10.0).Shape(),
                                TopAbs_FACE).Current()
            self.assertAlmostEqual(swing.rho_min_exact(ax, f), 2.0 - e, places=9)

    def test_cap_over_the_pin_fails(self):
        q = op(run(R.fixed_pin_project(_DIR, "fixed_cap", step("fixed", "cap"))))
        self.assertEqual(q["verdict"], "FAIL")
        self.assertEqual(q["result"]["first_failure"]["kind"], "below_minimum")


class Lever(unittest.TestCase):
    def test_full_turns(self):
        for name, a, b in (("lever_360", 0.0, 360.0), ("lever_neg", 0.0, -360.0)):
            res = run(R.lever_project(_DIR, name, step("lever"), from_deg=a, to_deg=b))
            q = op(res)
            self.assertEqual(q["verdict"], "PASS", q["reasons"])
            self.assertEqual(replay_all(res)["exit"], 0)


# ---- posed states (phase10/SPEC.md 6, P10-E1 10) ----------------------------------------------------------------------

def posed(name, v="base", to_deg=105.0, extra=""):
    ops = (R.REACH.format(state="door_open", required="")
           + R.REACH.format(state="closed", required="required = false").replace('id = "reach_screw"',
                                                                                 'id = "reach_closed"') + extra)
    return door(name, v, to_deg=to_deg, extra_states=R.OPEN_STATE.format(angle=105.0), extra_ops=ops)


class Posed(unittest.TestCase):
    def test_exposure(self):
        res = run(posed("posed"))
        pr = res["procedures"][0]
        self.assertEqual(pr["verdict"], "PASS", pr["summary"]["lines"])
        t = pr["transitions"][0]
        self.assertEqual((t["change"], t["credit"], t["pose"]["angle_deg"]), ("posed", "granted", 105.0))
        self.assertEqual(op(res, "reach_screw")["verdict"], "PASS")
        self.assertEqual(op(res, "reach_closed")["verdict"], "FAIL")       # the control: the closed door is in the way
        self.assertEqual(replay_all(res)["exit"], 0)
        st = op(res, "reach_screw")["record"]["frame"]["state"]
        self.assertEqual(st["posed"][0]["angle_deg"], 105.0)

    def test_shortened_swing_incomplete(self):
        res = run(posed("short", to_deg=60.0))
        pr = res["procedures"][0]
        t = pr["transitions"][0]
        self.assertEqual(op(res, "swing_door")["verdict"], "PASS")
        self.assertEqual(t["credit"], "incomplete")
        self.assertIn("transition_destination_unreached", t["codes"])
        self.assertNotEqual(pr["verdict"], "PASS")
        o = next(o for o in pr["operations"] if o["id"] == "reach_screw")
        self.assertEqual(o["prerequisite_status"], "unresolved")

    def test_pose_chain_uncovered_and_gap(self):
        """P10-E4 D4 / D5: a pose chain that does not start at 0, and one with a gap, give credit incomplete with the
        uncovered stretch in angles (no crash)."""
        reach = R.REACH.format(state="door_open", required="")
        res = run(door("chain_uncovered", from_deg=20.0, extra_states=R.OPEN_STATE.format(angle=105.0), extra_ops=reach))
        pr = res["procedures"][0]
        t = pr["transitions"][0]
        self.assertEqual(t["credit"], "incomplete")
        self.assertIn("transition_initial_pose_uncovered", t["codes"])
        self.assertEqual(pr["first_unresolved"]["uncovered"]["from_deg"], 0.0)
        self.assertEqual(pr["first_unresolved"]["uncovered"]["to_deg"], 20.0)
        self.assertTrue(any("uncovered 0 to 20 deg" in ln for ln in pr["summary"]["lines"]), pr["summary"]["lines"])
        two = ('\n[[procedure.operation]]\nid = "swing_b"\nstate = "closed"\nkind = "swing"\nhinge = "door_hinge"\n'
               'from_deg = 60.0\nto_deg = 105.0\nmin_clearance_mm = 0.2\nobstacles = "*"\n')
        st = R.OPEN_STATE.format(angle=105.0).replace('checked_by = { door = "swing_door" }',
                                                      'checked_by = { door = ["swing_door", "swing_b"] }')
        res = run(door("chain_gap", to_deg=50.0, extra_states=st, extra_ops=two + reach))
        pr = res["procedures"][0]
        t = pr["transitions"][0]
        self.assertEqual(t["credit"], "incomplete")
        self.assertIn("transition_gap", t["codes"])
        unc = pr["first_unresolved"]["uncovered"]
        self.assertEqual((unc["kind"], unc["from_deg"], unc["to_deg"]), ("gap", 50.0, 60.0))
        self.assertTrue(any("uncovered 50 to 60 deg" in ln for ln in pr["summary"]["lines"]), pr["summary"]["lines"])

    def test_pose_unresolved(self):
        res = run(door("posed_off", axis_point="[0.6, 0, 0]", extra_states=R.OPEN_STATE.format(angle=105.0),
                       extra_ops=CLEAR_OPEN))
        q = op(res, "door_open_clear")
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertEqual(codes(q)[0], "pose_unresolved")
        self.assertFalse(q["evaluated"])

    def test_state_rotation_replays(self):
        res = run(door("posed_clear", extra_states=R.OPEN_STATE.format(angle=105.0), extra_ops=CLEAR_OPEN))
        q = op(res, "door_open_clear")
        rots = [r for w in q["witnesses"] for r in (w.get("pose") or {}).get("rotations") or []]
        self.assertTrue(rots and all(r["pose"] == "state" and r["angle_deg"] == 105.0 for r in rots))
        self.assertEqual(replay_all(res)["exit"], 0)

    def test_presence_needs_the_same_pose(self):
        st = R.OPEN_STATE.format(angle=105.0) + ('\n[[state]]\nid = "no_screw"\nfrom = "door_open"\nremove = ["screw"]\n'
                                                 'checked_by = { screw = "pull_screw" }\n')
        mv = ('\n[[procedure.operation]]\nid = "pull_screw"\nstate = "closed"\nkind = "move"\nmoving = "screw"\n'
              'direction = [0, 1, 0]\nfrom_mm = 0\nto_mm = 2\nmin_clearance_mm = 0.1\nrequired = false\n'
              + CLEAR_OPEN.replace("door_open_clear", "after_screw").replace('state = "door_open"',
                                                                             'state = "no_screw"'))
        res = run(door("presence", extra_states=st, extra_ops=mv))
        t = next(t for t in res["procedures"][0]["transitions"] if t["alias"] == "screw")
        self.assertIn("transition_segment_state_mismatch", t["codes"])
        self.assertTrue(any("in the source state" in m for s in t["checks"]["segments"] for m in s["missing_solids"]))

    def test_tolerance_on_posed_solid(self):
        tol = ('\n[[tolerance]]\nid = "door_wobble"\nkind = "placement"\nparts = ["door"]\nx_mm = 0.1\n'
               'applies_to = ["service/door_open_clear"]\nbasis = "test value"\n')
        res = run(door("posed_tol", extra_states=R.OPEN_STATE.format(angle=105.0), extra_ops=CLEAR_OPEN + tol))
        q = op(res, "door_open_clear")
        self.assertIn("tolerance_unsupported", codes(q))
        self.assertNotEqual(q["overall"], "PASS")


if __name__ == "__main__":
    unittest.main()
