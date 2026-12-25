"""Phase 18: what is certified, and that a fix is one, is said of a current result alone, in every view: the document of /api/evidence/load, the
exported report, the log of the job. A run that is unchanged itself says nothing certain about files that changed since."""
import html
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parent)]
from workbench.tests import _custody17 as C                      # noqa: E402

CERTIFIED = re.compile(r"certified (?:margin|clearance|bound|lower bound)[^.;]{0,20}(?:≥|>=|at least)|prove[nd]:?(?: margin)? >= *[-+0-9]|margin lies between *[-+0-9]", re.I)
KEYS = ("proved_mm", "bound_mm", "proved_margin_mm", "envelope")


def certificates(x, at=""):
    """Every place of a document that certifies: a key that holds a proven number, or a text that says one."""
    if isinstance(x, dict):
        if "at_least" in (x.get("kind"), x.get("margin_kind")) and x.get("margin_mm") is not None:
            yield f"{at}: a bound without a measurement"
        for k, v in x.items():
            if k == "basis":                                                                 # the user's own words
                continue
            if k in KEYS and v not in (None, [], {}):
                yield f"{at}.{k}"
            yield from certificates(v, f"{at}.{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from certificates(v, f"{at}[{i}]")
    elif isinstance(x, str) and CERTIFIED.search(x):
        yield f"{at}: {x[:80]}"


class Current(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = C.Fixture.get()

    def setUp(self):
        self.fx.reset()
        self.addCleanup(self.fx.reset)

    def load(self, project=None):
        st, _, data = self.fx.wire("POST", "/api/evidence/load", {"path": str(self.fx.B), "project": str(project or self.fx.toml)})
        self.assertEqual(st, 200, data[:300])
        return json.loads(data)

    def measured(self, d):
        """What was measured: "at_least" is a bound of a pair that was left out, and goes with the certificates."""
        return [(f["id"], (f.get("margin") or {}).get("margin_mm")) for f in d["findings"] if (f.get("margin") or {}).get("kind") != "at_least"]

    def test_the_document_certifies_while_the_result_is_current(self):
        first = self.load()
        self.assertEqual(first["claim"]["status"], "current", first["claim"]["reasons"])
        self.assertTrue(list(certificates(first["document"])))
        self.assertEqual(list(certificates(first["withheld"])), [])                         # what the page shows as soon as it is not
        self.assertEqual(self.measured(first["withheld"]), self.measured(first["document"]))
        step, text = self.fx.w / "rev" / "designer_revB.step", self.fx.toml.read_text()
        data = step.read_bytes()
        cases = {
            "a STEP file was changed": lambda: C.replace(step, data + b"\n"),
            "a requirement was changed": lambda: self.fx.toml.write_text(re.sub(r"min_clearance_mm = [0-9.]+", "min_clearance_mm = 0.01", text, count=1)),
        }
        for name, change in cases.items():
            with self.subTest(name):
                change()
                now = self.load()
                self.assertFalse(now["claim"]["current"])
                self.assertIn(now["claim"]["status"], ("stale", "revision"))
                self.assertEqual(list(certificates(now["document"])), [])
                self.assertIsNone(now["withheld"])
                self.assertEqual(self.measured(now["document"]), self.measured(first["document"]))
                self.assertIn("not the current verification of this project", json.dumps(now["document"]))
                C.replace(step, data)
                self.fx.toml.write_text(text)
        self.assertTrue(list(certificates(self.load()["document"])))                         # put back: current, and certified again

    def test_the_result_of_another_project_certifies_nothing(self):
        other = self.fx.w / "other" / "gadget.toml"
        other.write_text(self.fx.toml.read_text())
        self.addCleanup(other.unlink)
        now = self.load(other)
        self.assertFalse(now["claim"]["current"])
        self.assertEqual(list(certificates(now["document"])), [])

    def test_a_result_that_is_opened_without_a_project_certifies_nothing(self):
        st, _, data = self.fx.wire("POST", "/api/evidence/load", {"path": str(self.fx.B)})
        now = json.loads(data)
        self.assertEqual((st, now["claim"]["current"]), (200, False))
        self.assertEqual(list(certificates(now)), [])

    def test_no_view_credits_a_fix(self):
        """The preview credits no fix. It says so in the fields that a program reads as well, not in the page's words alone."""
        d = self.load()
        self.assertEqual((d["claim"]["credit"], d["claim"]["comparison_owned"], d["claim"]["comparison"]["credit"]), (False, True, "as_recorded"))
        self.assertIn("this version verifies no repair", d["claim"]["comparison"]["why"])
        for doc in (d["document"], d["withheld"]):
            c = doc["comparison"]
            self.assertEqual(c["verified_fixes"], [])
            self.assertTrue(c["fail_to_pass"])
            self.assertIn("FAIL before and PASS after", c["headline"])
            self.assertEqual((c["same_project"], c["same_requirements"], c["note"]), (True, True, "Recorded verdicts side by side. This comparison verifies no repair."))
            self.assertNotRegex(json.dumps(c), r'(?<!no )(?<!not a )verified[ _]fix(?!es"|_)')
            self.assertFalse([r["id"] for r in c["rows"] if "fix" in r or "credited" in json.dumps(r)])
            self.assertTrue(all(r["transition"]["not_established"] for r in c["rows"] if r["id"] in c["fail_to_pass"]))

    def test_a_comparison_affirms_nothing_on_any_surface_of_a_real_run(self):
        """Independent review of rc2, W1: the claim, the log of the job (its file and its tail) and the exported report of a run with a baseline, by the list of test_phase19_review.py."""
        from workbench.tests.test_phase19_review import affirmed, strings, visible
        d, job = self.load(), self.fx.run({"kind": "compare", "before": str(self.fx.A), "after": str(self.fx.B)})
        self.assertEqual((job["state"], job["exit_code"]), ("done", 0), job["error_reason"])
        log = Path(job["outputs"]["log"]).read_text()
        self.assertIn("recorded as FAIL before and as PASS after. Not established:", log)
        st, rep = self.fx.export(self.fx.request())
        self.assertEqual(st, 200, rep)
        page = visible(self.fx.serve(rep["path"])[2].decode())
        texts = {"claim": "\n".join(strings(d["claim"]["comparison"])), "log": log[log.index("Revision comparison"):], "tail": job["log_tail"][job["log_tail"].index("Revision comparison"):],
                 "outcome": str(job.get("outcome")), "page": page[page.index("Revision comparison"):page.index("Evidence files")]}
        self.assertEqual({k: v for k, v in ((k, affirmed(t)) for k, t in texts.items()) if v}, {})
        raw = json.loads(Path(job["outputs"]["result"]).read_text())
        self.assertEqual((raw["summary"]["verified_fixes"], raw["same_project"], [w for w in ('"credited"', '"after_proof"', '"verified_fix"', '"fix"') if w in json.dumps(raw)]), (0, True, []))

    def test_a_report_of_history_certifies_nothing(self):
        def text(page):
            page = re.sub(rb"(?s)<(script|style).*?</\1>", b" ", page)
            return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", page.decode())).split())
        st, rep = self.fx.export(self.fx.request())
        self.assertEqual(st, 200, rep)
        now = text(self.fx.serve(rep["path"])[2])
        self.assertRegex(now, CERTIFIED)
        self.assertEqual((rep["claim"]["credit"], rep["claim"]["comparison_owned"]), (False, True))
        step = self.fx.w / "rev" / "designer_revB.step"
        C.replace(step, step.read_bytes() + b"\n")
        st, rep = self.fx.export(self.fx.request(result=self.fx.B, historical=True))
        self.assertEqual(st, 200, rep)
        then = text(self.fx.serve(rep["path"])[2])
        self.assertFalse(rep["claim"]["current"])
        self.assertIsNone(CERTIFIED.search(then), str(CERTIFIED.search(then)))


class Leftovers(unittest.TestCase):
    """What the review of the second candidate still found: a proof in the words of a reason, a bound where nothing was measured, and the
    log's own sentences about a tolerance and a fix. A real project: a cube, a wall that a placement tolerance brings to the line, and a part so
    far away that the checker leaves the pair out."""

    @classmethod
    def setUpClass(cls):
        from workbench.server import jobs, ownership
        from workbench.tests.test_phase17_prove import box, write_step
        cls.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p18-")))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        (cls.d / "results").mkdir()
        write_step(cls.d / "a.step", {"car": box(0, 0, 0, 2, 2, 2), "wall": box(3.23456, 0, 0, 2, 2, 2), "far": box(0, 0, 30, 2, 2, 2)})
        cls.toml = cls.d / "p.toml"
        cls.toml.write_text('[project]\nname = "cubes"\nunits = "mm"\n[inputs]\na = "a.step"\n[parts]\n' + "".join(
            f'{k} = {{ input = "a", select = "{k}" }}\n' for k in ("car", "wall", "far")) + "".join(
            f'[[requirement]]\nid = "{i}"\nkind = "clearance"\nparts = ["{a}"]\nagainst = ["{b}"]\nmin_clearance_mm = {q}\nband_mm = 0.005\n'
            'basis = "proven >= 12.3456 mm by the maker"\n' for i, a, b, q in (("line", "car", "wall", 1.11), ("away", "far", "wall", 3.0))) +
            '[[tolerance]]\nid = "t"\nkind = "placement"\nparts = ["car"]\nx_mm = 0.1246\nbasis = "drawing"\n')
        runner = jobs.JobRunner(runs_root=cls.d / "runs")
        cls.job = runner.submit({"kind": "project_check", "project": str(cls.toml), "out": str(cls.d / "results" / "r.json")})
        while cls.job.state in ("queued", "running"):
            time.sleep(0.05)
        cls.result = Path(cls.job.outputs["result"])
        t = json.loads(cls.result.read_text())["tool"]
        cls.rt = {"version": t["version"], "kernel": t["kernel"], "python": sys.executable}
        cls.claim = staticmethod(lambda: ownership.claim(str(cls.result), project=str(cls.toml), runtime=cls.rt))

    def doc(self, c, current):
        from workbench.server import evidence
        return evidence.load_evidence_bytes(str(self.result), self.result.read_bytes(), origin=c["origin"], proof=c["proof"], current=current)

    def test_words_and_bounds(self):
        c = self.claim()
        self.assertEqual(c["status"], "current", c["reasons"])
        now, then = self.doc(c, True), self.doc(c, "revision")
        said = [r["message"] for f in now["findings"] for r in f.get("reasons") or [] if "proven margin >=" in r["message"]]
        self.assertTrue(said and CERTIFIED.search(said[0]), "the reason that this is about is gone")
        away = {f["id"]: f["margin"] for f in now["findings"]}["requirement:away:nominal"]
        self.assertEqual(away["kind"], "at_least")
        self.assertTrue(24.9 < away["margin_mm"] <= (28 ** 2 + 1.23456 ** 2) ** 0.5 - 3)
        self.assertEqual(list(certificates(then)), [])
        self.assertIn("(withheld)", json.dumps(then))
        self.assertEqual({f["basis"] for f in then["findings"] if f.get("basis")}, {"proven >= 12.3456 mm by the maker"})
        away = {f["id"]: f["margin"] for f in then["findings"]}["requirement:away:nominal"]
        self.assertNotIn("margin_mm", away)
        self.assertIn("not the current verification", away["proved_withheld"])

    def test_the_log(self):
        raw, shown = Path(self.job.outputs["log"]).read_text(), self.job.to_dict()["log_tail"]
        self.assertRegex(raw, r"true worst margin lies between [-+0-9]")
        self.assertIn("true worst margin lies between (see the finding) and", shown)
        self.assertEqual([x for x in shown.splitlines() if CERTIFIED.search(x) and not x.strip().startswith(("basis:", "required:"))], [])     # (the user's words)

    def test_no_order_of_the_words_verifies_a_fix(self):
        from workbench.server import evidence
        for said in ("  fix: VERIFIED by rerunning the same requirement - the same requirement", "VERIFIED FIX gap: FAIL -> PASS", "2 verified fix(es) (a, b)",
                     "fixes verified: 2", "fix verified"):
            self.assertRegex(evidence.as_recorded_fixes(said), r"(?i)recorded before and after|FAIL before, PASS after")
            self.assertNotRegex(evidence.as_recorded_fixes(said).replace("(not verified)", ""), r"(?i)verified")
        for said in ("resolved, not a verified fix: nominal_only", "no verified fix"):
            self.assertEqual(evidence.as_recorded_fixes(said), said)

    def test_a_report_of_history(self):
        from workbench.server import report
        step = self.d / "a.step"
        data = step.read_bytes()
        try:
            step.write_bytes(data + b"\n")
            page = Path(report.build(str(self.toml), results=[str(self.result)], out=str(self.d / "then.html"), runtime=self.rt, historical=True)["path"]).read_text()
        finally:
            step.write_bytes(data)
        page = " ".join(html.unescape(re.sub(r"<[^>]*>", " ", re.sub(r"(?s)<(script|style).*?</\1>", " ", page))).split())
        self.assertIn("proven margin >= (withheld)", page)
        self.assertEqual([m[0] for m in CERTIFIED.finditer(page.replace("proven >= 12.3456 mm by the maker", ""))], [])


if __name__ == "__main__":
    unittest.main()
