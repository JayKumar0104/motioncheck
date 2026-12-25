"""Phase-6 ordered-procedure verdicts (phase6/SPEC.md section 1): dependency cycles, checked_by chains, origin_mm,
cleared conditions, assumed actions, transition evidence and credit, prerequisites, the procedure verdict and the
first unresolved transition, summary lines and page panels.

Synthetic fixtures only, built here in a temporary folder (procedure lane; not the graded examples/phase6 fixtures).
Cubes of 1 mm, centred (mm): mover (0, 0, 0), gate (4, 0, 0), witness (0, 4, 0) as in the reviewer's cycle reproduction;
`l_shape.step` adds a blocker cube at (-3, 0, 0) in the mover's straight -X path at Z = 0, so a -X move is clear only
when lifted first (an L-shaped path, origin_mm). Every move: floor 0.25 mm, band 0.005 mm (declared test values)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import build123d as bd  # noqa: E402

from motioncheck.errors import EvaluationError, SetupError  # noqa: E402
from motioncheck.project import load_project, project_setup_result, run_project  # noqa: E402

_DIR = None
GRADER = os.path.join(ROOT, "tests", "fixtures", "rigs", "grade_report.py")


def quiet(*_):
    pass


def cube(label, c):
    b = bd.Box(1, 1, 1).moved(bd.Location(c))
    b.label = label
    return b


def setUpModule():
    global _DIR
    _DIR = tempfile.mkdtemp(prefix="mc-procedure6-")
    for name, extra in (("cubes.step", []), ("l_shape.step", [cube("blocker", (-3, 0, 0))])):
        comp = bd.Compound(children=[cube("mover", (0, 0, 0)), cube("gate", (4, 0, 0)), cube("witness", (0, 4, 0))]
                           + extra)
        comp.label = "cubes"
        assert bd.export_step(comp, os.path.join(_DIR, name), timestamp="2026-01-01T00:00:00")


HEAD = """
[project]
name = "{name}"
units = "mm"

[inputs]
a = "{step}"

[parts]
m = {{ input = "a", select = "mover" }}
g = {{ input = "a", select = "gate" }}
w = {{ input = "a", select = "witness" }}
{parts}
"""


def move(oid, state, moving, direction, frm, to, extra=""):
    return f"""
