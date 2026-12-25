"""Phase 19, independent review of rc2: W1 (a comparison affirms no repair, no binding, no proof), W2 (no printed bound above what was proven), W3 (a report speaks for the project of
its result) and E (no answer is a text of Python). The expected answers stand here before anything runs: what may be said follows from what is recorded, not from the program."""
import contextlib
import functools
import hashlib
import html
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parents[1]
sys.path.insert(0, str(APP))
from motioncheck import bounds, cli, compare, pair, project, project_report, transitions, words  # noqa: E402
from motioncheck import report as raw_report  # noqa: E402
from workbench.server import evidence, jobs, report  # noqa: E402

# ---------------------------------------------------------------------------------------------------------------- W1: one list of meanings
AFFIRMS = {name: re.compile(x, re.I) for name, x in {
    "a repair": r"\b(?:verified|confirmed|proven|proved|certified|validated|credited|recorded)[\s_-]*(?:fix(?:es|\(es\))?|repairs?|corrections?)\b|\b(?:fix(?:es|\(es\))?|repairs?)\s+(?:is |are |was |were )?"
                r"(?:verified|confirmed|as recorded|credited)\b|\b(?:is|are|was|now|successfully|has been)\s+(?:fixed|repaired|resolved|settled)\b",
    "that a failure is gone": r"\bresolved\b|\bno longer (?:fails|collides|violates)\b|\bnow (?:passes|passing|clear)\b",
    "an identity": r"\b(?:confirmed|verified|same|unchanged|established)\s+(?:binding|identity|part identit\w+|selection)\b|\bbinding (?:is )?(?:confirmed|verified)\b|\blike[- ]for[- ]like\b",
    "a proof": r"\b(?:required|after[- ]?)\s?proof\b|\bproof (?:is )?(?:complete|obtained)\b|\b(?:prove[nd]|certified|guaranteed) (?:>=|≥|margin|clear|bound)|\bcomplete:? true\b|\bnominal_proved\b",
    "tolerances": r"\bevery applicable tolerance\b|\ball tolerances applied\b",
    "the same check again": r"\brerun of the same requirement\b|\bthe same requirement was run again\b|\bunchanged semantic definition\b",
    "credit": r"\bcredit(?:ed|s)?\b"}.items()}
# what denies it: whole clauses, taken out first. "Not established: that ...; that ..." names what is open and affirms nothing of it
DENIES = [re.compile(x, re.I) for x in (
    r"not established:?(?:\s*(?:-\s*)?that [^;.\n]*(?:\([^()]*(?:\([^()]*\)[^()]*)*\))?[;.]?)+", r"^\s*-?\s*that [^\n]*$", r"this comparison verifies no repair",
    r"it verified no repair", r"nothing is counted as resolved", r"not counted as resolved", r"\bno verified fix\b", r"\bnot like-for-like\b", r"\(not resolved: no proof\)", r"the file credits a fix[^\n]*?this version verifies none")]
FILE_WORDS = ('"credited"', '"after_proof"', '"verified_fix"', '"complete": true', "required proof", "confirmed binding", '"fix"')


def visible(page):
    page = re.sub(r"(?s)<(style|script).*?</\1>", "", page)
    page = re.sub(r"</?(?:p|div|li|ul|tr|table|h\d|th|td|br)\b[^>]*>", "\n", page)
    return html.unescape(re.sub(r"<[^>]*>", "", page))


def affirmed(text):
    """[(what, where)] of everything that a text about a comparison affirms."""
    out = []
    for line in text.split("\n"):
        for d in DENIES:
            line = d.sub(" ", line)
        out += [(k, line[max(0, m.start() - 50):m.end() + 40].strip()) for k, r in AFFIRMS.items() for m in r.finditer(line)]
    return out


def strings(x, key=None):
    if isinstance(x, dict):
        return [t for k, v in x.items() for t in strings(v, k)]
    if isinstance(x, list):
        return [t for v in x for t in strings(v, key)]
    return [x] if isinstance(x, str) else []


class Meanings(unittest.TestCase):
    """The list finds what the review found, and leaves alone what denies it."""

    def test_what_affirms(self):
        for text in ("fix: as recorded (not verified), the same requirement was run again - the same requirement (unchanged semantic definition) on a changed input, with a confirmed binding, every "
                     "applicable tolerance applied and the required proof (nominal_proved)", "1 fix(es) as recorded (not verified) (gap)", "RESOLVED FAILURE gap: FAIL -> PASS", "after-proof: complete True",
                     "the collision is resolved", "now passing", "binding confirmed", "proved >= +0.2000 mm", "verified fix", "credited: true", "a like-for-like rerun", "successfully repaired"):
            self.assertTrue(affirmed(text), text)

    def test_what_denies(self):
        for text in (transitions.NOTE, "NOT ESTABLISHED gap: that the parts are the same in both files (not pinned: a, b); that the PASS has a proof (a comparison does not look at that); that a "
                     "change of the design is the reason", "    - that the requirement is the same (travel_mm 8 -> 2)", "0 new failure(s), 1 FAIL before and PASS after, 0 reduced margin(s)",
                     "TWO PROJECTS: before A (a.toml), after B (b.toml): nothing is counted as resolved."):
            self.assertEqual(affirmed(text), [], text)


def box(x0, y0, z0, x1, y1, z1):
    from tests.test_phase19_enough import box as b
    return b(x0, y0, z0, x1, y1, z1)


TOML = '''[project]
name = "{name}"
units = "mm"
[inputs]
a = "{step}"
[parts]
m = {{ input = "a", select = "m" }}
o = {{ input = "a", select = "o" }}
[[requirement]]
id = "gap"
kind = "clearance"
parts = ["m"]
against = ["o"]
min_clearance_mm = {need}
band_mm = 0.005
basis = "x"
'''


