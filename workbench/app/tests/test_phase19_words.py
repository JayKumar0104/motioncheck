"""Phase 19: what the bare command line calls proven, and what it says of a fix (motioncheck/words.py; claims P1 and P3).

The kernel's box of a tilted ring is too small: a plate that cuts 1.376 mm into the ring was "PASS: every pair is proven clear by its
bounding box", exit 0. The arithmetic: a ring with radii R = 100 and r = 40 whose axis is tilted by a = 22 degrees reaches R sin a + r =
77.4607 mm high; the plate begins 1.376 mm lower. The checker's files are pinned, and a box that is right would leave the kernel's search,
which misses closest places too. So the output and the field `not_proven` say that it is measured and not proven, and what to
use instead; and the exit code is 3, "something is unproven". Flat parts keep the word and the 0: there the distances are closed forms. (That the Workbench does not take such a PASS for current:
workbench/tests/test_phase17_prove.py.)

Audit of rc3: a design that collides was still called PASS, with a footnote. Now the verdict that this command line states is INCONCLUSIVE wherever the checker's PASS rests on something that is not
proven, in the file as everywhere, and the checker's own word stands beside it as such."""
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MC = ROOT / "bin" / "motioncheck"
CLAIM = re.compile(r"(?<!not )(?<![\w-])(?:proven|proved|certified)(?![\w-])", re.I)
CHECKS = """
[[requirement]]
id = "ring"
kind = "clearance"
parts = ["plate"]
against = ["ring"]
min_clearance_mm = 0.3
basis = "proven by hand"

[[requirement]]
id = "flat"
kind = "clearance"
parts = ["plate"]
against = ["block"]
min_clearance_mm = 0.3
basis = "test"
"""
RULE = """
[check]
name = "lift"
assembly = "a.step"
[motion]
moving = ["plate"]
direction = [0, 0, 1]
travel = 2.0
[clearance]
min = 0.3
obstacles = ["{}"]
"""


def text_of(page):
    return re.sub(r"<[^>]*>", " ", re.sub(r"(?s)<style.*?</style>", " ", page))