[[procedure.operation]]
id = "{oid}"
state = "{state}"
kind = "move"
moving = "{moving}"
{"direction = " + str(direction) if direction is not None else ""}
from_mm = {frm}
to_mm = {to}
min_clearance_mm = 0.25
{extra}
"""


CLOSED = '\n[[state]]\nid = "closed"\npresent = "*"\n'


def state(sid, frm, body):
    return f'\n[[state]]\nid = "{sid}"\nfrom = "{frm}"\n{body}\n'


def write(name, text):
    p = os.path.join(_DIR, name)
    with open(p, "w") as fh:
        fh.write(text)
    return p


def project(name, body, step="cubes.step", parts=""):
    return write(name, HEAD.format(name=name, step=step, parts=parts) + body)


def run(name, body, **kw):
    res = run_project(load_project(project(name, body, **kw)), progress=quiet)
    return json.loads(json.dumps(res))


def proc(res, i=0):
    return res["procedures"][i]


def ops(p):
    return {o["id"]: o for o in p["operations"]}


def trans(p):
    return {t["key"]: t for t in p["transitions"]}


# m_off: the mover removed, checked by CHAIN; then the gate moved 3 mm -X in m_off (through where the mover was)
def removal(chain, ops_text, cleared=""):
    return (CLOSED + state("m_off", "closed", f'remove = ["m"]\nchecked_by = {{ m = {chain} }}\n{cleared}')
            + '\n[[procedure]]\nid = "removal"\n' + ops_text
            + move("move_g", "m_off", "g", [-1, 0, 0], 0.0, 3.0))


# =============================================================================================
# 1.1 dependency cycles
# =============================================================================================

SOL_CYCLE = (CLOSED + state("m_off", "closed", 'remove = ["m"]\nchecked_by = {m = "move_m"}')
             + state("g_off", "closed", 'remove = ["g"]\nchecked_by = {g = "move_g"}')
             + '\n[[procedure]]\nid = "removal"\n'
             + move("move_m", "g_off", "m", [1, 0, 0], 0.0, 6.0)
             + move("move_g", "m_off", "g", [-1, 0, 0], 0.0, 6.0))

SOL_CHAIN = ("move_m runs in g_off; g_off needs move_g (checked_by g); move_g runs in m_off; "
             "m_off needs move_m (checked_by m)")


class Cycles(unittest.TestCase):
    def bad(self, name, body):
        with self.assertRaises(SetupError) as cm:
            load_project(project(name, body))
        return cm.exception

    def test_sol_cycle_is_a_setup_error_with_the_chain(self):
        e = self.bad("cycle.toml", SOL_CYCLE)
        self.assertEqual(e.reason_code, "dependency_cycle")
        self.assertIn(SOL_CHAIN, e.message)
        r = e.as_reason()
        self.assertEqual(r["cycle"], [
            {"node": "op:removal/move_m"}, {"edge": "runs in"}, {"node": "state:g_off"}, {"edge": "checked_by g"},
            {"node": "op:removal/move_g"}, {"edge": "runs in"}, {"node": "state:m_off"}, {"edge": "checked_by m"},
            {"node": "op:removal/move_m"}])
        self.assertTrue(r["next_step"].startswith("an operation cannot depend on itself"))

    def test_setup_result_json_and_cli_exit(self):
        p = project("cycle_cli.toml", SOL_CYCLE)
        try:
            load_project(p)
        except SetupError as e:
            res = project_setup_result(p, e)
        self.assertEqual(res["reasons"][0]["code"], "dependency_cycle")
        self.assertEqual(res["reasons"][0]["cycle"][0], {"node": "op:removal/move_m"})
        self.assertEqual(res["verdict"]["overall"], "INCONCLUSIVE")         # never a PASS
        out = os.path.join(_DIR, "cycle_cli.json")
        r = subprocess.run([sys.executable, "-m", "motioncheck", "project", "check", p, "--out", out, "--brief"],
                           cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)             # a setup error (P6-E1)
        with open(out) as fh:
            j = json.load(fh)
        self.assertEqual(j["reasons"][0]["code"], "dependency_cycle")
        self.assertIn(SOL_CHAIN, j["reasons"][0]["message"])
        self.assertEqual(len(j["reasons"][0]["cycle"]), 9)

    def test_cycle_starts_at_the_first_operation_in_file_order(self):
        # the same cycle with the operations declared in the other order starts at move_g
        body = SOL_CYCLE.split("\n[[procedure]]")[0] + '\n[[procedure]]\nid = "removal"\n' + \
            move("move_g", "m_off", "g", [-1, 0, 0], 0.0, 6.0) + move("move_m", "g_off", "m", [1, 0, 0], 0.0, 6.0)
        e = self.bad("cycle_rev.toml", body)
        self.assertIn("move_g runs in m_off; m_off needs move_m (checked_by m); move_m runs in g_off; "
                      "g_off needs move_g (checked_by g)", e.message)

    def test_direct_self_dependency_checked_by(self):
        e = self.bad("self_cb.toml", removal('"move_m"', move("move_m", "m_off", "m", [-1, 0, 0], 0.0, 6.0)))
        self.assertEqual(e.reason_code, "dependency_cycle")
        self.assertIn("move_m runs in m_off; m_off needs move_m (checked_by m)", e.message)
        self.assertEqual([x.get("node") or x.get("edge") for x in e.as_reason()["cycle"]],
                         ["op:removal/move_m", "runs in", "state:m_off", "checked_by m", "op:removal/move_m"])

    def test_direct_self_dependency_after_through_ancestry(self):
        body = (CLOSED + state("ready", "closed", 'actions = ["unlatch the cover by hand"]\nafter = ["probe"]')
                + state("deeper", "ready", 'actions = ["second step"]')
                + '\n[[procedure]]\nid = "p"\n' + move("probe", "deeper", "w", [0, 1, 0], 0.0, 3.0))
        e = self.bad("self_after.toml", body)
        self.assertIn("probe runs in deeper; deeper derived from ready; ready needs probe (after)", e.message)

    def test_acyclic_and_closed_state_control(self):
        # The reviewer's control: both moves in closed: each path hits the other cube (FAIL, exit 1), no setup error
        body = SOL_CYCLE.replace('state = "g_off"', 'state = "closed"').replace('state = "m_off"', 'state = "closed"')
        res = run("cycle_control.toml", body)
        self.assertEqual(proc(res)["verdict"], "FAIL")
        self.assertEqual(res["verdict"]["overall"], "FAIL")
        self.assertEqual(proc(res)["transitions"], [])          # m_off and g_off are not used by any operation


# =============================================================================================
# 1.2 transitions: credit, chains, origin_mm, cleared
# =============================================================================================

class AcyclicPass(unittest.TestCase):
    """The mover withdrawn -X over 0..6 mm (clear), credited to escape; the gate then moves through its place."""

    @classmethod
    def setUpClass(cls):
        cls.res = run("pass.toml", removal('"move_m"', move("move_m", "closed", "m", [-1, 0, 0], 0.0, 6.0)))
        cls.p = proc(cls.res)

    def test_verdict_and_credit(self):
        self.assertEqual(self.p["verdict"], "PASS", "\n".join(self.p["summary"]["lines"]))
        self.assertEqual(self.res["verdict"]["overall"], "PASS")
        t = trans(self.p)["m_off/m"]
        self.assertEqual((t["how"], t["credit"], t["codes"], t["chain"]), ("checked", "granted", [], ["move_m"]))
        self.assertEqual(t["cleared"], {"condition": "escape", "declared": False})
        ck = t["checks"]
        self.assertTrue(ck["initial_pose"]["ok"])
        self.assertIsNone(ck["initial_pose"]["uncovered"])
        self.assertEqual(ck["continuity"], {"ok": True, "joints": []})
        seg = ck["segments"][0]
        self.assertEqual((seg["operation"], seg["kind"], seg["state"], seg["overall"], seg["reversed"]),
                         ("move_m", "move", "closed", "PASS", False))
        self.assertEqual((seg["from_translation_mm"], seg["to_translation_mm"]), ([0.0, 0.0, 0.0], [-6.0, 0.0, 0.0]))
        self.assertEqual((seg["missing_solids"], seg["unchecked_solids"]), ([], []))
        d = ck["destination"]
        # mover at -6: -x in [5.5, 6.5]; the others' largest -x is the witness's 0.5: 5.5 - 0.5 - 0.25
        self.assertTrue(d["ok"])
        self.assertAlmostEqual(d["margin_mm"], 4.75, places=6)
        self.assertEqual(t["evidence"], "installed pose to escape at 6 mm")

    def test_prerequisites(self):
        o = ops(self.p)["move_g"]
        self.assertEqual(o["prerequisite_status"], "met")
        self.assertEqual(o["blocked_by_transitions"], [])
        self.assertEqual(o["prerequisites"], [
            {"kind": "transition", "key": "m_off/m", "state": "m_off", "alias": "m", "change": "removed",
             "how": "checked", "credit": "granted", "chain": ["move_m"], "codes": []}])
        self.assertEqual(o["depends_on"], ["move_m"])
        self.assertEqual(o["blocked_by"], [])

    def test_summary_lines(self):
        lines = self.p["summary"]["lines"]
        self.assertEqual(lines[0], "procedure removal: PASS")
        self.assertEqual(lines[1], "m_off: m removed, checked by move_m: granted (installed pose to escape at 6 mm)")
        self.assertTrue(any(ln.startswith("assumed: every pose is the CAD pose") for ln in lines))

    def test_single_and_list_chain_have_the_same_semantics(self):
        res = run("pass_list.toml", removal('["move_m"]', move("move_m", "closed", "m", [-1, 0, 0], 0.0, 6.0)))
        a = ops(self.p)["move_g"]["requirement"]["semantic_sha256"]
        b = ops(proc(res))["move_g"]["requirement"]["semantic_sha256"]
        self.assertEqual(a, b)
        self.assertEqual(proc(res)["verdict"], "PASS")


class PartialStroke(unittest.TestCase):
    """The reviewer's partial lift: the chain starts 0.5 mm out, so the installed pose is not covered."""

    @classmethod
    def setUpClass(cls):
        body = removal('"move_m"', move("move_m", "closed", "m", [-1, 0, 0], 0.5, 6.0, "required = false"))
        cls.res = run("partial.toml", body)
        cls.p = proc(cls.res)

    def test_not_pass_with_the_uncovered_stretch(self):
        self.assertEqual(self.p["verdict"], "INCONCLUSIVE")
        self.assertEqual(self.res["verdict"]["overall"], "INCONCLUSIVE")
        o = ops(self.p)
        self.assertEqual((o["move_m"]["overall"], o["move_g"]["overall"]), ("PASS", "PASS"))
        self.assertTrue(o["move_m"]["effective_required"])          # in the chain of a required operation's state
        t = trans(self.p)["m_off/m"]
        self.assertEqual((t["credit"], t["codes"]), ("incomplete", ["transition_initial_pose_uncovered"]))
        unc = t["checks"]["initial_pose"]["uncovered"]
        self.assertEqual(unc["kind"], "stretch")
        self.assertEqual((unc["from_translation_mm"], unc["to_translation_mm"], unc["length_mm"]),
                         ([0.0, 0.0, 0.0], [-0.5, 0.0, 0.0], 0.5))
        self.assertEqual(unc["direction"], [-1.0, 0.0, 0.0])
        self.assertEqual(t["checks"]["initial_pose"]["chain_start_translation_mm"], [-0.5, 0.0, 0.0])

    def test_first_unresolved_names_the_transition(self):
        self.assertIsNone(self.p["first_blocked"])
        fu = self.p["first_unresolved"]
        self.assertEqual((fu["operation"], fu["transition"], fu["kind"], fu["state"]),
                         (None, "m_off/m", "transition", "m_off"))
        self.assertEqual(fu["codes"], ["transition_initial_pose_uncovered"])
        self.assertEqual(fu["uncovered"]["to_translation_mm"], [-0.5, 0.0, 0.0])
        self.assertEqual(fu["dependents"], ["move_g"])
        self.assertTrue(any(ln.startswith("first unresolved: transition m_off/m") for ln in self.p["summary"]["lines"]))

    def test_dependent_prerequisites(self):
        o = ops(self.p)["move_g"]
        self.assertEqual(o["prerequisite_status"], "unresolved")
        self.assertEqual(o["blocked_by_transitions"], ["m_off/m"])
        self.assertEqual(o["blocked_by"], [])               # phase 5 meaning: operation ids only
        self.assertTrue(o["result_conditional"])


