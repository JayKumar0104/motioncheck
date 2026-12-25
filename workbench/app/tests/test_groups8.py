"""Phase-8 groups lane (phase8/SPEC.md section 2; errata P8-E1 items 1, 4, 5, 6 and P8-E3 items 2, 6, 7, 8): rigid
groups. Own analytic fixtures only, built here in a temporary folder (never examples/phase8/ or lanes/review8/).

Rig (mm; lift +Z; floor 0.2, near-seat 0.5, near-seat floor 0.025, band 0.005). It is a small Pico on its carrier:
  carrier  X[0,40]  Y[0,20]  Z[0,2]
  sock_a   X[5,9]   Y[2,18]  Z[2,6]      sock_b  X[31,35] Y[2,18] Z[2,6]        (group `sockets`, the seat base)
  hdr_a    X[5.5,8.5] Y[2.5,17.5] Z[6,8]  hdr_b  X[31.5,34.5] Y[2.5,17.5] Z[6,8]  (on the sockets: the seat, gap 0)
  sub      X[3,37]  Y[1,19]  Z[8,9]      (on both headers)
  chip     X[15,25] Y[8,14]  Z[9,10]     (on sub)
  conn     X[17,23] Y[-2,4]  Z[9,11]     (on sub; overhangs sub's -Y edge by 3 mm: the only member outside sub's footprint)
  post     X[-3,-1] Y[8,12]  Z[0,20]     (another obstacle, 4 mm beside sub; the highest other solid)
The group `board` = hdr_a, hdr_b, sub, chip, conn lifts off the sockets; T = 15 puts its lowest point (Z 6) 1 mm above
the post (Z 20). Variants:
  blocked   + blk X[18,22] Y[-1.5,0.5] Z[12,12.5]: over conn's overhang, 1.0 mm above conn, 0.5 mm beside sub; conn
            meets it for t in (1.0, 3.5); below the floor for t in (0.8, 3.7); both ends clear
  renamed   chip labelled chip_x (member `chip` matches nothing; `chip_x` is a name candidate)
  dup       a second solid labelled conn, X[77,83] (member `conn` matches two occurrences)"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import build123d as bd  # noqa: E402

from motioncheck import replay  # noqa: E402
from motioncheck.errors import SetupError  # noqa: E402
from motioncheck.project import load_project, run_project  # noqa: E402

_DIR = None
MIN = (bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)
TIMES = {}


def quiet(*_):
    pass


def box(x0, x1, y0, y1, z0, z1):
    return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=MIN).moved(bd.Location((x0, y0, z0)))


SOLIDS = {
    "carrier": (0, 40, 0, 20, 0, 2), "sock_a": (5, 9, 2, 18, 2, 6), "sock_b": (31, 35, 2, 18, 2, 6),
    "hdr_a": (5.5, 8.5, 2.5, 17.5, 6, 8), "hdr_b": (31.5, 34.5, 2.5, 17.5, 6, 8), "sub": (3, 37, 1, 19, 8, 9),
    "chip": (15, 25, 8, 14, 9, 10), "conn": (17, 23, -2, 4, 9, 11), "post": (-3, -1, 8, 12, 0, 20),
}


def make_rig(path, variant="intended"):
    kids = []
    for name, b in SOLIDS.items():
        s = box(*b)
        s.label = "chip_x" if (variant == "renamed" and name == "chip") else name
        kids.append(s)
    if variant == "blocked":
        s = box(18, 22, -1.5, 0.5, 12, 12.5)
        s.label = "blk"
        kids.append(s)
    if variant == "dup":
        s = box(77, 83, -2, 4, 9, 11)
        s.label = "conn"
        kids.append(s)
    comp = bd.Compound(children=kids)
    comp.label = "group_rig"
    bd.export_step(comp, path, timestamp="2026-01-01T00:00:00")
    return path


def rig(variant="intended"):
    step = os.path.join(_DIR, f"rig_{variant}.step")
    if not os.path.exists(step):
        make_rig(step, variant)
    return step


PARTS = "\n".join(f'{a} = {{ input = "a", select = "{a}" }}' for a in SOLIDS)

HEAD = """
[project]
name = "groups8 {name}"
units = "mm"