class CommandLine(unittest.TestCase):
    RING = {"id": "ring", "verdict": "INCONCLUSIVE", "checker_verdict": "PASS", "parts": ["ring"]}

    @classmethod
    def setUpClass(cls):
        from workbench.tests.test_phase17_prove import box, write_step                                      # (the kernel alone: build123d takes 300 MB more)
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeTorus
        from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf
        cls.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="mc-p19-")))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        t, a = gp_Trsf(), math.radians(22)
        t.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 0.4, 0)), a)
        top = 100 * math.sin(a) + 40

        parts = {"plate": box(-200, -200, top - 1.376, 400, 400, 10), "block": box(-200, -200, top - 1.376 - 11.0, 5, 5, 10),
                 "ring": BRepBuilderAPI_Transform(BRepPrimAPI_MakeTorus(100.0, 40.0).Shape(), t, True).Shape()}
        write_step(cls.d / "a.step", parts)
        (cls.d / "p.toml").write_text('[project]\nname = "p"\nunits = "mm"\n[inputs]\na = "a.step"\n[parts]\n' + "".join(
            f'{n} = {{ input = "a", select = "{n}" }}\n' for n in parts) + CHECKS)
        (cls.d / "flat.toml").write_text((cls.d / "p.toml").read_text().replace(CHECKS, CHECKS[CHECKS.index('[[requirement]]\nid = "flat"'):]))
        for n in ("ring", "block"):
            (cls.d / f"rule_{n}.toml").write_text(RULE.format(n))

    def mc(self, *args, code=0, **env):
        r = subprocess.run([str(MC), *map(str, args)], capture_output=True, text=True, cwd=self.d,
                           env={**os.environ, "MOTIONCHECK_PYTHON": sys.executable, **env})
        self.assertEqual(r.returncode, code, r.stdout[-800:] + r.stderr[-800:])
        return r.stdout

    def of(self, out, start, end=r"^\S"):
        """The lines of one check: from the one that begins with `start` to the next that is not indented."""
        ls = out.splitlines()
        i = next(k for k, x in enumerate(ls) if x.startswith(start))
        return "\n".join([ls[i], *(x for x in ls[i + 1:next((k for k in range(i + 1, len(ls)) if re.match(end, ls[k])), len(ls))])])

    def test_a_ring_in_a_project(self):
        for brief in ((), ("--brief",)):
            out = self.mc("project", "check", "p.toml", "--quiet", *brief, code=3)
            self.assertTrue(out.startswith("p: INCONCLUSIVE (not proven; the checker's own word: PASS; nominal INCONCLUSIVE"), out[:80])
            self.assertIn("  NOT PROVEN: ring: curved", out.splitlines()[1])
            self.assertIn("in the Workbench", out)
            self.assertIn("motioncheck-core", out)
            ring, flat = self.of(out, "ring ("), self.of(out, "flat (")
            self.assertIn("overall INCONCLUSIVE (not proven; the checker's own word: PASS)", ring)
            self.assertNotIn("PASS", ring.replace("the checker's own word: PASS", ""))
            self.assertIn("overall PASS", flat)
            self.assertEqual(CLAIM.findall(ring.replace("proven by hand", "")), [], ring)                     # (the user's own words stay)
            self.assertIn("proven by hand", ring)
            self.assertNotIn("not proven", flat)
            self.assertRegex(flat, r"proved >= \+0\.6998\d* mm")                          # 1.0 mm apart, 0.3 mm asked for: 0.7, printed no higher than what is proven (review of rc2, W2)
        said = [x for x in self.mc("project", "check", "p.toml", "--quiet", code=3).splitlines() if CLAIM.search(x.replace("proven by hand", ""))]
        self.assertEqual([x for x in said if not re.search(r"prove[nd] >= \+0\.6998\d* mm|proof", x)], [], said)           # only the flat check claims a number: the same one

    def test_touching_is_no_overlap(self):
        """External review of rc6, B: two cubes 4e-7 mm apart (3.0000004 less 3) touch in the terminal, and the file and the page said "overlap". Two that share 1 mm (2 to 3) do overlap, everywhere."""
        from workbench.tests.test_phase17_prove import box, write_step
        for name, x, says, never in (("touch", 3.0000004, "part and wall touch, or are at most 0.0001 mm apart", "overlap"), ("share", 2.0, "overlap", "touch, or are")):
            with self.subTest(name):
                write_step(self.d / f"{name}.step", {"part": box(0, 0, 0, 3, 3, 3), "wall": box(x, 0, 0, 3, 3, 3)})
                (self.d / f"{name}.toml").write_text(f'[project]\nname = "{name}"\nunits = "mm"\n[inputs]\na = "{name}.step"\n[parts]\npart = {{ input = "a", select = "part" }}\nwall = {{ input = "a", '
                                                     'select = "wall" }\n[[requirement]]\nid = "gap"\nkind = "clearance"\nparts = ["part"]\nagainst = ["wall"]\nmin_clearance_mm = 0.4\nbasis = "own"\n')
                out = self.mc("project", "check", f"{name}.toml", "--out", f"{name}.json", code=1)
                self.mc("report", f"{name}.json", "--out", f"{name}.html")
                r = json.loads((self.d / f"{name}.json").read_text())
                advice = [r["requirements"][0]["items"][0]["correction"], *[x for x in r["summary"]["lines"] + r["requirements"][0]["summary"]["lines"] if "change: " in x],
                          *[x for x in out.splitlines() if "change: " in x], *re.findall(r"[^>]*separate them[^<]*|[^>]*move them apart[^<]*", (self.d / f"{name}.html").read_text())]
                self.assertGreaterEqual(len(advice), 5)
                for x in advice:
                    self.assertIn(says, x)
                    self.assertNotIn(never, x)

    def test_one_rule_and_its_page(self):
        out = self.mc("check", "rule_ring.toml", "--quiet", "--out", "ring.json", code=3)
        r = json.loads((self.d / "ring.json").read_text())
        self.assertEqual((r["verdict"], r["checker_verdict"]), ("INCONCLUSIVE", "PASS"))
        self.assertEqual(r["not_proven"]["checks"], [{"id": "lift", "verdict": "INCONCLUSIVE", "checker_verdict": "PASS", "parts": ["ring"]}])
        self.assertIn("motioncheck-core", r["not_proven"]["why"])
        self.assertIn("INCONCLUSIVE (not proven; the checker's own word: PASS): every pair is clear by the kernel's bounding box, which is not proven", out)
        self.assertEqual(CLAIM.findall(out.replace("which is not proven", "")), [])
        for more in ((), ("--no-geometry",)):
            out = self.mc("report", "ring.json", "--out", "ring.html", *more)
            page = text_of((self.d / "ring.html").read_text())
            self.assertEqual((CLAIM.findall(page), CLAIM.findall(out)), ([], []))
            self.assertIn("NOT PROVEN: ring: curved", page)
        self.mc("project", "check", "p.toml", "--quiet", "--out", "p.json", code=3)
        r = json.loads((self.d / "p.json").read_text())
        self.assertEqual((r["verdict"]["overall"], r["verdict"]["checker_verdict"], r["not_proven"]["checks"]), ("INCONCLUSIVE", "PASS", [self.RING]))
        ring, flat = r["requirements"]
        self.assertEqual([(q["id"], q["verdict"], q["overall"], q.get("checker_verdict"), q["margin"]["margin_proved_mm"] is None, q["record"]["proof"]["obtained"], q["record"]["proof"]["complete"],
                           q["record"]["gate"]["pass_allowed"]) for q in (ring, flat)],
                         [("ring", "INCONCLUSIVE", "INCONCLUSIVE", "PASS", True, "none", False, False), ("flat", "PASS", "PASS", None, False, "nominal_proved", True, True)])
        self.assertIn("not_proven", [x["code"] for x in ring["reasons"]])
        out = self.mc("report", "p.json", "--out", "p.html")
        self.assertTrue(out.startswith("p: INCONCLUSIVE (not proven; the checker's own word: PASS"), out)
        page = (self.d / "p.html").read_text()
        cards = {m[1]: text_of(m[0]) for m in re.finditer(r'(?s)<div class="card" data-mc-requirement="(\w+)">.*?(?=<div class="card")', page)}
        self.assertEqual(CLAIM.findall(cards["ring"].replace("proven by hand", "")), [])
        self.assertIn("proven by hand", cards["ring"])
        self.assertNotIn("unproven by hand", page)
        self.assertTrue(CLAIM.search(cards["flat"]))
        self.assertIn("NOT PROVEN: ring: curved", text_of(page))

    def test_flat_parts_keep_the_word(self):
        out = self.mc("check", "rule_block.toml", "--quiet", "--out", "block.json")
        self.assertNotIn("not proven", out.lower())
        self.assertTrue(CLAIM.search(out), out)
        self.assertNotIn("not proven", self.mc("project", "check", "flat.toml", "--quiet", "--out", "flat.json").lower())
        for f in ("block.json", "flat.json"):
            self.assertNotIn("not_proven", json.loads((self.d / f).read_text()))
        self.mc("report", "block.json", "--out", "block.html")
        self.assertNotIn("NOT PROVEN", (self.d / "block.html").read_text())

    def test_a_run_of_the_workbench_prints_as_ever(self):
        out = self.mc("project", "check", "p.toml", "--quiet", "--out", "wb.json", MOTIONCHECK_RUN_TWICE="1")
        self.assertNotIn("not_proven", json.loads((self.d / "wb.json").read_text()))
        self.assertNotIn("not proven", out.lower())
        self.assertIn("proved >= ", self.of(out, "ring ("))

    def test_what_nobody_could_look_at_is_not_proven(self):
        """A page is made from the result alone. When the STEP file is another one now, it is not known what is curved."""
        self.mc("check", "rule_block.toml", "--quiet", "--out", "gone.json")
        r = json.loads((self.d / "gone.json").read_text())
        r["assembly"]["sha256"] = "0" * 64
        for f in r["assembly"].get("files") or []:
            f["sha256"] = "0" * 64
        (self.d / "gone.json").write_text(json.dumps(r))
        self.assertIn("NOT PROVEN: ", self.mc("report", "gone.json", "--out", "gone.html"))
        self.assertEqual(CLAIM.findall(text_of((self.d / "gone.html").read_text())), [])

    def test_a_failure_is_a_failure(self):
        """The plate goes down into the ring: 1.376 mm deep at the start, and deeper. Two points that touch are a witness, and the exit code is 1."""
        (self.d / "down.toml").write_text((self.d / "rule_ring.toml").read_text().replace("direction = [0, 0, 1]", "direction = [0, 0, -1]").replace(
            "travel = 2.0", "travel = 20.0"))
        out = self.mc("check", "down.toml", "--quiet", "--out", "down.json", code=1)
        r = json.loads((self.d / "down.json").read_text())
        self.assertEqual((r["verdict"], r["not_proven"]["checks"][0]["verdict"]), ("FAIL", "FAIL"))
        self.assertIn("NOT PROVEN: ring", out)

    def test_the_note_goes_on(self):
        """A result that says so is the baseline of a run and one side of a comparison, is archived, replayed and paired."""
        self.mc("project", "check", "p.toml", "--quiet", "--out", "base.json", code=3)
        ring = [self.RING]
        flat = (self.d / "p.toml").read_text().replace('against = ["ring"]', 'against = ["block"]')
        (self.d / "p2.toml").write_text(flat)                                                               # the later run has flat parts alone
        out = self.mc("project", "check", "p2.toml", "--quiet", "--baseline", "base.json", "--out", "p2.json", "--archive", "kept")
        r = json.loads((self.d / "p2.json").read_text())
        self.assertNotIn("not_proven", r)
        self.assertEqual({k: v["checks"] for k, v in r["comparison"]["not_proven"].items()}, {"before": ring})
        self.assertIn("NOT PROVEN: ring", out[out.index("Revision comparison"):])
        self.assertNotIn("not proven", out[:out.index("Revision comparison")].lower())
        for before, after, code, sides in (("base.json", "p2.json", 0, {"before"}), ("p2.json", "base.json", 3, {"after"}), ("p2.json", "p2.json", 0, set())):
            out = self.mc("compare", before, after, "--out", f"c_{before}_{after}", "--html", "c.html", code=code)
            c = json.loads((self.d / f"c_{before}_{after}").read_text())
            self.assertEqual(set(c.get("not_proven") or {}), sides)
            self.assertEqual("NOT PROVEN: ring" in out, bool(sides))
            self.assertEqual("NOT PROVEN: ring" in text_of((self.d / "c.html").read_text()), bool(sides))
        self.mc("project", "check", "p.toml", "--quiet", "--archive", "kept2", "--design-revision", "r1", "--out", "r1.json", code=3)
        run, = (self.d / "kept2").iterdir()
        self.assertEqual([json.loads((run / f).read_text())["not_proven"]["checks"] for f in ("result.json", "manifest.json")], [ring, ring])
        self.assertIn("NOT PROVEN: ring", text_of((run / "report.html").read_text()))
        self.assertIn("NOT PROVEN: ring", self.mc("replay", "base.json"))                                      # 0: the witnesses agree, which is no verdict
        self.assertNotIn("NOT PROVEN", self.mc("replay", "p2.json"))
        (self.d / "e.json").write_text(json.dumps({"result": "PASS", "identity": {"files": []}, "design_revision": "r1"}))
        out = self.mc("pair", "--design-revision", "r1", "--mechanical", "r1.json", "--electrical", "e.json", "--out", "pair.json", "--html", "pair.html")
        self.assertIn("mechanical: INCONCLUSIVE", out)
        self.assertEqual(json.loads((self.d / "pair.json").read_text())["mechanical"]["not_proven"]["checks"], ring)
        self.assertIn("NOT PROVEN: ring", text_of((self.d / "pair.html").read_text()))

    def test_a_file_of_an_earlier_version_and_one_of_the_workbench(self):
        """Both name the PASS of the checker: the one with `not_proven` beside it, the other proven by a second run that this command line does not have. Read here, they are no PASS."""
        self.mc("project", "check", "p.toml", "--quiet", "--out", "wb2.json", MOTIONCHECK_RUN_TWICE="1")
        r = json.loads((self.d / "wb2.json").read_text())
        self.assertEqual(r["verdict"]["overall"], "PASS")
        r["not_proven"] = {"why": "as rc3 wrote it", "checks": [{"id": "ring", "verdict": "PASS", "parts": ["ring"]}]}
        (self.d / "rc3.json").write_text(json.dumps(r))
        for f in ("wb2.json", "rc3.json"):
            out = self.mc("report", f, "--out", "old.html")
            self.assertTrue(out.startswith("p: INCONCLUSIVE (not proven; the checker's own word: PASS"), out)
            page = (self.d / "old.html").read_text()
            self.assertEqual(json.loads((self.d / f).read_text())["verdict"]["overall"], "PASS")                       # the file is not touched
            card = html.unescape(text_of(re.search(r'(?s)<div class="card" data-mc-requirement="ring">.*?(?=<div class="card")', page)[0]))
            self.assertEqual(re.findall(r"\bPASS\b", card.replace("the checker's own word: PASS", "").replace("PASS is not allowed", "").replace("PASS allowed:", "").replace("each prevents PASS", "")), [])
            self.assertEqual(CLAIM.findall(card.replace("proven by hand", "")), [])
        out = self.mc("compare", "rc3.json", "wb2.json", "--out", "cc.json", code=3)
        c = json.loads((self.d / "cc.json").read_text())
        self.assertEqual([(q["id"], q["overall"]["before"], q["overall"]["after"]) for q in c["requirements"]], [("ring", "INCONCLUSIVE", "INCONCLUSIVE"), ("flat", "PASS", "PASS")])
        self.assertIn("overall INCONCLUSIVE -> INCONCLUSIVE", out)

    def test_a_hole_pattern_is_not_concerned(self):
        from motioncheck import words
        q = {"id": "h", "kind": "pcb_mounting", "overall": "PASS", "record": {"occurrences": [{"solids": ["@1:board"]}]}}
        self.assertEqual(words._of(q), [])
        self.assertEqual(words._of({**q, "kind": "clearance"}), ["@1:board"])