class Chains(unittest.TestCase):
    def test_omitted_initial_pose_is_a_missing_link(self):
        # the second leg of an L-shaped path alone: it starts 2 mm above the installed pose, off its own line
        body = removal('"slide"', move("slide", "closed", "m", [-1, 0, 0], 0.0, 6.0, "origin_mm = [0, 0, 2]"))
        p = proc(run("omitted.toml", body, step="l_shape.step", parts='b = { input = "a", select = "blocker" }\n'))
        t = trans(p)["m_off/m"]
        self.assertEqual(ops(p)["slide"]["overall"], "PASS")
        self.assertEqual((t["credit"], t["codes"]), ("incomplete", ["transition_initial_pose_uncovered"]))
        unc = t["checks"]["initial_pose"]["uncovered"]
        self.assertEqual((unc["kind"], unc["to_translation_mm"], unc["length_mm"]), ("missing_link", [0.0, 0.0, 2.0], 2.0))
        self.assertEqual(p["verdict"], "INCONCLUSIVE")

    def test_interior_gap(self):
        body = removal('["leg1", "leg2"]', move("leg1", "closed", "m", [-1, 0, 0], 0.0, 3.0)
                       + move("leg2", "closed", "m", [-1, 0, 0], 3.5, 6.0))
        p = proc(run("gap.toml", body))
        t = trans(p)["m_off/m"]
        self.assertEqual((t["credit"], t["codes"]), ("incomplete", ["transition_gap"]))
        j = t["checks"]["continuity"]["joints"]
        self.assertEqual(len(j), 1)
        self.assertEqual((j[0]["after"], j[0]["before"], j[0]["ok"], j[0]["gap_mm"]), ("leg1", "leg2", False, 0.5))
        self.assertEqual((j[0]["end_translation_mm"], j[0]["start_translation_mm"]), ([-3.0, 0.0, 0.0], [-3.5, 0.0, 0.0]))
        self.assertEqual(p["verdict"], "INCONCLUSIVE")
        self.assertEqual(p["first_unresolved"]["uncovered"]["kind"], "gap")

    def test_wrong_end_pose_escape_not_reached(self):
        body = removal('"move_m"', move("move_m", "closed", "m", [-1, 0, 0], 0.0, 0.5))
        p = proc(run("short.toml", body))
        t = trans(p)["m_off/m"]
        self.assertEqual((t["credit"], t["codes"]), ("incomplete", ["transition_destination_unreached"]))
        d = t["checks"]["destination"]
        self.assertFalse(d["ok"])
        self.assertEqual(d["end_translation_mm"], [-0.5, 0.0, 0.0])
        self.assertAlmostEqual(d["margin_mm"], -0.75, places=6)     # 0 - 0.5 (witness) - 0.25
        self.assertEqual(p["verdict"], "INCONCLUSIVE")

    def test_valid_colinear_two_segment_chain_with_a_reversed_leg(self):
        # leg2 is declared +X from -6 to -3 (endpoints -6 and -3): the chain traverses it reversed
        body = removal('["leg1", "leg2"]', move("leg1", "closed", "m", [-1, 0, 0], 0.0, 3.0)
                       + move("leg2", "closed", "m", [1, 0, 0], -6.0, -3.0))
        p = proc(run("colinear.toml", body))
        t = trans(p)["m_off/m"]
        self.assertEqual((t["credit"], t["codes"], t["chain"]), ("granted", [], ["leg1", "leg2"]), t["evidence"])
        segs = t["checks"]["segments"]
        self.assertEqual([s["reversed"] for s in segs], [False, True])
        self.assertEqual(segs[1]["from_translation_mm"], [-3.0, 0.0, 0.0])
        self.assertEqual(segs[1]["direction"], [-1.0, 0.0, 0.0])
        self.assertEqual(t["checks"]["continuity"]["joints"][0]["gap_mm"], 0.0)
        self.assertEqual(p["verdict"], "PASS")
        st = next(s for s in p["states"] if s["id"] == "m_off")
        self.assertEqual((st["removed"][0]["by"], st["removed"][0]["chain"]), ("leg1", ["leg1", "leg2"]))
        self.assertEqual(sorted(ops(p)["move_g"]["depends_on"]), ["leg1", "leg2"])


