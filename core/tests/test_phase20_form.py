"""Review 0.1.4 rc2, C2: plain replay agreed with a record whose rows were not those that the checker writes: an alias in place of a solid's name,
a row that is null, a requirement beside the pair that is not the one of the check, a library without a name.

Now the record is held to its form, and to this problem. The scene has every kind of record in it: two STEP files with quotes in their names, a
group, an ignored solid, a component with two solids, contact, an overlap, pruned pairs, curved parts, PASS, FAIL and UNDECIDED. One place at a time is
damaged (gone, null, doubled, renamed, of another kind, another number or text). Plain replay may agree only when the place is one of
NOT_JUDGED, a list written by hand, which docs/DATA_MODEL.md repeats; and from a damaged table of results `check` makes no PASS.

Expected answers: 1 or a refusal for every damage outside of NOT_JUDGED, 0 for the clean record; distances from the boxes of the scene.
Run with the qualified interpreter (development mode, as tests/test_core.py)."""
from __future__ import annotations

import copy
import json
import os
import random
import re
import shutil
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_phase18_replay as R  # noqa: E402

PARTS = {"car": "a", "arm": "a", "pin": "a", "far": "a", "two": "a", "stop": "b", "post": "b", "touch": "b", "inside": "b", "gate": "b"}


def scene(d):
    """Cubes of 1 mm (and a pin of radius 0.5) at the places given; the car stands at 0. Gaps: car to stop 0.7123588 along x, pin to post 0.7, car to far 59,
    arm to touch 0, car in inside 0.6 mm deep, two to gate 0.9 (the first of its two solids, which is named). The solid of the part stop is called wall."""
    import build123d as bd
    pin = bd.Solid(bd.Solid.make_cylinder(0.5, 1).moved(bd.Location((0.5, 0.5, 3.0))).wrapped)
    pin.label = "pin"
    two = bd.Compound([R.box(0.0, 8.0), R.box(9.0, 8.0)])
    two.label = "two"
    a = [R.box(label="car"), R.box(0, 5, label="arm"), pin, R.box(0, 0, 60, label="far"), R.box(40, 40, 40, label="spare"), two]
    b = [R.box(1.7123588, label="wall"), R.box(1.7, 0, 3.0, label="post"), R.box(1.0, 5.0, label="touch"), R.box(0.4, 0.4, 0.4, label="inside"), R.box(1.9, 8.0, label="gate")]
    t = ['schema = "motioncheck.core/1"', "[project]", 'name = "a \\"quoted\\" name /mccore-x/y"', 'units = "mm"', "[inputs.a]", "file = 'a \"1\".step'",
         f'sha256 = "{R.step(d / chr(97), a)}"', "[inputs.b]", 'file = "b.step"', f'sha256 = "{R.step(d / "b.step", b)}"']
    (d / "a").rename(d / 'a "1".step')
    for p, i in PARTS.items():
        t += [f"[parts.{p}]", f'input = "{i}"', f'select = "{dict(stop="wall").get(p, p)}"', 'confirmed_by = "test"']
    t += ["[groups.sled]", 'members = ["car", "arm"]', 'confirmed_by = "test"', "[ignore]", '"spare" = "a spare"', '"two#1" = "a second one"']

    def gap(n, a, b, F=0.5):
        return ["[[clearance]]", f'id = "{n}"', f"parts = {json.dumps(a)}", f"against = {json.dumps(b)}", f"min_clearance_mm = {F}", "band_mm = 0.005", 'basis = "a \\"note\\""']

    def go(n, mover, u, lo, hi, obstacles):
        used = {"car", "arm"} if mover == "sled" else {mover}
        return [R.move(n, mover, u, lo, hi, "X", excluded=[p for p in PARTS if p not in used and p not in obstacles]).replace('["X"]', json.dumps(obstacles))]
    t += gap("clear", ["car", "pin"], ["stop", "post", "far"]) + gap("bad", ["arm", "car"], ["touch", "inside"]) + gap("band", ["car"], ["stop"], 0.71)
    t += gap("pair", ["two"], ["gate"]) + go("pass", "car", [0, 0, 1], 0.0, 0.5, ["stop", "far"]) + go("hit", "sled", [1, 0, 0], 0.0, 2.5, ["stop", "touch"])
    t += go("round", "pin", [0, 1, 0], -0.25, 0.25, ["post"]) + go("near", "car", [1, 0, 0], 0.0, 0.5123588, ["stop"]) + go("twice", "two", [0, 1, 0], 0.0, 0.5, ["gate"])
    (d / "scene.toml").write_text("\n".join(t) + "\n")
    return d / "scene.toml"