class Comparisons(unittest.TestCase):
    """Real runs of the bare command line, and every way in which their comparison leaves the program."""

    @classmethod
    def setUpClass(cls):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
        from workbench.tests.test_phase17_prove import write_step
        cls.d = Path(tempfile.mkdtemp(prefix="mc-review-")).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        flat, rod = box(0, 0, 0, 2, 2, 2), BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(3.7, 1, 0), gp_Dir(0, 0, 1)), 1.0, 2.0).Shape()
        for f, parts in (("near.step", {"m": flat, "o": box(2.35, 0, 0, 4, 2, 2)}), ("far.step", {"m": flat, "o": box(2.7, 0, 0, 4.35, 2, 2)}), ("rod.step", {"m": flat, "o": rod})):
            write_step(cls.d / f, parts)
        (cls.d / "p.toml").write_text(TOML.format(name="Quill", step="near.step", need=0.5))
        (cls.d / "other.toml").write_text(TOML.format(name="Quill", step="far.step", need=0.5))            # the same name, another project file
        (cls.d / "lower.toml").write_text(TOML.format(name="Quill", step="near.step", need=0.3))
        cls.env = {**{k: v for k, v in os.environ.items() if k != words.RUN_TWICE}, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(APP)}
        cls.said = {}
        cls.run_it("before", "p.toml")
        cls.run_it("far", "p.toml", "--input", "a=far.step", "--baseline", "before.json")
        cls.run_it("brief", "p.toml", "--input", "a=far.step", "--baseline", "before.json", "--brief")
        cls.run_it("rod", "p.toml", "--input", "a=rod.step", "--baseline", "before.json")
        cls.run_it("other", "other.toml")
        cls.run_it("lower", "lower.toml", "--input", "a=near.step", "--baseline", "before.json")

    @classmethod
    def mc(cls, *a):
        r = subprocess.run([sys.executable, "-B", "-m", "motioncheck", *map(str, a)], cwd=cls.d, env=cls.env, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout + r.stderr

    @classmethod
    def run_it(cls, name, toml, *more):
        cls.said[name] = cls.mc("project", "check", toml, "--out", f"{name}.json", *more)

    # case: (before, after, one project?, one requirement?, FAIL before and PASS after counted?, open points besides proof and cause, exit code of compare)
    # (rod: a round part, and nothing proves on the command line what was measured beside it: INCONCLUSIVE since the audit of rc3, so there is no FAIL that became a PASS)
    CASES = (("far", True, True, ["gap"], ["identity"], 0), ("rod", True, True, [], None, 3),
             ("other", False, True, [], ["project", "identity"], 0), ("lower", False, False, [], ["project", "requirement", "identity"], 0))

    def test_what_is_recorded_and_what_is_open(self):
        self.assertEqual(self.said["before"][0], 1)
        for after, one, same, counted, open_, rc in self.CASES:
            with self.subTest(after):
                code, text = self.mc("compare", "before.json", f"{after}.json", "--out", f"c_{after}.json", "--html", f"c_{after}.html")
                self.assertEqual(code, rc, text[-300:])
                c = json.loads((self.d / f"c_{after}.json").read_text())
                self.assertEqual((c["same_project"], c["same_requirements"], c["summary"]["fail_to_pass"], c["summary"]["fail_before_pass_after_count"]), (one, same, counted, len(counted)))
                (r,) = c["requirements"]
                then = "INCONCLUSIVE" if after == "rod" else "PASS"
                self.assertEqual((r["overall"]["before"], r["overall"]["after"]), ("FAIL", then))                             # pair by pair, what was recorded
                self.assertIn(f"FAIL -0.1500 -> {then} " + ("+0.0500" if after == "lower" else "+0.2000") + " mm", text)       # 0.35 between them before; 0.5 required, then 0.3
                if after == "rod":
                    self.assertIsNone(r.get("transition"))
                    self.assertIn("failure now inconclusive (not resolved: no proof)", text)
                    self.assertIn("NOT PROVEN", text)
                else:
                    self.assertEqual([x["code"] for x in r["transition"]["not_established"]], [*open_, "proof", "cause"])
                self.assertEqual("nothing is counted as resolved. One project is one project file: the same path, or the same bytes elsewhere. Names do not count." in text, not one)

    def test_no_surface_affirms_anything(self):
        """The command line (full, brief, a run with a baseline), its pages, its files, a page made from a file, an archive; the window's document, the log and the line of a job; the
        exported report."""
        made, files = {}, {}
        for after, *_rest in self.CASES:
            made[f"compare {after}"] = self.mc("compare", "before.json", f"{after}.json", "--out", f"c_{after}.json", "--html", f"c_{after}.html")[1]
            made[f"compare {after}, page"] = visible((self.d / f"c_{after}.html").read_text())
            made[f"report of compare {after}"] = self.mc("report", f"c_{after}.json", "--out", "r.html")[1] + visible((self.d / "r.html").read_text())
            files[f"compare {after}"] = json.loads((self.d / f"c_{after}.json").read_text())
        for name in ("far", "brief", "rod", "lower"):
            text = self.said[name][1]
            made[f"baseline {name}"] = text[text.index("against baseline"):]
            files[f"baseline {name}"] = json.loads((self.d / f"{name}.json").read_text())["comparison"]
            page = self.mc("report", f"{name}.json", "--out", "r.html") and (self.d / "r.html").read_text()
            made[f"page of {name}"] = "\n".join(visible(x) for x in re.findall(r'(?s)<h2>Against the baseline</h2>.*?</div>|data-mc-block="transition">.*?</div>.*?</table>', page))
            self.assertIn("FAILURE NOW INCONCLUSIVE gap" if name == "rod" else "Recorded as FAIL before and as PASS after.", made[f"page of {name}"])
        for k, c in files.items():
            doc = evidence.build_evidence(c, origin="run") if k.startswith("compare") else {"comparison": evidence.build_evidence(json.loads((self.d / f"{k.split()[1]}.json").read_text()),
                                                                                                                                  origin="run")["comparison"]}
            made[f"window, {k}"] = "\n".join(strings(doc["comparison"]))
            self.assertEqual((doc["comparison"]["same_project"], doc["comparison"]["same_requirements"]), (c["same_project"], c["same_requirements"]))
            made[f"job, {k}"] = jobs.comparison_outcome(c["summary"], (c.get("verdict") or {}).get("overall"))
        for name in ("far", "lower"):
            r = report.build(str(self.d / "p.toml"), [str(self.d / f"{name}.json")], dfma_results=[], out=str(self.d / f"x_{name}.html"), historical=True)
            page = visible(Path(r["path"]).read_text())
            made[f"export {name}"] = page[page.index("Revision comparison"):page.index("Evidence files")]
            made[f"export {name}, first page"] = page[page.index("Compared with the earlier result"):page.index("Complete record")]
        self.assertEqual({k: v for k, v in ((k, affirmed(t)) for k, t in made.items()) if v}, {})
        for k, c in files.items():
            text = json.dumps(c)
            self.assertEqual([w for w in FILE_WORDS if w in text], [], k)
            self.assertEqual((c["summary"]["verified_fixes"], c["summary"]["verified_fix_rows"]), (0, []), k)

    def test_comparisons_of_earlier_versions(self):
        """The recorded examples were made by an earlier version, with its credit: no surface repeats it."""
        found = 0
        for p in sorted((APP / "workbench" / "examples").rglob("*.json")):
            d = json.loads(p.read_text())
            c = d if d.get("kind") == "motioncheck.comparison" else d.get("comparison")
            if not isinstance(c, dict) or "summary" not in c:
                continue
            found += 1
            self.assertEqual(affirmed(compare.format_comparison_text(c)), [], p)
            self.assertEqual(affirmed(visible(project_report.render_comparison(c))), [], p)
            self.assertEqual(affirmed("\n".join(strings(evidence.build_evidence(d, origin="run")["comparison"]))), [], p)
            with contextlib.redirect_stdout(io.StringIO()) as out, tempfile.TemporaryDirectory() as t:
                raw_report.main([str(p), "--out", os.path.join(t, "o.html")])
            self.assertEqual(affirmed(out.getvalue()) if d is c else [], [], p)
        self.assertGreater(found, 3)
        old = ("1 verified fix(es) (gap); 0 new failure(s)\n  fix: VERIFIED by rerunning the same requirement - the same requirement (unchanged semantic definition) on a changed input, with a confirmed "
               "binding, every applicable tolerance applied and the required proof (nominal_proved)\nVERIFIED FIX gap: overall FAIL -> PASS\n")
        said = evidence.as_recorded_fixes(old)                                              # the tail of a log that an earlier version wrote
        for word in ("binding", "required proof", "VERIFIED FIX", "applicable tolerance"):
            self.assertNotIn(word, said)


# ---------------------------------------------------------------------------------------------------------------- W2
PROOF = re.compile(r"\b(?:prove[nd]|certified|guaranteed)\b[^\n;()]{0,40}?(?:>=|≥|at least)\s*([-+]?\d+(?:\.\d+)?(?:e-?\d+)?)", re.I)


def without(x):
    """A result without the checker's own words that a lowering has set aside (`checker_...`)."""
    if isinstance(x, dict):
        return {k: without(v) for k, v in x.items() if not k.startswith("checker_")}
    return [without(v) for v in x] if isinstance(x, list) else x


class Bounds(unittest.TestCase):
    """What is recorded as proven was rounded to nearest, with 6 decimals, or with 4 for a pair that was left out. Whatever prints it: the number is not above the record less what that
    may have added (half a step of the record, and once more for the margin), and no lower than it takes: 0.0003 and one step of the decimals shown."""

    def setUp(self):
        self.base = json.loads((APP / "tests" / "fixtures" / "compare" / "before.json").read_text())
        self.base["requirements"] = [q for q in self.base["requirements"] if q["verdict"] == "PASS"]                 # two of them with tolerances, which prove a bound of their own
        self.assertGreater(sum(bool(q.get("tolerance")) for q in self.base["requirements"]), 1)

    @staticmethod
    def of(res):
        return res["requirements"]

    def with_bound(self, b):
        res = json.loads(json.dumps(self.base))
        for q in self.of(res):
            q["margin"].update(margin_proved_mm=b, margin_mm=round(b + 0.01, 6))
            for it in q["items"]:
                it.update(margin_proved_mm=b, margin_mm=round(b + 0.01, 6))
            if q.get("tolerance"):
                q["tolerance"].setdefault("proved", {}).update(margin_lower_bound_mm=b)
            q["summary"] = project._req_summary(q)
        return res

    def surfaces(self, res):
        full = words.low(project_report.format_project_text(res, False))
        page = words.out(project_report.render_project(res), res)
        cells = re.findall(r'data-mc-field="[^"]*(?:margin_proved_mm|margin_lower_bound_mm)"[^>]*>([^<]*)<', page)
        self.assertGreater(len(cells), 0)
        old, words._watching = words._watching, True
        try:
            stored = "\n".join(strings([q["summary"] for q in self.of(words.texts(res))]))
        finally:
            words._watching = old
        return {"terminal": [Decimal(x) for x in PROOF.findall(full)], "brief": [Decimal(x) for x in PROOF.findall(words.low(project_report.format_project_text(res, True)))],
                "file": [Decimal(x) for x in PROOF.findall(stored)], "page": [Decimal(x) for x in PROOF.findall(visible(page))], "cells": [Decimal(x) for x in cells]}, full + stored + visible(page)

    def test_random_bounds(self):
        rng, seen = random.Random(20261224), 0
        some = [0.2023496, 0.20235, 0.2, 0.00004, -0.00004, 0.000001, 1.0, 12.3456789, 0.09995, 0.19995]
        some += [round(rng.uniform(0.0, 10.0 ** rng.randint(-4, 2)), places) for places in range(0, 10) for _ in range(6)]
        for b in some:
            stored = Decimal(repr(b))
            off = Decimal("0.0000005") * 2 if stored.as_tuple().exponent < -4 else Decimal("0.00005")
            found, text = self.surfaces(self.with_bound(b))
            for where, numbers in found.items():
                if where not in ("brief", "page"):
                    self.assertTrue(numbers, (where, b))
                for x in numbers:
                    seen += 1
                    self.assertLessEqual(x, stored - off, (where, b))
                    self.assertGreaterEqual(x, stored - Decimal("0.0003") - Decimal(10) ** min(x.as_tuple().exponent, 0), (where, b))
            self.assertNotRegex(text, r"(?<![\w.])-0\.0+(?!\d)", b)
        self.assertGreater(seen, 300)

    def test_the_case_of_the_review(self):
        """2.7023496 - 2 - 0.5 = 0.2023496: "+0.2024" was 0.0000504 too much."""
        found, text = self.surfaces(self.with_bound(0.2023496))
        for where, numbers in found.items():
            self.assertTrue(all(x <= Decimal("0.2023496") for x in numbers), (where, numbers))
        self.assertRegex(text, r"proved >= \+0\.202[123]\d*")

    # What a result calls proven: every field of these names, wherever it stands, and every number in a sentence that bounds._SAID knows.
    PROVEN = re.compile(r"^(?:margin_proved_mm|proved_margin_mm|proved_bound_mm|pruned_bound_mm|\w*lower_bound\w*_mm)$")
    # The bounds of a result that no page and no text shows, by their field and what holds it, and why nobody has to see them. A bound that is neither shown nor here fails the test.
    NOT_SHOWN = {
        r"\.checker_\w+$": "the checker's own number beside one that the bare command line has lowered (words.py): no surface shows it, because it is not proven",
        r"^\.(?:comparison\.)?requirements\.items\.(?:before|after)\.margin_proved_mm$": "a comparison repeats no proof of either result (W1); it is on that result's own page",
        r"\.seating\.gap_lower_bound_mm$": "the gap under a board's hole is shown as measured (holes/check.py decides with it)",
        r"\.closest_approach\.proven_lower_bound_after_band_mm$": "certified_lower_bound_mm of the same object less the band",
        r"^\.(?:procedures\.operations\.requirement|requirements)\.result\.closest_approach\.certified_lower_bound_mm$": "of a project the page shows the check's proven margin (margin_proved_mm); a single rule's is shown",
        r"\.result\.pairs\.certified_lower_bound_mm$": "the item of this pair shows it as its proven margin (margin_proved_mm)",
        r"\.result\.(?:clear_segment\.pairs|near_seat\.searches)\.certified_lower_bound_mm$": "single searches: the page shows the least of each stage",
        r"\.result\.(?:pairs\.pruned\.bounding_box_lower_bound_mm|pairs\.pruned_bound_mm|traces\.pruned_bound_mm|coverage\.pruned_pairs_lower_bound_mm)$":
            "a pair that was left out by its boxes, in a project: the item shows its proven margin; a single rule's is shown",
    }

    @staticmethod
    def recorded():
        """Every result that is recorded in this repository: single rules, clearances, plugs, moves, slides and guides, hinges, seats, tools, tolerances, holes, procedures, comparisons."""
        for d in (APP / "tests" / "fixtures", APP / "workbench" / "tests" / "fixtures", APP / "workbench" / "examples"):
            for p in sorted(d.rglob("*.json")):
                r = json.loads(p.read_text())
                if isinstance(r, dict) and (r.get("kind") in ("motioncheck.project_result", "motioncheck.comparison") or "rule" in r and "verdict" in r or "holes" in r and "verdict" in r):
                    yield p, r

    def marked(self, r, sign):
        """The same result with another number in every place that holds a bound: {integer part: (the bound, unrounded; where it stands)}. Each has an integer part of its own, by which it is
        known again on any page, and decimals that rounding to nearest LIFTS with 1 to 7 of them: 0.15678955 above zero, 0.14321044 below."""
        put, part = {}, Decimal("0.15678955") if sign > 0 else Decimal("0.14321044")

        def new(at):
            n = 20000 + len(put)
            put[n] = (sign * (Decimal(n) + part), at)
            return put[n][0]

        def sentence(text, at):
            """A sentence of the checker holds the bound rounded to nearest with 4 decimals or more ("1.5" is 1.5000 without its zeros; test_phase19_sentences.py): so does the marked one."""
            def number(old):
                if not re.fullmatch(r"[-+]?\d+(?:\.\d+)?", old):
                    return old
                x = new(at + ", in words")
                return f"{x:{'+' if old[0] in '+-' else ''}.{max(len(old.partition('.')[2]), 4)}f}"
            return bounds._SAID.sub(lambda m: m[1] + number(m[2]) + (m[3] + number(m[4]) if m[3] else ""), text)

        def walk(x, at):
            for k, v in (list(x.items()) if isinstance(x, dict) else list(enumerate(x)) if isinstance(x, list) else ()):
                here = f"{at}.{k}" if isinstance(k, str) else at
                if isinstance(k, str) and self.PROVEN.match(k) and isinstance(v, (int, float)) and not isinstance(v, bool):
                    x[k] = float(new(here))
                elif isinstance(v, str) and k not in words._OWN:
                    x[k] = sentence(v, here)
                else:
                    walk(v, here)
        walk(r, "")
        return put

    @staticmethod
    def judged(x, verdict):
        """The same result with this verdict in all its places: a page says other things of a PASS than of a FAIL, and the recorded results do not have each kind with each verdict."""
        if isinstance(x, list):
            return [Bounds.judged(v, verdict) for v in x]
        if not isinstance(x, dict):
            return x
        return {k: verdict if verdict and k in ("verdict", "overall", "nominal", "status") and v in ("PASS", "FAIL", "INCONCLUSIVE") else Bounds.judged(v, verdict) for k, v in x.items()}

    @staticmethod
    def variants(base):
        """The recorded result, and what no recorded one has: a single rule without its summary (an old file), with one pair left out by its boxes, and with all of them; a seat with another
        solid that is clear by the box of the swept path."""
        yield base
        if "rule" in base and isinstance(base.get("pairs"), list) and base["pairs"]:
            old, one, all_ = (json.loads(json.dumps(base)) for _ in range(3))
            old.pop("summary", None)
            left = {"moving": "m", "obstacle": "o", "status": "PASS", "reason": "clear by its box", "pruned": {"bounding_box_lower_bound_mm": 7.5}}
            one["pairs"].append(left)
            one.setdefault("coverage", {}).update(pruned_pairs_lower_bound_mm=7.5, pairs_pruned=1)
            all_.update(pairs=[left], closest_approach=None, verdict="PASS")
            all_.setdefault("coverage", {}).update(pruned_pairs_lower_bound_mm=7.5, pairs_pruned=1)
            all_.pop("summary", None)
            yield from (old, one, all_)
        ops = [o for q in base.get("procedures") or [] for o in q.get("operations") or [] if o.get("kind") == "lift_off" and isinstance((o.get("requirement") or {}).get("result"), dict)]
        if ops:
            ops[0]["requirement"]["result"]["others"] = [{"obstacle": "far", "status": "PASS", "pruned_bound_mm": 7.5}]
            yield base

    def surfaces_of(self, r, tmp, flat):
        """Everything that the command line and the export write of a result: the page, what it prints (full and brief), the texts of the file that is written, the exported report.
        `flat`: are all its parts flat? Of curved ones nothing is called proven (words.py), so their bounds disappear; and a part whose file is not here counts as curved."""
        from unittest import mock
        with mock.patch.object(words, "doubtful", (lambda *a, **k: []) if flat else words.doubtful):
            return self._surfaces_of(r, tmp)

    def _surfaces_of(self, r, tmp):
        f, page = tmp / "r.json", tmp / "r.html"
        f.write_text(json.dumps(r))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            raw_report.main([str(f), "--out", str(page)])
            if r.get("kind") == "motioncheck.project_result":
                print(project_report.format_project_text(r, False), project_report.format_project_text(r, True))
            elif r.get("kind") == "motioncheck.comparison":
                print(compare.format_comparison_text(r))
            elif "rule" in r and r.get("pairs"):
                print(cli._fmt(r), cli._fmt_brief(r))
        made = {"page": visible(page.read_text()), "terminal": words.low(out.getvalue()), "file": "\n".join(strings(words.texts(r)))}
        if r.get("kind") == "motioncheck.project_result":
            (tmp / "p.toml").write_text('[project]\nname = "P"\nunits = "mm"\n[inputs]\na = "a.step"\n')
            x = Path(report.build(str(tmp / "p.toml"), [str(f)], dfma_results=[], out=str(tmp / "x.html"), historical=True)["path"])
            made["export"] = visible(x.read_text())
            for y in (x, Path(str(x) + ".claim.json")):
                y.unlink()
            (tmp / "e.json").write_text(json.dumps({"result": "PASS", "identity": {"files": []}}))
            with contextlib.redirect_stdout(io.StringIO()) as said, contextlib.redirect_stderr(io.StringIO()):
                pair.main(["--design-revision", "r", "--mechanical", str(f), "--electrical", str(tmp / "e.json"), "--html", str(tmp / "pair.html"), "--out", str(tmp / "pair.json")])
            made["pair"] = visible((tmp / "pair.html").read_text()) + words.low(said.getvalue()) + "\n".join(strings(json.loads((tmp / "pair.json").read_text())))
        return made

    def test_every_bound_of_every_kind_of_result(self):
        """Review of rc2, W2, as a class (lead): from the raw values of every kind of result to every number that any surface shows of them. shown <= bound, always; and what is shown nowhere is
        named. It does not matter how a page says it: beside the number, or in the heading of a column."""
        wrong, shown, held, kinds, seen = {}, {}, {}, set(), 0
        old, words._watching = words._watching, True
        try:
            with tempfile.TemporaryDirectory() as t:
                tmp = Path(t).resolve()
                for p, base in ((p, v) for p, r in self.recorded() for v in self.variants(r)):
                    ops = [o for q in base.get("procedures") or [] for o in q.get("operations") or []]
                    kinds |= {o.get("kind") for o in ops} | {q.get("kind") for q in base.get("requirements") or []} | {base.get("kind") or ("holes" if "holes" in base else "rule")}
                    kinds |= {"tolerance"} if any(q.get("tolerance") for q in base.get("requirements") or []) else set()
                    for sign, verdict, flat in ((1, None, True), (-1, None, True), (1, "PASS", True), (1, "FAIL", True), (1, "INCONCLUSIVE", True), (1, None, False), (-1, "PASS", False)):
                        r = self.judged(base, verdict)
                        put = self.marked(r, sign)
                        for _x, at in put.values():
                            held.setdefault(at, p.name)
                        for where, text in self.surfaces_of(r, tmp, flat).items():
                            for m in re.finditer(r"(?<![\d.])([-+−]?)(2\d{4})(?:\.(\d+))?(?![\d])", text):
                                if int(m[2]) not in put:
                                    continue
                                bound, at = put[int(m[2])]
                                x = Decimal(m[0].replace("−", "-"))
                                seen += 1
                                shown.setdefault(at, set()).add(where)
                                if x > bound:
                                    wrong.setdefault((where, at), []).append(f"{p.name}: {m[0]} for {bound}: ...{' '.join(text[max(0, m.start() - 60):m.start()].split())}")
        finally:
            words._watching = old
        self.assertEqual({k: v[:2] for k, v in wrong.items()}, {})
        self.assertGreater(seen, 1000)
        self.assertLessEqual({"swing", "slide", "lift_off", "tool_approach", "move", "clearance", "usb_mating", "tolerance", "rule", "holes", "motioncheck.comparison"}, kinds)
        silent = {}
        for at in set(held) - set(shown):
            silent.setdefault(next((k for k in self.NOT_SHOWN if re.search(k, at)), at), []).append(at)
        self.assertEqual(sorted(set(silent) - set(self.NOT_SHOWN)), [], "bounds that no surface shows: name them in NOT_SHOWN with the reason, or show them")
        self.assertEqual(sorted(set(self.NOT_SHOWN) - set(silent)), [], "named, but shown or gone")

    # a sentence that states something of every place, angle or case; and the fields of the checker in which that is no promise of a gap
    MEANS = re.compile(r"\b(?:any|every|all|never|always|whole|entire|everywhere|throughout|guaranteed|none|beyond|at no)\b|\bno (?:\w+ ){0,2}(?:at|within|in|for|over) ", re.I)
    NO_PROMISE = {"basis", "assumptions", "not_claimed", "definition", "semantic", "frame", "name", "why", "kind", "witnesses", "sections",        # typed by the user, or what is assumed, left open or drawn
                  "message", "next_step", "text", "correction", "code",                                                            # why it failed or is open, and what to do
                  "contact_possible_note", "counts_note", "extremal_points_note", "location_note", "travel_bracket_note"}           # how a number is counted

    def promised(self, x, key=None):
        """[(field, sentence)] of the checker in one check."""
        if isinstance(x, dict):
            return [y for k, v in x.items() if k not in self.NO_PROMISE for y in self.promised(v, k)]
        if isinstance(x, list):
            return [y for v in x for y in self.promised(v, key)]
        return [(key, x)] if isinstance(x, str) and len(x.split()) > 3 and self.MEANS.search(x) and not x.lstrip().startswith(("basis: ", "required: ", "assumed: ", "change: ", "requirement ")) else []

    def designers(self, x, key=None):
        """The reasons that the designer typed for one check: every `basis` in its definition, which holds the project's own text (and in nothing that the checker writes)."""
        if isinstance(x, dict):
            return {y for k, v in x.items() for y in self.designers(v, k)}
        if isinstance(x, list):
            return {y for v in x for y in self.designers(v, key)}
        return {x} if key == "basis" and isinstance(x, str) and x.strip() else set()

    def every_surface(self, r, tmp):
        """What `_surfaces_of` makes, and the comparison (text and page) and the archive."""
        from motioncheck import archive
        c = compare.compare(r, r)
        return {k: v for k, v in self._surfaces_of(r, tmp).items() if k != "file"} | {
            "comparison": compare.format_comparison_text(c), "comparison page": visible(words.out(project_report.render_comparison(c))),
            "archive": visible((Path(archive.write_archive(r, types.SimpleNamespace(path=None, lock_path=None), str(tmp / "archive"))) / "report.html").read_text())}

    def test_a_part_that_was_left_out_is_named_as_that(self):
        """Independent review of the rc4 packages, W1: the exported report of a lift-off, a slide and a hinge named every part that was there under "Against", a beam too that the check had been told
        to leave out, and that is in the way. Every recorded kind of check that says what it looked at, with one more part that it did not: left out by `exclude` (the record has that role), or
        only among the parts of the state (`obstacles` is a list without it). Every surface names it as not checked, and none names it as what the check was made against. The part has a name of its
        own, so that no other check of the file can answer for this one. (test_phase19_audit.Coverage runs the reviewer's scene for real.)"""
        kinds, old, name = {}, words._watching, "beam_left_out"
        gone = "@1:" + name
        try:
            with tempfile.TemporaryDirectory() as t:
                tmp = Path(t).resolve()
                for p, raw in self.recorded():
                    if raw.get("kind") != "motioncheck.project_result":
                        continue
                    for at in [(None, i) for i in range(len(raw.get("requirements") or []))] + [
                            (i, j) for i, q in enumerate(raw.get("procedures") or []) for j in range(len(q.get("operations") or []))]:
                        for way in ("exclude", "not_named"):
                            r = json.loads(json.dumps({k: v for k, v in raw.items() if k != "comparison"}))
                            o = r["requirements"][at[1]] if at[0] is None else r["procedures"][at[0]]["operations"][at[1]]
                            q, kind = o if at[0] is None else o.get("requirement") or {}, o.get("kind")
                            state = q.get("record") or {}
                            for step in ("binding", "current", "context", "state"):
                                state = state.get(step) or {}
                            if not (q.get("record") or {}).get("occurrences") or way == "not_named" and not isinstance(state.get("present"), list) or kinds.get((kind, way), 0) >= 2:
                                continue
                            if way == "exclude":
                                q["record"]["occurrences"].append({"role": "exclude", "selection": "alias", "aliases": ["x"], "solids": [gone], "count": 1})
                            if isinstance(state.get("present"), list):
                                state["present"].append(gone)
                            kinds[kind, way] = kinds.get((kind, way), 0) + 1
                            for where, text in self.every_surface(r, tmp).items():
                                text = " ".join(text.split())
                                with self.subTest(p.name, check=at, kind=kind, way=way, surface=where):
                                    said = rf"(?i)not checked\b:?[^.;]*\b{name}\b[^.;]*, left out in the check"
                                    self.assertRegex(text, said)
                                    rest = re.sub(rf"(?i)not against [^.]*\b{name}\b", "", re.sub(said, "", text))
                                    rest = rest.replace(f"exclude alias x 1 1 solid key(s){gone}", "")               # (the table of the record: its row of the role `exclude`)
                                    self.assertNotRegex(rest, rf"(?i)\bagainst\b[^.;]*\b{name}\b")
                            f = next(f for f in evidence.build_evidence(r, "/r.json", origin="imported")["findings"] if f["json_path"].startswith(
                                f"requirements[{at[1]}]" if at[0] is None else f"procedures[{at[0]}].operations[{at[1]}]"))
                            self.assertNotIn(gone, f["coverage"]["against"])
                            self.assertIn({"solid": gone, "why": "excluded" if way == "exclude" else "not_named"}, f["coverage"]["left_out"])
        finally:
            words._watching = old
        steps = ("move", "tool_approach", "swing", "slide", "lift_off", "clearance")
        self.assertEqual({(k, w) for k in steps for w in ("exclude", "not_named")} - set(kinds), set())
        self.assertEqual({(k, "exclude") for k in ("usb_mating", "pcb_mounting")} - set(kinds), set())

    def test_a_long_list_of_parts_that_were_left_out(self):
        """docs/WORKBENCH.md: a short line names the first 12 and the number of the others; the full list is in the exported report under "What each check was made against", and in the terminal's text
        without --brief. By hand: 15 parts come to the state, after the n that this check has left out already (the state less what the roles of its record looked at; `exclude` is no such role), so the first 12 and "3 + n more"."""
        names, old = [f"extra_{i:02d}" for i in range(15)], words._watching
        try:
            with tempfile.TemporaryDirectory() as t:
                for _p, raw in self.recorded():
                    q = next((o["requirement"] for q in raw.get("procedures") or [] for o in q.get("operations") or [] if o.get("kind") == "tool_approach" and o.get("requirement")), None)
                    if q:
                        break
                there = q["record"]["binding"]["current"]["context"]["state"]["present"]
                n = len(set(there) - {k for o in q["record"]["occurrences"] if o["role"] != "exclude" for k in o["solids"]})
                there += ["@1:" + x for x in names]
                raw.pop("comparison", None)
                every = self.every_surface(raw, Path(t).resolve())
                brief = project_report.format_project_text(raw, True)
        finally:
            words._watching = old
        short = f"{names[10 - n]}, {names[11 - n]} and {3 + n} more, left out in the check"
        self.assertIn(short, brief)
        self.assertNotIn(names[-1], brief)
        for where in ("terminal", "page", "archive", "export"):
            with self.subTest(where):
                self.assertIn("extra_12, extra_13 and extra_14, left out in the check", " ".join(every[where].split()))
        self.assertIn(short, " ".join(every["export"].split()))                              # on the first page
        self.assertIn(short, " ".join(every["comparison"].split()))

    def test_no_sentence_promises_what_is_not_proven(self):
        """The page of the command line for the frozen rc4 called a swing INCONCLUSIVE, not proven, and said below: "Claim: ... no interpenetration at any angle". A control that looks for the word
        "proven" misses that. So: of a check that was lowered, no sentence of the checker that states something for any, every or the whole stands on any surface, but where its own line says that it
        is the checker's own word and not proven. Every kind of check; each result as the checker made it and lowered now, and as rc4 had lowered and recorded it."""
        from motioncheck import archive
        from workbench.tests.test_evidence import checkers
        flat = lambda t: re.sub(r"\s+", " ", re.sub(r"[-+−]?\d[\d.,]*(?:e-?\d+)?", "#", t)).lower()  # noqa: E731
        old, words._watching, kinds, seen, wrong = words._watching, True, set(), 0, {}
        try:
            with tempfile.TemporaryDirectory() as t:
                tmp = Path(t).resolve()
                for p, raw in self.recorded():
                    if raw.get("kind") != "motioncheck.project_result":
                        continue
                    own = checkers(raw)
                    for form in (own, *([raw] if "not_proven" in raw else [])):
                        r = json.loads(json.dumps({k: v for k, v in form.items() if k != "comparison"}))
                        words._typed.clear()
                        for f in words._files(r):
                            words._solids.pop(f[2], None)                                      # nobody has looked: every part counts as curved
                        words.qualify(r)
                        low = {x["id"] for x in (r.get("not_proven") or {}).get("checks") or [] if x.get("checker_verdict") == "PASS"}
                        ops = {f"{q['id']}/{o['id']}": o for q in own.get("procedures") or [] for o in q.get("operations") or []}
                        some = [(i, {**ops.get(i, {}), "requirement": q}) for i, q in words._checks(own) if i in low]
                        if not some:
                            continue
                        kinds |= {ops[i]["kind"] if i in ops else q["requirement"].get("kind") for i, q in some} | ({"tolerance"} if any(q["requirement"].get("tolerance") for _i, q in some) else set())
                        c = compare.compare(r, r)
                        made = {k: v for k, v in self._surfaces_of(r, tmp).items() if k != "file"}
                        made |= {"comparison": compare.format_comparison_text(c), "comparison page": visible(words.out(project_report.render_comparison(c))),
                                 "archive": visible((Path(archive.write_archive(r, types.SimpleNamespace(path=None, lock_path=None), str(tmp / "archive"))) / "report.html").read_text()),
                                 "file": "\n".join(strings({"r": without(r)}))}
                        # what the designer gave as a reason is not the checker's to prove. A line of the checker can repeat it: only that text goes, the rest of the line is looked at as before
                        reasons = sorted({flat(b) for _i, q in words._checks(own) for b in self.designers(q.get("definition"))}, key=len, reverse=True)
                        own_only = lambda y: functools.reduce(lambda z, b: z.replace(b, " "), reasons, y)  # noqa: E731
                        lines = {where: [own_only(flat(x)) for x in text.split("\n")] for where, text in made.items()}
                        may = {flat(x) for i, q in words._checks(own) if i not in low for _k, x in self.promised(q)}            # what a check beside it says that was not lowered (a hole pattern)
                        for i, q in some:
                            for key, x in self.promised(q):
                                if flat(x) in may:
                                    continue
                                y = own_only(flat(x))
                                m = self.MEANS.search(y)
                                if not m and y != flat(x):                              # it promised something in the words of the designer alone
                                    continue
                                bit = y[max(m.start() - 25, 0):m.end() + 25] if m else y[:60]
                                seen += 1
                                for where, ls in lines.items():
                                    for line in ls:
                                        if bit in line and "not proven" not in line:
                                            wrong.setdefault((where, key, bit), f"{p.name} {i}: {line[max(line.index(bit) - 60, 0):][:200]}")
        finally:
            words._watching = old
            words._typed.clear()
        self.maxDiff = None
        self.assertEqual("\n".join(f"{k}: {v}" for k, v in wrong.items()), "")
        self.assertGreater(seen, 100)
        self.assertLessEqual({"swing", "slide", "lift_off", "move", "tool_approach", "clearance", "usb_mating", "tolerance"}, kinds)

    def test_upper_statements_go_up(self):
        """"<= x" and "at most x": the margin of a failure without a measured dimension, and the volume that a certificate allows. shown >= bound, with decimals that rounding to nearest lowers."""
        seen = 0
        for p, base in self.recorded():
            for sign, part in ((1, "0.14321044"), (-1, "0.15678955")):
                r, put = json.loads(json.dumps(base)), {}
                for q in [*(r.get("requirements") or []), *(o.get("requirement") or {} for x in r.get("procedures") or [] for o in x.get("operations") or [])]:
                    for it in [i for i in q.get("items") or [] if isinstance(i, dict)] if r.get("kind") == "motioncheck.project_result" and isinstance(q, dict) else ():
                        n = 20000 + len(put)
                        put[n] = sign * (Decimal(n) + Decimal(part))
                        it.update(margin_mm=float(put[n]), margin_kind="at_most", status="FAIL")
                        q.update(verdict="FAIL", margin={"margin_mm": float(put[n]), "item": it.get("key")})
                if not put:
                    continue
                for text in (visible(words.out(project_report.render_project(r), r)),):
                    for m in re.finditer(r"≤\s*([-+]?)(2\d{4})\.(\d+)", text):
                        seen += 1
                        self.assertGreaterEqual(Decimal(m[1] + m[2] + "." + m[3]), put[int(m[2])], (p.name, m[0]))
        self.assertGreater(seen, 50)
        for volume in ("0.0012", "0.12344"):
            said = words.low(f"the section certificate allows at most {volume} mm^3 with b")
            self.assertGreater(Decimal(re.search(r"at most ([\d.]+)", said)[1]), Decimal(volume))
        self.assertEqual([bounds.upper_text(x, 3, True) for x in (0.2, 0.2004, -0.0004, -0.2)], ["+0.201", "+0.201", "+0.000", "-0.199"])
        self.assertEqual([bounds.lower_text(x, 4, True) for x in (0.2023496, 0.00004, -0.00004, 0.0)], ["+0.2023", "+0.0000", "-0.0001", "-0.0001"])

    def test_no_code_writes_a_bound_past_the_one_place(self):
        """What no result reaches: the sources. Every expression that puts a bound into a text goes through bounds.py (lower_text, by the names that the pages have for it), or stands in a sentence
        that bounds._SAID reads when it is printed. The pinned modules are read as well: their sentences have to be known, and hold 4 decimals or more."""
        import ast
        # (proven_text: bounds.text, for what the server certified; _mm of report.py prints every digit and rounds nothing)
        one_place = re.compile(r"\b(?:_low|fmt_bound|fmt_said|_mm_f|F|G|lower_text|floor_text|_least|proven_text)\(|\b_mm\(m\.get\('proved_mm'\), dp=dp\)")
        a_bound = re.compile(r"proved_bound|pruned_bound|lower_bound|margin_proved|proved_margin|\bproved_mm\b")
        no_text = re.compile(r"data-mc|_sub\(")
        own_way = {("project.py", "res")}                                          # pinned: words.watch wraps its _write
        past, spec, seen = [], [], 0
        for p in [*sorted((APP / "motioncheck").rglob("*.py")), *sorted((APP / "workbench" / "server").rglob("*.py"))]:
            if p.name in ("bounds.py", "words.py"):
                continue
            for n in ast.walk(ast.parse(p.read_text())):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("dump", "dumps") and getattr(n.func.value, "id", "") == "json" and p.parent.name != "server":
                    what = ast.unparse(n.args[0])
                    if re.fullmatch(r"res|cmp|p|result|doc", what) and (p.name, what) not in own_way:
                        past.append(f"{p.name}:{n.lineno}: json of {what}, not words.texts({what})")
                if not isinstance(n, ast.JoinedStr):
                    continue
                before = ""
                for v in n.values:
                    if isinstance(v, ast.Constant):
                        before += v.value
                        continue
                    expr = ast.unparse(v.value)
                    if a_bound.search(expr) and not isinstance(v.value, (ast.IfExp, ast.JoinedStr)) and " if " not in expr:
                        seen += 1
                        sentence = "0.1234" in bounds._SAID.sub(lambda m: m[0].replace(m[2], "0.1234"), html.unescape(before) + "7.7777") and bounds._SAID.search(html.unescape(before) + "7.7777")
                        if not one_place.search(expr) and not sentence and not no_text.search(expr):
                            past.append(f"{p.name}:{v.lineno}: ...{before[-50:]!r} {{{expr[:70]}}}")
                        form = v.format_spec.values[0].value if v.format_spec and isinstance(v.format_spec.values[0], ast.Constant) else ""
                        digits = re.search(r"\.(\d+)f", form)
                        if digits and int(digits[1]) < 4 or form.endswith("g"):
                            spec.append(f"{p.name}:{v.lineno}: {form}")
                    before += "\x01"
        self.assertEqual(past, [])
        self.assertEqual(spec, [], "a sentence with fewer than 4 decimals: bounds.said takes too little off")
        self.assertGreater(seen, 25)

    def test_the_test_above_finds_a_cell_that_is_rounded_to_nearest(self):
        """(What it is for: with the pages as they were, it fails.)"""
        from unittest import mock

        from motioncheck import seat_report, slide_report
        r = self.judged(json.loads((APP / "workbench" / "tests" / "fixtures" / "results" / "jam.json").read_text()), None)
        put = self.marked(r, 1)
        with tempfile.TemporaryDirectory() as t, mock.patch.object(slide_report, "_low", seat_report._mm):
            text = self.surfaces_of(r, Path(t).resolve(), True)["page"]
        over = [m[0] for m in re.finditer(r"(?<![\d.])(2\d{4})\.\d+", text) if int(m[1]) in put and Decimal(m[0]) > put[int(m[1])][0]]
        self.assertTrue(over)

    def test_whatever_module_prints(self):
        """The stream of the bare command line itself: a sentence of any module, also of the pinned ones, and a point keeps its places."""
        code = ("from motioncheck import words; words.print_low(); print('[x] proven >= 0.2024 mm over the stroke\\npruned (>= 1.5000 mm)\\nmargin -0.0000 mm at (1.00, -0.00, 2.00)\\n"
                "basis: proven >= 0.2024 mm, says the drawing')")
        r = subprocess.run([sys.executable, "-B", "-c", code], cwd=APP, env={**os.environ, words.RUN_TWICE: "", "PYTHONDONTWRITEBYTECODE": "1"}, capture_output=True, text=True)
        a, b, c, d = r.stdout.splitlines()
        self.assertLess(Decimal(re.search(r">= ([\d.]+)", a)[1]), Decimal("0.20235"))
        self.assertLess(Decimal(re.search(r">= ([\d.]+)", b)[1]), Decimal("1.49995"))
        self.assertEqual(c, "margin below 0 by less than 0.0001 mm at (1.00, 0.00, 2.00)")
        self.assertEqual(d, "basis: proven >= 0.2024 mm, says the drawing")                              # the user's own words

    def test_curved_parts_have_no_bound(self):
        self.assertEqual(words.said("limiting: a / b: margin +0.2000 mm; proven >= +0.2000 mm"), "limiting: a / b: margin +0.2000 mm; not proven")
        self.assertEqual(words.said("proved over the whole range: margin >= +0.1000 mm"), "not proven over the whole range")
        self.assertNotIn("unproven >=", words.said("proven >= 0.3 mm over the stroke"))

    def test_one_rule_for_both(self):
        from workbench.server import bounds as served
        self.assertEqual(served.said.__code__.co_code, bounds.said.__code__.co_code)
        self.assertEqual(Path(served._FILE).resolve(), (APP / "motioncheck" / "bounds.py").resolve())


# ---------------------------------------------------------------------------------------------------------------- W3
class Whose(unittest.TestCase):
    """Two projects A and B with a result each. The report is asked for in every project, for every result; the projects are where they were, renamed, moved, edited or gone.
    Title, heading and command name the project of the RESULT, by its record, or say that it is not known."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="mc-whose-")).resolve()
        self.addCleanup(shutil.rmtree, self.d, True)
        base = json.loads((APP / "workbench" / "examples" / "designer" / "revA.json").read_text())
        for k, name in (("a", "Alpha extraction"), ("b", "Beta passage")):
            f = self.d / k
            f.mkdir()
            (f / f"{k}.step").write_text(k)
            (f / f"{k}.toml").write_text(f'[project]\nname = "{name}"\nunits = "mm"\n[inputs]\na = "{k}.step"\n')
            r = json.loads(json.dumps(base))
            r["project"].update(file=str(f / f"{k}.toml"), name=name, sha256=self.sha(f / f"{k}.toml"))
            r["inputs"][0].update(file=str(f / f"{k}.step"), sha256=self.sha(f / f"{k}.step"))
            (self.d / f"{k}.json").write_text(json.dumps(r))

    @staticmethod
    def sha(p):
        import hashlib
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()

    def ask(self, project, result, **more):
        self.asked = getattr(self, "asked", 0) + 1
        page = Path(report.build(str(project), [str(result)], dfma_results=[], out=str(self.d / f"o{self.asked}.html"), historical=True, **more)["path"]).read_text()
        text = visible(page)
        command = re.search(r"bin/motioncheck project check ([^\n]*?)(?:\. Without the Workbench| *\n)", text)
        return re.search(r"<title>(.*?)</title>", page)[1], re.search(r"<h1>(.*?)</h1>", page)[1], command and command[1].strip().rstrip("."), text

    def test_every_pair(self):
        names = {"a": "Alpha extraction", "b": "Beta passage"}
        for asked in "ab":
            for of in "ab":
                with self.subTest(asked=asked, result=of):
                    title, h1, command, text = self.ask(self.d / asked / f"{asked}.toml", self.d / f"{of}.json")
                    self.assertEqual((title, h1), (f"{of}.step, with the requirements of project {names[of]}",) * 2)
                    self.assertEqual(command, f'"$FOLDER/{of}.toml" --input a="$FOLDER/{of}.step"')
                    if asked == of:
                        self.assertNotIn("of another project", text)
                    else:
                        self.assertIn(f"The checks on this page and their requirements are those of {names[of]} ({of}.toml). This page was asked for in {names[asked]}, and it says nothing about", text)
                        self.assertNotIn(f"requirements of project {names[asked]}", text)

    def test_a_project_that_is_no_longer_where_it_was(self):
        a = self.d / "a" / "a.toml"
        renamed = a.with_name("renamed.toml")
        os.rename(a, renamed)                                                               # the same bytes under another name: that file is the one to run
        title, _h1, command, _text = self.ask(renamed, self.d / "a.json")
        self.assertEqual((title, command), ("a.step, with the requirements of project Alpha extraction", '"$FOLDER/renamed.toml" --input a="$FOLDER/a.step"'))
        title, _h1, command, text = self.ask(self.d / "b" / "b.toml", self.d / "a.json")    # asked for elsewhere: the file of the record is gone
        self.assertEqual((title, command), ("a.step, with the requirements of project Alpha extraction", None))
        self.assertIn("No command to repeat this result is printed: its project file a.toml is no longer where it was", text)
        renamed.write_text(renamed.read_text() + "# edited\n")                              # renamed and edited: nobody knows whether it is the same project
        self.assertIsNone(self.ask(renamed, self.d / "a.json")[2])
        shutil.move(str(self.d / "b"), str(self.d / "moved"))                               # the whole folder
        self.assertEqual(self.ask(self.d / "moved" / "b.toml", self.d / "b.json")[2], '"$FOLDER/b.toml" --input a="$FILE1"')

    def test_an_edited_project_keeps_the_name_of_the_record(self):
        a = self.d / "a" / "a.toml"
        a.write_text(a.read_text().replace("Alpha extraction", "Something else"))
        title, h1, command, _text = self.ask(a, self.d / "a.json")
        self.assertEqual((title, h1, command), ("a.step, with the requirements of project Alpha extraction",) * 2 + ('"$FOLDER/a.toml" --input a="$FOLDER/a.step"',))

    def test_a_result_that_does_not_name_its_project(self):
        r = json.loads((self.d / "a.json").read_text())
        for gone, title, why in ((("name",), "a.step, with the requirements of project a.toml", None),
                                 (("file", "name"), "a.step, with the requirements of a project that the result does not name", "the result does not name its project file"),
                                 (("file",), "a.step, with the requirements of project Alpha extraction", "the result does not name its project file")):
            x = json.loads(json.dumps(r))
            for k in gone:
                x["project"].pop(k)
            (self.d / "x.json").write_text(json.dumps(x))
            got, _h1, command, text = self.ask(self.d / "b" / "b.toml", self.d / "x.json")
            self.assertEqual(got, title)
            self.assertEqual(command, '"$FOLDER/a.toml" --input a="$FOLDER/a.step"' if why is None else None)
            if why:
                self.assertIn(why, text)
            self.assertNotIn("Beta passage</", got)

    # every field in which two projects can differ, each with a word of its own: ALFA... in the one, BETA... in the other
    FIELDS = ("NAME", "FILE", "FOLDER", "STEP", "PART", "REQ", "BASIS", "PERSON", "REVISION", "SOURCE", "PROC", "OPER", "STATE", "TOLERANCE", "DFMAJOINT", "DFMARESULT", "OTHERRESULT", "LOCK")

    def twin(self, w):
        """A project whose every name, person, basis and file carries the word w, with its STEP file, lock file, fastener project and result, another result, and a result of its own."""
        d = self.d / f"{w}FOLDER"
        (d / "results").mkdir(parents=True)
        (d / f"{w}STEP.step").write_text(w)
        toml = d / f"{w}FILE.toml"
        toml.write_text(f'[project]\nname = "{w}NAME"\nunits = "mm"\ndesign_revision = "{w}REVISION"\n[inputs]\n{w.lower()}role = "{w}STEP.step"\n[parts]\n{w}PART = {{ input = "{w.lower()}role", select = "x" }}\n'
                        f'[[tolerance]]\nid = "{w}TOLERANCE"\nconfirmed_by = "{w}PERSON"\nsource = "{w}SOURCE"\n[[requirement]]\nid = "{w}REQ"\nkind = "clearance"\nbasis = "{w}BASIS"\n')
        (d / f"{w}FILE.lock.json").write_text(json.dumps({"note": f"{w}LOCK"}))
        (d / f"{w}FILE.dfma.toml").write_text(f'[project]\nname = "{w}DFMAJOINT"\n')
        (d / "results" / f"{w}DFMARESULT.json").write_text(json.dumps({"tool": "mcdfma", "command": "check", "verdict": "PASS", "joints": [{"id": f"{w}DFMAJOINT"}]}))
        r = json.loads((APP / "workbench" / "examples" / "designer" / "revA.json").read_text())
        r["project"].update(file=str(toml), name=f"{w}NAME", sha256=self.sha(toml))
        r["design_revision"] = f"{w}REVISION"
        r["inputs"][0].update(role=f"{w.lower()}role", file=str(d / f"{w}STEP.step"), sha256=self.sha(d / f"{w}STEP.step"))
        q = r["procedures"][0]
        q.update(id=f"{w}PROC")
        q["operations"][0].update(id=f"{w}OPER", state=f"{w}STATE")
        q["operations"][0]["requirement"].update(id=f"{w}REQ")

        def reasons(x):
            for k, v in (x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ()):
                if k == "basis" and isinstance(v, str):
                    x[k] = f"{w}BASIS, confirmed by {w}PERSON, {w}SOURCE"
                else:
                    reasons(v)
        reasons(r)
        self.assertTrue(report._is_dfma_result((d / "results" / f"{w}DFMARESULT.json").read_bytes()))      # (else the export would pass over it anyway)
        (d / "results" / f"{w}OTHERRESULT.json").write_text(json.dumps(r))
        (self.d / f"{w}.json").write_text(json.dumps(r))
        return toml

    # how the page may name the project that it was asked for in: only so
    LABELLED = re.compile(r"asked for|not the selected project|^\s*\[content\]")

    def loose(self, page, w):
        """Every line of a page, its hidden parts included, that has a word of the project w and does not say whose it is."""
        hidden = "\n".join(f"[content] {html.unescape(x)}" for x in re.findall(r'content="([^"]*)"', page))
        attributes = "\n".join(html.unescape(x) for x in re.findall(r"<(?!meta)[^>]*>", page))
        rows = visible(re.sub(r"</t[dh]>", " | ", re.sub(r"<t[dh]\b[^>]*>", "", page)))                               # a row of a table is one line: its first cell says whose file it names
        return [x.strip()[:160] for x in (rows + "\n" + hidden + "\n" + attributes).split("\n") if re.search(rf"{w}[A-Z]|{w.lower()}role", x) and not self.LABELLED.search(x)]

    def test_everything_about_a_project_is_about_the_one_of_the_result(self):
        """Review of rc2, W3, as a class (lead): title, inputs, requirements, command, lock file, fastener part, limits, who confirmed, file names, the hidden claim."""
        alfa, beta = self.twin("ALFA"), self.twin("BETA")
        for historical in (True, False):
            for extra in ({"dfma_results": None}, {"dfma_results": [str(beta.parent / "results" / "BETADFMARESULT.json")]}):
                with self.subTest(historical=historical, extra=bool(extra["dfma_results"])):
                    made = Path(report.build(str(beta), [str(self.d / "ALFA.json")], historical=historical, **extra)["path"])
                    page = made.read_text()
                    self.assertEqual(self.loose(page, "BETA"), [])
                    text = visible(page)
                    self.assertTrue(made.name.startswith("ALFASTEP "), made.name)                                       # the file is called by what was checked
                    self.assertIn("ALFASTEP.step, with the requirements of project ALFANAME", text)
                    self.assertIn('bin/motioncheck project check "$FOLDER/ALFAFILE.toml" --input alfarole="$FOLDER/ALFASTEP.step"', text)
                    self.assertRegex(text, r"project this report was asked for\s+BETAFILE\.toml")
                    self.assertRegex(text, r"project of the result\s+ALFAFILE\.toml")
                    self.assertNotIn("this project", text)
                    self.assertNotIn("Fastener diagnostics", text)
                    claim = report.stamp_of(page.encode())
                    self.assertEqual((claim["result_project"], claim["project"]), ("ALFAFILE.toml", "BETAFILE.toml"))
                    self.assertFalse(claim["current"])
                    if extra["dfma_results"]:
                        self.assertIn("Not taken in: BETADFMARESULT.json, named with the project this report was asked for.", text)
        # the control: asked for in its own project, all of it is there, and nothing of the other one
        page = Path(report.build(str(alfa), [str(self.d / "ALFA.json")], dfma_results=[], historical=True)["path"]).read_text()
        text = visible(page)
        self.assertEqual(self.loose(page, "BETA"), [])
        for word in ("ALFANAME", "ALFASTEP", "ALFAFILE.toml", "ALFAREQ", "ALFABASIS, confirmed by ALFAPERSON, ALFASOURCE", "ALFAFILE.dfma.toml", "input alfarole declared by the project"):
            self.assertIn(word, text)
        self.assertNotIn("asked for", text)

    def test_the_same_file_in_another_place_is_the_same_project(self):
        """One project is one project file: moved, renamed or copied, with the same bytes, it is not "another project"; with one byte changed it is."""
        alfa = self.twin("ALFA")
        moved = self.d / "elsewhere" / "renamed.toml"
        moved.parent.mkdir()
        shutil.copyfile(alfa, moved)
        text = visible(Path(report.build(str(moved), [str(self.d / "ALFA.json")], dfma_results=[], historical=True)["path"]).read_text())
        self.assertNotIn("asked for", text)
        self.assertNotIn("of another project", text)
        self.assertIn("it was calculated when the project file was in another place", text)
        self.assertIn("SAME PROJECT FILE, IN ANOTHER PLACE", text)
        self.assertIn('project check "$FOLDER/renamed.toml" --input alfarole="$FILE1"', text)                   # (the STEP file stayed where it was)
        self.assertIn("FILE1 to the file ALFASTEP.step", text)
        moved.write_text(moved.read_text() + "\n")
        text = visible(Path(report.build(str(moved), [str(self.d / "ALFA.json")], dfma_results=[], historical=True, out=str(self.d / "o.html"))["path"]).read_text())
        self.assertIn("As recorded, of another project.", text)

    def test_without_a_result(self):
        page = visible(Path(report.build(str(self.d / "a" / "a.toml"), [], dfma_results=[], out=str(self.d / "o.html"))["path"]).read_text())
        self.assertIn("To check this project: in the folder", page)


# ---------------------------------------------------------------------------------------------------------------- E
PYTHONS = re.compile(r"unhashable|'(?:NoneType|dict|list|int|str|float|bool)'|\bobject (?:is|has) (?:not|no)\b|Traceback|not supported between|positional argument|list indices|string indices|"
                     r"^'[\w.]+'$|\bNoneType\b|expected str|Error: |must be (?:str|string|int|real number|bytes|None)\b[^.]{0,30}, not |argument of type|has no attribute", re.I)


class Answers(unittest.TestCase):
    """A file can hold anything, and an answer is a sentence. Refusals of the export and of the loader are ValueErrors and ReportRefused; everything else would be a text of Python."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="mc-odd-")).resolve()
        self.addCleanup(shutil.rmtree, self.d, True)
        (self.d / "a.step").write_text("a")
        (self.d / "p.toml").write_text('[project]\nname = "P"\nunits = "mm"\n[inputs]\na = "a.step"\n')

    def test_a_comparison_by_itself(self):
        (self.d / "c.json").write_text(json.dumps({"kind": "motioncheck.comparison", "schema": 1, "before": {}, "after": {}, "verdict": {"overall": {"before": "FAIL", "after": "PASS"}},
                                                   "requirements": [], "summary": {}}))
        for historical in (True, False):
            with self.assertRaises(report.ReportRefused) as e:
                report.build(str(self.d / "p.toml"), [str(self.d / "c.json")], dfma_results=[], out=str(self.d / "o.html"), historical=historical)
            self.assertEqual(e.exception.code, "comparison_not_a_result")
            self.assertIn("c.json is a comparison of two results, and a report is about one result", str(e.exception))
        self.assertFalse((self.d / "o.html").exists())

    def places(self, x, path=()):
        """Every place of a document, down to the fifth level, one of each list."""
        yield path
        if len(path) < 6:
            for k, v in (x.items() if isinstance(x, dict) else list(enumerate(x))[:1] if isinstance(x, list) else ()):
                yield from self.places(v, (*path, k))

    #: The one place where a damaged file still ends in an internal error, and not in a sentence: a recorded comparison in which `not_established` is no list of objects. *Save report* iterates over it
    #: (report.py, the table of the comparison) and raises; no page is written, and the window reads the same file. See KNOWN_ISSUES.md. Found on rc5, and in rc4 as well.
    KNOWN = ("report", ("comparison", "requirements", 0, "transition", "not_established"))

    def test_the_known_place_still_ends_in_the_internal_error(self):
        """The entry above has to go when it is repaired: this test is then red."""
        for value in (-1.5, 3, True, "x", [None]):
            with self.subTest(value=value):
                doc = json.loads((APP / "workbench" / "examples" / "designer" / "revB.json").read_text())
                doc["project"].update(file=str(self.d / "p.toml"), name="P")
                at = doc
                for k in self.KNOWN[1][:-1]:
                    at = at[k]
                self.assertIsInstance(at["not_established"], list)                          # (undamaged it is a list)
                at["not_established"] = value
                (self.d / "k.json").write_text(json.dumps(doc))
                with self.assertRaises((TypeError, AttributeError)):
                    report.build(str(self.d / "p.toml"), [str(self.d / "k.json")], dfma_results=[], out=str(self.d / "k.html"), historical=True)
                self.assertFalse((self.d / "k.html").exists())
                evidence.load_evidence_bytes(str(self.d / "k.json"), (self.d / "k.json").read_bytes(), origin="run")

    def test_a_value_of_another_kind_anywhere(self):
        base = json.loads((APP / "workbench" / "examples" / "designer" / "revB.json").read_text())
        base["project"].update(file=str(self.d / "p.toml"), name="P")
        for bulky in ("profile", "witnesses"):
            json.dumps(base.pop(bulky, None))
        rng, tried, odd = random.Random(7), 0, []
        places = [p for p in self.places(base) if p]
        first = [p for p in places if len(p) == 1]                                           # every field of the result itself with every value, and a sample of the rest (all of them were tried
        rest = rng.sample([p for p in places if len(p) > 1], 160)                              # once when this was written: 6440 documents)
        for path in [*first, *rest]:
            values = [{}, {"a": 1}, [], [None], None, "x", "", 3, -1.5, True, [[]]]
            for value in values if len(path) == 1 else rng.sample(values, 2):
                doc = json.loads(json.dumps(base))
                at = doc
                for k in path[:-1]:
                    at = at[k]
                at[path[-1]] = value
                f = self.d / "r.json"
                f.write_text(json.dumps(doc))
                tried += 1
                for name, call in (("report", lambda: report.build(str(self.d / "p.toml"), [str(f)], dfma_results=[], out=str(self.d / f"o{tried}.html"), historical=True)),
                                   ("window", lambda: evidence.load_evidence_bytes(str(f), f.read_bytes(), origin="run"))):
                    try:
                        call()
                    except (report.ReportRefused, ValueError) as e:
                        if PYTHONS.search(str(e)):
                            odd.append((name, path, value, f"{type(e).__name__}: {e}"[:110]))
                    except Exception as e:  # noqa: BLE001 - that is what is looked for
                        if (name, path) != self.KNOWN:
                            odd.append((name, path, value, f"{type(e).__name__}: {e}"[:110]))
        self.assertGreater(tried, 400)
        self.assertEqual(odd, [], len(odd))


class Routes(unittest.TestCase):
    """Every route that takes a body or a path gets values of another kind, and files that hold something else than their name says. No answer is an internal error or a text of Python."""

    POSTS = ("channel/probe", "model/load", "measure", "probe", "evidence/load", "claim", "jobs", "preflight/destination", "stale", "authoring/new", "authoring/apply", "dfma/result",
             "dfma/profile", "dfma/apply", "dfma/selection", "features", "report/bundle", "examples/copy", "projects/copy", "recent", "units", "stacks/compute", "stacks/save", "stacks/new",
             "stacks/delete", "stacks/record", "modules/autoscan/confirm", "modules/autoscan/jobs", "modules/autoscan/review", "modules/ecad/review", "modules/ecad/scene", "modules/printability/review_bundle", "modules/x/jobs", "modules/jobs/x/cancel")
    GETS = ("project?path=", "authoring/doc?path=", "authoring/results?path=", "authoring/deliveries?path=", "dfma/doc?path=", "file?path=", "fs/list?path=", "model?id=", "jobs/", "stacks/doc?path=", "stacks/list?project=",
            "modules/autoscan/against?scan={0}&project=", "modules/status?x=", "modules/jobs/")
    ODD = (None, True, 0, -1.5, "", "x", [], [1], [None], [[]], {}, {"a": {"b": []}}, "/", "a\u0000b")

    @classmethod
    def setUpClass(cls):
        from workbench.server import app
        from workbench.tests import _hosts
        _hosts.need_loopback()
        import threading
        cls.app = app
        cls.d = Path(tempfile.mkdtemp(prefix="mc-routes-")).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        cls.srv = app.make_server(port=0, token="testtoken")
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.srv.server_close)
        cls.addClassCleanup(cls.srv.shutdown)
        good = '[project]\nname = "P"\nunits = "mm"\n[inputs]\na = "a.step"\n'
        docs = {"list.json": [], "text.json": "x", "null.json": None, "empty.json": {}, "comparison.json": {"kind": "motioncheck.comparison", "verdict": {"overall": {}}},
                "odd.json": {"kind": "motioncheck.project_result", "schema": [], "verdict": [], "project": "x", "inputs": {}, "requirements": {"a": 1}, "procedures": 3, "comparison": []},
                "rows.json": {"kind": "motioncheck.project_result", "verdict": {"overall": {}}, "project": {"file": {}, "name": []}, "inputs": [None, 3, {"file": []}],
                              "requirements": [None, {"id": {}, "items": [[]], "margin": "x"}], "procedures": [{"operations": [None, {"requirement": []}]}]}}
        cls.files = [cls.d / "gone.json", cls.d, cls.d / "a.step"]
        for n, x in docs.items():
            (cls.d / n).write_text(json.dumps(x))
            cls.files.append(cls.d / n)
        tomls = {"p.toml": good, "bytes.toml": "\x00\x01", "broken.toml": "[project\n", "inputs.toml": 'inputs = ["a"]\nproject = 3\n', "parts.toml": good + '[parts]\nm = 3\n[[requirement]]\nid = []\nkind = {}\n',
                 "procedure.toml": good + "procedure = 3\n"}
        for n, x in tomls.items():
            (cls.d / n).write_text(x)
            cls.files.append(cls.d / n)
        (cls.d / "a.step").write_text("a")

    def ask(self, method, path, body=None):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=60)
        try:
            c.request(method, "/api/" + path, body=None if body is None else json.dumps(body).encode(), headers={"X-MC-Token": "testtoken", "Content-Type": "application/json"})
            r = c.getresponse()
            data = r.read()
        finally:
            c.close()
        try:
            return r.status, json.loads(data) if data else None
        except ValueError:
            return r.status, None

    maxDiff = None

    def test_no_answer_is_a_text_of_python(self):
        from urllib.parse import quote
        names = sorted(set(re.findall(r"""\bb(?:\.get\(|\[)["'](\w+)["']""", (APP / "workbench" / "server" / "app.py").read_text())))
        self.assertGreater(len(names), 20)
        rng, odd, asked = random.Random(3), {}, 0

        def note(what, got):
            nonlocal asked
            asked += 1
            status, answer = got
            e = (answer or {}).get("error") if isinstance(answer, dict) else None
            message = str((e or {}).get("message") if isinstance(e, dict) else e or "")
            if status >= 500 and status != 503 or PYTHONS.search(message):
                odd.setdefault((what.split(" ")[0], status, re.sub(r"0x[0-9a-f]+", "0x", message)[:120]), what[:160])
        good = {"path": str(self.d / "p.toml"), "project": str(self.d / "p.toml")}
        with contextlib.redirect_stderr(io.StringIO()):
            for route in self.POSTS:
                given = {} if route in ("projects/copy", "examples/copy", "authoring/new") else good                 # (with a project they would make copies of it by the hundred)
                for value in self.ODD:
                    note(f"{route} {value!r}", self.ask("POST", route, value))
                for value in rng.sample(self.ODD, 5):
                    note(f"{route} all={value!r}", self.ask("POST", route, {n: value for n in names}))
                for n in rng.sample(names, 20):                                              # (a sample: every name with three values was asked once when this was written)
                    note(f"{route} {n}={(value := rng.choice(self.ODD))!r}", self.ask("POST", route, {**given, n: value}))
                for f in self.files if given else self.files[:3]:
                    for key in ("path", "project", "result"):
                        note(f"{route} {key}={f.name}", self.ask("POST", route, {**given, key: str(f), "historical": True}))
            for route in self.GETS:
                for f in [*map(str, self.files), "", "x", "/", "%00", "relative.toml", "[]"]:
                    note(f"{route} {f}", self.ask("GET", route.format(quote(str(self.d / "list.json"))) + quote(f)))
        self.assertGreater(asked, 2000)
        self.assertEqual(odd, {}, len(odd))


