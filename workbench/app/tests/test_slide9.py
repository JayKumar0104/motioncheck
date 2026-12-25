"""Phase-9 slide lane (phase9/SPEC.md, errata P9-E1): guided sliding contact. Own synthetic fixtures only, built here in
a temporary folder from tests/slide9_rigs.py (never examples/phase9/ or lanes/review9/). Every floor, stroke and offset
is a declared test value; the rig geometry is described in slide9_rigs.py.

Rig S (sill, liner-like; guide plane Z 10, slide -Y): PASS; a rib met only mid-stroke (FAIL, endpoints measured clear
here by exact distances) and its repair (PASS, fail_to_pass); an undeclared coplanar pad (FAIL undeclared_contact in
c2); collision elsewhere (FAIL in e); declaration controls (omitted pair, tilted path, off-guide, raised sill, missing,
ambiguous, curved); the STEP_A Q3 chamfer, the P9-E1 c3 hover face and a base relief pocket (FAIL); partial slide
(transition incomplete); groups; binding (guide_moved); tolerances; kernel failures (never PASS); spurious extremal
points (never decide a FAIL). Rig L / C (an L-rail tray, two planes, sharp corner; a channel, three planes; a lid, four
planes)."""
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
sys.path.insert(0, os.path.join(ROOT, "tests"))

import slide9_rigs as R  # noqa: E402

from motioncheck import project as P  # noqa: E402
from motioncheck import replay, seat, slide  # noqa: E402
from motioncheck.errors import SetupError  # noqa: E402
from motioncheck.project import load_project, run_project  # noqa: E402
from motioncheck.step_loader import load_step  # noqa: E402

_DIR = None
TIMES = {}


def quiet(*_):
    pass


def step(kind, v="base", block=False):
    p = os.path.join(_DIR, f"{kind}_{v}{'_block' if block else ''}.step")
    if not os.path.exists(p):
        if kind == "sill":
            R.sill_rig(p, v, block=block)
        elif kind == "rail":
            R.rail_rig(p, v)
        else:
            R.rod_rig(p)
    return p


def sill(name, v="base", block=False, **kw):
    return R.sill_project(_DIR, name, step("sill", v, block), **kw)


def rail(name, v="base", **kw):
    extra = {"channel": R.CHANNEL_PAIR, "lid": R.LID_PAIR}.get(v, "")
    return R.rail_project(_DIR, name, step("rail", v), extra_pairs=extra, **kw)


def run(path, inputs=None):
    t0 = time.time()
    res = run_project(load_project(path, inputs), progress=quiet)
    TIMES[os.path.basename(path)] = round(time.time() - t0, 2)
    return res


def op(res, oid=None):
    proc = res["procedures"][0]
    o = proc["operations"][0] if oid is None else next(o for o in proc["operations"] if o["id"] == oid)
    return o.get("requirement") or o


def opj(res, oid):
    return next(o for o in res["procedures"][0]["operations"] if o["id"] == oid)


def codes(q, status=None):
    return [r.get("code") for r in q["reasons"] if status is None or r.get("status") == status]