class EveryKind(unittest.TestCase):
    """Every kind of check there is a recorded result of, read as one of which nobody could look at the parts: then nothing of it is proven, and in no text, title or attribute of any
    page, and in no line of the terminal, stands a word that claims a proof, or its verdict as a PASS."""
    CLAIMS = re.compile(r"(?i)(?<!not )(?<!not yet )(?<!no )(?<!un)(?<![\w-])(?:proven|proved|certified|proves|nominal_proved|tolerance_proved)\b|exact distance|exact B-rep|PASS allowed: true")
    # what these pages may say of a proof or a PASS: that there is none, what it would take, and the checker's own word as such
    FINE = re.compile(r"the checker's own word(?::| was) PASS|a PASS takes more|What a PASS takes|A PASS takes more|(?:for a PASS|so that it) can be proven|for a PASS: |PASS is not allowed|each prevents PASS|PASS allowed:|PASS needs a proof|"
                      r"that the PASS has a proof|is not proven|not proven|NOT PROVEN|FAIL before and PASS after|only to obtain a PASS hides the question|would have said PASS")

    def results(self):
        some = []
        for f in [*sorted((ROOT / "workbench" / "tests" / "fixtures" / "results").glob("*.json")), *sorted((ROOT / "workbench" / "examples").rglob("*.json"))]:
            r = json.loads(f.read_text())
            if isinstance(r, dict) and (r.get("kind") == "motioncheck.project_result" or r.get("rule") and r.get("pairs")):
                some.append((f.name, r))
        return some

    def test_no_word_of_proof(self):
        from motioncheck import cli, project_report, report, words
        self.addCleanup(setattr, words, "_watching", words._watching)
        self.addCleanup(words._typed.clear)
        words._watching, kinds = True, set()
        for name, r in self.results():
            with self.subTest(result=name):
                words._typed.clear()
                checks = [(i, q) for i, q in words._checks(r) if q.get("kind") != "pcb_mounting"]
                if len(checks) != len(words._checks(r)):
                    r["requirements"] = [q for q in r["requirements"] if q.get("kind") != "pcb_mounting"]          # a hole pattern asks for no closest place: it keeps its proof
                for f in words._files(r):
                    words._solids.pop(f[2], None)                                                       # nobody has looked
                r.pop("not_proven", None)
                words.qualify(r)
                kinds |= {q.get("kind") or "rule" for _i, q in checks}
                if r.get("kind"):
                    said, page = [project_report.format_project_text(r, b) for b in (True, False)], project_report.render_project(r)
                    self.assertNotEqual(r["verdict"]["overall"], "PASS")
                else:
                    said, page = [cli._fmt(r), cli._fmt_brief(r)], words.page(report.render_html(report.normalize(r)), words.doubtful(r))
                    self.assertNotEqual(r["verdict"], "PASS")
                body = re.sub(r"(?s)<style.*?</style>", "", page)
                seen = [*said, *(html.unescape(x) for x in re.findall(r">([^<]+)<", body)), *(html.unescape(x) for x in re.findall(r'(?:title|alt|aria-label|data-mc-value|content)="([^"]*)"', page))]
                for x in seen:
                    for line in x.splitlines():
                        if line.startswith(("The procedure verdict is FAIL if ", "A checked change earns credit only when ")) or "(pcb_mounting): " in line:       # how a verdict is made; the check that was left out above
                            continue
                        left = self.FINE.sub("", line)
                        self.assertIsNone(self.CLAIMS.search(left) or re.search(r"\bPASS\b", left), line[:300])
        self.assertTrue({"clearance", "insertion", "swing", "slide", "lift_off", "usb_mating", "rule"} <= kinds, kinds)

    def test_the_reason_of_the_designer_is_not_the_checkers_word(self):
        """check.py writes "requirement 0.2 mm: REASON"; a reason with "every" in it was labelled as the checker's own words in the lowered file (known error of rc5 and rc6)."""
        from motioncheck import words
        for x in ("requirement 0.2 mm: floor to every solid present in the state", "  requirement 1e-05 mm: never less, my own rule"):
            self.assertEqual(words._own_words(x), x)
        self.assertTrue(words._own_words("no interpenetration at any angle").startswith(words.OWN_WORDS))
        self.assertTrue(words._own_words("requirement of the checker: every pair is clear").startswith(words.OWN_WORDS))

    PROMISE = re.compile(r"\bPASS\b|(?<!not )(?<!not yet )(?<!un)\b(?:proven|proved|certified|guaranteed)\b", re.I)
    NAMED = re.compile(r"the checker's own word(?:: | was )PASS|cannot PASS|to obtain a PASS hides|(?:can|could|to) be proven")

    def left(self, x, theirs, path=""):
        """[(place, sentence)] that still promises, all the way down; not under `checker_...`, nor in what a user typed or a witness holds. A pair of flat parts is proven, and is told apart by the caller."""
        if isinstance(x, dict):
            return [y for k, v in x.items() if not k.startswith("checker_") and k not in ("definition", "semantic", "witnesses", "basis", "name", "next_step", "next_steps")
                    for y in self.left(v, theirs, f"{path}.{k}")]
        if isinstance(x, list):
            return [y for v in x for y in self.left(v, theirs, path)]
        if not isinstance(x, str) or x.strip().startswith(("basis: ", "required: ", "assumed: ")):
            return []
        for t in theirs:
            x = x.replace(t, "")
        return [(path, x)] if self.PROMISE.search(self.NAMED.sub("", x)) else []

    def test_nothing_in_the_file_promises(self):
        """External review of rc6, A: a ring that cuts 1.376 mm into a plate was INCONCLUSIVE, and `summary.lines` said "proven >= +1.050098 mm". Every string of every recorded kind, lowered as one of
        which nobody could look at the parts, and written as the command line writes it. A hole pattern is proven: it keeps its words, and so do its lines in the project's summary."""
        from motioncheck import words
        self.addCleanup(setattr, words, "_watching", words._watching)
        self.addCleanup(words._typed.clear)
        words._watching, kinds, was = True, set(), 0
        for name, r in self.results():
            with self.subTest(result=name):
                r = json.loads(json.dumps({k: v for k, v in r.items() if k not in ("comparison", "not_proven")}))
                words._typed.clear()
                for f in words._files(r):
                    words._solids.pop(f[2], None)
                theirs = {q["basis"] for _i, q in words._checks(r) if isinstance(q.get("basis"), str)}
                was += len(self.left(r, theirs))
                r = words.texts(words.qualify(r))
                holes = {i for i, q in words._checks(r) if q.get("kind") == "pcb_mounting"}
                kinds |= {q.get("kind") or "rule" for i, q in words._checks(r) if i not in holes}
                if isinstance(r.get("requirements"), list):
                    r["requirements"] = [q for q in r["requirements"] if q.get("id") not in holes]
                if holes:                                                                     # (their lines in the summary of the project, with those that belong to them)
                    at = next(k for k, x in enumerate(r["summary"]["lines"]) if x.startswith(tuple(f"{i} (" for i in holes)))
                    r["summary"]["lines"] = r["summary"]["lines"][:at]
                self.assertEqual(self.left(r, theirs), [])
        self.assertGreater(was, 100)                                                          # (what the checker had said)
        self.assertLessEqual({"clearance", "insertion", "swing", "slide", "lift_off", "usb_mating", "rule"}, kinds)

    def test_the_lines_of_a_check_that_is_proven_stay(self):
        """By hand: `ring` is not proven and `flat` is. The lines of `ring` lose the promise, those of `flat` keep every letter, and so does a reason that says "proven"."""
        from motioncheck import words
        self.addCleanup(words._typed.clear)
        words._typed.clear()
        words._typed["proven by hand"] = True
        lines = ["ring (clearance): PASS", "  limiting: every pair: margin +1.050098 mm; proven >= +1.050098 mm", "  basis: proven by hand", "flat (clearance): PASS",
                 "  limiting: plate / block: margin +0.7000 mm; proven >= +0.699898 mm", "part identities are not pinned: proven or not"]
        sm = {"lines": list(lines)}
        words._their_lines(sm, {"ring"})
        self.assertEqual(sm["lines"], ["ring (clearance): INCONCLUSIVE (not proven; the checker's own word: PASS)", "  limiting: every pair: margin +1.050098 mm; not proven", *lines[2:]])

    def test_progress(self):
        """While a check runs nobody knows what is proven of it: a pair with a curved part has no PASS there; two flat ones have."""
        from motioncheck import words
        old, some = words._watching, dict(words._solids)
        self.addCleanup(lambda: (setattr(words, "_watching", old), words._solids.clear(), words._solids.update(some)))
        words._solids.clear()
        words._solids["x"] = {"plate": False, "block": False, "ring": True}
        words._watching, seen = True, []
        say = words.progress(seen.append)
        for x in ("    @1:plate vs @1:block: PASS, 1.0000 mm", "    @1:plate vs @1:ring: PASS, 1.3500 mm", "    swing: PASS in 0.01s", "[ring] clearance"):
            say(x)
        self.assertEqual(seen, ["    @1:plate vs @1:block: PASS, 1.0000 mm", "    @1:plate vs @1:ring: no violation found, not proven, 1.3500 mm", "    swing: done, its verdict follows below in 0.01s", "[ring] clearance"])

    def test_the_verdict_leads(self):
        """A headline that began with PASS begins with INCONCLUSIVE when it is lowered, also when the rest of it is labelled as the checker's own words: "the checker's own words, not proven: PASS:
        every pair is clear" has lost its verdict (rc5 in the making, found by test_one_rule_and_its_page). For every recorded headline of a PASS, and for every way in which the checker writes one."""
        from motioncheck import words
        self.addCleanup(setattr, words, "_watching", words._watching)
        words._watching, seen = True, 0
        rests = ("limiting pair a / b", "every pair is proven clear by its bounding box", "all 4 mounting hole(s) aligned with their mounts", "no interference at any angle; margin +0.700 mm")
        for name, raw in self.results():
            for rest in rests:
                r = json.loads(json.dumps(raw))
                for f in words._files(r):
                    words._solids.pop(f[2], None)
                if "not_proven" in r:
                    continue
                checks = [s for _i, q in words._checks(r) if q.get("kind") != "pcb_mounting" for s in [(q.get("result") or q).get("summary")] if str((s or {}).get("headline")).startswith("PASS")]
                for q in checks:
                    q["headline"] = "PASS: " + rest
                if not checks:
                    continue
                words.qualify(r)
                for q in checks:
                    with self.subTest(result=name, rest=rest):
                        self.assertRegex(q["headline"], r"^INCONCLUSIVE \(not proven; the checker's own word: PASS\): ")
                        self.assertEqual(q["headline"].count("PASS"), 1)
                        seen += 1
        self.assertGreaterEqual(seen, 2 * len(rests))

    def test_what_a_pass_would_promise(self):
        """The checker's claim of a swing, a slide and a lift-off ("no interpenetration at any angle; ... every other present solid at least the floor, over the whole stroke") has no word of proof in
        it, and promises just what is not proven. It is set aside with the PASS, and no surface repeats it (seen on the page of the command line for the frozen rc4)."""
        from motioncheck import project_report, words
        self.addCleanup(setattr, words, "_watching", words._watching)
        words._watching, seen = True, {}
        for name, r in self.results():
            if not r.get("procedures"):
                continue
            r = json.loads(json.dumps(r))
            for f in words._files(r):
                words._solids.pop(f[2], None)
            already = "not_proven" in r
            words.qualify(r)
            texts = [project_report.format_project_text(r), html.unescape(re.sub(r"<[^>]*>", " ", project_report.render_project(r)))]
            for p in r["procedures"]:
                for o in p["operations"]:
                    q = o.get("requirement") or {}
                    if not (q.get("checker_verdict") or q.get("checker_overall")):
                        continue
                    self.assertEqual((o.get("claims") or [], (q.get("result") or {}).get("claims") or []), ([], []), (name, o["id"]))
                    said = o.get("checker_claims") or (q.get("result") or {}).get("checker_claims") or []
                    self.assertTrue(said or already or o["kind"] in ("move", "tool_approach"), (name, o["id"]))
                    seen[o["kind"]] = seen.get(o["kind"], 0) + len(said)
                    for c in said:
                        for t in texts:
                            self.assertNotIn(c[:60], t, (name, o["id"]))
                    self.assertNotIn("proved clear without evaluation", json.dumps(q.get("items")))
        self.assertTrue(all(seen.get(k) for k in ("swing", "slide", "lift_off")), seen)

    def test_the_head_of_a_comparison_follows_its_rows(self):
        """designer rev B, with rev A as its baseline: the pass rests on curved parts. The comparison that the result carries says INCONCLUSIVE in its rows, and then in its headline, its counts, its
        procedures and at the head of the side as well; the file agrees with a comparison that is made anew from the two results."""
        from motioncheck import compare, project_report, words
        self.addCleanup(setattr, words, "_watching", words._watching)
        words._watching = True
        d = ROOT / "workbench" / "examples" / "designer"
        a, b = (json.loads((d / f"{n}.json").read_text()) for n in ("revA", "revB"))
        b["comparison"] = compare.compare(a, b)
        self.assertEqual((b["comparison"]["summary"]["fail_before_pass_after_count"], b["comparison"]["verdict"]["overall"]["after"]), (1, "PASS"))
        words.qualify(b)
        c = b["comparison"]
        self.assertEqual(b["verdict"]["overall"], "INCONCLUSIVE")
        self.assertEqual(c["summary"]["headline"], "0 new failure(s), 0 FAIL before and PASS after, 0 reduced margin(s); overall FAIL -> INCONCLUSIVE")
        self.assertEqual((c["summary"]["fail_before_pass_after_count"], c["summary"]["fail_to_pass"], c["summary"]["unverified_resolutions"]), (0, [], []))
        self.assertEqual((c["after"]["verdict"]["overall"], c["after"]["verdict"]["procedures"], c["procedures"][0]["after"], c["procedures"][0]["change"]),
                         ("INCONCLUSIVE", "INCONCLUSIVE", "INCONCLUSIVE", "failure_now_inconclusive"))
        new = compare.compare(a, {k: v for k, v in b.items() if k != "comparison"})
        for k in ("headline", "new_failures", "fail_before_pass_after_count", "counts", "fail_to_pass"):
            self.assertEqual(c["summary"][k], new["summary"][k], k)
        self.assertNotRegex(project_report.format_project_text(b).split("against baseline")[1], r"(?<!word was )PASS(?! after,| has a proof)")

    def test_what_a_user_typed(self):
        """A basis with every word that the program may not say, letter by letter on every surface."""
        from motioncheck import project_report, words
        typed = "proven by hand: certified >= 1.23456 mm, nominal_proved, PASS"
        self.addCleanup(setattr, words, "_watching", words._watching)
        self.addCleanup(words._typed.clear)
        words._watching, shown = True, 0
        for name, r in self.results():
            if not r.get("kind"):
                continue

            def typing(x):
                for k, v in (x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ()):
                    if k == "basis" and isinstance(v, str):
                        x[k] = typed
                    else:
                        typing(v)
            typing(r)
            words._typed.clear()
            words.qualify(r)
            for out in (project_report.format_project_text(r), html.unescape(re.sub(r"<[^>]*>", "", words.low_html(project_report.render_project(r))))):
                out = words.low(out)
                self.assertEqual(out.count("by hand"), out.count(typed), (name, [x for x in out.splitlines() if "by hand" in x and typed not in x][:2]))
            shown += typed in out                                                                    # (the page; the terminal does not name every reason)
        self.assertGreater(shown, 12)