class OneSource(unittest.TestCase):
    """What a page says of the origin, the currency and the identity of a result is what the claim says: the server's answer and the exported report are asked about one result
    in every state that a claim can have. (Of a copied result the report said "it was not made by this Workbench", from a table of its own; the window, from the claim,
    "an authentic run result, copied from where its run wrote it". Found by the interface lane.)"""

    @classmethod
    def setUpClass(cls):
        from workbench.tests import _custody17 as C
        cls.C, cls.fx = C, C.Fixture.get()

    def setUp(self):
        self.fx.reset()
        self.addCleanup(self.fx.reset)

    # ---- the states: each makes one and returns (project, result, the codes that the claim gives for it)
    def own_current(self):
        return self.fx.toml, self.fx.B, set()

    def own_stale(self):
        self.fx.toml.write_text(self.fx.toml.read_text() + "\n# later\n")
        return self.fx.toml, self.fx.B, {"project_changed"}

    def another_step_file(self):
        self.C.replace(self.fx.w / "rev" / "designer_revB.step", (self.fx.w / "rev" / "designer_revA.step").read_bytes())
        return self.fx.toml, self.fx.B, {"input_changed"}

    def trial(self, name="T.json"):
        from workbench.server import provenance
        other, doc = self.fx.w / "rev" / "copy_of_B.step", json.loads(self.fx.B.read_text())
        next(i for i in doc["inputs"] if i["role"] == "a")["file"] = str(other)
        p, rec = self.fx.results / name, json.loads(Path(str(self.fx.B) + ".run.json").read_text())
        data = json.dumps(doc, indent=1).encode()
        p.write_bytes(data)
        provenance.sign(str(p), job_id="j-trial", argv=[*rec["argv"], "--input", f"a={other}"], project=str(self.fx.toml), basis=rec["basis"], verdict=doc["verdict"]["overall"],
                        python=sys.executable, result_sha256=hashlib.sha256(data).hexdigest(), held=rec["held"])
        return self.fx.toml, p, {"revision_input"}

    def trial_and_a_later_project(self):
        _, p, codes = self.trial()
        self.fx.toml.write_text(self.fx.toml.read_text() + "\n# later\n")
        return self.fx.toml, p, {"project_changed", "revision_input"}                          # the trial brought its input itself: the project file does not name another one

    def copied(self):
        there = self.fx.proj / "sent"
        shutil.rmtree(there, True)                                                          # (each state is made twice)
        there.mkdir()
        self.addCleanup(shutil.rmtree, there, True)
        for n in ("B.json", "B.json.run.json"):
            shutil.copy(self.fx.results / n, there / n)
        return self.fx.toml, there / "B.json", {"imported"}

    def moved_project(self):
        there = self.fx.w / "moved"
        shutil.rmtree(there, True)
        shutil.copytree(self.fx.proj, there, symlinks=True)
        self.addCleanup(shutil.rmtree, there, True)
        return there / "gadget.toml", there / "results" / "B.json", {"imported", "project_moved"}

    def other_project(self):
        return self.fx.w / "other" / "gadget.toml", self.fx.B, {"foreign_project"}

    def foreign(self):
        p = self.fx.results / "sent.json"
        shutil.copy(self.fx.B, p)
        return self.fx.toml, p, {"imported"}

    def edited(self):
        self.fx.B.write_bytes(self.fx.B.read_bytes().replace(b'"kind"', b' "kind"', 1))
        return self.fx.toml, self.fx.B, {"result_changed"}

    def another_record(self):
        shutil.copy(str(self.fx.A) + ".run.json", str(self.fx.B) + ".run.json")
        return self.fx.toml, self.fx.B, {"run_record_other_file"}

    def twice(self):
        p = self.fx.signed("twice.json", data=self.fx.B.read_bytes().replace(b"{", b'{"kind": "motioncheck.project_result",', 1))
        return self.fx.toml, p, {"repeated_key"}

    STATES = ("own_current", "own_stale", "another_step_file", "trial", "trial_and_a_later_project", "copied", "moved_project", "other_project", "foreign", "edited", "another_record", "twice")

    def first_page(self, page):
        return visible(page.split("<h2>Complete record</h2>")[0])

    def test_every_state(self):
        from workbench.server import ownership
        flat = lambda t: re.sub(r"\s+", " ", t)  # noqa: E731
        everything = set(ownership.THEN.values()) | set(ownership.THEN_OF.values())
        for state in self.STATES:
            for historical in (True, None):
                with self.subTest(state=state, historical=historical):
                    self.fx.reset()
                    project, result, codes = getattr(self, state)()
                    claim = self.fx.claim(result, project)
                    self.assertEqual({r["code"] for r in claim["reasons"]}, codes, claim["reasons"])
                    if claim["current"] and historical:
                        continue
                    st, rep = self.fx.export(self.fx.request(project, result, historical=historical))
                    self.assertEqual(st, 200, rep)
                    page = Path(rep["path"]).read_text()
                    first, whole = flat(self.first_page(page)), flat(visible(page))
                    then = [r["then"] for r in claim["reasons"]]
                    self.assertTrue(all(isinstance(x, str) and x in everything for x in then), then)
                    if {"input_redeclared", "revision_input"} & codes:                      # the first page gives the other STEP file, and not the change of the project file beside it
                        then = [r["then"] for r in claim["reasons"] if r["code"] != "project_changed"]      # (plainpage.reasons; of a trial that is incomplete: see KNOWN_ISSUES.md). The record has both, below
                    of_another = claim["project"]["place"] is None
                    said = {x for x in everything if x in first}
                    if claim["current"] or claim["trial"] and historical or of_another:      # these have a box of their own, which gives no reasons (a trial: as a record only, see below)
                        self.assertEqual(said, set())
                    else:
                        self.assertEqual({x for x in said if not any(x != y and x in y for y in said)}, set(then), first[:600])
                    self.assertEqual("As recorded, of another project." in first, of_another)
                    self.assertEqual("Trial with copy_of_B.step" in first, claim["trial"] and bool(historical))
                    self.assertEqual("WAS CURRENT WHEN WRITTEN." in whole, claim["current"])
                    self.assertEqual("SAME PROJECT FILE, IN ANOTHER PLACE" in whole, claim["project"]["place"] == "moved" and bool(historical))
                    if not claim["current"] and not (claim["trial"] and historical):          # the record repeats the sentences of the window
                        for r in claim["reasons"]:
                            self.assertIn(re.sub(r"[^\s,;(]*/(?=\S)", "", flat(r["message"]))[:60], whole)             # (a page names files, and no folders)
                    if state == "trial_and_a_later_project":                                 # both reasons, each by its own words, in a page that was really written
                        self.assertRegex(whole, r"the project file \S+ changed since this result")
                        self.assertRegex(whole, r"copy_of_B\.step")
                        self.assertEqual(len(claim["reasons"]), 2)
                    self.assertEqual(rep["claim"]["status"], claim["status"])
                    shown = json.loads(self.fx.wire("POST", "/api/stale", {"path": str(result), "project": str(project)})[2])
                    self.assertEqual((shown["reasons"], shown["revision"]), ([r["message"] for r in claim["reasons"]], claim["status"] == "revision"))

    def test_the_words_of_a_copy(self):
        for state, want, never in (("copied", "an authentic result of a run, copied from where its run wrote it", "no record of a run"),
                                   ("foreign", "it had no record of a run of this Workbench, so nobody could say how it came about", "authentic"),
                                   ("moved_project", "it was calculated when the project file was in another place", "belonged to another project")):
            self.fx.reset()
            project, result, _ = getattr(self, state)()
            _, rep = self.fx.export(self.fx.request(project, result, historical=True))
            first = re.sub(r"\s+", " ", self.first_page(Path(rep["path"]).read_text()))
            self.assertIn(want, first)
            self.assertNotIn(never, first)
            self.assertNotIn("not made by this Workbench", first)

    def test_no_second_table(self):
        """The report and its first page hold none of these sentences, and every reason that a claim can give has one."""
        from workbench.server import ownership, plainpage, report
        for mod in (plainpage, report):
            text = Path(mod.__file__).read_text()
            for x in (*ownership.THEN.values(), *ownership.THEN_OF.values()):
                self.assertNotIn(x, text, mod.__name__)
        text = Path(ownership.__file__).read_text()
        given = set(re.findall(r'why\("(\w+)", "(\w+)"', text))
        given |= {("stale", c) for c in re.findall(r'(?:doubts\.append\(|return None, \[)\("(\w+)"', text)}      # (held(): doubts of a run record)
        given |= {("", c) for c in ("changed_while_read", "claim_error")}
        self.assertGreater(len(given), 25)
        for status, code in given:
            if code != "imported":                                                         # (the run record's code says which: no_run_record, copied_run, record_without_path)
                self.assertTrue(code in ownership.THEN or status in ("altered", "malformed", "unavailable"), (status, code))
        from workbench.server import provenance
        for code in re.findall(r'"status": "imported", "code": "(\w+)"', Path(provenance.__file__).read_text()):
            self.assertIn(code, ownership.THEN)


if __name__ == "__main__":
    unittest.main()
