"""Phase-5 procedures (phase5/SPEC.md section 2): datums, envelopes, states, operations compiled onto the
existing engines, procedure verdicts, first blocked operation and dependents, claims. Synthetic fixtures only
(tests/fixtures/rigs/make_rig.py, built here in a temporary folder; datum tests use in-memory solids).

Rig (mm): base block Z[0,20] with a diameter-6 bore on the Z axis; screw head plate Z[20,22] (target: its
underside, Z = 20, outward normal -Z); cover plate Z[-3,-1] under the bore; bracket X[12,16] Z[0,5];
optional post X[12,14] Z[-4,-0.5] in the cover's +X path; optional ridge narrowing the bore to diameter 4.6 over
Z[9,11]. Tool envelope: cylinder diameter 5, length 3, approaching +Z from s = -25 (tip Z = -5) to s = -0.2
(tip Z = 19.8), floor 0.1 mm, band 0.005 mm."""
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests", "fixtures", "rigs"))

import build123d as bd  # noqa: E402
from make_rig import base as rig_base, box as rig_box, cyl as rig_cyl, make_rig  # noqa: E402
from OCP.BRepExtrema import BRepExtrema_DistShapeShape  # noqa: E402
from OCP.gp import gp_Trsf, gp_Vec  # noqa: E402
from OCP.TopLoc import TopLoc_Location  # noqa: E402

from motioncheck import datums, envelopes  # noqa: E402
from motioncheck.errors import SetupError  # noqa: E402
from motioncheck.procedure import StateScene, compiled_operations  # noqa: E402
from motioncheck.project import EXIT, load_project, run_project  # noqa: E402
from motioncheck.project_types import AliasMatch, DatumDef, EnvelopeDef, solid_key  # noqa: E402
from motioncheck.step_loader import Leaf, bbox_tuple, load_steps  # noqa: E402

_DIR = None
ALWAYS = ["tip engagement", "hand/handle access", "thread engagement", "force", "deformation"]


def quiet(*_):
    pass


def setUpModule():
    global _DIR
    _DIR = tempfile.mkdtemp(prefix="mc-procedure-")
    make_rig(os.path.join(_DIR, "rig.step"))
    make_rig(os.path.join(_DIR, "rig_post.step"), post=True)
    make_rig(os.path.join(_DIR, "rig_open.step"), cover=False)
    make_rig(os.path.join(_DIR, "rig_ridge.step"), ridge=4.6, cover=False)


def write(name, text):
    p = os.path.join(_DIR, name)
    with open(p, "w") as fh:
        fh.write(text)
    return p


HEAD = """
[project]
name = "{name}"
units = "mm"

[inputs]
rig = "{step}"

[parts]
base = {{ input = "rig", select = "base" }}
screw = {{ input = "rig", select = "screw" }}
bracket = {{ input = "rig", select = "bracket" }}
{parts}
[datums.bore_axis]
kind = "axis"
part = "base"
feature = "cylinder"
radius_mm = {radius}
near_mm = [0, 0, 10]
direction = [0, 0, 1]

[datums.screw_head]
kind = "plane"
part = "screw"
feature = "plane"
normal = [0, 0, -1]
near_mm = [0, 0, 20]

[envelopes.tip]
kind = "cylinder"
diameter_mm = 5.0
length_mm = 3.0
basis = "test value"
"""

COVER = 'cover = { input = "rig", select = "cover" }\n'

SERVICE = """
[[state]]
id = "closed"
present = "*"

[[state]]
id = "cover_off"
from = "closed"
remove = ["cover"]
checked_by = { cover = "slide_cover" }

[[state]]
id = "screw_out"
from = "cover_off"
remove = ["screw"]
after = ["reach_screw"]
assumed = { screw = "screw withdrawal through the thread is not modeled" }

[[procedure]]
id = "service"
basis = "test procedure"

[[procedure.operation]]
id = "slide_cover"
state = "closed"
kind = "move"
moving = "cover"
direction = [1, 0, 0]
from_mm = 0.0
to_mm = 30.0
min_clearance_mm = 0.2

[[procedure.operation]]
id = "reach_closed"
state = "closed"
kind = "tool_approach"
tool = "tip"
axis = "bore_axis"
target = "screw_head"
from_mm = -25.0
to_mm = -0.2
min_clearance_mm = 0.1
required = false

[[procedure.operation]]
id = "reach_screw"
state = "cover_off"
kind = "tool_approach"
tool = "tip"
axis = "bore_axis"
target = "screw_head"
from_mm = -25.0
to_mm = -0.2
min_clearance_mm = 0.1

[[procedure.operation]]
id = "bracket_clear"
state = "screw_out"
kind = "clearance"
parts = "bracket"
against = "*"
min_clearance_mm = 0.5
"""

APPROACH = """
[[state]]
id = "open"
present = "*"

[[procedure]]
id = "service"

[[procedure.operation]]
id = "reach"
state = "open"
kind = "tool_approach"
tool = "tip"
axis = "bore_axis"
target = "screw_head"
from_mm = -25.0
to_mm = -0.2
min_clearance_mm = 0.1
"""


def service_project(name, step, extra="", radius=3.0):
    return write(name, HEAD.format(name=name, step=step, parts=COVER, radius=radius) + SERVICE + extra)


def approach_project(name, step, extra="", radius=3.0, parts=""):
    return write(name, HEAD.format(name=name, step=step, parts=parts, radius=radius) + APPROACH + extra)


def ops_by_id(proc):
    return {o["id"]: o for o in proc["operations"]}


def leaf(shape, path, slot=1):
    return Leaf(path=path, label=path, ancestors=(), shape=shape.wrapped, slot=slot, node=path)