EXPECTED = {"clear": ("PASS", 0.7), "bad": ("FAIL", 0.0), "band": ("UNDECIDED", 0.7123588), "pair": ("UNDECIDED", 0.9), "pass": ("PASS", 0.7123588),
            "hit": ("FAIL", 0.0), "round": ("PASS", 0.7), "near": ("UNDECIDED", 0.2), "twice": ("UNDECIDED", 0.9)}


class Clean20(unittest.TestCase):
    """Whatever the checker's own search writes is in form. Its code runs on made-up gap functions, which change by at most 1 mm per mm of the way, with lines
    that lie on a distance, or half a rounding step beside it, strokes down to 1e-7 mm, overlaps, failed volumes and failed distances. (No CAD: each
    distance is that of the function.)"""

    @classmethod
    def setUpClass(cls):
        R.install()

    @staticmethod
    def gaps(rnd):
        kind, c, w, m = rnd.randrange(4), rnd.uniform(-3, 3), rnd.uniform(0, 2), rnd.choice([1.0, 1.0, 0.6, 0.05])
        if kind == 0:
            return lambda s: w
        if kind == 1:
            return lambda s: max(0.0, m * abs(s - c) - w)                                            # through an obstacle
        if kind == 2:
            return lambda s: (w * w + (m * (s - c)) ** 2) ** 0.5                                     # past it
        return lambda s: max(0.0, w - m * (s - c))                                                   # up to it

    def test_moves(self):
        from motioncheck import check, engine as search, errors, rules
        from mccore import engine, form
        rnd, seen = random.Random(2026), Counter()
        for n in range(700):
            lo = rnd.choice([0.0, round(rnd.uniform(-3, 3), 7), -0.3000000006])
            hi = lo + rnd.choice([1e-7, 3e-7, 0.0013, 0.4, 1.0, 2.7, 6.0])
            u = rnd.choice([(1.0, 0.0, 0.0), (0.6, 0.8, 0.0), (0.0, -1.0, 0.0), (0.7071067811865476, 0.0, -0.7071067811865475)])
            movers, others = ("m1", "m2")[:rnd.randint(1, 2)], ("o1", "o2")[:rnd.randint(1, 2)]
            fs = {(a, b): self.gaps(rnd) for a in movers for b in others}
            at = next(iter(fs.values()))(rnd.choice([lo, hi, (lo + hi) / 2]))
            band = rnd.choice([0.005, 0.02])
            wide = engine.sweep_band(band)
            F = max(1e-3, rnd.choice([at + wide, at - wide, at, 0.5]) + rnd.choice([0.0, 5e-7, -5e-7, 1e-6, -1e-9]))
            F = rnd.choice([F, round(F, 6)])
            fails, broken = rnd.random() < 0.1, rnd.random() < 0.1                                    # a volume, a distance that the kernel does not give
            c = SimpleNamespace(id="go", direction=u, from_mm=lo, to_mm=hi, min_clearance_mm=F, band_mm=band, basis="a note", moving="m")
            st = search.Settings(min_clearance=F, band=wide)
            end, pairs = lo + (hi - lo), []

            class Pair(search.PairSearch):
                gap = None

                def prepare(self, never_prune=False):
                    self.res.faces_used = ("6/6", "6/6")
                    least = min(self.gap(lo + (end - lo) * k / 64) for k in range(65)) - 0.05                    # noqa: B023
                    if least > self.R:
                        self.res.pruned_bound = round(least, 4)
                    return least <= self.R

                def evaluate(self, s, probe=False):
                    self.res.evals += 1
                    if broken and self.res.evals == 7:                                               # noqa: B023
                        raise errors.EvaluationError("distance query failed", pair=(self.m_name, self.o_name), s=s)
                    d = self.gap(s)
                    x = search.Sample(s=s, d=0.0 if d <= self.st.contact_tol else d, p_moving=(s, 0.0, 0.0), p_obstacle=(s, d, 0.0))
                    if x.d == 0.0:
                        x.overlap = None if fails else max(0.0, 1.7 - abs(s)) * rnd.choice([1.0, 1e-4, 5.88e-4])        # noqa: B023
                        x.overlap_failed = x.overlap is None
                    return x
            for (a, b), f in fs.items():
                p = Pair((a, None), (b, None), motion_way(c), lo, end, F, st)
                p.gap = f
                pairs.append(p.run())
                pairs[-1].bbox_moving = pairs[-1].bbox_obstacle = [0.0] * 6
            rule = rules.Rule(path="p", sha256="0", name="p: core/go", assembly=["a"], moving=["m"], direction=motion_way(c), travel=hi - lo, start=lo, min_clearance=F,
                              obstacles=["o"], exclude=[], band=wide, basis="a note")
            who = {"moving": [{"path": a} for a in movers], "stops": [], "obstacles": len(others), "excluded": 0, "note": "n"}
            res = check._result(rule, SimpleNamespace(source="a", sha256="0", root_label="r", load_check={"ok": True}, leaves=[]), st, pairs, lo, end, 0.1, who)
            res.update(mode="general", start_pose={"inside_bounding_boxes_of": []})
            for x in (res, json.loads(json.dumps(res))):                                              # as it is, and as it is read back
                self.assertEqual(form.move_result(c, x, list(fs)), [], (n, lo, hi, F, band))
            seen.update(p.status for p in pairs)
            seen.update(r["code"] for p in pairs for r in p.reasons)
            seen["pruned"] += sum(p.pruned_bound is not None for p in pairs)
            seen["overlap"] += any(v["kind"] == "interference" for p in pairs for v in p.contact_runs)
        for what in ("PASS", "FAIL", "INCONCLUSIVE", "interference", "below_minimum", "near_threshold", "coverage_gap", "overlap_unknown", "evaluation_failure", "pruned"):
            self.assertGreater(seen[what], 5, (what, seen))

    def test_static_pairs(self):
        from motioncheck import engine as search, project
        from mccore import form
        rnd, seen, names = random.Random(7), Counter(), ("bbox", "_a_vertex", "_box_gap", "_common_volume", "_distance", "_inside")
        import motioncheck.step_loader as L
        keep = {n: getattr(L if n == "bbox" else search, n) for n in names}
        try:
            L.bbox = lambda _x: None
            for n in range(3000):
                band, d = rnd.choice([0.005, 0.02]), rnd.choice([0.0, 5e-5, 1e-4, 1.01e-4, rnd.uniform(0, 1.2), 0.5])
                F = max(1e-4, d + rnd.choice([0.0, band, -band, 0.3, -0.3]) + rnd.choice([0.0, 5e-7, -5e-7, 4e-10]))
                v = rnd.choice([None, 0.0, 0.001, 0.0010004, 0.0009996, 2.0])
                gap = rnd.choice([0.0, F + band + 1.0, F + band + 1.0 + 1e-9, F + 3.0])
                inside, lost = rnd.random() < 0.2, rnd.random() < 0.1
                search._box_gap, search._a_vertex, search._common_volume = lambda a, b, g=gap: g, lambda _x: None, lambda a, b, v=v: v
                search._distance, search._inside = lambda a, b, r=None if lost else (d, (0.0, 1.0, 2.0), (3.0, 4.0, 5.0)): r, lambda p, s, x=inside: x
                c = SimpleNamespace(min_clearance_mm=F, band_mm=band, basis="b", parts=("a",), against=("b", "c"))
                a, *others = (SimpleNamespace(slot=1, path=x, shape=None, node_path=x) for x in "abc")
                pairs = [project._static_pair(a, b, F, band, search.Settings(min_clearance=F, band=band)) for b in others]
                res = project._static_result(SimpleNamespace(values={"basis": "b"}), pairs, F, band)
                self.assertEqual(form.static_result(c, json.loads(json.dumps(res)), [("@1:a", "@1:b"), ("@1:a", "@1:c")]), [], (n, d, F, band, v, gap, inside))
                seen.update([pairs[0].status, *(r["code"] for r in pairs[0].reasons), "pruned" if pairs[0].pruned_bound else "measured"])
        finally:
            for n, f in keep.items():
                setattr(L if n == "bbox" else search, n, f)
        for what in ("PASS", "FAIL", "INCONCLUSIVE", "interference", "below_minimum", "near_threshold", "overlap_unknown", "evaluation_failure", "pruned"):
            self.assertGreater(seen[what], 5, (what, seen))