class LShape(unittest.TestCase):
    """Lift 2 mm (+Z), then slide 6 mm -X from origin_mm = [0, 0, 2]: the blocker at (-3, 0, 0) is passed 1 mm below
    (the slide at Z = 0 would hit it)."""

    @classmethod
    def setUpClass(cls):
        cls.parts = 'b = { input = "a", select = "blocker" }\n'
        body = removal('["lift", "slide"]', move("lift", "closed", "m", [0, 0, 1], 0.0, 2.0)
                       + move("slide", "closed", "m", [-1, 0, 0], 0.0, 6.0, "origin_mm = [0, 0, 2]"))
        cls.path = project("lshape.toml", body, step="l_shape.step", parts=cls.parts)
        cls.res = json.loads(json.dumps(run_project(load_project(cls.path), progress=quiet)))
        cls.p = proc(cls.res)

    def test_granted_to_escape(self):
        t = trans(self.p)["m_off/m"]
        self.assertEqual((t["credit"], t["codes"]), ("granted", []), t["evidence"])
        self.assertEqual(t["checks"]["segments"][1]["from_translation_mm"], [0.0, 0.0, 2.0])
        self.assertEqual(t["checks"]["destination"]["end_translation_mm"], [-6.0, 0.0, 2.0])
        # moved -x from 5.5; the blocker's largest -x is 3.5: 5.5 - 3.5 - 0.25
        self.assertAlmostEqual(t["checks"]["destination"]["margin_mm"], 1.75, places=6)
        self.assertEqual(self.p["verdict"], "PASS", "\n".join(self.p["summary"]["lines"]))

    def test_origin_is_evaluated(self):
        o = ops(self.p)["slide"]
        self.assertEqual(o["overall"], "PASS")
        self.assertEqual(o["frame"]["origin_mm"], [0.0, 0.0, 2.0])
        self.assertEqual(o["path"]["origin_mm"], [0.0, 0.0, 2.0])
        it = next(i for i in o["requirement"]["items"] if "blocker" in " ".join(i["parts"]))
        self.assertAlmostEqual(it["value_mm"], 1.0, places=4)       # passes 1 mm above the blocker
        # the same slide from the CAD pose hits the blocker
        body = removal('"slide0"', move("slide0", "closed", "m", [-1, 0, 0], 0.0, 6.0))
        p0 = proc(run("lshape0.toml", body, step="l_shape.step", parts=self.parts))
        self.assertEqual(ops(p0)["slide0"]["overall"], "FAIL")
        fb = p0["first_blocked"]
        self.assertEqual(fb["operation"], "slide0")
        self.assertEqual(trans(p0)["m_off/m"]["credit"], "failed")
        self.assertEqual(ops(p0)["move_g"]["prerequisite_status"], "blocked")

    def test_origin_semantics_only_when_declared(self):
        sem = ops(self.p)["slide"]["requirement"]["semantic"]["definition"]
        self.assertIn("origin_mm", json.dumps(sem))
        sem = ops(self.p)["lift"]["requirement"]["semantic"]["definition"]
        self.assertNotIn("origin_mm", json.dumps(sem))

    def test_witnesses_replay_from_the_cad_pose(self):
        o = ops(self.p)["slide"]
        ws = o["requirement"]["witnesses"]
        self.assertTrue(ws)
        for w in ws:
            self.assertEqual(w["pose"]["solid_offsets_mm"]["@1:mover"], [0.0, 0.0, 2.0])
        out = os.path.join(_DIR, "lshape.json")
        with open(out, "w") as fh:
            json.dump(self.res, fh)
        rep = os.path.join(_DIR, "lshape_replay.json")
        r = subprocess.run([sys.executable, "-m", "motioncheck", "replay", out, "--out", rep],
                           cwd=ROOT, capture_output=True, text=True)
        with open(rep) as fh:
            j = json.load(fh)
        self.assertEqual((j["summary"]["agree"], j["summary"]["disagree"], j["summary"]["not_replayable"]),
                         (len(ws), 0, 0), r.stdout + r.stderr)

    def test_tolerance_on_an_origin_move_is_unsupported(self):
        tol = ('\n[[tolerance]]\nid = "wobble"\nkind = "placement"\nparts = ["m"]\ny_mm = 0.1\n'
               'applies_to = ["removal/slide"]\nbasis = "test value"\n')
        body = removal('["lift", "slide"]', move("lift", "closed", "m", [0, 0, 1], 0.0, 2.0)
                       + move("slide", "closed", "m", [-1, 0, 0], 0.0, 6.0, "origin_mm = [0, 0, 2]")) + tol
        p = proc(run("lshape_tol.toml", body, step="l_shape.step", parts=self.parts))
        o = ops(p)["slide"]
        self.assertEqual(o["verdict"], "PASS")
        self.assertEqual(o["requirement"]["tolerance"]["verdict"], "INCONCLUSIVE")
        self.assertEqual(o["requirement"]["tolerance"]["reasons"][0]["code"], "tolerance_unsupported")
        self.assertEqual(o["overall"], "INCONCLUSIVE")
        self.assertEqual(trans(p)["m_off/m"]["credit"], "unresolved")
        self.assertEqual(p["verdict"], "INCONCLUSIVE")