def amatch(alias, leaves, status="matched", identity="not_pinned"):
    return AliasMatch(alias=alias, input="rig", select=[alias], many=len(leaves) > 1, status=status,
                      identity=identity, leaves=list(leaves))


def dist(a, b):
    ex = BRepExtrema_DistShapeShape(a, b)
    return ex.Value()


def moved(shape, v):
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(*v))
    return shape.Moved(TopLoc_Location(t))


# =============================================================================================
# datums (SPEC 2.2)
# =============================================================================================

class Datums(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = leaf(rig_base(), "base")
        cls.screw = leaf(rig_box(-4, 4, -4, 4, 20, 22), "screw")
        cls.m = {"base": amatch("base", [cls.base]), "screw": amatch("screw", [cls.screw])}

    def axis(self, **kw):
        d = dict(id="ax", kind="axis", source="measured", part="base", feature="cylinder", radius_mm=3.0,
                 near_mm=(0.0, 0.0, 10.0), direction=(0.0, 0.0, 1.0))
        d.update(kw)
        return DatumDef(**d)

    def plane(self, **kw):
        d = dict(id="pl", kind="plane", source="measured", part="screw", feature="plane", normal=(0.0, 0.0, -1.0),
                 near_mm=(0.0, 0.0, 20.0))
        d.update(kw)
        return DatumDef(**d)

    def test_measured_axis(self):
        r = datums.resolve_datum(self.axis(near_mm=(0.3, 0.2, 7.0)), None, self.m)
        self.assertEqual(r["status"], "resolved")
        self.assertEqual(r["source"], "measured")
        for got, want in zip(r["point_mm"], (0.0, 0.0, 7.0)):     # the axis point nearest near_mm
            self.assertAlmostEqual(got, want, places=7)
        self.assertEqual(r["direction"], [0.0, 0.0, 1.0])
        self.assertAlmostEqual(r["measured_on"]["radius_mm"], 3.0, places=7)
        self.assertAlmostEqual(r["measured_on"]["distance_from_near_mm"], math.hypot(0.3, 0.2), places=6)
        self.assertEqual(r["measured_on"]["solid"], "@1:base")
        self.assertEqual(r["measured_on"]["alias"], "base")

    def test_measured_axis_takes_the_declared_sign(self):
        r = datums.resolve_datum(self.axis(direction=(0.0, 0.0, -1.0)), None, self.m)
        self.assertEqual(r["status"], "resolved")
        self.assertEqual(r["direction"], [0.0, 0.0, -1.0])

    def test_radius_tolerance(self):
        self.assertEqual(datums.resolve_datum(self.axis(radius_mm=3.004), None, self.m)["status"], "resolved")
        r = datums.resolve_datum(self.axis(radius_mm=3.006), None, self.m)
        self.assertEqual(r["status"], "missing")
        self.assertIn("radius 3.0000", r["message"])       # names the nearest cylinder it saw

    def test_axis_missing_when_far_or_not_parallel(self):
        self.assertEqual(datums.resolve_datum(self.axis(near_mm=(0.6, 0.0, 10.0)), None, self.m)["status"], "missing")
        self.assertEqual(datums.resolve_datum(self.axis(near_mm=(0.45, 0.0, 10.0)), None, self.m)["status"], "resolved")
        tilted = self.axis(direction=(0.0, math.sin(1e-4), math.cos(1e-4)))
        self.assertEqual(datums.resolve_datum(tilted, None, self.m)["status"], "missing")

    def test_two_faces_on_one_axis_are_one_datum(self):
        # a wider cavity in the middle splits the diameter-6 bore into two cylindrical faces on the same axis
        m = {"base": amatch("base", [leaf(rig_base(ridge=7.0), "base")])}
        r = datums.resolve_datum(self.axis(), None, m)
        self.assertEqual(r["status"], "resolved")
        self.assertEqual(r["measured_on"]["faces_on_axis"], 2)

    def test_ambiguous_axis(self):
        tubes = [leaf(rig_cyl(4.0, 0, 10, x=x) - rig_cyl(3.0, 0, 10, x=x), f"tube{i}")
                 for i, x in enumerate((30.0, 30.4))]
        m = {"tubes": amatch("tubes", tubes)}
        r = datums.resolve_datum(self.axis(part="tubes", near_mm=(30.2, 0.0, 5.0)), None, m)
        self.assertEqual(r["status"], "ambiguous")
        self.assertEqual(len(r["candidates"]), 2)
        self.assertIsNone(r["point_mm"])
        # near_mm on one of them (the other axis is 0.4 + 0.15 > 0.5 mm away) resolves
        r = datums.resolve_datum(self.axis(part="tubes", near_mm=(29.85, 0.0, 5.0)), None, m)
        self.assertEqual(r["status"], "resolved")
        self.assertAlmostEqual(r["point_mm"][0], 30.0, places=7)

    def test_measured_plane(self):
        r = datums.resolve_datum(self.plane(near_mm=(1.0, 2.0, 20.3)), None, self.m)
        self.assertEqual(r["status"], "resolved")
        for got, want in zip(r["point_mm"], (1.0, 2.0, 20.0)):
            self.assertAlmostEqual(got, want, places=7)
        self.assertEqual(r["normal"], [0.0, 0.0, -1.0])
        self.assertAlmostEqual(r["measured_on"]["distance_from_near_mm"], 0.3, places=7)

    def test_plane_outward_normal_and_distance(self):
        # the top face (Z = 22) has outward normal +Z; near (0, 0, 20) is 2 mm from it
        r = datums.resolve_datum(self.plane(normal=(0.0, 0.0, 1.0)), None, self.m)
        self.assertEqual(r["status"], "missing")
        r = datums.resolve_datum(self.plane(normal=(0.0, 0.0, 1.0), near_mm=(0.0, 0.0, 22.4)), None, self.m)
        self.assertEqual(r["status"], "resolved")
        self.assertAlmostEqual(r["point_mm"][2], 22.0, places=7)

    def test_ambiguous_plane(self):
        plates = [leaf(rig_box(-4, 4, -4, 4, z, z + 2), f"p{i}") for i, z in enumerate((20.0, 20.3))]
        r = datums.resolve_datum(self.plane(part="plates"), None, {"plates": amatch("plates", plates)})
        self.assertEqual(r["status"], "ambiguous")
        self.assertEqual(len(r["candidates"]), 2)

    def test_unresolved_alias_makes_the_datum_missing(self):
        m = {"base": amatch("base", [], status="missing", identity="unresolved")}
        r = datums.resolve_datum(self.axis(), None, m)
        self.assertEqual(r["status"], "missing")
        self.assertIn("unresolved", r["message"])

    def test_declared(self):
        d = DatumDef(id="dx", kind="axis", source="declared", point_mm=(1.0, 2.0, 3.0), direction=(0.0, 1.0, 0.0))
        r = datums.resolve_datum(d, None, {})
        self.assertEqual((r["status"], r["source"], r["point_mm"], r["direction"]),
                         ("resolved", "declared", [1.0, 2.0, 3.0], [0.0, 1.0, 0.0]))
        p = datums.resolve_datum(DatumDef(id="pt", kind="point", source="declared", point_mm=(4.0, 5.0, 6.0)), None, {})
        self.assertEqual((p["status"], p["point_mm"]), ("resolved", [4.0, 5.0, 6.0]))


# =============================================================================================
# envelopes (SPEC 2.3)
# =============================================================================================

class Envelopes(unittest.TestCase):
    def test_axis_aligned_placement(self):
        e = EnvelopeDef(id="ph", kind="cylinder", diameter_mm=4.0, length_mm=10.0)
        lf = envelopes.build(e, (1.0, 2.0, 3.0), (0.0, 0.0, 2.0))
        self.assertEqual(solid_key(lf), "@env:ph")
        self.assertEqual((lf.slot, lf.path), ("env", "ph"))
        b = bbox_tuple(lf.shape)
        for got, want in zip(b, (-1.0, 0.0, -7.0, 3.0, 4.0, 3.0)):   # tip at Z 3, body 10 mm behind it
            self.assertAlmostEqual(got, want, places=3)
        self.assertEqual(lf.envelope["tip_mm"], [1.0, 2.0, 3.0])
        self.assertEqual(lf.envelope["direction"], [0.0, 0.0, 1.0])

    def test_tilted_placement_tip_is_the_leading_face_centre(self):
        u = (1 / math.sqrt(2), 1 / math.sqrt(2), 0.0)
        tip = (5.0, -2.0, 1.0)
        lf = envelopes.build(EnvelopeDef(id="t", kind="cylinder", diameter_mm=3.0, length_mm=8.0), tip, u)
        s = bd.Solid(lf.shape)
        self.assertAlmostEqual(s.volume, math.pi * 1.5 ** 2 * 8.0, places=6)
        centres = sorted(((f.center().X, f.center().Y, f.center().Z) for f in s.faces().filter_by(bd.GeomType.PLANE)),
                         key=lambda c: -(c[0] * u[0] + c[1] * u[1]))
        lead, back = centres
        for i in range(3):
            self.assertAlmostEqual(lead[i], tip[i], places=6)
            self.assertAlmostEqual(back[i], tip[i] - 8.0 * u[i], places=6)


# =============================================================================================
# parsing and setup errors (SPEC 2.2-2.5)
# =============================================================================================

class Parse(unittest.TestCase):
    def bad(self, text, code, name="bad.toml"):
        p = write(name, HEAD.format(name="bad", step="rig.step", parts=COVER, radius=3.0) + text)
        with self.assertRaises(SetupError) as cm:
            load_project(p)
        self.assertEqual(cm.exception.reason_code, code, cm.exception.message)
        return cm.exception

    def test_procedure_only_project_loads(self):
        prj = load_project(service_project("ok.toml", "rig.step"))
        self.assertEqual(prj.requirements, [])
        self.assertEqual([o.key for o in prj.procedures[0].operations],
                         ["service/slide_cover", "service/reach_closed", "service/reach_screw", "service/bracket_clear"])
        self.assertEqual(prj.states["screw_out"].assumed, {"screw": "screw withdrawal through the thread is not modeled"})
        # phase6/SPEC.md 1.2: checked_by values are chains (a chain of one here); phase 5 stored the operation id
        self.assertEqual(prj.states["cover_off"].checked_by, {"cover": ["slide_cover"]})
        self.assertEqual(prj.datums["bore_axis"].source, "measured")
        self.assertEqual(prj.envelopes["tip"].length_mm, 3.0)
        self.assertFalse(prj.procedures[0].operations[1].required)

    def test_transition_unaccounted(self):
        e = self.bad(SERVICE.replace('checked_by = { cover = "slide_cover" }\n', ""), "transition_unaccounted")
        self.assertIn("cover", e.message)
        self.bad(SERVICE.replace('assumed = { screw = "screw withdrawal through the thread is not modeled" }\n', ""),
                 "transition_unaccounted")

    def test_checked_by_must_be_a_move(self):
        e = self.bad(SERVICE.replace('checked_by = { cover = "slide_cover" }',
                                     'checked_by = { cover = "reach_closed" }'), "transition_unaccounted")
        self.assertIn("checked_by_invalid", e.message)      # SPEC 2.4: an invalid check leaves it unaccounted
        self.bad(SERVICE.replace('checked_by = { cover = "slide_cover" }', 'checked_by = { cover = "nope" }'),
                 "unknown_operation")

    def test_unknown_names_and_keys(self):
        self.bad(SERVICE.replace('axis = "bore_axis"', 'axis = "no_axis"', 1), "unknown_datum")
        self.bad(SERVICE.replace('axis = "bore_axis"', 'axis = "screw_head"', 1), "setup_error")    # wrong datum kind
        self.bad(SERVICE.replace('state = "closed"', 'state = "ajar"', 1), "unknown_state")
        self.bad(SERVICE.replace('tool = "tip"', 'tool = "drill"', 1), "unknown_envelope")
        self.bad(SERVICE.replace('to_mm = 30.0', 'to_mm = 30.0\nspeed_mm_s = 3', 1), "unknown_key")
        self.bad(SERVICE.replace('after = ["reach_screw"]', 'after = ["reach_nothing"]'), "unknown_operation")
        self.bad(SERVICE.replace('from_mm = 0.0', 'from_mm = 40.0', 1), "bad_range")
        self.bad("\n[envelopes.base]\nkind = \"cylinder\"\ndiameter_mm = 1\nlength_mm = 1\n" + SERVICE, "duplicate_id")

    def test_operation_naming_a_removed_part(self):
        self.bad(SERVICE.replace('parts = "bracket"', 'parts = "screw"'), "part_not_in_state")

    def test_tolerance_may_name_an_envelope_and_an_operation(self):
        tol = ('\n[[tolerance]]\nid = "wobble"\nkind = "placement"\nparts = ["tip"]\nx_mm = 0.2\n'
               'applies_to = ["service/reach_screw"]\n')
        prj = load_project(service_project("tol_ok.toml", "rig.step", extra=tol))
        self.assertEqual(prj.tolerances[0].parts, ["tip"])
        self.assertEqual(prj.tolerances[0].applies_to, ["service/reach_screw"])


# =============================================================================================
# the service procedure on the rig (SPEC 2.4, 2.5)
# =============================================================================================

class Service(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.prj = load_project(service_project("service.toml", "rig.step"))
        cls.res = run_project(cls.prj, progress=quiet)
        cls.proc = cls.res["procedures"][0]
        cls.ops = ops_by_id(cls.proc)

    def test_verdicts(self):
        self.assertEqual(self.proc["verdict"], "PASS")
        self.assertEqual(self.res["verdict"]["procedures"], "PASS")
        self.assertEqual(self.res["verdict"]["overall"], "PASS")
        self.assertEqual({k: o["overall"] for k, o in self.ops.items()},
                         {"slide_cover": "PASS", "reach_closed": "FAIL", "reach_screw": "PASS", "bracket_clear": "PASS"})

    def test_same_operation_in_two_states(self):
        closed, open_ = self.ops["reach_closed"], self.ops["reach_screw"]
        self.assertEqual(closed["requirement"]["verdict"], "FAIL")
        fail = [it for it in closed["requirement"]["items"] if it["status"] == "FAIL"]
        self.assertEqual([it["parts"] for it in fail], [["@env:tip", "@1:cover"]])
        self.assertEqual(open_["requirement"]["verdict"], "PASS")
        self.assertNotIn("@1:cover", {p for it in open_["requirement"]["items"] for p in it["parts"]})

    def test_non_required_failure_does_not_change_the_procedure(self):
        o = self.ops["reach_closed"]
        self.assertEqual((o["required"], o["effective_required"], o["required_by"]), (False, False, []))
        self.assertEqual(self.proc["verdict"], "PASS")
        # P5-E2: a failing operation that is not effectively required is informational, never the first blocked one
        self.assertIsNone(self.proc["first_blocked"])
        self.assertIsNone(self.proc["first_unresolved"])
        info = self.proc["informational_failures"]
        self.assertEqual([f["operation"] for f in info], ["reach_closed"])
        self.assertEqual(info[0]["pair"], ["@env:tip", "@1:cover"])
        self.assertAlmostEqual(info[0]["pose"]["stroke_mm"], -23.095, delta=0.01)    # tip meets the cover at Z = -3
        self.assertIsNotNone(info[0]["margin_mm"])

    def test_effective_required(self):
        # P5-E1: required_by lists the effectively required operations whose state chain needs the operation
        self.assertEqual({k: (o["required"], o["effective_required"], o["required_by"]) for k, o in self.ops.items()},
                         {"slide_cover": (True, True, ["reach_screw", "bracket_clear"]),
                          "reach_closed": (False, False, []),
                          "reach_screw": (True, True, ["bracket_clear"]),
                          "bracket_clear": (True, True, [])})

    def test_states_checked_and_assumed(self):
        st = {s["id"]: s for s in self.proc["states"]}
        self.assertEqual(list(st), ["closed", "cover_off", "screw_out"])
        self.assertEqual(st["closed"]["present_solids"], 4)
        self.assertEqual(st["cover_off"]["present_solids"], 3)
        self.assertEqual(st["screw_out"]["present_solids"], 2)
        rm = st["cover_off"]["removed"][0]
        self.assertEqual((rm["alias"], rm["solids"], rm["how"], rm["by"]), ("cover", ["@1:cover"], "checked", "slide_cover"))
        rm = st["screw_out"]["removed"][0]
        self.assertEqual((rm["alias"], rm["how"]), ("screw", "assumed"))
        self.assertIn("thread", rm["reason"])
        self.assertEqual(st["screw_out"]["after"], ["reach_screw"])
        self.assertEqual([a["alias"] for a in self.proc["assumptions"] if a["kind"] == "transition"], ["screw"])

    def test_dependencies(self):
        self.assertEqual(self.ops["slide_cover"]["depends_on"], [])
        self.assertEqual(self.ops["reach_closed"]["depends_on"], [])
        self.assertEqual(self.ops["reach_screw"]["depends_on"], ["slide_cover"])
        self.assertEqual(self.ops["bracket_clear"]["depends_on"], ["slide_cover", "reach_screw"])
        self.assertTrue(all(o["blocked_by"] == [] for o in self.proc["operations"]))

    def test_claims(self):
        self.assertEqual(self.ops["reach_screw"]["claims"],
                         ["geometric access for envelope tip from s=-25 to s=-0.2 along bore_axis"])
        self.assertEqual(self.ops["slide_cover"]["claims"], ["straight-line path clear by 0.2 mm"])
        self.assertEqual(self.ops["bracket_clear"]["claims"], ["static clearance >= 0.5 mm in state screw_out"])
        self.assertEqual(self.ops["reach_closed"]["claims"], [])
        for o in self.proc["operations"]:
            self.assertEqual(o["not_claimed"][:5], ALWAYS)
        assumed = [x for x in self.ops["bracket_clear"]["not_claimed"] if "assumed" in x]
        self.assertEqual(len(assumed), 1)
        self.assertIn("screw", assumed[0])
        self.assertFalse([x for x in self.ops["reach_screw"]["not_claimed"] if "assumed" in x])

    def test_operation_frame_path_mover(self):
        o = self.ops["reach_screw"]
        self.assertEqual(o["mover"]["kind"], "envelope")
        self.assertEqual((o["mover"]["name"], o["mover"]["key"], o["mover"]["diameter_mm"], o["mover"]["length_mm"]),
                         ("tip", "@env:tip", 5.0, 3.0))
        self.assertEqual(o["frame"]["origin_mm"], [0.0, 0.0, 20.0])        # axis meets the screw underside
        self.assertEqual(o["frame"]["direction"], [0.0, 0.0, 1.0])
        self.assertEqual((o["frame"]["axis"], o["frame"]["target"]), ("bore_axis", "screw_head"))
        self.assertEqual(o["path"], {"from_mm": -25.0, "to_mm": -0.2, "direction": [0.0, 0.0, 1.0]})
        self.assertEqual(o["condition"]["min_clearance_mm"], 0.1)
        self.assertEqual([d["status"] for d in o["datums"]], ["resolved", "resolved"])
        m = self.ops["slide_cover"]["mover"]
        self.assertEqual((m["kind"], m["alias"], m["solids"]), ("part", "cover", ["@1:cover"]))
        # the tip parks 0.2 mm shy of the screw: the limiting pair
        req = o["requirement"]
        self.assertEqual(req["kind"], "insertion")
        self.assertEqual(req["margin"]["item"], "@env:tip | @1:screw")
        self.assertAlmostEqual(req["margin"]["value_mm"], 0.2, places=4)

    def test_compiled_operations(self):
        asm = load_steps(self.prj.inputs[0][1])
        from motioncheck.identity import resolve_parts
        matches = resolve_parts(asm, self.prj.parts, {"rig": 1}, None)
        comp = compiled_operations(self.prj, asm, matches)
        self.assertEqual([r.id for r, _, _ in comp], [o["key"] for o in self.proc["operations"]])
        req, scene, m = comp[2]
        self.assertIsInstance(scene, StateScene)
        self.assertEqual(req.kind, "insertion")
        self.assertEqual(req.raw["start_mm"], -25.0)
        self.assertAlmostEqual(req.raw["travel_mm"], 24.8)
        self.assertEqual(req.aliases["moving"], ["tip"])
        self.assertEqual(set(req.context), {"operation", "procedure", "operation_key", "state", "datums", "envelopes",
                                            "semantic", "binding"})
        self.assertEqual(req.context["state"]["id"], "cover_off")
        self.assertEqual(req.context["envelopes"][0]["tip_mm"], [0.0, 0.0, 20.0])
        self.assertEqual(sorted(solid_key(x) for x in scene.leaves), ["@1:base", "@1:bracket", "@1:screw", "@env:tip"])
        self.assertEqual([solid_key(x) for x in scene.select("@env:tip")], ["@env:tip"])
        self.assertEqual(len(scene.select("*")), 4)
        with self.assertRaises(SetupError) as cm:
            scene.select("@1:cover")
        self.assertEqual(cm.exception.reason_code, "part_not_in_state")
        self.assertEqual((m["tip"].status, m["tip"].identity), ("matched", "modeled"))
        self.assertEqual(req.context["binding"]["state"]["removed"], {"cover": ["@1:cover"]})
        self.assertIn("datums", req.context["semantic"])


class ImplicitlyRequired(unittest.TestCase):
    """P5-E1: an operation declared required = false but named in after / checked_by of a state in a required
    operation's chain is effectively required: its FAIL fails the procedure, its INCONCLUSIVE prevents PASS."""

    def test_failure_of_an_implicitly_required_operation_fails_the_procedure(self):
        text = SERVICE.replace('to_mm = 30.0\nmin_clearance_mm = 0.2', 'to_mm = 30.0\nmin_clearance_mm = 0.2\nrequired = false')
        p = write("implicit_fail.toml", HEAD.format(name="implicit", step="rig_post.step", parts=COVER, radius=3.0) + text)
        proc = run_project(load_project(p), progress=quiet)["procedures"][0]
        ops = ops_by_id(proc)
        o = ops["slide_cover"]
        self.assertEqual((o["required"], o["effective_required"], o["required_by"]),
                         (False, True, ["reach_screw", "bracket_clear"]))
        self.assertEqual(o["overall"], "FAIL")
        self.assertEqual(proc["verdict"], "FAIL")
        fb = proc["first_blocked"]
        self.assertEqual((fb["operation"], fb["required"], fb["effective_required"]), ("slide_cover", False, True))
        self.assertEqual(fb["dependents"], ["reach_screw", "bracket_clear"])
        self.assertEqual([f["operation"] for f in proc["informational_failures"]], ["reach_closed"])

    def test_inconclusive_implicitly_required_operation_prevents_pass(self):
        # bore radius 3.3: the axis datum is missing, both tool approaches are INCONCLUSIVE; reach_screw (declared not
        # required) is named in screw_out's after, the state of the required bracket_clear
        text = SERVICE.replace('to_mm = -0.2\nmin_clearance_mm = 0.1\n\n[[procedure.operation]]\nid = "bracket_clear"',
                               'to_mm = -0.2\nmin_clearance_mm = 0.1\nrequired = false\n\n[[procedure.operation]]\n'
                               'id = "bracket_clear"')
        p = write("implicit_inc.toml", HEAD.format(name="implicit", step="rig.step", parts=COVER, radius=3.3) + text)
        proc = run_project(load_project(p), progress=quiet)["procedures"][0]
        ops = ops_by_id(proc)
        self.assertEqual((ops["reach_screw"]["required"], ops["reach_screw"]["effective_required"]), (False, True))
        self.assertEqual(ops["reach_screw"]["overall"], "INCONCLUSIVE")
        self.assertEqual(ops["bracket_clear"]["overall"], "PASS")
        self.assertEqual(proc["verdict"], "INCONCLUSIVE")
        self.assertIsNone(proc["first_blocked"])
        # reach_closed comes first in file order and is INCONCLUSIVE too, but it is not required
        self.assertEqual(proc["first_unresolved"]["operation"], "reach_screw")
        self.assertEqual(proc["informational_failures"], [])


class Blocked(unittest.TestCase):
    """A post in the cover's path: the first operation fails; its dependents are blocked but still evaluated."""

    @classmethod
    def setUpClass(cls):
        cls.res = run_project(load_project(service_project("blocked.toml", "rig_post.step")), progress=quiet)
        cls.proc = cls.res["procedures"][0]
        cls.ops = ops_by_id(cls.proc)

    def test_first_blocked_and_dependents(self):
        self.assertEqual(self.proc["verdict"], "FAIL")
        self.assertEqual(self.res["verdict"]["overall"], "FAIL")
        fb = self.proc["first_blocked"]
        self.assertEqual((fb["operation"], fb["kind"], fb["state"]), ("slide_cover", "move", "closed"))
        self.assertEqual(fb["pair"], ["@1:cover", "@1:post"])
        # cover +X face at X = 8, post at X = 12: definite violation once 4 - s < 0.2 - 0.005
        self.assertAlmostEqual(fb["pose"]["stroke_mm"], 3.805, delta=0.01)
        self.assertAlmostEqual(fb["pose"]["translation_mm"][0], fb["pose"]["stroke_mm"], places=6)
        self.assertEqual(fb["dependents"], ["reach_screw", "bracket_clear"])

    def test_blocked_operations_still_evaluated(self):
        o = self.ops["reach_screw"]
        self.assertEqual(o["blocked_by"], ["slide_cover"])
        self.assertTrue(o["evaluated"])
        self.assertEqual(o["overall"], "PASS")          # its own geometry; conditional on slide_cover
        self.assertEqual(o["claims_conditional_on"], ["slide_cover"])
        self.assertEqual(self.ops["bracket_clear"]["blocked_by"], ["slide_cover"])
        self.assertEqual(self.ops["reach_closed"]["blocked_by"], [])


class Ridge(unittest.TestCase):
    """Endpoints clear, interior blocked: a diameter-4.6 ridge over Z[9,11] inside the bore. The 3 mm envelope
    (radius 2.5) overlaps it while its body [tip - 3, tip] meets Z[9, 11]: tip Z = 20 + s, so the definite
    violation (distance below 0.1 - 0.005) is s in (9 - 0.095 - 20, 11 + 3 + 0.095 - 20) = (-11.095, -5.905)."""

    @classmethod
    def setUpClass(cls):
        cls.prj = load_project(approach_project("ridge.toml", "rig_ridge.step"))
        cls.res = run_project(cls.prj, progress=quiet)
        cls.proc = cls.res["procedures"][0]

    def test_endpoints_clear(self):
        asm = load_steps(self.prj.inputs[0][1])
        base = next(lf for lf in asm.leaves if lf.path == "base")
        env = envelopes.build(self.prj.envelopes["tip"], (0.0, 0.0, 20.0), (0.0, 0.0, 1.0))
        for s in (-25.0, -0.2):
            self.assertGreaterEqual(dist(moved(env.shape, (0, 0, s)), base.shape), 0.1 + 0.005)
        self.assertLess(dist(moved(env.shape, (0, 0, -8.5)), base.shape), 1e-6)

    def test_fail_inside_with_the_hand_computed_interval(self):
        self.assertEqual(self.proc["verdict"], "FAIL")
        self.assertEqual(self.res["verdict"]["overall"], "FAIL")
        self.assertEqual(EXIT[self.res["verdict"]["overall"]], 1)
        fb = self.proc["first_blocked"]
        self.assertEqual(fb["pair"], ["@env:tip", "@1:base"])
        self.assertGreaterEqual(fb["pose"]["stroke_mm"], -11.095 - 1e-3)
        self.assertLessEqual(fb["pose"]["stroke_mm"], -11.095 + 0.01)
        self.assertAlmostEqual(fb["pose"]["tip_xyz_mm"][2], 20.0 + fb["pose"]["stroke_mm"], places=5)
        self.assertAlmostEqual(fb["pose"]["from_start_mm"], fb["pose"]["stroke_mm"] + 25.0, places=5)
        lo, hi = fb["where"]["interval_mm"]
        self.assertAlmostEqual(lo, -11.095, delta=0.01)
        self.assertAlmostEqual(hi, -5.905, delta=0.01)
        self.assertAlmostEqual(fb["where"]["xyz_mm"][2], 9.0, places=3)     # the ridge's lower face
        self.assertEqual(fb["dependents"], [])

    def test_cli_exit_code(self):
        p = approach_project("ridge_cli.toml", "rig_ridge.step")
        out = os.path.join(_DIR, "ridge_cli.json")
        r = subprocess.run([sys.executable, "-m", "motioncheck", "project", "check", p, "--out", out, "--brief"],
                           cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        with open(out) as fh:
            self.assertEqual(json.load(fh)["verdict"]["procedures"], "FAIL")


class Tolerance(unittest.TestCase):
    """A placement tolerance on the envelope (x +-0.6 mm) applied to one operation by PROC/OP: the bore leaves
    0.5 mm radially, so the tolerance aspect fails; an identical operation outside applies_to passes."""

    @classmethod
    def setUpClass(cls):
        extra = """
[[procedure.operation]]
id = "reach_again"
state = "open"
kind = "tool_approach"
tool = "tip"
axis = "bore_axis"
target = "screw_head"
from_mm = -25.0
to_mm = -0.2
min_clearance_mm = 0.1

[[tolerance]]
id = "tip_wobble"
kind = "placement"
parts = ["tip"]
x_mm = 0.6
applies_to = ["service/reach"]
basis = "test value"
"""
        cls.res = run_project(load_project(approach_project("tol.toml", "rig_open.step", extra=extra)), progress=quiet)
        cls.proc = cls.res["procedures"][0]
        cls.ops = ops_by_id(cls.proc)

    def test_tolerance_moves_the_envelope(self):
        req = self.ops["reach"]["requirement"]
        self.assertEqual(req["verdict"], "PASS")
        self.assertEqual(req["tolerance"]["verdict"], "FAIL")
        self.assertEqual(self.ops["reach"]["overall"], "FAIL")
        self.assertEqual([a["solids"] for a in req["tolerance"]["applied"]], [["@env:tip"]])
        self.assertEqual(self.proc["verdict"], "FAIL")
        fb = self.proc["first_blocked"]
        self.assertEqual((fb["operation"], fb["aspect"], fb["pair"]), ("reach", "tolerance", ["@env:tip", "@1:base"]))
        self.assertAlmostEqual(fb["pose"]["stroke_mm"], -20.0, delta=0.01)    # the tip enters the bore at Z = 0

    def test_applies_to_scopes_the_tolerance(self):
        req = self.ops["reach_again"]["requirement"]
        self.assertEqual(req["overall"], "PASS")
        self.assertFalse((req["tolerance"] or {}).get("applied"))


ASSEMBLY_STATES_P5 = """
[[state]]
id = "bare"
present = ["base", "bracket"]

[[state]]
id = "assembled"
from = "bare"
add = ["screw"]
checked_by = { screw = "insert_screw" }
"""

# phase6/SPEC.md 1.1: an operation evaluated in the state whose addition it checks depends on itself (a cycle, a setup
# error). The insertion is evaluated in its own state, where the screw is placed by assumption for that check only.
ASSEMBLY_STATES = """
[[state]]
id = "bare"
present = ["base", "bracket"]

[[state]]
id = "screw_placed"
from = "bare"
add = ["screw"]
assumed = { screw = "placed at its CAD pose only to evaluate its own insertion" }

[[state]]
id = "assembled"
from = "bare"
add = ["screw"]
checked_by = { screw = "insert_screw" }
"""


class Assembly(unittest.TestCase):
    """An assembly procedure: an explicit present list without the screw, the screw added and checked by its own
    insertion (a move along a declared axis datum, seating on the base: a stop), and a tool approach to a declared
    point target (s = 0 at the point's projection on the axis).

    phase6/SPEC.md 1.1 changes the fixture: phase 5 evaluated insert_screw in `assembled`, the state whose addition it
    checks (its dependency set discarded itself); that is now a dependency cycle (test_self_check_is_a_cycle). The
    insertion runs in `screw_placed` instead; every phase-5 expectation below is unchanged."""

    @classmethod
    def setUpClass(cls):
        text = """
[datums.down_axis]
kind = "axis"
point_mm = [0, 0, 0]
direction = [0, 0, -1]

[datums.head_point]
kind = "point"
point_mm = [0.3, 0, 20]
""" + ASSEMBLY_STATES + """
[[procedure]]
id = "build"

[[procedure.operation]]
id = "bare_clear"
state = "bare"
kind = "clearance"
parts = "bracket"
min_clearance_mm = 0.5

[[procedure.operation]]
id = "insert_screw"
state = "screw_placed"
kind = "move"
moving = "screw"
axis = "down_axis"
from_mm = -10.0
to_mm = 0.0
min_clearance_mm = 0.2
stop = "base"

[[procedure.operation]]
id = "reach_point"
state = "assembled"
kind = "tool_approach"
tool = "tip"
axis = "bore_axis"
target = "head_point"
from_mm = -25.0
to_mm = -0.2
min_clearance_mm = 0.1
"""
        cls.text = text
        p = write("build.toml", HEAD.format(name="build", step="rig_open.step", parts="", radius=3.0) + text)
        cls.res = run_project(load_project(p), progress=quiet)
        cls.proc = cls.res["procedures"][0]
        cls.ops = ops_by_id(cls.proc)

    def test_self_check_is_a_cycle(self):
        # the phase-5 form of this fixture: insert_screw evaluated in the state it checks
        text = self.text.replace(ASSEMBLY_STATES, ASSEMBLY_STATES_P5).replace('state = "screw_placed"', 'state = "assembled"')
        p = write("build_p5.toml", HEAD.format(name="build", step="rig_open.step", parts="", radius=3.0) + text)
        with self.assertRaises(SetupError) as cm:
            load_project(p)
        self.assertEqual(cm.exception.reason_code, "dependency_cycle")
        self.assertIn("insert_screw runs in assembled; assembled needs insert_screw (checked_by screw)",
                      cm.exception.message)

    def test_verdict_and_states(self):
        self.assertEqual(self.proc["verdict"], "PASS", json.dumps(self.proc["summary"]))
        st = {s["id"]: s for s in self.proc["states"]}
        self.assertEqual((st["bare"]["present_solids"], st["assembled"]["present_solids"]), (2, 3))
        self.assertEqual(st["bare"]["present"], ["base", "bracket"])
        ad = st["assembled"]["added"][0]
        self.assertEqual((ad["alias"], ad["solids"], ad["how"], ad["by"]), ("screw", ["@1:screw"], "checked", "insert_screw"))
        items = self.ops["bare_clear"]["requirement"]["result"]["pairs"]
        self.assertEqual(sorted(p["b"] for p in items), ["@1:base"])         # the screw is not in state bare

    def test_move_along_declared_axis_with_stop(self):
        o = self.ops["insert_screw"]
        self.assertEqual(o["overall"], "PASS")
        self.assertEqual(o["path"], {"from_mm": -10.0, "to_mm": 0.0, "direction": [0.0, 0.0, -1.0]})
        self.assertEqual(o["condition"]["stop"], "base")
        self.assertEqual(o["depends_on"], [])               # it runs in screw_placed, which needs nothing
        self.assertIn("end-of-travel seat on base at s=0", o["claims"])
        kinds = {it["kind"] for it in o["requirement"]["items"]}
        self.assertIn("stop_pair", kinds)

    def test_point_target(self):
        o = self.ops["reach_point"]
        self.assertEqual(o["overall"], "PASS")
        self.assertEqual(o["frame"]["origin_mm"], [0.0, 0.0, 20.0])          # projection of (0.3, 0, 20) on the axis
        self.assertEqual(o["depends_on"], ["insert_screw"])
        self.assertEqual(sorted(a["datum"] for a in self.proc["assumptions"] if a["kind"] == "datum"), ["down_axis", "head_point"])


class Unresolved(unittest.TestCase):
    def test_unresolved_datum_is_not_evaluated(self):
        res = run_project(load_project(approach_project("nodatum.toml", "rig_open.step", radius=3.3)), progress=quiet)
        proc = res["procedures"][0]
        o = proc["operations"][0]
        self.assertEqual(proc["verdict"], "INCONCLUSIVE")
        self.assertEqual(res["verdict"]["overall"], "INCONCLUSIVE")
        self.assertFalse(o["evaluated"])
        self.assertEqual(o["overall"], "INCONCLUSIVE")
        codes = [r["code"] for r in o["requirement"]["reasons"]]
        self.assertIn("datum_unresolved", codes)
        r = next(r for r in o["requirement"]["reasons"] if r["code"] == "datum_unresolved")
        self.assertEqual((r["datum"], r["rule"]), ("bore_axis", "service/reach"))
        self.assertEqual(o["datums"][0]["status"], "missing")
        self.assertEqual(o["claims"], [])
        self.assertIsNone(proc["first_blocked"])
        self.assertEqual(proc["first_unresolved"]["operation"], "reach")

    def test_unresolved_state_alias_blocks_pass(self):
        # the cover is not in this export: the state that removes it has an unknown present set
        text = APPROACH.replace('[[procedure]]', '[[state]]\nid = "cover_off"\nfrom = "open"\nremove = ["cover"]\n'
                                'assumed = { cover = "lifted by hand" }\n\n[[procedure]]').replace(
            'state = "open"\nkind = "tool_approach"', 'state = "cover_off"\nkind = "tool_approach"')
        p = write("gone.toml", HEAD.format(name="gone", step="rig_open.step", parts=COVER, radius=3.0) + text)
        res = run_project(load_project(p), progress=quiet)
        proc = res["procedures"][0]
        o = proc["operations"][0]
        self.assertEqual(o["overall"], "INCONCLUSIVE")
        self.assertIn(("dependency_missing", "cover"),
                      [(r["code"], r.get("alias")) for r in o["requirement"]["reasons"]])
        self.assertEqual(proc["verdict"], "INCONCLUSIVE")
        st = next(s for s in proc["states"] if s["id"] == "cover_off")
        self.assertEqual(st["unresolved"][0]["alias"], "cover")

    def test_checked_by_must_cover_the_removed_solids(self):
        text = SERVICE.replace('remove = ["cover"]', 'remove = ["lid"]').replace(
            'checked_by = { cover = "slide_cover" }', 'checked_by = { lid = "slide_cover" }')
        parts = COVER + 'lid = { input = "rig", select = ["cover", "bracket"], many = true }\n'
        p = write("cb.toml", HEAD.format(name="cb", step="rig.step", parts=parts, radius=3.0) + text)
        res = run_project(load_project(p), progress=quiet)
        self.assertEqual(res["verdict"]["overall"], "INCONCLUSIVE")
        self.assertEqual(res["reasons"][0]["code"], "transition_unaccounted")
        self.assertIn("checked_by_invalid", res["reasons"][0]["message"])


if __name__ == "__main__":
    unittest.main()