[inputs]
a = "{step}"

[parts]
{parts}

[groups.board]
members = {members}
basis = "{gbasis}"

[groups.sockets]
members = ["sock_a", "sock_b"]
"""

SEAT = """
[seats.{seat}]
moving = "{moving}"
base = "{base}"
normal = [0, 0, 1]
{var}
[[seats.{seat}.pair]]
name = "row_a"
moving_near_mm = [7, 10, {z}]
base_near_mm = [7, 10, {z}]

[[seats.{seat}.pair]]
name = "row_b"
moving_near_mm = [33, 10, {z}]
base_near_mm = [33, 10, {z}]
"""

LIFT = """
[[procedure.operation]]
id = "{op}"
state = "{state}"
kind = "lift_off"
seat = "{seat}"
to_mm = {to}
min_clearance_mm = 0.2
near_seat_mm = 0.5
near_seat_floor_mm = 0.025
obstacles = "*"
"""

MOVE = """
[[procedure.operation]]
id = "{op}"
state = "{state}"
kind = "move"
moving = "{moving}"
direction = [0, 0, 1]
from_mm = 0.5
to_mm = 15.0
min_clearance_mm = 0.2
obstacles = "*"
"""

WITNESS = """
[[procedure.operation]]
id = "witness"
state = "off"
kind = "clearance"
parts = "carrier"
against = ["post"]
min_clearance_mm = 0.2
"""

BOARD = '["hdr_a", "hdr_b", "sub", "chip", "conn"]'


def write(name, body, variant="intended", members=BOARD, gbasis="test group", extra_groups=""):
    p = os.path.join(_DIR, f"{name}.toml")
    with open(p, "w") as fh:
        fh.write(HEAD.format(name=name, step=rig(variant), parts=PARTS, members=members, gbasis=gbasis)
                 + extra_groups + body)
    return p


def states(remove="board", by="lift_board", alias=None):
    alias = alias or remove
    return f"""
[[state]]
id = "open"
present = "*"

[[state]]
id = "off"
from = "open"
remove = ["{remove}"]
checked_by = {{ {alias} = "{by}" }}
cleared = {{ {alias} = "escape" }}