class Odd20(unittest.TestCase):
    """Clean results of rare kinds agree in plain replay. The checker finds nothing under the name of a later solid (two#1), so its record lacks that solid, or is
    none; and solids of two files may have one name. The car stands at 0; the gap to a cube at x is x - 1."""

    @classmethod
    def setUpClass(cls):
        cls.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="mccore-p20o-")))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        cls.build = R.install()

    def run_it(self, name, files, parts, checks, groups="", ignore=()):
        """({check: decision}, the exit of plain replay, what it notes) of a scene."""
        import build123d as bd
        from mccore import engine, replay, schema
        t = 'schema = "motioncheck.core/1"\n[project]\nname = "p"\nunits = "mm"\n'
        for role, solids in files.items():
            made = []
            for label, *boxes in solids:
                s = R.box(*boxes[0], label=label) if len(boxes) == 1 else bd.Compound([R.box(*b) for b in boxes])
                s.label = label
                made.append(s)
            t += f'[inputs.{role}]\nfile = "{name}_{role}.step"\nsha256 = "{R.step(self.d / f"{name}_{role}.step", made)}"\n'
        for alias, (role, solid) in parts.items():
            t += f'[parts.{alias}]\ninput = "{role}"\nselect = "{solid}"\nconfirmed_by = "test"\n'
        p = self.d / f"{name}.toml"
        p.write_text(t + groups + "[ignore]\n" * bool(ignore) + "".join(f'"{i}" = "a test"\n' for i in ignore) + checks)
        r = engine.evaluate(schema.parse(str(p)), build=self.build)
        f = self.d / f"{name}.json"
        f.write_text(json.dumps(r))
        again = replay.replay(str(f), self.build)
        return {c["id"]: c["decision"] for c in r["checks"]}, again["exit"], json.dumps([again.get("problems"), again.get("notes")])

    @staticmethod
    def checks(against):
        return ('[[clearance]]\nid = "gap"\nparts = ["car"]\n' f"against = {json.dumps(against)}\n" 'min_clearance_mm = 0.5\nband_mm = 0.005\nbasis = "test"\n' +
                R.move("go", "car", [0, 1, 0], 0, 0.5, "X").replace('["X"]', json.dumps(against)))

    def test_partly_found(self):
        car, wall, two = ("car", (0,)), ("wall", (0, 1.2)), ("two", (3.1,), (5.0,))
        parts = {"car": ("a", "car"), "wall": ("a", "wall"), "late": ("a", "two#1")}
        got, code, said = self.run_it("wall", {"a": [car, wall, two]}, parts, self.checks(["wall", "late"]), ignore=["two"])
        self.assertEqual((got, code), ({"gap": "FAIL", "go": "FAIL"}, 0), said)                       # 0.2 mm to the wall
        self.assertIn("leaves out a solid that is not the first of its component", said)
        for c in json.loads((self.d / "wall.json").read_text())["checks"]:                            # and the result itself names the solid (review rc3, C15)
            self.assertIn("finds no solid two#1 (part late). Its own verdict, FAIL (", c["checker_note"])
            self.assertTrue(c["checker_note"].endswith("The FAIL rests on the core's own measurement alone"), c["checker_note"])
        for name, x, want in (("near", 1.1, "FAIL"), ("far", 3.1, "UNDECIDED")):                    # both solids of the component are named
            got, code, said = self.run_it(name, {"a": [car, ("two", (x,), (6.0,))]}, {"car": ("a", "car"), "one": ("a", "two"), "late": ("a", "two#1")}, self.checks(["one", "late"]))
            self.assertEqual((got, code), ({"gap": want, "go": want}, 0), said)

    def test_a_group_that_the_checker_does_not_find(self):
        got, code, said = self.run_it("group", {"a": [("car", (0,)), ("two", (0, 3), (0, 5)), ("stop", (4,))]}, {"car": ("a", "car"), "late": ("a", "two#1"), "stop": ("a", "stop")},
                                      R.move("go", "sled", [1, 0, 0], 0, 0.5, "stop"), groups='[groups.sled]\nmembers = ["car", "late"]\nconfirmed_by = "test"\n', ignore=["two"])
        self.assertEqual((got, code), ({"go": "UNDECIDED"}, 0), said)                                # 2.5 mm, and no record of the checker
        self.assertIn("go: the checker has no record of this check: the checker knows a component by its name alone, and finds no solid two#1 (part late). Its own "
                      "verdict, INCONCLUSIVE (group_member_missing), is not used", said)
        got, code, said = self.run_it("first", {"a": [("car", (0,)), ("two", (0, 3), (0, 5)), ("stop", (4,))]}, {"car": ("a", "car"), "early": ("a", "two"), "stop": ("a", "stop")},
                                      R.move("go", "sled", [1, 0, 0], 0, 0.5, "stop"), groups='[groups.sled]\nmembers = ["car", "early"]\nconfirmed_by = "test"\n', ignore=["two#1"])
        self.assertEqual((got, code), ({"go": "UNDECIDED"}, 0), said)                                # the same with the first solid: a record with two#1 in it
        for name in ("group", "first"):
            c, = json.loads((self.d / f"{name}.json").read_text())["checks"]
            self.assertTrue(c["action"].startswith("export the bodies of the component two as components of their own, or join them to one solid"), c["action"])
            self.assertNotIn("report the input", c["action"])

    def test_one_name_in_two_files(self):
        """Both posts are called post; one is ruled out by its boxes, the other is measured."""
        got, code, said = self.run_it("names", {"a": [("car", (0,)), ("post", (3,))], "b": [("post", (0, 0, 50))]},
                                      {"car": ("a", "car"), "far": ("b", "post"), "near": ("a", "post")}, self.checks(["far", "near"]))
        self.assertEqual((got, code), ({"gap": "PASS", "go": "PASS"}, 0), said)                      # 2 mm, and 49
        got, code, said = self.run_it("hits", {"a": [("car", (0,)), ("post", (3,))], "b": [("post", (1.1,))]},      # the one that is too close is in the second
                                      {"car": ("a", "car"), "far": ("a", "post"), "near": ("b", "post")}, self.checks(["far", "near"]))
        self.assertEqual((got, code), ({"gap": "FAIL", "go": "FAIL"}, 0), said)