def cli(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        code = P.main(list(argv))
    return code, buf.getvalue()


def replay_all(res):
    return replay.replay(json.loads(json.dumps(res, default=str)), base_dir=_DIR)


def setUpModule():
    global _DIR
    _DIR = tempfile.mkdtemp(prefix="mc-slide9-")


def tearDownModule():
    shutil.rmtree(_DIR, ignore_errors=True)
    if TIMES:
        sys.stderr.write("\nslide9 run times (s): " + json.dumps(TIMES) + "\n")


# ---- parsing (phase9/SPEC.md 1.1, 2; P9-E1 12) -------------------------------------------------------------

class Parse(unittest.TestCase):
    def problem(self, a, b, code, name="parse_tmp"):
        p = sill(name, replace=[(a, b)])
        with self.assertRaises(SetupError) as cm:
            load_project(p)
        self.assertEqual(cm.exception.reason_code, code, str(cm.exception))
        return str(cm.exception)

    def test_unknown_guide_key(self):
        self.problem('basis = "test guide', 'colour = "red"\nbasis = "test guide', "unknown_key")

    def test_unknown_pair_key(self):
        self.problem('name = "bottom_on_sill"', 'name = "bottom_on_sill"\nlevel = "x"', "unknown_key")

    def test_duplicate_pair(self):
        self.problem("[[state]]", '[[guides.liner_on_sill.pair]]\nname = "bottom_on_sill"\nnormal = [0, 0, 1]\n'
                     'moving_near_mm = [0, -4, 10]\nbase_near_mm = [0, -4, 10]\n\n[[state]]', "duplicate_id")

    def test_guide_without_pairs(self):
        p = sill("nopairs")
        with open(p) as fh:
            s = fh.read()
        i, j = s.index("[[guides.liner_on_sill.pair]]"), s.index("[[state]]")
        with open(p, "w") as fh:
            fh.write(s[:i] + s[j:])
        with self.assertRaises(SetupError) as cm:
            load_project(p)
        self.assertEqual(cm.exception.reason_code, "bad_range")

    def test_zero_normal(self):
        self.problem("normal = [0, 0, 1]", "normal = [0, 0, 0]", "bad_range")

    def test_unknown_guide(self):
        self.problem('guide = "liner_on_sill"', 'guide = "nope"', "bad_range")

    def test_to_mm_positive(self):
        self.problem("to_mm = 12.0", "to_mm = 0", "bad_range")

    def test_zero_direction(self):
        self.problem("direction = [0, -1, 0]", "direction = [0, 0, 0]", "bad_range")

    def test_missing_direction(self):
        self.problem("direction = [0, -1, 0]\n", "", "bad_range")

    def test_moving_equals_base(self):
        self.problem('base = "pan"', 'base = "liner"', "bad_range")

    def test_obstacles_name_moving(self):
        self.problem('obstacles = "*"', 'obstacles = ["liner"]', "bad_range")

    def test_stop_origin_datum_are_unknown_keys(self):
        for extra in ('stop = "pan"', "origin_mm = [0, 0, 0]", 'axis = "a"', "near_seat_mm = 0.5"):
            self.problem('obstacles = "*"', f'obstacles = "*"\n{extra}', "unknown_key", name="parse_key")

    def test_slide_without_guides_is_bad_range(self):
        p = sill("noguides")
        with open(p) as fh:
            s = fh.read()
        i, j = s.index("[guides.liner_on_sill]"), s.index("[[state]]")
        with open(p, "w") as fh:
            fh.write(s[:i] + s[j:])
        with self.assertRaises(SetupError) as cm:
            load_project(p)
        self.assertEqual(cm.exception.reason_code, "bad_range")

    def test_removed_moving_is_bad_range(self):
        p = sill("gone", extra_states='\n[[state]]\nid = "gone"\nfrom = "open"\nremove = ["liner"]\n'
                                      'assumed = { liner = "test" }\n',
                 replace=[('state = "open"\nkind = "slide"', 'state = "gone"\nkind = "slide"')])
        with self.assertRaises(SetupError) as cm:
            load_project(p)
        self.assertEqual(cm.exception.reason_code, "bad_range", str(cm.exception))

    def test_old_messages_unchanged(self):
        # SPEC 0 / P9-E1 12: without [guides], the kind list and the section list do not mention the new keys
        src = os.path.join(_DIR, "old.toml")
        with open(src, "w") as fh:
            fh.write(f'[project]\nname = "old"\nunits = "mm"\n[inputs]\na = "{step("sill")}"\n[parts]\n'
                     'pan = { input = "a", select = "pan" }\n[[state]]\nid = "s"\npresent = "*"\n'
                     '[[procedure]]\nid = "p"\n[[procedure.operation]]\nid = "o"\nstate = "s"\nkind = "glide"\n'
                     'min_clearance_mm = 0.2\n')
        with self.assertRaises(SetupError) as cm:
            load_project(src)
        self.assertIn("kind must be one of tool_approach, move, clearance, lift_off (got 'glide')", str(cm.exception))
        with open(src, "a") as fh:
            fh.write("[junk]\nx = 1\n")
        with self.assertRaises(SetupError) as cm:
            load_project(src)
        self.assertNotIn("guides", str(cm.exception))


# ---- rig S --------------------------------------------------------------------------------------------------

class Sill(unittest.TestCase):
    def test_pass(self):
        res = run(sill("pass"))
        q = op(res)
        r = q["result"]
        self.assertEqual(q["verdict"], "PASS", q["reasons"])
        self.assertEqual(r["kind"], "slide")
        pr = r["guide"]["pairs"][0]
        self.assertEqual(pr["status"], "on_guide")
        self.assertEqual(pr["contact_possible_t_mm"], [0.0, 10.0])
        self.assertAlmostEqual(pr["area_start_mm2"], 140.0, places=4)
        self.assertEqual(r["guide"]["allowance"], "granted")
        self.assertEqual(r["guide"]["planes"][0]["offset_mm"], 10.0)
        self.assertTrue(r["split"]["verified"])
        # the outer wall face continues past the notch: split by the prism over the sill (STEP_A Q1, P9-E1 3)
        sep = r["separated"][0]
        self.assertGreaterEqual(sep["classes"]["base"]["G"], 2)
        lim = r["limiting"]
        self.assertEqual(lim["criterion"], "guide_trace")
        self.assertAlmostEqual(lim["worst_observed_mm"], 0.3, places=6)
        self.assertEqual(r["reverse"]["status"], "PASS")
        self.assertTrue(r["claims"][0].startswith("slide along u = [0, -1, 0] from t = 0 to 12 mm on the declared guide "
                                                  "(1 face pair on 1 plane)"))
        self.assertIn("the same poses traversed back (sliding in)", r["claims"][0])
        self.assertIn("friction, force, tilt or rocking about a guide edge", r["not_claimed"])
        o = opj(res, "slide_liner")
        self.assertEqual(o["claims"], r["claims"])
        for x in slide.NOT_CLAIMED:
            self.assertIn(x, o["not_claimed"])
        self.assertTrue(r["summary"]["headline"].startswith("slide_liner PASS"))
        self.assertEqual(r["search_budget"]["max_evals"], 1200)
        rp = replay_all(res)
        self.assertEqual(rp["exit"], 0, rp["witnesses"])
        self.assertEqual({w["kind"] for w in rp["witnesses"]}, {"start_volume", "guide_contact", "limiting"})
        item = next(it for it in q["items"] if it["kind"] == "guide")
        self.assertEqual(item["requirement_mm"], 0.2)
        self.assertAlmostEqual(item["value_mm"], 0.3, places=6)
        # the semantic definition carries the guide; the binding carries the measured faces
        sem = q["semantic"]["definition"]["context"]["operation"]
        self.assertEqual(sem["guide"]["pairs"][0]["name"], "bottom_on_sill")
        gb = q["record"]["binding"]["current"]["context"]["guide"]
        self.assertEqual([(e["pair"], e["side"]) for e in gb], [("bottom_on_sill", "moving"), ("bottom_on_sill", "base")])

    def test_jam_interior_fail_and_repair(self):
        # a rib met only mid-stroke. Endpoints measured clear here, independently of the checker: the exact distance
        # from the liner (read from the STEP) to the rib (rebuilt from its declared boxes) at t = 0 and t = T.
        asm = load_step(step("sill", "jam_wall"), slot=1)
        liner = next(x for x in asm.leaves if x.path.endswith("liner")).shape
        rib = R.union([R.box(9.0, 14, -9.75, -9.6, 12, 14), R.box(12, 14, -9.75, -8, 12, 14)]).wrapped
        ends = [seat._dist(seat._translate(liner, (0, -1, 0), t), rib)[0] for t in (0.0, 12.0)]
        self.assertGreaterEqual(min(ends), 0.205, ends)
        q = op(run(sill("jam", "jam_wall")))
        self.assertEqual(q["verdict"], "FAIL")
        ff = q["result"]["first_failure"]
        self.assertEqual(ff["kind"], "below_minimum")
        self.assertGreater(ff["t_mm"], 0.0)
        self.assertLess(ff["interval_mm"][1], 12.0)
        self.assertEqual(ff["stage"], "non_separated")
        self.assertIsNotNone(ff["faces"]["moving"]["face_index"])
        self.assertIsNotNone(ff["faces"]["base"]["face_index"])
        self.assertIn("interference", codes(q, "FAIL"))
        self.assertTrue(q["result"]["summary"]["headline"].startswith("slide_liner FAIL: liner f"))
        q2 = op(run(sill("jam_repaired", "repaired")))
        self.assertEqual(q2["verdict"], "PASS", q2["reasons"])

    def test_recorded_before_and_after(self):
        p = sill("fix")
        jam, rep = step("sill", "jam_wall"), step("sill", "repaired")
        self.assertEqual(cli("pin", p)[0], 0)
        a, b = os.path.join(_DIR, "fix_jam.json"), os.path.join(_DIR, "fix_rep.json")
        self.assertEqual(cli("check", p, "--input", f"a={jam}", "--out", a)[0], 1)
        self.assertEqual(cli("check", p, "--input", f"a={rep}", "--out", b)[0], 0)
        from motioncheck.compare import compare
        with open(a) as fa, open(b) as fb:
            cmp = compare(json.load(fa), json.load(fb))
        rows = [r for r in cmp.get("procedures", []) for r in r.get("operations", [])] if cmp.get("procedures") else []
        self.assertEqual((cmp["summary"]["fail_to_pass"], cmp["summary"]["verified_fixes"]), (["service/slide_liner"], 0), json.dumps(cmp["summary"], default=str)[:800])
        self.assertIn("service", json.dumps(rows) + json.dumps(cmp["procedures"]))

    def test_undeclared_pad_mid_stroke(self):
        q = op(run(sill("pad", "jam_pad")))
        self.assertEqual(q["verdict"], "FAIL")
        ff = q["result"]["first_failure"]
        self.assertEqual(ff["stage"], "traces")
        self.assertEqual(ff["search"], "c2")
        self.assertGreater(ff["t_mm"], 0.5)
        self.assertIn("undeclared_contact", codes(q, "FAIL"))
        self.assertEqual(replay_all({"procedures": [{"id": "service", "operations": [{"id": "slide_liner",
                                                                                     "requirement": q}]}]})["exit"], 0)

    def test_collision_elsewhere(self):
        q = op(run(sill("post", "post")))
        self.assertEqual(q["verdict"], "FAIL")
        ff = q["result"]["first_failure"]
        self.assertEqual(ff["stage"], "others")
        self.assertEqual(ff["pair"], ["@1:liner", "@1:post"])
        self.assertIn("post", q["result"]["summary"]["headline"])
        self.assertTrue(any(it["parts"] == ["@1:liner", "@1:post"] and it["status"] == "FAIL" for it in q["items"]))

    def test_omitted_pair_fails(self):
        # the sill pair replaced by a pair on another plane: the sill contact is undeclared (not PASS: FAIL)
        p = sill("omitted", v="base", replace=[
            ("normal = [0, 0, 1]\nmoving_near_mm = [0, -4, 10]\nbase_near_mm = [0, -4, 10]",
             "normal = [0, 0, 1]\nmoving_near_mm = [0, -4, 16]\nbase_near_mm = [0, -4, 16]")])
        q = op(run(p))
        self.assertNotEqual(q["verdict"], "PASS")

    def test_tilted_direction(self):
        q = op(run(sill("tilt", direction="[0, -1, 0.01]")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        r = next(x for x in q["reasons"] if x["code"] == "guide_unsupported")
        self.assertGreater(r["angle_deg"], 0.5)
        self.assertEqual(q["result"]["split"]["status"], "not_run")
        self.assertEqual(q["result"]["start"]["status"], "PASS")

    def test_off_guide_is_unbound(self):
        q = op(run(sill("off", "off")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("guide_not_seated", codes(q))
        self.assertAlmostEqual(q["result"]["guide"]["pairs"][0]["gap_mm"], 0.001, places=9)
        self.assertTrue(any(r.get("unbound") for r in q["reasons"]))
        self.assertNotIn("FAIL", [r["status"] for r in q["reasons"]])

    def test_raised_sill_penetrates(self):
        q = op(run(sill("raised", "raised")))
        self.assertEqual(q["verdict"], "FAIL")
        ff = q["result"]["first_failure"]
        self.assertEqual(ff["kind"], "guide_penetration")
        self.assertEqual(ff["t_mm"], 0.0)
        self.assertGreater(ff["common_volume_mm3"], 1e-3)
        self.assertEqual(ff["interval_mm"][0], 0.0)

    def test_plane_not_exact(self):
        # P9-E1 7: on the guide (|gap| <= 1e-4) but the declared moving face reaches below c - 1e-6
        q = op(run(sill("sunk3", "sunk3")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        r = next(x for x in q["reasons"] if x["code"] == "guide_not_seated")
        self.assertAlmostEqual(r["depth_mm"], 3e-6, places=8)
        self.assertEqual(q["result"]["split"]["status"], "not_run")
        self.assertEqual(q["result"]["guide"]["pairs"][0]["status"], "on_guide")
        q = op(run(sill("sunk50", "sunk50")))
        self.assertEqual(q["verdict"], "FAIL")
        self.assertEqual(q["result"]["first_failure"]["kind"], "guide_penetration")
        self.assertNotIn("guide_not_seated", codes(q))

    def test_flush_side_fails(self):
        q = op(run(sill("flush", "flush")))
        self.assertEqual(q["verdict"], "FAIL")
        self.assertEqual(q["result"]["first_failure"]["stage"], "non_separated")

    def test_missing_and_ambiguous_faces(self):
        q = op(run(sill("missing", replace=[("base_near_mm = [0, -4, 10]", "base_near_mm = [0, -4, 12]")])))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("guide_face_missing", codes(q))
        self.assertNotIn("FAIL", [r["status"] for r in q["reasons"]])
        q = op(run(sill("ambiguous", "chamfer_rib", replace=[("base_near_mm = [0, -4, 10]",
                                                               "base_near_mm = [9.95, -4, 10]")])))
        self.assertIn("guide_face_ambiguous", codes(q))
        self.assertNotEqual(q["verdict"], "PASS")

    def test_curved_guide_face(self):
        p = os.path.join(_DIR, "rod.toml")
        text = R.SILL.format(name="rod", step=step("rod"), direction="[0, -1, 0]", to_mm=2.0, extra_parts="",
                             extra_pairs="", extra_states="", extra_ops="")
        text = text.replace("moving_near_mm = [0, -4, 10]", "moving_near_mm = [0, 0, 4]").replace(
            "base_near_mm = [0, -4, 10]", "base_near_mm = [0, 0, 4]")
        with open(p, "w") as fh:
            fh.write(text)
        q = op(run(p))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("guide_unsupported", codes(q))
        self.assertEqual(q["result"]["guide"]["pairs"][0]["base_face"]["status"], "unsupported")

    def test_chamfer_over_undeclared_rib_fails(self):
        # STEP_A Q3 / P9-E1 4 c2: the chamfer (guide neighbourhood) 0.25/sqrt(2) from an undeclared rib
        q = op(run(sill("chamfer", "chamfer_rib")))
        self.assertEqual(q["verdict"], "FAIL")
        ff = q["result"]["first_failure"]
        self.assertEqual(ff["kind"], "below_minimum")
        self.assertEqual(ff["search"], "c2")
        self.assertAlmostEqual(ff["distance_mm"], 0.25 / math.sqrt(2.0), places=5)

    def test_hovering_face_within_contact_tolerance_fails(self):
        # P9-E1 4 c3 (review9 R4): an undeclared moving face 5e-5 above the declared base guide face
        q = op(run(sill("hover", "hover")))
        self.assertEqual(q["verdict"], "FAIL")
        self.assertEqual(q["result"]["first_failure"]["kind"], "undeclared_contact")
        c3 = [r for r in q["reasons"] if r.get("search") == "c3"]
        self.assertTrue(c3 and c3[0]["code"] == "undeclared_contact")

    def test_base_relief_pocket_fails(self):
        # P9-E1 4 floor policy: a base relief under the guide, shallower than the floor, FAILs
        q = op(run(sill("relief", "relief", replace=[("base_near_mm = [0, -4, 10]", "base_near_mm = [8, -4, 10]")])))
        self.assertEqual(q["verdict"], "FAIL")
        ff = q["result"]["first_failure"]
        self.assertEqual((ff["kind"], ff["search"]), ("below_minimum", "c2"))
        self.assertAlmostEqual(ff["distance_mm"], 0.1, places=6)

    def test_tolerance_unsupported(self):
        p = sill("tol", replace=[("[[state]]", '[[tolerance]]\nid = "t1"\nkind = "placement"\nparts = ["liner"]\n'
                                               'x_mm = [-0.1, 0.1]\nbasis = "test"\n\n[[state]]')])
        q = op(run(p))
        self.assertEqual(q["tolerance"]["reasons"][0]["code"], "tolerance_unsupported")
        self.assertEqual(q["overall"], "INCONCLUSIVE")


STATES = """
[[state]]
id = "liner_out"
from = "open"
remove = ["liner"]
checked_by = { liner = "slide_liner" }
cleared = { liner = "escape" }
"""
DEP_OP = """
[[procedure.operation]]
id = "block_check"
state = "liner_out"
kind = "clearance"
parts = ["block"]
min_clearance_mm = 0.2
"""


class Transitions(unittest.TestCase):
    def project(self, name, T):
        return sill(name, block=True, to_mm=T, extra_parts='block = { input = "a", select = "block" }',
                    extra_states=STATES, extra_ops=DEP_OP)

    def test_full_slide_is_granted(self):
        res = run(self.project("trans_full", 12.0))
        pr = res["procedures"][0]
        t = pr["transitions"][0]
        self.assertEqual(t["credit"], "granted", t)
        self.assertAlmostEqual(t["checks"]["destination"]["margin_mm"], 1.8, places=6)
        self.assertEqual(opj(res, "block_check")["prerequisite_status"], "met")
        self.assertEqual(pr["verdict"], "PASS", pr["summary"]["lines"])

    def test_partial_slide_is_not_credited(self):
        res = run(self.project("trans_part", 8.0))
        pr = res["procedures"][0]
        self.assertEqual(op(res, "slide_liner")["verdict"], "PASS")
        t = pr["transitions"][0]
        self.assertEqual(t["credit"], "incomplete")
        self.assertIn("transition_destination_unreached", t["codes"])
        self.assertEqual(opj(res, "block_check")["prerequisite_status"], "unresolved")
        self.assertNotEqual(pr["verdict"], "PASS")


class Groups(unittest.TestCase):
    def test_group_pass_and_member_fail(self):
        p = sill("group", "group", replace=[R.GROUP_PARTS])
        q = op(run(p))
        self.assertEqual(q["verdict"], "PASS", q["reasons"])
        mf = q["result"]["guide"]["pairs"][0]["moving_face"]
        self.assertEqual(mf["member"], "liner_body")
        self.assertIsNotNone(q["result"]["group"]["moving"])
        p2 = sill("group_post", "group_post", replace=[R.GROUP_PARTS])
        res = run(p2)
        q2 = op(res)
        self.assertEqual(q2["verdict"], "FAIL")
        self.assertEqual(q2["result"]["first_failure"]["member"], "liner_lip")
        self.assertIn("liner_lip", q2["result"]["summary"]["headline"])
        self.assertIn("fastening between members", opj(res, "slide_liner")["not_claimed"])


class Binding(unittest.TestCase):
    def test_guide_moved_blocks_until_accepted(self):
        p = sill("moved")
        self.assertEqual(cli("pin", p)[0], 0)
        with open(os.path.join(_DIR, "moved.lock.json")) as fh:
            lock = json.load(fh)
        self.assertEqual(len(lock["bindings"]["service/slide_liner"]["context"]["guide"]), 2)
        self.assertEqual(op(run(p))["verdict"], "PASS")
        wide = step("sill", "wide")
        q = op(run(p, {"a": wide}))
        self.assertEqual(q["result"]["verdict"], "PASS")
        gm = [r for r in q["reasons"] if r.get("code") == "guide_moved"]
        self.assertEqual([(r["pair"], r["side"]) for r in gm], [("bottom_on_sill", "base")])
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertEqual(cli("rebind", p, "--accept-binding", "service/slide_liner", "--input", f"a={wide}",
                             "--reason", "sill widened on purpose", "--confirm")[0], 0)
        q3 = op(run(p, {"a": wide}))
        self.assertNotIn("guide_moved", codes(q3))
        self.assertEqual(q3["verdict"], "PASS", q3["reasons"])

    def test_diff_rules(self):
        def b(off=10.0, area=100.0, solid="@1:pan", status="resolved"):
            return {"context": {"guide": [{"pair": "p", "side": "base", "status": status, "solid": solid,
                                           "plane_offset_mm": off, "normal": [0, 0, 1], "area_mm2": area}]}}
        self.assertEqual(P.diff_bindings(b(), b(10.00005, 100.0009)), [])
        for cur in (b(10.0002), b(area=100.01), b(solid="@1:other"), b(status="missing")):
            ch = P.diff_bindings(b(), cur)
            self.assertEqual([c["kind"] for c in ch], ["guide_moved"])


class Rails(unittest.TestCase):
    def test_two_planes_sharp_corner_pass(self):
        res = run(rail("rail_pass"))
        q = op(res)
        self.assertEqual(q["verdict"], "PASS", q["reasons"])
        self.assertEqual(len(q["result"]["guide"]["planes"]), 2)
        # the cell under the wall is separated by both planes; its cut faces are never traces (P9-E1 1)
        two = [s for s in q["result"]["separated"] if len(s["planes"]) == 2]
        self.assertTrue(two)
        self.assertEqual(replay_all(res)["exit"], 0)

    def test_rib_interior_fail_and_repair(self):
        q = op(run(rail("rail_rib", "rib")))
        self.assertEqual(q["verdict"], "FAIL")
        ff = q["result"]["first_failure"]
        self.assertTrue(4.0 < ff["t_mm"] < 5.0, ff)
        self.assertLess(ff["interval_mm"][1], 20.0)
        self.assertEqual(op(run(rail("rail_rib_high", "rib_high")))["verdict"], "PASS")

    def test_three_planes_pass(self):
        q = op(run(rail("rail_channel", "channel")))
        self.assertEqual(q["verdict"], "PASS", q["reasons"])
        self.assertEqual(len(q["result"]["guide"]["planes"]), 3)

    def test_four_planes_unsupported(self):
        q = op(run(rail("rail_lid", "lid")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("guide_unsupported", codes(q))
        self.assertEqual(q["result"]["split"]["status"], "not_run")


# ---- fail-closed behaviour ---------------------------------------------------------------------------------

class FailClosed(unittest.TestCase):
    def test_region_failure_is_never_pass(self):
        with mock.patch.object(replay, "slide_region", side_effect=RuntimeError("injected")):
            q = op(run(sill("kernel_region")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("kernel_failure", codes(q))

    def test_clip_failure_is_never_pass(self):
        with mock.patch.object(replay, "lift_off_clip_solid", side_effect=RuntimeError("injected")):
            q = op(run(sill("kernel_clip")))
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("kernel_failure", codes(q))

    def test_budget_spent_is_never_pass(self):
        from motioncheck.project_types import ToleranceBudget
        res = run_project(load_project(sill("budget")), progress=quiet,
                          budget=ToleranceBudget(max_seconds_per_requirement=1e-9))
        q = op(res)
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertIn("search_limit", codes(q))


class SpuriousPoints(unittest.TestCase):
    """Lead note (fixtures lane report): BRepExtrema can return solution points unset at (0, 0, 0) for edge-on-face
    contacts. Reproduced here on our own L-rail tray; such points never decide a classification."""

    def test_raw_solutions_contain_unset_points(self):
        asm = load_step(step("rail"), slot=1)
        lf = {x.path.split("/")[-1]: x for x in asm.leaves}
        tf, rf = seat._faces_of(lf["tray"]), seat._faces_of(lf["rail"])
        raw_bad = kept_bad = 0
        for fm in tf:
            for fb in rf:
                d = seat._ext(fm.face, fb.face)
                if d is None or d.Value() > 1e-4:
                    continue
                for k in range(1, d.NbSolution() + 1):
                    p1, p2 = seat._pt(d.PointOnShape1(k)), seat._pt(d.PointOnShape2(k))
                    if seat._point_dist(p1, fm.face) > 1e-6 or seat._point_dist(p2, fb.face) > 1e-6:
                        raw_bad += 1
                good, dropped = slide.usable_solutions(fm.face, fb.face)
                for p1, p2 in good or []:
                    if seat._point_dist(p1, fm.face) > 1e-6 or seat._point_dist(p2, fb.face) > 1e-6:
                        kept_bad += 1
        self.assertGreater(raw_bad, 0, "the probe no longer reproduces unset extremal points")
        self.assertEqual(kept_bad, 0)

    def test_unusable_points_never_decide_a_fail(self):
        # every extremal solution replaced by an unset pair at the origin: the c2 finding of the undeclared pad must not
        # be a verified FAIL (fail closed: INCONCLUSIVE guide_boundary_contact)
        with mock.patch.object(slide._seat, "_solutions", return_value=[([0.0, 0.0, 0.0], [0.0, 0.0, 0.0])]):
            q = op(run(sill("pad_spurious", "jam_pad")))
        self.assertNotIn("FAIL", [r["status"] for r in q["reasons"] if r.get("stage") == "traces"])
        self.assertIn("guide_boundary_contact", codes(q))
        self.assertNotEqual(q["verdict"], "PASS")
        self.assertGreater(q["result"]["coverage"]["extremal_points_dropped"], 0)


class Stress(unittest.TestCase):
    def test_many_faces_and_filleted_sill(self):
        # 214 base faces; 0.5 mm fillets on both sill edges are cylinders tangent to the guide plane along the sill's
        # edges: guide neighbourhood (P9-E1 3, cylinder rule), so the slide still PASSes
        p_step = os.path.join(_DIR, "stress.step")
        R.stress_rig(p_step)
        p = R.sill_project(_DIR, "stress", p_step, replace=[("base_near_mm = [0, -4, 10]", "base_near_mm = [0, -4.5, 10]")])
        captured = {}
        orig = slide._Slide._classify

        def spy(self_, part, Ks, side):
            out = orig(self_, part, Ks, side)
            for q, c in out:
                captured.setdefault((side, c), []).append(seat._surface_name(seat._face(
                    seat.TopExp_Explorer(q.shape, seat.TopAbs_FACE).Current())))
            return out
        with mock.patch.object(slide._Slide, "_classify", spy):
            q = op(run(p))
        self.assertEqual(q["verdict"], "PASS", q["reasons"])
        self.assertEqual(sorted(captured.get(("base", "G"), [])), ["cylinder", "cylinder"])


class Helpers(unittest.TestCase):
    def test_prism_split_of_the_notch_wall(self):
        # STEP_A Q1 probe: the wall's outer face part below the sill, split by the prism over the sill
        asm = load_step(step("sill"), slot=1)
        pan = next(x for x in asm.leaves if x.path.endswith("pan"))
        faces = seat._faces_of(pan)
        sill_f = next(f for f in faces if f.plane and f.plane[0] == [0.0, 0.0, 1.0] and abs(f.plane[1][2] - 10) < 1e-9)
        outer = next(f for f in faces if f.plane and f.plane[0] == [0.0, -1.0, 0.0] and abs(f.plane[1][1] + 8) < 1e-9)
        prism = replay.slide_prism([sill_f.face], [0, 0, 1], 100.0)
        clip = replay.lift_off_clip(outer.face, replay.lift_off_halfspace(
            {"normal": [0, 0, 1], "plane_offset_mm": 10.0, "centre_mm": [0, 0, 10], "half_size_mm": 100.0}, "below"))
        ins = replay.slide_prism_part(clip, prism, "in")
        out = replay.slide_prism_part(clip, prism, "out")
        self.assertAlmostEqual(seat._area(ins), 24.0 * 10.0, places=6)
        self.assertAlmostEqual(seat._area(ins) + seat._area(out), seat._area(clip), places=6)

    def test_report_card(self):
        res = run(sill("report"))
        from motioncheck.project_report import render_project
        page = render_project(json.loads(json.dumps(res, default=str)))
        self.assertIn('data-mc-panel="slide"', page)


if __name__ == "__main__":
    unittest.main()