[[procedure]]
id = "service"
"""


def source_body(var=""):
    return (SEAT.format(seat="board_on_sockets", moving="board", base="sockets", z=6, var=var)
            + states() + LIFT.format(op="lift_board", state="open", seat="board_on_sockets", to=15.0) + WITNESS)


def run(path):
    t0 = time.time()
    res = run_project(load_project(path), progress=quiet)
    TIMES[os.path.basename(path)] = round(time.time() - t0, 2)
    return res


def op(res, oid):
    proc = res["procedures"][0]
    o = next(o for o in proc["operations"] if o["id"] == oid)
    return o.get("requirement") or o


def trans(res, key):
    return next(t for t in res["procedures"][0]["transitions"] if t["key"] == key)


def codes(q):
    return [r.get("code") for r in q["reasons"]]


def setup_code(text, variant="intended"):
    p = os.path.join(_DIR, "setup.toml")
    with open(p, "w") as fh:
        fh.write(text.replace("{step}", rig(variant)))
    try:
        load_project(p)
    except SetupError as e:
        return e.reason_code, e.message
    return None, None


def setUpModule():
    global _DIR
    _DIR = tempfile.mkdtemp(prefix="mc-groups8-")


def tearDownModule():
    shutil.rmtree(_DIR, ignore_errors=True)
    if TIMES:
        sys.stderr.write("\ngroups8 run times (s): " + json.dumps(TIMES) + "\n")


# ---- the source: a group lifted off a group base ----------------------------------------------------------------

class Source(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = run(write("source", source_body()))
        cls.q = op(cls.res, "lift_board")
        cls.r = cls.q["result"]

    def test_pass_and_group_record(self):
        self.assertEqual(self.r["verdict"], "PASS", self.r["reasons"])
        self.assertEqual(self.q["overall"], "PASS")
        g = self.r["group"]
        self.assertEqual(g["moving"]["group"], "board")
        self.assertEqual([m["alias"] for m in g["moving"]["members"]], ["hdr_a", "hdr_b", "sub", "chip", "conn"])
        self.assertEqual([m["solid"] for m in g["moving"]["members"]],
                         ["@1:hdr_a", "@1:hdr_b", "@1:sub", "@1:chip", "@1:conn"])
        self.assertEqual(g["base"], {"group": "sockets", "members": [{"alias": "sock_a", "solid": "@1:sock_a"},
                                                                     {"alias": "sock_b", "solid": "@1:sock_b"}]})
        self.assertEqual(g["start_contacts"], [])       # the sockets are the seat base; nothing else touches

    def test_internal_contacts(self):
        ic = self.r["group"]["internal_contacts"]
        pairs = sorted(tuple(x["members"]) for x in ic if x["group"] == "board")
        self.assertEqual(pairs, [("hdr_a", "sub"), ("hdr_b", "sub"), ("sub", "chip"), ("sub", "conn")])
        self.assertTrue(all(x["distance_mm"] <= 1e-4 and x["common_volume_mm3"] < 1e-6 for x in ic))
        self.assertIn("fastening between members", self.r["not_claimed"])
        o = next(o for o in self.res["procedures"][0]["operations"] if o["id"] == "lift_board")
        self.assertIn("fastening between members", o.get("not_claimed") or [])

    def test_faces_resolved_over_members(self):
        p = self.r["seat"]["pairs"]
        self.assertEqual([(x["moving_face"]["solid"], x["moving_face"]["member"]) for x in p],
                         [("@1:hdr_a", "hdr_a"), ("@1:hdr_b", "hdr_b")])
        self.assertEqual([x["base_face"]["member"] for x in p], ["sock_a", "sock_b"])
        self.assertEqual(self.r["seat"]["allowance"], "granted")
        self.assertEqual(sorted(self.r["solids"]["moving"]), sorted(f"@1:{a}" for a in ("hdr_a", "hdr_b", "sub",
                                                                                        "chip", "conn")))

    def test_limiting_attributed(self):
        lim = self.r["limiting"]
        self.assertIn("member", lim)
        self.assertIn("base_member", lim)
        self.assertIn("other_member", lim)
        if (lim.get("faces") or {}).get("moving"):       # the face solids decide (the pair may be representative)
            self.assertEqual(lim["member"], lim["faces"]["moving"]["member"])
            self.assertEqual(lim["base_member"], lim["faces"]["base"]["member"])

    def test_transition_granted_with_members(self):
        t = trans(self.res, "off/board")
        self.assertEqual(t["credit"], "granted", t)
        self.assertEqual([m["alias"] for m in t["members"]], ["hdr_a", "hdr_b", "sub", "chip", "conn"])
        self.assertEqual(t["left_behind"], [])
        seg = t["checks"]["segments"][0]
        self.assertEqual(sorted(seg["moving_solids"]), sorted(m["solid"] for m in t["members"]))
        d = t["checks"]["destination"]
        self.assertAlmostEqual(d["margin_mm"], 6.0 + 15.0 - 20.0 - 0.2, places=6)     # P8-E3 item 8
        self.assertEqual(self.res["procedures"][0]["verdict"], "PASS")

    def test_project_groups_record(self):
        g = {x["group"]: x for x in self.res["groups"]}
        self.assertEqual(g["board"]["status"], "matched")
        self.assertEqual([m["alias"] for m in g["board"]["members"]], ["hdr_a", "hdr_b", "sub", "chip", "conn"])
        self.assertEqual(g["board"]["solids"], ["@1:hdr_a", "@1:hdr_b", "@1:sub", "@1:chip", "@1:conn"])
        self.assertNotIn("board", [p["alias"] for p in self.res["parts"]])      # the group itself is not a part


# ---- a secondary member meets an obstruction; one transform; replay ---------------------------------------------

class Obstruction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        body = (SEAT.format(seat="board_on_sockets", moving="board", base="sockets", z=6, var="") + states()
                + LIFT.format(op="lift_board", state="open", seat="board_on_sockets", to=15.0)
                + MOVE.format(op="move_board", state="open", moving="board") + WITNESS)
        cls.path = write("blocked", body, variant="blocked")
        cls.res = run(cls.path)
        cls.q = op(cls.res, "lift_board")
        cls.r = cls.q["result"]
        cls.m = op(cls.res, "move_board")

    def test_lift_fails_naming_the_member(self):
        self.assertEqual(self.r["verdict"], "FAIL", self.r["reasons"])
        ff = self.r["first_failure"]
        self.assertEqual(ff["pair"], ["@1:conn", "@1:blk"])
        self.assertEqual((ff["member"], ff["base_member"], ff["other_member"]), ("conn", None, None))
        self.assertAlmostEqual(ff["t_mm"], 0.805, delta=0.003)          # below floor - band from t = 0.805
        self.assertEqual(ff["stage"], "others")
        self.assertTrue(self.r["summary"]["headline"].startswith("FAIL: conn (conn) "), self.r["summary"])
        self.assertIn("against blk", self.r["summary"]["headline"])
        sub = next(e for e in self.r["others"] if e["moving"] == "@1:sub" and e["obstacle"] == "@1:blk")
        self.assertEqual(sub["status"], "PASS")                          # the substrate passes it, 0.5 mm aside
        self.assertGreaterEqual(sub["certified_lower_bound_mm"], 0.205)     # conservative bound; true 0.5
        self.assertAlmostEqual(sub["closest"]["distance_mm"], 0.5, places=4)
        for e in (x for x in self.r["others"] if x.get("closest")):
            self.assertEqual(e["member"], e["moving"].split(":", 1)[1])   # member alias = label here

    def test_transition_failed(self):
        t = trans(self.res, "off/board")
        self.assertEqual(t["credit"], "failed")
        self.assertIn("transition_segment_failed", t["codes"])
        self.assertEqual(t["left_behind"], [])
        self.assertEqual(self.res["procedures"][0]["verdict"], "FAIL")

    def test_move_of_a_group_one_transform(self):
        r = self.m["result"]
        self.assertEqual(r["verdict"], "FAIL")
        fv = r["first_violation"]
        self.assertEqual((fv["moving"], fv["obstacle"]), ("conn", "blk"))
        self.assertEqual(fv["member"], "conn")
        self.assertAlmostEqual(fv["stroke_mm"], 0.305, delta=0.003)     # 1.0 - 0.5 start - floor + band
        movers = {p["moving"] for p in r["pairs"]}
        self.assertEqual(movers, {"hdr_a", "hdr_b", "sub", "chip", "conn"})
        self.assertFalse(any(p["obstacle"] in movers for p in r["pairs"]))     # members never paired with each other
        self.assertTrue(r["summary"]["headline"].startswith("FAIL: conn (conn) "))
        self.assertEqual(r["group"]["start_contacts"], [])            # at s = 0.5 nothing touches

    def test_replay_of_group_witnesses(self):
        out = os.path.join(_DIR, "blocked.json")
        with open(out, "w") as fh:
            json.dump(self.res, fh)
        rep = replay.replay(self.res, base_dir=_DIR)
        s = rep["summary"]
        self.assertGreater(s["witnesses"], 0)
        self.assertEqual(s["disagree"], 0, rep)
        ids = [w.get("id") for w in self.q["witnesses"]]
        self.assertTrue(any("first_failure" in (i or "") for i in ids), ids)
        wf = next(w for w in self.q["witnesses"] if "first_failure" in (w.get("id") or ""))
        self.assertEqual(wf.get("member"), "conn")


# ---- members that do not resolve, or share a solid -----------------------------------------------------------------

class Unmatched(unittest.TestCase):
    def test_missing_member(self):
        res = run(write("missing", source_body(), variant="renamed"))
        q = op(res, "lift_board")
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertFalse(q["evaluated"])
        r0 = q["reasons"][0]
        self.assertEqual((r0["code"], r0["group"], r0["member"], r0.get("role")),
                         ("group_member_missing", "board", "chip", "moving"))
        self.assertIn("chip_x", json.dumps(r0["candidates"]))
        self.assertNotIn("dependency_missing", codes(q))
        w = op(res, "witness")                                          # P8-E1 item 4: its state removes the group
        self.assertEqual(w["verdict"], "INCONCLUSIVE")
        self.assertFalse(w["evaluated"])
        self.assertEqual((w["reasons"][0]["code"], w["reasons"][0]["state"]), ("group_member_missing", "off"))
        wo = next(o for o in res["procedures"][0]["operations"] if o["id"] == "witness")
        self.assertEqual(wo["prerequisite_status"], "unresolved")
        self.assertEqual(trans(res, "off/board")["credit"], "unresolved")
        g = {x["group"]: x for x in res["groups"]}["board"]
        self.assertEqual((g["status"], g["code"], g["solids"]), ("missing", "group_member_missing", []))
        self.assertEqual(res["procedures"][0]["verdict"], "INCONCLUSIVE")

    def test_ambiguous_member(self):
        res = run(write("ambiguous", source_body(), variant="dup"))
        q = op(res, "lift_board")
        r0 = q["reasons"][0]
        self.assertEqual((r0["code"], r0["member"]), ("group_member_ambiguous", "conn"))
        self.assertEqual(sorted(r0["occurrences"]), ["conn[1]", "conn[2]"])
        self.assertFalse(q["evaluated"])
        self.assertEqual(res["procedures"][0]["verdict"], "INCONCLUSIVE")

    def test_shared_solid(self):
        extra = 'chip2 = { input = "a", select = "chip" }\n'
        p = write("shared", source_body(), members='["hdr_a", "hdr_b", "sub", "chip", "chip2", "conn"]')
        with open(p) as fh:
            t = fh.read().replace("[parts]\n", "[parts]\n" + extra)
        with open(p, "w") as fh:
            fh.write(t)
        res = run(p)
        q = op(res, "lift_board")
        r0 = q["reasons"][0]
        self.assertEqual((r0["code"], r0["member"]), ("group_member_unusable", "chip2"))
        self.assertIn("shares solid @1:chip", r0["message"])


# ---- coverage of the moved set (2.4, P8-E1 items 1, 5) -------------------------------------------------------------

class Coverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        g = ('\n[groups.sub3]\nmembers = ["sub", "chip", "conn"]\n\n[groups.hdrs]\nmembers = ["hdr_a", "hdr_b"]\n'
             '\n[groups.top2]\nmembers = ["chip", "conn"]\n\n[groups.board4]\nmembers = ["hdr_a", "hdr_b", "sub", "chip"]\n')
        body = (SEAT.format(seat="sub_on_hdrs", moving="sub3", base="hdrs", z=8, var="")
                + SEAT.format(seat="board_on_sockets", moving="board", base="sockets", z=6, var="")
                + SEAT.format(seat="board4_on_sockets", moving="board4", base="sockets", z=6, var="") + """