def motion_way(c):
    from mccore import motion
    return motion.checker_direction(c.direction)


# ------------------------------------------------------------------------------------------------------------------ one damage
def nodes(x, path=()):
    """(path, value) of every entry of every table and list."""
    for k, v in list(x.items()) if isinstance(x, dict) else list(enumerate(x)) if isinstance(x, list) else ():
        yield (*path, k), v
        yield from nodes(v, (*path, k))


def general(path):
    """The kind of a place: any index is [], and a name that the scene gives is NAME."""
    out = "".join("[]" if isinstance(k, int) else f".{k}" for k in path).lstrip(".")
    out = re.sub(r"^(runtime\.native_(?:loaded|pinned))\..*?(\.file|\.sha256)?$", r"\1.NAME\2", out)
    return re.sub(r"(definition\.parts|checker\.exact|per_check|profile_mm|excluded)\.[^.\[]+", r"\1.NAME", out)


OP = r"checker\.result\.procedures\[\]\.operations\[\]"
REQ = rf"(?:checker\.result\.requirements\[\]|{OP}\.requirement)"
PAIR = rf"{OP}\.requirement\.result\.pairs\[\]"
#: {what: the places}: what plain replay does not judge, on purpose. In docs/DATA_MODEL.md, section 3, each has a line of the same name.
NOT_JUDGED = {
    "texts": [r"checker\.result\.project\.name", rf"(?:checker\.result|checker\.result\.procedures\[\]|{REQ}|{REQ}\.result)\.summary(?!.*requirement_mm$)(?:\..*)?",
              r"checker\.result\.procedures\[\]\.(?:basis|assumptions.*)", rf"{OP}\.(?:not_claimed.*|frame\.(?:frame|origin_note))", rf"{REQ}\.items\[\]\.(?:label|correction)",
              rf"{OP}\.requirement\.result\.(?:stroke\.note|selection\.note|coverage\.(?:distance|not_computed)|closest_approach\.value_kind|first_violation\.travel_bracket_note|rule\.name)",
              rf"{PAIR}\.(?:dimension(?!\.requirement_mm$)(?:\..*)?|coverage\.faces_used_moving_obstacle\[\]|violations\[\]\.witness\.note)", r"checker\.result\.(?:parts|groups)\[\]\.(?:message|next_step)",
              r"checker\.result\.procedures\[\]\.first_(?:blocked|unresolved)\.(?:aspect|source|margin_note)"],
    "drawings": [rf"{REQ}\.sections(?!\[\]\.(?:item|requirement_mm)$)(?:\[\].*)?"],
    "places": [rf"{REQ}\.items\[\]\.where(?:\..*)?", r"checker\.result\.procedures\[\]\.first_(?:blocked|unresolved)\.(?:pose|where|pair|margin_mm)(?:[.\[].*)?",
               r"checker\.result\.requirements\[\]\.result\.pairs\[\]\.point_[ab](?:\[\])?", rf"{PAIR}\.(?:closest|violations\[\]\.witness)\.(?:point_on_moving|point_on_obstacle)(?:\[\])?",
               rf"{OP}\.requirement\.result\.group\.(?:internal_contacts|start_contacts)(?:\[\].*)?"],
    "poses": [rf"{PAIR}\.profile\[\]\[\]"],
    "boxes": [rf"{PAIR}\.bbox_(?:moving|obstacle)(?:\[\])?", r"checker\.result\.parts\[\]\.(?:fingerprint|candidates)(?:[.\[].*)?", r"checker\.result\.parts\[\]\.nodes\[\](?:\.(?:selector|label|path))?"],
    "libraries": [r"runtime\.native_loaded\.NAME(?:\.sha256|\.file)?", r"runtime\.observed\.python", rf"{OP}\.requirement\.result\.tool\.python", r"runtime\.preflight\.(?:checks|max_abs_error_mm)"],
    "times": [r"(?:.*\.)?(?:seconds|probe_seconds)", r"created_at", r"nonce"]}