class Unresolved(unittest.TestCase):
    """A nominally passing downstream check whose prerequisite segment is unresolved (a measured axis datum that
    a cube cannot give)."""

    @classmethod
    def setUpClass(cls):
        datum = ('\n[datums.m_axis]\nkind = "axis"\npart = "m"\nfeature = "cylinder"\nradius_mm = 0.5\n'
                 'near_mm = [0, 0, 0]\ndirection = [-1, 0, 0]\n')
        body = datum + removal('"move_m"', move("move_m", "closed", "m", None, 0.0, 6.0, 'axis = "m_axis"'))
        cls.p = proc(run("unresolved.toml", body))

    def test_downstream_pass_is_conditional(self):
        o = ops(self.p)
        self.assertEqual(o["move_m"]["overall"], "INCONCLUSIVE")
        self.assertEqual(o["move_g"]["overall"], "PASS")
        self.assertEqual(self.p["verdict"], "INCONCLUSIVE")
        self.assertEqual(self.p["first_unresolved"]["operation"], "move_m")      # an operation comes first
        t = trans(self.p)["m_off/m"]
        self.assertEqual(t["credit"], "unresolved")
        self.assertIn("transition_segment_unresolved", t["codes"])
        self.assertEqual(o["move_g"]["prerequisite_status"], "unresolved")
        self.assertEqual(o["move_g"]["blocked_by_transitions"], ["m_off/m"])
        self.assertEqual(o["move_g"]["blocked_by"], ["move_m"])
        self.assertIn("[prerequisites unresolved: m_off/m]",
                      next(ln for ln in self.p["summary"]["lines"] if ln.strip().startswith("move_g")))