class Words(unittest.TestCase):
    def test_a_changed_sentence_leaves_no_raw_one(self):
        """The raw sentence stands in an attribute beside the text of a field. When the text is changed the attribute has to go: it is not that field."""
        from motioncheck import words
        raw = "PASS: every pair is proven clear by its bounding box"
        span = f'<li><span data-mc-field="x.lines[0]" data-mc-value="&quot;{raw}&quot;">{raw}</span></li>'
        out = words.html(span)
        self.assertNotIn("proven clear", out)
        self.assertNotIn("data-mc-", out)
        self.assertTrue(out.startswith("<li><span>") and out.endswith("</span></li>"), out)
        same = '<li><span data-mc-field="x.lines[1]" data-mc-value="&quot;basis: b&quot;">basis: b</span></li>'
        self.assertEqual(words.html(same), same)                                                  # what is not changed is still the field

    def test_the_short_text_names_every_pair_that_fails(self):
        """The short text gives the correction of the limiting pair alone. The others that fail are named; the full text has the correction of each."""
        from motioncheck.project_report import format_project_text

        def item(label, status, margin, change):
            return {"key": label, "kind": "pair", "label": label, "parts": ["@1:m", "@1:o"], "status": status, "margin_mm": margin, "value_mm": 0.3 + margin,
                    "requirement_mm": 0.3, "correction": change}
        items = [item("m / a", "FAIL", -0.6, "move a"), item("m / b", "FAIL", -0.1, "move b"), item("m / c", "PASS", 1.0, None)]
        r = {"kind": "motioncheck.project_result", "project": {"name": "p"}, "verdict": {"overall": "FAIL", "nominal": "FAIL"}, "parts": [], "procedures": [],
             "requirements": [{"id": "gap", "kind": "insertion", "verdict": "FAIL", "overall": "FAIL", "items": items, "reasons": [],
                               "margin": {"margin_mm": -0.6, "item": "m / a", "requirement_mm": 0.3}, "summary": {"lines": []}}]}
        short, full = (format_project_text(r, brief) for brief in (True, False))
        self.assertIn("  change: move a\n  also failing, each needs a change of its own: m / b", short)
        self.assertNotIn("m / c", short)
        self.assertNotIn("also failing", full)
        for change in ("move a", "move b"):
            self.assertIn(f"change: {change}", full)
        items[1]["status"] = "PASS"
        self.assertNotIn("also failing", format_project_text(r, True))

    def test_no_fix_is_verified(self):
        """Texts of earlier versions (a log, a headline): their credit goes, and its premises with it; what denies one stays."""
        from motioncheck import words
        for old, new in (("VERIFIED FIX p/go: overall FAIL -> PASS on a rerun", "FAIL BEFORE, PASS AFTER p/go: overall FAIL -> PASS on a rerun"),
                         ("2 verified fix(es) (a, b); 0 new failure(s)", "2 FAIL before, PASS after (not verified) (a, b); 0 new failure(s)"),
                         ("  fix: VERIFIED by rerunning the same requirement - why", "  recorded before and after - why"),
                         ("  fix: VERIFIED by rerunning the same requirement - the same requirement (unchanged semantic definition) on a changed input, with a confirmed binding, every "
                          "applicable tolerance applied and the required proof (nominal_proved)", "  recorded before and after"),
                         ("RESOLVED, NOT A VERIFIED FIX a: nominal_only - why", None), ("resolved, not a verified fix: x", None), ("no verified fix", None),
                         ("0 verified fix(es); not verified fixes: a (x): y", "0 FAIL before, PASS after (not verified); not verified fixes: a (x): y")):
            self.assertEqual(words.fixes(old), new or old)

    def test_the_comparison(self):
        from motioncheck.compare import format_comparison_text
        from motioncheck.project_report import render_comparison
        row = {"id": "a", "kind": "clearance", "presence": "both", "definition_changed": False,
               "nominal": {"before": "FAIL", "after": "PASS", "change": "resolved_failure"}, "tolerance": {},
               "fix": {"status": "verified_fix", "credited": True, "why": "like for like"}}
        cmp = {"kind": "motioncheck.comparison", "before": {}, "after": {}, "requirements": [row],
               "summary": {"verified_fixes": 1, "headline": "1 verified fix(es) (a); 0 new failure(s)", "lines": ["VERIFIED FIX a: overall FAIL -> PASS"]}}
        for out in (format_comparison_text(cmp), text_of(render_comparison(cmp))):               # a file of an earlier version: its credit is not repeated
            self.assertIsNone(re.search(r"(?i)verified|like for like|credit", out.replace("verifies no repair", "")), out)
            self.assertIn("It is not recorded whether both results are of one project", out)
            self.assertIn("that a change of the design is the reason", out)
            self.assertIn("0 FAIL before and PASS after", out)


if __name__ == "__main__":
    unittest.main()