def not_judged(place):
    return next((what for what, some in NOT_JUDGED.items() if any(re.fullmatch(p, place) for p in some)), None)


def ways(x, k):
    """[(what, do, undo)]: the damages of one entry of a table or a list."""
    v = x[k]

    def put(new):
        return (lambda: x.__setitem__(k, new)), (lambda: x.__setitem__(k, v))
    out = [("null", *put(None))] if v is not None else [("something", *put(0.5)), ("other", *put("x"))]
    if isinstance(v, bool):
        out += [("other", *put(not v)), ("kind", *put(int(v)))]
    elif isinstance(v, (int, float)):
        out += [("other", *put(v + 1 if isinstance(v, int) else v + 0.25)), ("near", *put(float(v) * (1 + 1e-7) + 3e-6)), ("kind", *put(str(v)))]
    elif isinstance(v, str):
        out += [("other", *put(v + "x")), ("kind", *put(1.5))]
    elif isinstance(v, list):
        out += [("null row", lambda: v.append(None), v.pop), ("kind", *put({}))] + ([("twice", lambda: v.append(copy.deepcopy(v[-1])), v.pop), ("empty", *put([]))] if v else [])
    elif isinstance(v, dict):
        out += [("more", lambda: v.__setitem__("another", 1), lambda: v.pop("another")), ("kind", *put([]))]
    if isinstance(x, dict):
        order = list(x.items())

        def back():
            x.clear()
            x.update(order)
        out += [("gone", lambda: x.pop(k), back), ("renamed", lambda: x.__setitem__(f"{k}2", x.pop(k)), back)]
    else:
        out += [("gone", lambda: x.pop(k), lambda: x.insert(k, v))]
    return out