class Presence(unittest.TestCase):
    def test_segment_without_a_source_solid(self):
        # the checking move runs in a state without the witness: state mismatch
        body = (CLOSED + state("no_w", "closed", 'remove = ["w"]\nassumed = { w = "set aside by hand" }')
                + state("m_off", "closed", 'remove = ["m"]\nchecked_by = { m = "move_m" }')
                + '\n[[procedure]]\nid = "removal"\n' + move("move_m", "no_w", "m", [-1, 0, 0], 0.0, 6.0)
                + move("move_g", "m_off", "g", [-1, 0, 0], 0.0, 6.0))
        p = proc(run("mismatch.toml", body))
        t = trans(p)["m_off/m"]
        self.assertEqual((t["credit"], t["codes"]), ("incomplete", ["transition_segment_state_mismatch"]))
        self.assertEqual(t["checks"]["segments"][0]["missing_solids"], ["@1:witness"])
        self.assertEqual(p["verdict"], "INCONCLUSIVE")

    def test_obstacles_partial(self):
        body = removal('"move_m"', move("move_m", "closed", "m", [-1, 0, 0], 0.0, 6.0, 'obstacles = ["g"]'))
        t = trans(proc(run("partial_obs.toml", body)))["m_off/m"]
        self.assertEqual((t["credit"], t["codes"]), ("incomplete", ["transition_segment_obstacles_partial"]))
        self.assertEqual(t["checks"]["segments"][0]["unchecked_solids"], ["@1:witness"])
        body = removal('"move_m"', move("move_m", "closed", "m", [-1, 0, 0], 0.0, 6.0, 'exclude = ["w"]'))
        t = trans(proc(run("excl_obs.toml", body)))["m_off/m"]
        self.assertEqual(t["codes"], ["transition_segment_obstacles_partial"])

    def test_kernel_failure_in_escape_is_never_credit(self):
        def boom(*_a, **_k):
            raise EvaluationError("support extent query failed")
        body = removal('"move_m"', move("move_m", "closed", "m", [-1, 0, 0], 0.0, 6.0))
        with mock.patch("motioncheck.engine.support", boom):
            p = proc(run("kernel.toml", body))
        t = trans(p)["m_off/m"]
        self.assertEqual((t["credit"], t["codes"]), ("incomplete", ["transition_destination_unreached"]))
        self.assertIn("kernel_failure", t["checks"]["destination"]["detail"])
        self.assertEqual(p["verdict"], "INCONCLUSIVE")