[[state]]
id = "open"
present = "*"

[[state]]
id = "off"
from = "open"
remove = ["board"]
checked_by = { board = "lift_sub3" }

[[state]]
id = "top_off"
from = "open"
remove = ["top2"]
checked_by = { top2 = "lift_board" }

[[state]]
id = "off4"
from = "open"
remove = ["board"]
checked_by = { board = "lift_board4" }

[[procedure]]
id = "service"
""" + LIFT.format(op="lift_sub3", state="open", seat="sub_on_hdrs", to=13.0)
                + LIFT.format(op="lift_board", state="open", seat="board_on_sockets", to=15.0)
                + LIFT.format(op="lift_board4", state="open", seat="board4_on_sockets", to=15.0) + WITNESS
                + WITNESS.replace('id = "witness"', 'id = "witness_top"').replace('state = "off"', 'state = "top_off"')
                + WITNESS.replace('id = "witness"', 'id = "witness4"').replace('state = "off"', 'state = "off4"'))
        cls.res = run(write("coverage", body, extra_groups=g))

    def test_left_behind_incomplete(self):
        q = op(self.res, "lift_sub3")
        self.assertEqual(q["overall"], "PASS", q["reasons"])
        t = trans(self.res, "off/board")
        self.assertEqual(t["credit"], "incomplete")
        self.assertEqual(t["codes"], ["transition_group_incomplete"])
        self.assertEqual(t["left_behind"], [{"alias": "hdr_a", "solid": "@1:hdr_a"},
                                            {"alias": "hdr_b", "solid": "@1:hdr_b"}])
        self.assertEqual(len(t["members"]), 5)
        self.assertTrue(t["checks"]["destination"]["ok"])

    def test_moving_mismatch(self):
        t = trans(self.res, "top_off/top2")
        self.assertIn("transition_moving_mismatch", t["codes"])
        self.assertEqual(t["credit"], "incomplete")
        self.assertEqual([m["alias"] for m in t["members"]], ["chip", "conn"])

    def test_omitted_member_met(self):
        q = op(self.res, "lift_board4")
        r = q["result"]
        self.assertEqual(r["verdict"], "FAIL")
        ff = r["first_failure"]
        self.assertEqual((ff["t_mm"], ff["member"], ff["pair"][1]), (0.0, "sub", "@1:conn"))
        self.assertIn({"member": "sub", "solid": "@1:sub", "other": "@1:conn", "distance_mm": 0.0},
                      r["group"]["start_contacts"])
        t = trans(self.res, "off4/board")
        self.assertEqual(t["credit"], "failed")
        self.assertEqual(t["codes"][:2], ["transition_segment_failed", "transition_group_incomplete"])
        self.assertEqual(t["left_behind"], [{"alias": "conn", "solid": "@1:conn"}])


# ---- setup errors ----------------------------------------------------------------------------------------------------

BASE = HEAD + """
[[state]]
id = "open"
present = "*"