class Damaged20(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="mccore-p20f-")))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        cls.build = R.install()
        from mccore import engine, schema
        cls.toml = scene(cls.d)
        cls.core = schema.parse(str(cls.toml))
        cls.rec = json.loads(json.dumps(engine.evaluate(cls.core, build=cls.build)))
        cls.keep_the_geometry()
        roles = [i.role for i in cls.core.inputs]
        asm, others = engine.read_inputs(cls.core, {i.role: i.file for i in cls.core.inputs}, roles)
        chosen = engine.resolve(cls.core, engine.inventory(asm), roles, others)[0]
        probes = {k: v for k, v in cls.rec["checker"]["exact"].items() if v.get("kind") == "move_probe"}
        cls.loaded = chosen, asm, engine.alias_map(cls.core, chosen, roles), probes

    @classmethod
    def keep_the_geometry(cls):
        """What replay loads and measures again depends on the files and on what is asked, not on the damage: kept, so that many can be tried."""
        import motioncheck.replay as W
        from mccore import engine, motion, runtime
        kept = {}

        def keep(where, name, key, fresh=False):
            f = getattr(where, name)

            def g(*a, **k):
                q = name, key(*a, **k)
                if q not in kept:
                    kept[q] = f(*a, **k)
                return copy.deepcopy(kept[q]) if fresh else kept[q]
            setattr(where, name, g)
            cls.addClassCleanup(setattr, where, name, f)
        canon = lambda x: json.dumps(x, sort_keys=True, default=str)  # noqa: E731
        keep(runtime, "qualify", lambda **_k: 0, True)
        keep(engine, "read_inputs", lambda core, *_a: core.sha256)
        keep(engine, "inventory", lambda asm: id(asm), True)
        keep(engine, "exact_static", lambda core, *_a: core.sha256, True)
        keep(motion, "probe_move", lambda c, m, o, res, line, **k: (c.id, canon(res), canon(k["record"].problems)), True)
        keep(W, "replay", lambda q, **_k: engine.witness_digest(q), True)

    def exits(self, rec):
        from mccore import replay
        from mccore.errors import InputRefused
        p = self.d / "damaged.json"
        p.write_text(json.dumps(rec))
        try:
            return replay.replay(str(p), self.build)["exit"]
        except InputRefused:
            return 2

    def test_the_scene(self):
        self.assertEqual({c["id"]: c["decision"] for c in self.rec["checks"]}, {k: v[0] for k, v in EXPECTED.items()})
        for c in self.rec["checks"]:
            self.assertAlmostEqual(c["measured_mm"], EXPECTED[c["id"]][1], places=9)
        p = self.d / "clean.json"
        p.write_text(json.dumps(self.rec))
        for more in ((), ("--recheck",)):                                        # through the command line, with nothing kept
            r = R.Records18.cli("replay", p, *more)
            self.assertEqual(r.returncode, 0, r.stdout[-900:] + r.stderr[-300:])

    def test_the_counterexamples_of_the_review(self):
        """In a static check and in a move: an alias for a solid, another solid, a null row, a row twice, a missing one, another requirement in a row, a second
        requirement or operation of the same name before or after the first, a library without a name. Then two that a reader could take for harmless."""
        def static(j):
            return next(q for q in j["checker"]["result"]["requirements"] if q["id"] == "clear")

        def move(j):
            return next(o for o in j["checker"]["result"]["procedures"][0]["operations"] if o["id"] == "pass")

        def rows(j, which):
            return (static(j) if which is static else move(j)["requirement"])["result"]["pairs"]
        cases = {"a library without a name": lambda j: j["runtime"]["native_loaded"].__setitem__("madeup", {"file": "", "sha256": None}),
                 "a pinned library with another digest": lambda j: j["runtime"]["native_loaded"]["OCP.OCP"].__setitem__("sha256", "0" * 64),
                 "a requirement more, before": lambda j: j["checker"]["result"]["requirements"].insert(0, copy.deepcopy(static(j))),
                 "a requirement more, after": lambda j: j["checker"]["result"]["requirements"].append(copy.deepcopy(static(j))),
                 "an operation more, before": lambda j: j["checker"]["result"]["procedures"][0]["operations"].insert(0, copy.deepcopy(move(j))),
                 "a procedure more": lambda j: j["checker"]["result"]["procedures"].append(copy.deepcopy(j["checker"]["result"]["procedures"][0])),
                 "a move of another requirement": lambda j: move(j)["condition"].__setitem__("min_clearance_mm", 0.1),
                 "a move the other way": lambda j: move(j)["path"].__setitem__("direction", [0.0, 0.0, -1.0]),
                 "another word at the end": lambda j: j["checker"]["result"]["verdict"].__setitem__("overall", "PASS")}
        def in_rows(a, b, slot):
            return {"alias": lambda r: r[0].__setitem__(b, "stop"), "another solid": lambda r: r[0].__setitem__(b, slot + "post"),
                    "no slot, or one too much": lambda r: r[0].__setitem__(a, "car" if slot else "@1:car"), "null row": lambda r: r.append(None),
                    "null row first": lambda r: r.insert(0, None), "a text for a row": lambda r: r.append("x"), "a row twice": lambda r: r.append(copy.deepcopy(r[0])),
                    "a row less": lambda r: r.pop(), "no rows": lambda r: r.clear(), "another requirement in a row": lambda r: r[0].__setitem__("requirement_mm", 12.5),
                    "the last digit of a requirement": lambda r: r[0].__setitem__("requirement_mm", r[0]["requirement_mm"] + 1e-9),
                    "a field more": lambda r: r[0].__setitem__("note", 1), "a field less": lambda r: r[0].pop("status"),
                    "another word": lambda r: r[0].__setitem__("status", "INCONCLUSIVE")}
        for which, row in ((static, ("a", "b", "@2:")), (move, ("moving", "obstacle", ""))):
            for what, do in in_rows(*row).items():
                cases[f"{which.__name__}: {what}"] = lambda j, do=do, which=which: do(rows(j, which))
        said = {}
        for what, do in cases.items():
            j = copy.deepcopy(self.rec)
            do(j)
            said[what] = self.exits(j)
        # 3: the record names witnesses that were not there when it was written, so nothing is replayed
        self.assertEqual({k: v for k, v in said.items() if v != 1}, {k: 3 for k in cases if " more, " in k or k == "a procedure more"})
        self.assertGreater(len(said), 35)
        for what in ("static: alias", "move: null row", "a library without a name"):                  # and through the command line
            j = copy.deepcopy(self.rec)
            cases[what](j)
            p = self.d / "cli.json"
            p.write_text(json.dumps(j))
            r = R.Records18.cli("replay", p)
            self.assertEqual(r.returncode, 1, (what, r.stdout[-600:]))

    def flagged(self, j):
        """The parts of replay that look at the checker's record alone (each of what they find is a disagreement there)."""
        from motioncheck.replay import collect
        from mccore import engine, form
        chosen, asm, aliases, probes = self.loaded
        try:
            q = j["checker"]["result"]
            return [p for p, _ in collect(q)] != self.rec["witnesses"]["expected"] or engine.witness_digest(q) != self.rec["witnesses"]["digest"] or \
                bool(form.project_record(self.core, chosen, asm, q) or engine.unsound_records(self.core, chosen, q, probes, aliases, engine.whole_components(
                    self.core, chosen, asm, q)))
        except Exception:  # noqa: BLE001 - replay says "malformed" then; asked below, like all that is not flagged
            return False

    def test_one_damage_at_every_kind_of_place(self):
        """At a random one of the places of each kind, in two random ways. An eighth of the kinds at a time (MC_TEST_SEED: which one and at which places;
        MC_TEST_ALL: all kinds, some minutes)."""
        rnd, kinds, n, agreed, j = random.Random(SEED), {}, Counter(), {}, copy.deepcopy(self.rec)
        for p, _v in nodes(j):
            kinds.setdefault(general(p), []).append(p)
        for kind in sorted(kinds)[PART]:
            p = rnd.choice(kinds[kind])
            x = R.at(j, p)
            some = ways(x, p[-1])
            for what, do, undo in rnd.sample(some, min(2, len(some))):
                do()
                flagged = p[:2] == ("checker", "result") and self.flagged(j)
                if not flagged or rnd.random() < 0.05:
                    code = self.exits(j)
                    n[code] += 1
                    if code == 0:
                        self.assertFalse(flagged, (kind, what))
                        agreed.setdefault(kind, []).append(what)
                n["flagged"] += flagged
                undo()
        self.assertEqual(self.exits(j), 0)                                                          # every damage was undone
        self.assertEqual({k: v for k, v in agreed.items() if not not_judged(k)}, {}, n)
        self.assertGreater(n["flagged"] + n[1] + n[2] + n[3], 5 * n[0])

    def test_from_a_damaged_table_of_results_nothing_is_concluded(self):
        """The same rule in `check`: the tables that it takes evidence from, damaged at every kind of place. A PASS stays only when the place is not judged, or is
        judged by replay alone: which files and solids it is about, which `check` knows; the name of the method, which becomes public as it is; and how far
        two boxes are apart, which decides nothing where the core has measured."""
        from mccore import engine
        rnd, aliases, j = random.Random(SEED), self.loaded[2], copy.deepcopy(self.rec)
        raw, n, stays = j["checker"]["result"], Counter(), {}
        for check in ("clear", "pass"):
            core = SimpleNamespace(checks=[c for c in self.core.checks if c.id == check], groups=self.core.groups)
            res = (next(q for q in raw["requirements"] if q["id"] == check) if check == "clear" else
                   next(o for o in raw["procedures"][0]["operations"] if o["id"] == check)["requirement"])["result"]
            kinds, head = {}, "checker.result.requirements[].result." if check == "clear" else "checker.result.procedures[].operations[].requirement.result."
            for p, _v in nodes(res):
                kinds.setdefault(head + general(p), []).append(p)

            def decision():
                return engine.decide_checks(core, raw, [], aliases, self.rec["checker"]["exact"])[0]           # noqa: B023
            self.assertEqual(decision()["decision"], "PASS")
            for kind, places in kinds.items():
                p = rnd.choice(places)
                for what, do, undo in ways(R.at(res, p), p[-1]):
                    do()
                    d = decision()
                    undo()
                    n[d["decision"]] += 1
                    if d["decision"] == "PASS":
                        if not not_judged(kind) and not re.match(r"(?:assembly|tool|rule|coverage\.method)\b|selection\.moving\[\]|pairs\[\]\.pruned_bound_mm$", kind[len(head):]):
                            stays.setdefault(kind, []).append(what)
                    else:
                        self.assertEqual((d["decision"], d["lower_bound_mm"]), ("UNDECIDED", None), (kind, what))
                        why = {"record_not_conforming", "not_delivered", "evidence_inconsistent"}                  # (the last: in form, and not what the core measures)
                        self.assertTrue(why & {r["code"] for r in d["reasons"]}, (kind, what))
            self.assertEqual(decision()["decision"], "PASS")
        self.assertEqual(stays, {})
        self.assertGreater(n["UNDECIDED"], 300, n)

    def test_the_list_is_the_documented_one(self):
        text = (R.ROOT / "docs" / "DATA_MODEL.md").read_text().split("**What plain replay does not judge.**", 1)[1].split("## 4. ", 1)[0]
        self.assertEqual([m[1] for m in re.finditer(r"^\| ([a-z]+) \| ", text, re.M)], ["what", *NOT_JUDGED])


SEED = int(os.environ.get("MC_TEST_SEED", "20"))
PART = slice(None) if os.environ.get("MC_TEST_ALL") else slice(SEED % 8, None, 8)


if __name__ == "__main__":
    unittest.main()