class ClearedAndActions(unittest.TestCase):
    def test_declared_cleared_pose(self):
        body = removal('"move_m"', move("move_m", "closed", "m", [-1, 0, 0], 0.0, 0.5),
                       cleared="cleared = { m = { translation_mm = [-0.5, 0, 0] } }")
        p = proc(run("cleared.toml", body))
        t = trans(p)["m_off/m"]
        self.assertEqual(t["cleared"], {"condition": "pose", "declared": True, "translation_mm": [-0.5, 0.0, 0.0]})
        self.assertEqual(t["credit"], "granted")
        self.assertIn("motion beyond it is not checked", t["evidence"])
        self.assertIn("not checked", t["checks"]["destination"]["detail"])
        self.assertEqual(p["verdict"], "PASS")
        # a declared pose the chain does not end at
        body = removal('"move_m"', move("move_m", "closed", "m", [-1, 0, 0], 0.0, 0.5),
                       cleared="cleared = { m = { translation_mm = [-1, 0, 0] } }")
        t = trans(proc(run("cleared_bad.toml", body)))["m_off/m"]
        self.assertEqual((t["credit"], t["codes"]), ("incomplete", ["transition_destination_unreached"]))
        self.assertAlmostEqual(t["checks"]["destination"]["distance_mm"], 0.5, places=6)

    def test_assumed_actions_visible(self):
        body = (CLOSED + state("untied", "closed", 'actions = ["untie the sleeve (the leads stay at their CAD pose)"]')
                + state("m_off", "untied", 'remove = ["m"]\nchecked_by = { m = "move_m" }')
                + '\n[[procedure]]\nid = "removal"\n' + move("move_m", "untied", "m", [-1, 0, 0], 0.0, 6.0)
                + move("move_g", "m_off", "g", [-1, 0, 0], 0.0, 6.0))
        p = proc(run("actions.toml", body))
        self.assertEqual(p["verdict"], "PASS")
        act = [a for a in p["assumptions"] if a["kind"] == "action"]
        self.assertEqual(act, [{"kind": "action", "state": "untied",
                                "text": "untie the sleeve (the leads stay at their CAD pose)"}])
        for oid in ("move_m", "move_g"):
            o = ops(p)[oid]
            self.assertIn({"kind": "action", "state": "untied", "text": act[0]["text"]}, o["assumed_prerequisites"])
            self.assertTrue(any("untie the sleeve" in x and "assumed" in x for x in o["not_claimed"]))
            self.assertEqual(o["prerequisite_status"], "met")
        self.assertIn("assumed: state untied: untie the sleeve (the leads stay at their CAD pose)", p["summary"]["lines"])
        st = next(s for s in p["states"] if s["id"] == "untied")
        self.assertEqual(st["actions"], [act[0]["text"]])

    def test_parse_rules(self):
        def bad(body, code):
            with self.assertRaises(SetupError) as cm:
                load_project(project("bad6.toml", body))
            self.assertEqual(cm.exception.reason_code, code, cm.exception.message)
            return cm.exception
        mm = move("move_m", "closed", "m", [-1, 0, 0], 0.0, 6.0)
        bad(removal('"move_m"', mm, cleared='cleared = { g = "escape" }'), "unknown_key")
        bad(removal('"move_m"', mm, cleared='cleared = { m = "far" }'), "setup_error")
        bad(removal('[]', mm), "setup_error")
        bad(removal('["move_m", "move_m"]', mm), "duplicate_id")
        bad(removal('["move_m", "nope"]', mm), "unknown_operation")
        e = bad(removal('["move_m", "gap"]', mm + '\n[[procedure.operation]]\nid = "gap"\nstate = "closed"\n'
                        'kind = "clearance"\nparts = "m"\nmin_clearance_mm = 0.1\n'), "transition_unaccounted")
        self.assertIn("checked_by_invalid", e.message)
        bad(CLOSED + '\n[[state]]\nid = "x"\npresent = "*"\ncleared = { m = "escape" }\n', "setup_error")
        bad(removal('"move_m"', move("move_m", "closed", "m", [-1, 0, 0], 0.0, 6.0, "origin_mm = [0, 0]")), "bad_range")
        # a derived state of actions alone loads
        prj = load_project(project("only_actions.toml", CLOSED + state("s", "closed", 'actions = ["press the latch"]')
                                   + '\n[[procedure]]\nid = "p"\n' + move("mv", "s", "w", [0, 1, 0], 0.0, 3.0)))
        self.assertEqual(prj.states["s"].actions, ["press the latch"])


# =============================================================================================
# a lift_off as transition evidence (phase6/SPEC.md 2, seat lane engine)
# =============================================================================================

SEAT_TOML = """
[project]
name = "lift"
units = "mm"

[inputs]
a = "{step}"

[parts]
base = {{ input = "a", select = "base" }}
plate = {{ input = "a", select = "plate" }}
post = {{ input = "a", select = "post" }}
{parts}
[seats.plate_on_base]
moving = "plate"
base = "base"
normal = [0, 0, 1]
basis = "test value"

[[seats.plate_on_base.pair]]
name = "centre"
moving_near_mm = [0, 0, 1]
base_near_mm = [0, 0, 1]

[[state]]
id = "closed"
present = "*"

[[state]]
id = "plate_off"
from = "closed"
remove = ["plate"]
checked_by = {{ plate = "lift_plate" }}

[[procedure]]
id = "service"

[[procedure.operation]]
id = "lift_plate"
state = "closed"
kind = "lift_off"
seat = "plate_on_base"
to_mm = 5.0
min_clearance_mm = 0.2
near_seat_mm = 0.5
near_seat_floor_mm = 0.025
basis = "test value"

[[procedure.operation]]
id = "base_clear"
state = "plate_off"
kind = "clearance"
parts = "base"
against = "*"
min_clearance_mm = 0.5
"""


def _box(label, x0, x1, y0, y1, z0, z1):
    b = bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3).moved(bd.Location((x0, y0, z0)))
    b.label = label
    return b


def _seats_supported():
    try:
        load_project(write("seat_probe.toml", SEAT_TOML.format(step="none.step", parts="")))
    except SetupError as e:
        return "[seats]" not in e.message and "seats" not in e.message.split("known")[0]
    except Exception:       # noqa: BLE001
        return False
    return True