[[procedure]]
id = "service"
"""


def base_text(extra_parts="", members=BOARD, extra=""):
    t = BASE.format(name="setup", step="{step}", parts=PARTS + "\n" + extra_parts, members=members, gbasis="b")
    return t + extra


class SetupErrors(unittest.TestCase):
    def check(self, text, code, variant="intended"):
        got, msg = setup_code(text, variant)
        self.assertEqual(got, code, msg)
        return msg

    def test_group_unsupported_roles(self):
        clear = '\n[[procedure.operation]]\nid = "c"\nstate = "open"\nkind = "clearance"\nparts = "{p}"\nagainst = {a}\nmin_clearance_mm = 0.2\n'
        self.check(base_text(extra=clear.format(p="board", a='["post"]')), "group_unsupported")
        self.check(base_text(extra=clear.format(p="post", a='["board"]')), "group_unsupported")
        stop = MOVE.format(op="m", state="open", moving="post") + 'stop = "board"\n'
        self.check(base_text(extra=stop), "group_unsupported")
        datum = '\n[datums.d]\nkind = "plane"\npart = "board"\nnormal = [0, 0, 1]\nnear_mm = [0, 0, 9]\n'
        self.check(base_text(extra=datum + MOVE.format(op="m", state="open", moving="post")), "group_unsupported")
        tol = '\n[[tolerance]]\nid = "t"\nkind = "placement"\nparts = ["board"]\nx_mm = 0.1\n'
        self.check(base_text(extra=tol + MOVE.format(op="m", state="open", moving="post")), "group_unsupported")
        pres = base_text().replace('present = "*"', 'present = ["board", "post"]') + MOVE.format(
            op="m", state="open", moving="post")
        self.check(pres, "group_unsupported")

    def test_group_declaration_errors(self):
        self.check(base_text(members='["sub"]', extra=MOVE.format(op="m", state="open", moving="board")), "bad_range")
        self.check(base_text(members='["sub", "sub"]', extra=MOVE.format(op="m", state="open", moving="board")),
                   "bad_range")
        self.check(base_text(members='["sub", "nope"]', extra=MOVE.format(op="m", state="open", moving="board")),
                   "unknown_part")
        many = 'both = { input = "a", select = ["sub", "chip"], many = true }\n'
        self.check(base_text(extra_parts=many, members='["both", "conn"]',
                             extra=MOVE.format(op="m", state="open", moving="board")), "group_member_many")
        dup = base_text(extra=MOVE.format(op="m", state="open", moving="board")).replace("[groups.board]",
                                                                                        "[groups.sub]")
        self.check(dup, "duplicate_id")
        self.check(base_text(extra=MOVE.format(op="m", state="open", moving="board").replace(
            'obstacles = "*"', 'obstacles = ["sub", "post"]')), "bad_range")
        seat = SEAT.format(seat="s", moving="board", base="sub", z=6, var="")
        self.check(base_text(extra=seat + MOVE.format(op="m", state="open", moving="board")), "bad_range")

    def test_state_rules(self):
        t = base_text(extra="""
[[state]]
id = "a"
from = "open"
remove = ["sub"]
assumed = { sub = "r" }

[[state]]
id = "b"
from = "a"
remove = ["board"]
assumed = { board = "r" }
""" + MOVE.format(op="m", state="b", moving="post"))
        self.check(t, "transition_unaccounted")
        t2 = base_text(extra="""
[[state]]
id = "a"
from = "open"
remove = ["board"]
assumed = { board = "r" }
""" + MOVE.format(op="m", state="a", moving="sub"))
        self.check(t2, "part_not_in_state")

    def test_single_part_keeps_the_setup_error(self):
        t = base_text(extra="""
[[state]]
id = "a"
from = "open"
remove = ["post"]
checked_by = { post = "m" }
""" + MOVE.format(op="m", state="open", moving="carrier") + MOVE.format(op="w", state="a", moving="sub"))
        res = run_project(load_project(self._write(t)), progress=quiet)
        self.assertEqual(res["reasons"][0]["code"], "transition_unaccounted")
        self.assertIn("checked_by_invalid", res["reasons"][0]["message"])

    def _write(self, text):
        p = os.path.join(_DIR, "single.toml")
        with open(p, "w") as fh:
            fh.write(text.replace("{step}", rig()))
        return p


# ---- group + variation; semantic hashing ------------------------------------------------------------------------

class VariationAndHash(unittest.TestCase):
    def test_variation_unsupported(self):
        var = ('\n[seats.board_on_sockets.variation]\nstart = "seated"\nshared_mm = [-0.1, 0.1]\nseated_gap_mm = 0.05\n'
               'source = "test_value"\nbasis = "declared test values"\n')
        res = run(write("variation", source_body(var=var)))
        q = op(res, "lift_board")
        r = q["result"]
        self.assertEqual(q["verdict"], "INCONCLUSIVE")
        self.assertEqual(codes(q)[0], "variation_unsupported")
        self.assertIsNone(r["first_failure"])
        self.assertEqual(q["witnesses"], [])
        self.assertEqual([r[k]["status"] for k in ("seated", "near_seat", "clear_segment")], ["not_run"] * 3)
        self.assertEqual(r["others"], [])
        self.assertEqual(r["seat"]["allowance"], "granted")
        self.assertEqual(len(r["group"]["moving"]["members"]), 5)
        self.assertNotEqual(res["procedures"][0]["verdict"], "PASS")

    def _sem(self, name, **kw):
        res = run(write(name, source_body(), **kw))
        return op(res, "lift_board")["semantic_sha256"], res

    def test_semantic_hash(self):
        a, ra = self._sem("hash_a")
        b, _ = self._sem("hash_b", gbasis="another basis text")
        c, _ = self._sem("hash_c", members='["hdr_b", "hdr_a", "sub", "chip", "conn"]')
        self.assertEqual(a, b)              # basis is not hashed
        self.assertNotEqual(a, c)           # member order is
        sem = op(ra, "lift_board")["semantic"]["definition"]
        mv = sem["context"]["operation"]["seat"]["moving"]
        self.assertEqual([m["select"] for m in mv["members"]], [[x] for x in ("hdr_a", "hdr_b", "sub", "chip", "conn")])
        self.assertEqual(sem["roles"]["moving"][0], mv)


# ---- more mechanics: shared solids across aliases, pin, origin_mm ------------------------------------------------

class Mechanics(unittest.TestCase):
    def test_shared_solid_between_roles(self):
        # chip2 selects the solid of member chip; the alias-level check cannot see it, the compile-time check does
        body = (SEAT.format(seat="board_on_sockets", moving="board", base="sockets", z=6, var="") + states()
                + LIFT.format(op="lift_board", state="open", seat="board_on_sockets", to=15.0).replace(
                    'obstacles = "*"', 'obstacles = ["chip2", "post"]') + WITNESS)
        p = write("shared_roles", body)
        with open(p) as fh:
            t = fh.read().replace("[parts]\n", '[parts]\nchip2 = { input = "a", select = "chip" }\n')
        with open(p, "w") as fh:
            fh.write(t)
        res = run(p)
        self.assertEqual(res["reasons"][0]["code"], "bad_range", res["reasons"])
        self.assertIn("share solid(s) @1:chip", res["reasons"][0]["message"])

    def test_pin_pins_members_not_groups(self):
        from motioncheck import project as P
        import contextlib
        import io
        p = write("pin", source_body())
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = P.main(["pin", p])
        self.assertEqual(code, 0)
        with open(p[:-5] + ".lock.json") as fh:
            lock = json.load(fh)
        self.assertIn("conn", lock["parts"])
        self.assertNotIn("board", lock["parts"])
        self.assertNotIn("sockets", lock["parts"])
        self.assertIn("service/lift_board", lock["bindings"])
        res = run(p)                                    # with the lock: same verdict, binding confirmed
        q = op(res, "lift_board")
        self.assertEqual(q["overall"], "PASS", q["reasons"])
        os.remove(p[:-5] + ".lock.json")

    def test_move_with_origin(self):
        mv = MOVE.format(op="move_board", state="open", moving="board").replace(
            "from_mm = 0.5\nto_mm = 15.0", "from_mm = 0.0\nto_mm = 14.5\norigin_mm = [0, 0, 0.5]")
        body = (SEAT.format(seat="board_on_sockets", moving="board", base="sockets", z=6, var="") + states()
                + LIFT.format(op="lift_board", state="open", seat="board_on_sockets", to=15.0) + mv + WITNESS)
        res = run(write("origin", body, variant="blocked"))
        q = op(res, "move_board")
        fv = q["result"]["first_violation"]
        self.assertEqual((fv["moving"], fv["member"]), ("conn", "conn"))
        self.assertAlmostEqual(fv["stroke_mm"], 0.305, delta=0.003)
        rep = replay.replay(res, base_dir=_DIR)
        self.assertEqual(rep["summary"]["disagree"], 0, [w for w in rep["witnesses"] if w["status"] != "agree"])


if __name__ == "__main__":
    unittest.main()