class LiftOffTransition(unittest.TestCase):
    """A plate seated on a base, lifted 5 mm along +Z: the lift_off checks the plate's removal. A short post stands
    beside it; in the hook variant a hook overhangs the plate 1.5 mm above its top (a verified failure)."""

    @classmethod
    def setUpClass(cls):
        if not _seats_supported():
            raise unittest.SkipTest("[seats] is not a known project section in this tree (lead's project.py hook)")
        for name, extra in (("seat.step", []), ("seat_hook.step", [_box("hook", 2, 4, -1, 1, 3.5, 4.5)])):
            comp = bd.Compound(children=[_box("base", -5, 5, -5, 5, 0, 1), _box("plate", -3, 3, -3, 3, 1, 2),
                                         _box("post", 8, 9, -1, 1, 0, 3)] + extra)
            comp.label = "seat"
            assert bd.export_step(comp, os.path.join(_DIR, name), timestamp="2026-01-01T00:00:00")

    def test_granted_by_a_passing_lift_off(self):
        res = json.loads(json.dumps(run_project(load_project(write(
            "lift.toml", SEAT_TOML.format(step="seat.step", parts=""))), progress=quiet)))
        p = proc(res)
        o = ops(p)
        self.assertEqual(o["lift_plate"]["overall"], "PASS", json.dumps(o["lift_plate"]["requirement"]["reasons"])[:800])
        t = trans(p)["plate_off/plate"]
        self.assertEqual((t["credit"], t["codes"]), ("granted", []), t["evidence"])
        seg = t["checks"]["segments"][0]
        self.assertEqual((seg["kind"], seg["from_translation_mm"], seg["to_translation_mm"]),
                         ("lift_off", [0.0, 0.0, 0.0], [0.0, 0.0, 5.0]))
        self.assertEqual(seg["unchecked_solids"], [])                  # the base counts as checked
        self.assertAlmostEqual(t["checks"]["destination"]["margin_mm"], 2.8, places=6)   # 6 - 3 (post) - 0.2
        self.assertEqual(p["verdict"], "PASS")
        self.assertTrue(o["lift_plate"]["claims"][0].startswith("lift-off from the declared seat (1 face pair) along +n"))
        self.assertIn("screw withdrawal", o["lift_plate"]["not_claimed"])
        self.assertIn("fit range of printed parts", o["lift_plate"]["not_claimed"])
        self.assertEqual(o["lift_plate"]["mover"]["seat"], "plate_on_base")
        from motioncheck.project_report import render_project
        self.assertIn('data-mc-panel="lift-off"', render_project(res))

    def test_failing_lift_off_first_blocked_pose(self):
        res = json.loads(json.dumps(run_project(load_project(write(
            "lift_hook.toml", SEAT_TOML.format(step="seat_hook.step", parts='hook = { input = "a", select = "hook" }\n'))),
            progress=quiet)))
        p = proc(res)
        self.assertEqual(p["verdict"], "FAIL")
        fb = p["first_blocked"]
        self.assertEqual((fb["operation"], fb["kind"]), ("lift_plate", "lift_off"))
        self.assertIn("@1:hook", fb["pair"])
        t = fb["pose"]["stroke_mm"]
        self.assertGreater(t, 1.0)
        self.assertLess(t, 1.5)                                         # the floor is reached before contact at 1.5
        self.assertEqual(fb["pose"]["translation_mm"], [0.0, 0.0, t])
        self.assertEqual(trans(p)["plate_off/plate"]["credit"], "failed")
        self.assertEqual(ops(p)["base_clear"]["prerequisite_status"], "blocked")


# =============================================================================================
# the page (procedure panels)
# =============================================================================================

class Page(unittest.TestCase):
    def test_panels_and_frozen_grader(self):
        from motioncheck.project_report import render_project
        body = removal('"move_m"', move("move_m", "closed", "m", [-1, 0, 0], 0.5, 6.0, "required = false"))
        body = body.replace('remove = ["m"]', 'remove = ["m"]\nactions = ["hold the gate by hand"]')
        res = run("page.toml", body)
        page = render_project(res)
        self.assertIn('data-mc-panel="transitions"', page)
        self.assertIn('data-mc-panel="prerequisites"', page)
        self.assertIn("First unresolved transition", page)
        self.assertIn('data-mc-field="procedures[removal].transitions[0].credit" data-mc-value="&quot;incomplete&quot;"', page)
        self.assertIn('data-mc-field="procedures[removal].first_unresolved.transition"', page)
        self.assertIn('data-mc-field="procedures[removal].operations[move_g].prerequisite_status"', page)
        self.assertIn("hold the gate by hand", page)
        self.assertIn("transition_initial_pose_uncovered", page)
        with tempfile.TemporaryDirectory() as d:
            jp, hp = os.path.join(d, "g.json"), os.path.join(d, "g.html")
            with open(jp, "w") as fh:
                json.dump(res, fh)
            with open(hp, "w") as fh:
                fh.write(page)
            g = subprocess.run([sys.executable, GRADER, jp, hp], capture_output=True, text=True)
        bad = [ln for ln in g.stdout.splitlines() if ln.startswith("MISMATCH")]
        self.assertEqual(bad, [], g.stdout[-3000:])


if __name__ == "__main__":
    unittest.main()
