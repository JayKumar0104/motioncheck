"""Phase 17 report custody (contract R1-R7): one snapshot of what was declared, and no page that contradicts it.

The independent review of rc3 redirected the link of a declared input during an export and got 200, "WAS CURRENT WHEN
WRITTEN" and PASS above a row that said "differs". This module holds the named cases: normal exports first, then the
reviewer's schedules, contradictions inside signed results, selections, copies, interruptions, and the single read. The
exhaustive schedules (every line, every file-system call) are in test_phase17_custody_schedules.py; the fixture, the
changes and the judge in _custody17.py. Real checker runs, the real HTTP handler, no network."""
from __future__ import annotations

import contextlib
import hashlib
import html
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from workbench.tests import _custody17 as C

ROOT = Path(__file__).resolve().parents[2]


class Custody(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = C.Fixture.get()

    def setUp(self):
        self.addCleanup(self.fx.reset)

    def page(self, body, current=None):
        """An export that must succeed: (answer, page). Judged like every other answer, and true of the disk now."""
        before = C.exports(self.fx)
        st, rep = self.fx.export(body)
        self.assertEqual(st, 200, rep)
        page = Path(rep["path"]).read_bytes()
        self.assertEqual(C.judge(self.fx, st, rep, before), [])
        self.assertEqual(C.as_on_disk(self.fx, body, rep, page), [])
        if current is not None:
            self.assertEqual(rep["claim"]["current"], current, rep["claim"])
        return rep, page

    def refused(self, body, *codes):
        before = C.exports(self.fx)
        st, rep = self.fx.export(body)
        self.assertEqual(st, 409, rep)
        self.assertIn(rep["error"]["code"], codes, rep)
        self.assertEqual(C.judge(self.fx, st, rep, before), [])
        return rep["error"]

    @contextlib.contextmanager
    def nobody_waits(self, pipe):
        """Reading a named pipe waits until somebody writes. A server that does so is let go after a while (it reads
        nothing), so that the test fails instead of never ending."""
        done, waited = threading.Event(), []

        def let_go():
            done.wait(20)
            while not done.wait(0.05):
                try:
                    os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK))           # works only while somebody reads
                    waited.append(os.path.basename(pipe))
                except OSError:
                    pass
        t = threading.Thread(target=let_go, daemon=True)
        t.start()
        try:
            yield
        finally:
            done.set()
            t.join()
        self.assertEqual(waited, [], "the export waited for a named pipe")

    def text(self, page):
        return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", page.decode("utf-8"))).split())


class NormalExports(Custody):
    """R6: what must keep working, with the same judge as every refusal."""

    def assert_pass(self, body):
        rep, page = self.page(body, current=True)
        self.assertEqual((rep["claim"]["comparison_owned"], rep["claim"]["credit"]), (True, False), rep["claim"])
        head = C.before_evidence(page)
        self.assertIn(b"WAS CURRENT WHEN WRITTEN", head)
        self.assertIn(b"verdict PASS;", head)
        self.assertIn(b'class="v PASS"', head)
        self.assertNotIn(b"differs", page)
        self.assertIn(b"<h3>Revision comparison</h3>", head)
        return rep, page

    def test_links_and_folder_aliases_that_stay_as_they_are(self):
        rep, page = self.assert_pass(self.fx.request())
        ev = {r[0]: r for r in C.rows(page)}
        for role, f in (("a", "part.step"), ("b", "shared/plate.step")):               # named as declared, one digest
            want = C.sha(self.fx.proj / f)
            self.assertEqual(ev[f"input {role} declared by the project"][1:4], (f, "—", want))
            self.assertEqual(ev[f"input {role} used by the result"][1:4], (f, want, want))
        self.assertEqual(ev["project (MotionCheck)"][2:4], (C.sha(self.fx.toml),) * 2)
        self.assertEqual(ev["project (DFMA)"][3], C.sha(self.fx.dfma))

    def test_ordinary_files(self):
        for p in (self.fx.part, self.fx.shared):
            real = os.path.realpath(p)
            os.unlink(p)
            shutil.copytree(real, p) if os.path.isdir(real) else shutil.copy(real, p)
        self.assert_pass(self.fx.request())

    def test_requests_through_aliases_and_links_give_the_same_page(self):
        w, dates = self.fx.w, rb"\d{4}-\d\d-\d\d \d\d:\d\d:\d\dZ"
        pages = {re.sub(dates, b"DATE", self.assert_pass(b)[1]) for b in (
            self.fx.request(), self.fx.request(project=w / "alias" / "gadget.toml"),
            self.fx.request(project=w / "links" / "gadget.toml", result=w / "links" / "B.json"),
            self.fx.request(project=w / "alias" / "gadget.toml", result=w / "alias" / "results" / "B.json"))}
        self.assertEqual(len(pages), 1)

    def test_a_results_folder_that_is_a_link(self):
        """Results kept elsewhere: published there, current there; and refused when the link is redirected meanwhile."""
        fx, kept = self.fx, self.fx.w / "kept"
        os.rename(fx.results, kept)
        os.symlink("../kept", fx.results)
        try:
            b = kept / "B.json"
            rec = json.loads(Path(str(b) + ".run.json").read_text())                # the run wrote it through the link
            from workbench.server import provenance
            provenance.sign(str(b), job_id="j", argv=rec["argv"], verdict="PASS", project=rec["project"], basis=[],
                            python=sys.executable, result_sha256=C.sha(b),
                            **{k: rec[k] for k in ("held",) if k in rec})
            for body in (fx.request(), fx.request(result=None), fx.request(result=b)):
                rep, page = self.page(body, current=True)
                self.assertTrue(fx.serve(rep["path"])[1]["x-mc-report-live"].startswith("verified-current-at="))
            c = C.Change("results/ redirected", lambda: C.link("../other/results", fx.results),
                         lambda: C.link("../kept", fx.results), [fx.results])
            for at in range(len(C.run_points(fx, fx.request(), [str(fx.results)]))):
                s = C.Schedule(fx, fx.request(), c, at)
                before = C.exports(fx)
                st, rep = s.looks()
                if st == 200 and not os.path.exists(rep["path"]):          # redirected after the last look at the page
                    c.undo()
                self.assertEqual(C.judge(fx, st, rep, before), [], (s.fired, rep))
                c.undo()
        finally:
            os.unlink(fx.results)
            os.rename(kept, fx.results)

    def test_automatic_selection(self):
        rep, page = self.assert_pass(self.fx.request(result=None))
        self.assertEqual((rep["claim"]["result"], rep["claim"]["selection"]), (str(self.fx.B), "automatic"))

    def test_files_changed_and_restored_before_the_export(self):
        for t, cs in C.changes(self.fx).items():
            for c in cs:
                c.fire()
                c.undo()
        self.assert_pass(self.fx.request())

    def test_a_current_fail_is_printed_as_fail(self):
        C.link("../rev/designer_revA.step", self.fx.part)               # the link leads to rev A again: A is current
        rep, page = self.page(self.fx.request(result=self.fx.A), current=True)
        self.assertIn(b"verdict FAIL;", page)
        self.assertNotIn(b"verdict PASS;", page)
        rep, page = self.page(self.fx.request(result=None), current=True)   # and is what is selected, though B is newer
        self.assertEqual(rep["claim"]["result"], str(self.fx.A))

    def test_changes_that_are_no_changes_never_refuse(self):
        """Touched, re-permissioned or linked during the export: same file, same bytes, nothing the page says moves."""
        step = Path(os.path.realpath(self.fx.part))

        def fuss():
            os.utime(step)
            os.chmod(step, 0o600)
            os.utime(self.fx.toml)
            os.link(self.fx.B, self.fx.w / "another name of B")
        c = C.Change("metadata only", fuss, lambda: None, [step, self.fx.toml, self.fx.B], counts=False)
        n = len(C.run(self.fx, self.fx.request(), affects=c.affects)[0].points)
        for at in range(0, n, max(1, n // 12)):
            s, st, rep, wrong = C.run(self.fx, self.fx.request(), c, at)
            self.assertEqual((st, wrong), (200, []), (at, s.fired, rep))
            self.assertTrue(rep["claim"]["current"] and s.fired)

    def test_other_files_that_appear_in_results_do_not_matter(self):
        """A stack record, a comparison, another report: nothing the automatic selection could have chosen."""
        pipe = self.fx.results / "pipe.json"

        def fire():
            for n in ("x-stack-s.json", "comparison.json"):
                (self.fx.results / n).write_text('{"kind": "something else"}')
            os.mkfifo(pipe)
        c = C.Change("other files appear", fire, lambda: None, [self.fx.results], counts=False)
        body = self.fx.request(result=None)
        for at in range(0, len(C.run_points(self.fx, body, c.affects)), 7):
            with self.nobody_waits(pipe):
                s, st, rep, wrong = C.run(self.fx, body, c, at)
            self.assertEqual((st, wrong), (200, []), (s.fired, rep))

    def test_a_named_pipe_in_results_is_no_result(self):
        """rc3 waited for its writer, for ever: in the export and in the list of results."""
        pipe = self.fx.results / "pipe.json"
        os.mkfifo(pipe)
        with self.nobody_waits(pipe):
            self.page(self.fx.request(result=None), current=True)
        with self.nobody_waits(pipe):
            st, _, listed = self.fx.wire("GET", "/api/authoring/results?path=" + str(self.fx.toml))
        self.assertEqual((st, b"B.json" in listed, b"pipe.json" in listed), (200, True, False))

    def test_a_dfma_result_beside_the_project_does_not_break_the_export(self):
        # rc3 answered 500 for every report of a project with an mcdfma result in a release (the engine is not in it)
        rep, page = self.page(self.fx.request(dfma=self.fx.D), current=True)
        self.assertIn(b"QUARANTINED", page)
        self.assertIn("DFMA result", {r[0] for r in C.rows(page)})
        shutil.copy(self.fx.D, self.fx.results / "D.json")                   # found by itself, in results/
        self.assertIn(b"QUARANTINED", self.page(self.fx.request(), current=True)[1])

    def test_historical_export_is_labelled_whatever_the_files_are(self):
        """R7: available with changed and missing evidence, and it says so."""
        self.fx.toml.write_bytes(self.fx.toml.read_bytes() + b"\n# later\n")
        os.unlink(self.fx.part)
        rep, page = self.page(self.fx.request(historical=True), current=False)
        t = self.text(page)
        self.assertEqual(rep["claim"]["selection"], "historical")
        self.assertIn("HISTORICAL EXPORT (explicitly requested)", t)
        self.assertIn("verdict PASS (as recorded); at the time of writing it was not the current verification", t)
        self.assertNotIn("WAS CURRENT WHEN WRITTEN", t)
        self.assertIn("project file gadget.toml changed since", t)
        ev = {r[0]: r for r in C.rows(page)}
        self.assertTrue(ev["project (MotionCheck)"][4])
        self.assertEqual(ev["input a used by the result"][3], "missing")
        self.fx.reset()                                                      # and of a current result, too
        rep, page = self.page(self.fx.request(historical=True), current=True)
        self.assertIn(b"HISTORICAL EXPORT", page)
        self.assertIn(b"WAS CURRENT WHEN WRITTEN", page)


class FindingsTable(Custody):
    """What the page says about a margin: whose it is, whether it is a clearance, and whether it is a difference."""

    def table(self, page):
        head = C.before_evidence(page).decode()
        cell = lambda x: " ".join(html.unescape(re.sub(r"<[^>]*>", " ", x)).split())                      # noqa: E731
        return {cells[0].split()[0]: cells[1:] for cells in (
            [cell(x) for x in re.findall(r"<td.*?</td>", row, re.S)]
            for row in re.findall(r"<tr><td><span class='mono'>.*?</tr>", head, re.S))}

    def test_a_failure_names_its_pair_and_its_needed_change(self):
        """Rev A: the parts overlap by 0.5 where 0.3 is required, so `remaining` is minus both of them (the change that is needed), not measured minus required."""
        C.link("../rev/designer_revA.step", self.fx.part)
        _, page = self.page(self.fx.request(result=self.fx.A), current=True)
        row = self.table(page)["fit_module/lower_module"]
        verdict, required, measured, remaining, limiting = row[0], row[1], row[2], row[3], row[6]
        self.assertTrue(verdict.startswith("FAIL"))
        self.assertNotAlmostEqual(float(measured.split()[0]) - float(required), float(remaining.split()[-1]))
        self.assertAlmostEqual(float(remaining.split()[-1]), -(0.5 + float(required)))
        self.assertIn("overlap by 0.500 mm", measured)
        self.assertIn(b"of an overlap minus the required gap and the depth", page)
        self.assertRegex(limiting, r"^module / \w+$")
        C.link("../rev/designer_revB.step", self.fx.part)
        _, page = self.page(self.fx.request(), current=True)                         # nothing of it on a passing page
        self.assertNotIn("the parts overlap", self.text(page))
        self.assertNotIn("≤", self.text(page))
        self.assertEqual({k: v[6] for k, v in self.table(page).items() if k != "fit_module/lower_module"},
                         {"lid_card": "every pair, by bounding box", "card_lid": "every pair, by bounding box"})

    def test_upper_bounds_and_names_that_repeat(self):
        from workbench.server import report
        real = report._evidence.build_evidence
        pairs = {"lid_card": (["@1:cart", "@2:clip"], "cart / group (seat s1)"),
                 "card_lid": (["@1:left/plate", "@1:right/plate"], "plate / plate"),
                 "fit_module/lower_module": (["@env:driver", "@1:clip"], "H3")}

        def adapted(*a, **k):
            d = real(*a, **k)
            for f in d["findings"]:
                if f["requirement_id"] in pairs:
                    pair, label = pairs[f["requirement_id"]]
                    f["margin"] = dict(f["margin"], pair=pair, label=label, value_mm=1.305,
                                       upper_bound=f["requirement_id"] == "lid_card")
                    if f["statements"] and f["statements"][0]["value"] is not None:                       # (the row prints from it; the two others were left out by their boxes)
                        f["statements"][0].update(between=pair, value=1.305)
            return d
        with mock.patch.object(report._evidence, "build_evidence", adapted):
            _, page = self.page(self.fx.request(), current=True)
        rows = self.table(page)
        self.assertEqual({k: v[6] for k, v in rows.items()}, {
            "lid_card": "cart / clip (input b) (seat s1)", "card_lid": "left/plate / right/plate",
            "fit_module/lower_module": "driver / clip (input a), H3"})
        # a row has the decimals of its finest number: the certified margin, which is rounded down to 6
        self.assertEqual({k: v[2] for k, v in rows.items()}, {
            "lid_card": "≤ 1.305000", "card_lid": "1.305000", "fit_module/lower_module": "1.305000"})


class KnownSchedules(Custody):
    """The four schedules of the independent review (W2) and their relatives, by meaning instead of by line number."""
    AT = (("while the page is written", "build", "_evidence_table("),
          ("just before the page is published", "build", "_publish(out, page"),
          ("just before the record is written", "_publish", "provenance.sign_bytes("),
          ("at the last look at the page", "_publish", '_confirm(out, page, mine, "after its record was written")'),
          ("at the last look at everything", "_publish", 'ids.check("while this report was published")'),
          ("after the publication", "_publish", "os.close(folder)"))

    def _line(self, fn, marker):
        from workbench.server import report
        src, start = inspect.getsourcelines(getattr(report, fn))
        return next((fn, start + i) for i, x in enumerate(src) if marker in x)

    def _run(self, change, where, body=None):
        from workbench.server import report
        codes = {report.build.__code__, report._publish.__code__}
        points = C.run(self.fx, body or self.fx.request(), None, None, "lines", codes)[0].points
        s, st, rep, wrong = C.run(self.fx, body or self.fx.request(), change, points.index(where), "lines", codes)
        self.assertTrue(s.fired, where)
        self.assertEqual(wrong, [], (change.name, where, st, rep.get("claim") or rep))
        return st, rep

    def test_the_link_of_a_declared_input_is_redirected(self):
        for restore in (False, True):                               # review rc1 W2: also when it is put back at once
            for name in ("link retargeted to rev A", "link retargeted to a copy of the same bytes", "link deleted"):
                change = next(c for c in C.changes(self.fx, restore)["input a (a link)"] if c.name.startswith(name))
                for what, fn, marker in self.AT[:5]:
                    with self.subTest(change=change.name, at=what):
                        st, rep = self._run(change, self._line(fn, marker))
                        self.assertEqual((st, rep.get("error", {}).get("code")), (409, "inputs_changed"), (what, rep))
                        self.assertIn("part.step", rep["error"]["message"])       # R4: the reason names the file

    def test_the_alias_of_a_parent_folder_is_redirected(self):
        for change in C.changes(self.fx)["input b (through a folder alias)"][:3]:
            for what, fn, marker in self.AT[:5]:
                with self.subTest(change=change.name, at=what):
                    st, rep = self._run(change, self._line(fn, marker))
                    self.assertEqual((st, rep.get("error", {}).get("code")), (409, "inputs_changed"), (what, rep))
                    self.assertIn("plate.step", rep["error"]["message"])

    def test_the_request_itself_was_made_through_a_link(self):
        for what_path, (body, changes) in C.request_changes(self.fx).items():
            for what, fn, marker in self.AT[:5]:
                with self.subTest(path=what_path, at=what):
                    st, rep = self._run(changes[0], self._line(fn, marker), body)
                    self.assertEqual((st, rep.get("error", {}).get("code")), (409, "inputs_changed"), (what, rep))

    def test_a_change_after_the_publication_is_a_later_event(self):
        """Nothing can look again after the last look. The page is then true of the files as they were, and is served as
        not current from the first request on."""
        change = C.changes(self.fx)["input a (a link)"][0]
        st, rep = self._run(change, self._line(*self.AT[5][1:]))
        self.assertEqual(st, 200, rep)
        self.assertTrue(rep["claim"]["current"])


class Contradictions(Custody):
    """R3: a result whose signature verifies and that still cannot be true is never current, wherever it is asked."""

    CASES = {
        "input role recorded twice": (lambda d: d["inputs"].append(dict(d["inputs"][0])), "input a"),
        "input role recorded twice with another file": (
            lambda d: d["inputs"].append(dict(d["inputs"][1], role="a")), "input a"),
        "input role missing": (lambda d: d["inputs"].pop(1), "input b"),
        "input role the project does not declare": (
            lambda d: d["inputs"].append(dict(d["inputs"][0], role="c")), "input c"),
        "input digest of other bytes": (lambda d: d["inputs"][0].update(sha256="0" * 64), "part.step"),
        "input without a digest": (lambda d: d["inputs"][0].pop("sha256"), "part.step"),
        "input digest that is none": (lambda d: d["inputs"][0].update(sha256="unknown"), "part.step"),
        "no inputs": (lambda d: d.update(inputs=[]), "no input files"),
        "project without a digest": (lambda d: d["project"].pop("sha256"), "gadget.toml"),
        "project digest of other bytes": (lambda d: d["project"].update(sha256="0" * 64), "gadget.toml"),
        "no project": (lambda d: d.pop("project"), "gadget.toml"),
        "requirement recorded twice": (lambda d: d["requirements"].append(d["requirements"][0]), "lid_card"),
        "requirement missing": (lambda d: d["requirements"].pop(1), "card_lid"),
        "requirement id the project does not know": (lambda d: d["requirements"][1].update(id="x"), "requirement x"),
        "procedure missing": (lambda d: d.update(procedures=[]), "fit_module"),
        "operation missing": (lambda d: d["procedures"][0].update(operations=[]), "fit_module/lower_module"),
        "PASS over a failed requirement": (lambda d: d["requirements"][0].update(verdict="FAIL", overall="FAIL"),
                                           "its checks give FAIL"),
        "PASS over a failed operation": (
            lambda d: [x.update(verdict="FAIL", overall="FAIL") for o in d["procedures"][0]["operations"]
                       for x in (o, o["requirement"])], "procedure fit_module"),
        "requirement overall unlike its parts": (
            lambda d: d["requirements"][0].update(verdict="INCONCLUSIVE"), "lid_card"),
        "operation unlike its own record": (
            lambda d: d["procedures"][0]["operations"][0]["requirement"].update(overall="FAIL"),
            "fit_module/lower_module"),
        "PASS over a failed item": (lambda d: d["requirements"][0]["items"].append({"status": "FAIL"}), "lid_card"),
        "PASS over an open item of an operation": (
            lambda d: d["procedures"][0]["operations"][0]["requirement"]["items"][0].update(status="INCONCLUSIVE"),
            "fit_module/lower_module"),
        "PASS with a negative margin": (lambda d: d["requirements"][1]["margin"].update(margin_mm=-0.4), "card_lid"),
        "PASS with a negative worst case": (
            lambda d: (d["requirements"][0].update(tolerance={"verdict": "PASS", "items": [],
                                                              "worst_evaluated": {"margin_mm": -0.4}}),
                       d["verdict"].update(tolerance="PASS")), "lid_card"),
        "a verdict that is no verdict": (lambda d: d["requirements"][0].update(verdict="pass"), "lid_card"),
        "overall verdict missing": (lambda d: d["verdict"].pop("overall"), "overall"),
    }
    COMPARISON = {
        "another verdict for this result": lambda c: c["requirements"][0]["overall"].update(after="FAIL"),
        "another verdict for an operation": lambda c: next(
            r for r in c["requirements"] if r["id"] == "fit_module/lower_module")["nominal"].update(after="FAIL"),
        "another verdict for a procedure": lambda c: c["procedures"][0].update(after="FAIL"),
        "another overall verdict": lambda c: c["verdict"]["overall"].update(after="FAIL"),
        "a requirement left out": lambda c: c["requirements"].pop(0),
        "a requirement twice": lambda c: c["requirements"].append(c["requirements"][0]),
        "another input of this result": lambda c: c["after"]["inputs"][0].update(sha256="0" * 64),
        "another project of this result": lambda c: c["after"].update(project_sha256="0" * 64),
    }
    BASELINE = {                                                 # only the baseline's own bytes can tell
        "another verdict of the baseline": lambda c: c["requirements"][0]["overall"].update(before="FAIL"),
        "another input of the baseline": lambda c: c["before"]["inputs"][0].update(sha256="0" * 64),
        "another file as the baseline": lambda c: c["before"].update(file=c["before"]["file"].replace("A.", "B.")),
        "a fix that was none": lambda c: c["summary"].update(verified_fixes=9, headline="9 verified fix(es)"),
        "a margin that was none": lambda c: c["requirements"][0]["margin"]["nominal"].update(delta=5.0),
    }

    def assert_withheld(self, p, says=None, project=None):
        c = self.fx.claim(p, project)
        self.assertFalse(c["current"] or c["credit"], c["reasons"])
        if says:
            self.assertIn(says, " ".join(r["message"] for r in c["reasons"]))
        rep, page = self.page(self.fx.request(result=p, project=project), current=False)
        head = C.before_evidence(page)
        self.assertIn(b"verdict withheld", head)
        self.assertIsNone(re.search(rb'class="v (PASS|FAIL|INCONCLUSIVE)"', page))
        self.assertNotIn(b"WAS CURRENT", page)
        rep, page = self.page(self.fx.request(result=p, project=project, historical=True), current=False)
        self.assertIn(b"HISTORICAL EXPORT", page)
        self.assertIsNone(re.search(rb'class="v (PASS|FAIL|INCONCLUSIVE)"', C.before_evidence(page)))
        return c

    def test_a_signed_result_that_contradicts_itself(self):
        control = self.fx.signed("control.json")
        self.assertTrue(self.fx.claim(control)["current"], self.fx.claim(control)["reasons"])      # signed: current
        self.page(self.fx.request(result=control), current=True)
        for name, (edit, says) in self.CASES.items():
            with self.subTest(name):
                p = self.fx.signed("case.json", edit)
                c = self.assert_withheld(p, says)
                self.assertEqual(c["origin"], "run", c["reasons"])                    # the signature is not what fails
                os.utime(p, (time.time() + 60,) * 2)                                    # newest, and never selected
                self.assertNotEqual(self.fx.export(self.fx.request(result=None))[1]["claim"]["result"], str(p))

    def test_a_comparison_that_is_not_the_one_of_these_two_results(self):
        """The page prints the embedded comparison beside the verdicts and says whether its baseline was owned: it must
        be what the checker says about exactly this result and that baseline."""
        self.assertEqual((self.fx.claim()["comparison_owned"], self.fx.claim()["credit"]), (True, False))
        for name, edit in {**self.COMPARISON, **self.BASELINE}.items():
            with self.subTest(name):
                p = self.fx.signed("case.json", lambda d: edit(d["comparison"]))
                c = self.assert_withheld(p, "its comparison")
                self.assertEqual((c["status"], c["origin"]), ("malformed", "run"), c["reasons"])
        with self.subTest("the baseline was another file while the check ran, and was put back"):
            from motioncheck.compare import compare
            other = json.loads(self.fx.B.read_text())
            p = self.fx.signed("case.json", lambda d: d.update(comparison=None) or d.update(
                comparison=compare(other, dict(d), before_file=str(self.fx.A))))
            self.assert_withheld(p, "with its baseline results/A.json")

    def test_a_comparison_whose_baseline_is_gone(self):
        """Printed as recorded, without credit, while the result stays current; what it says of the result itself must
        still be so."""
        C.replace(self.fx.A, self.fx.A.read_bytes() + b"\n")
        rep, page = self.page(self.fx.request(), current=True)
        self.assertFalse(rep["claim"]["comparison_owned"] or rep["claim"]["credit"])
        self.assertIn(b"its comparison is printed as recorded, and it verified no repair", page)
        for name, edit in self.COMPARISON.items():
            with self.subTest(name):
                self.assert_withheld(self.fx.signed("case.json", lambda d: edit(d["comparison"])), "its comparison")

    def test_a_comparison_the_checker_could_not_make_earns_no_credit(self):
        p = self.fx.signed("error.json", lambda d: d.update(comparison={"error": "ValueError: odd baseline"}))
        rep, page = self.page(self.fx.request(result=p), current=True)
        self.assertFalse(rep["claim"]["comparison_owned"] or rep["claim"]["credit"])
        self.assertNotIn(b"Revision comparison", page)

    def test_a_result_that_says_one_thing_twice(self):
        """JSON readers keep the last of two equal keys: FAIL for one reader, PASS for the next."""
        raw = self.fx.B.read_bytes()
        two = raw.rstrip()[:-1] + (b',\n "verdict": {"nominal": "PASS", "tolerance": null, "overall": "PASS", '
                                   b'"procedures": "PASS"}\n}')
        self.assertEqual(json.loads(two)["verdict"]["overall"], "PASS")
        c = self.assert_withheld(self.fx.signed("twice.json", data=two, verdict="PASS"), "repeated key")
        self.assertEqual(c["status"], "malformed")

    def test_the_record_and_the_result_must_state_the_same_verdict(self):
        for verdict in ("FAIL", None):
            with self.subTest(verdict=verdict):
                self.assert_withheld(self.fx.signed("record.json", verdict=verdict), "record.json")

    def test_the_order_of_entries_means_nothing(self):
        """Reordered ids: every row is found by its id, with its own numbers, verdict and digest."""
        def reorder(d):
            for x in (d["inputs"], d["requirements"], d["parts"]):
                x.reverse()

        def read(page):
            head = C.before_evidence(page).decode()
            checks = {m[0]: m[1] for m in re.findall(r"<tr><td><span class='mono'>([^<]*)</span>(.*?)</tr>", head)}
            return ({k: re.sub(r"(requirements|inputs)\[\d+\]", r"\1[]", v) for k, v in checks.items()},
                    {r[0]: r[1:] for r in C.rows(page) if not r[0].startswith("MotionCheck result")})
        a = read(self.page(self.fx.request(), current=True)[1])
        b = read(self.page(self.fx.request(result=self.fx.signed("reordered.json", reorder)), current=True)[1])
        self.assertEqual(a, b)
        self.assertGreater(len(a[0]), 2)
        self.assertNotEqual(a[0]["lid_card (nominal)"], a[0]["card_lid (nominal)"])

    def test_another_project_never_gets_the_result(self):
        other = self.fx.w / "other" / "gadget.toml"
        c = self.assert_withheld(self.fx.B, "not the selected project", project=other)
        self.assertEqual(c["status"], "foreign_project")
        c = self.assert_withheld(self.fx.signed("elsewhere.json", lambda d: d["project"].update(file=str(other))))
        self.assertEqual(c["status"], "foreign_project")


class Selections(Custody):
    def test_a_named_result_is_exported_or_refused_never_replaced(self):
        body = self.fx.request()
        for b in (body, {k: v for k, v in body.items() if k != "result_sha256"}):    # with and without its digest
            c = C.changes(self.fx)["result"][2]
            n = len(C.run(self.fx, b, affects=c.affects)[0].points)
            seen = set()
            for at in range(n):
                s, st, rep, wrong = C.run(self.fx, b, c, at)
                self.assertEqual(wrong, [], (s.fired, rep))
                self.assertIn(st, (404, 409) if s.published is None or at < s.published else (200,), (s.fired, rep))
                seen.add(rep["error"]["code"] if st != 200 else "published before it")
            self.assertIn("result_changed", seen)

    def test_the_newest_file_is_not_the_newest_run(self):
        for name, data in (("forged.json", self.fx.B.read_bytes()), ("edited.json", self.fx.B.read_bytes().replace(
                b"PASS", b"FAIL"))):
            (self.fx.results / name).write_bytes(data)
            os.utime(self.fx.results / name, (time.time() + 60,) * 2)
        rep, _ = self.page(self.fx.request(result=None), current=True)
        self.assertEqual(rep["claim"]["result"], str(self.fx.B))
        p = self.fx.signed("newer.json", lambda d: d.update(seconds=9.99))
        os.utime(p, (time.time() + 120,) * 2)
        rep, _ = self.page(self.fx.request(result=None), current=True)               # an owned, newer run is
        self.assertEqual(rep["claim"]["result"], str(p))
        rep, _ = self.page(self.fx.request(), current=True)                          # the selected one stays selected
        self.assertEqual((rep["claim"]["result"], rep["claim"]["selection"]), (str(self.fx.B), "explicit"))

    def test_nothing_current_is_said_as_such(self):
        os.unlink(str(self.fx.B) + ".run.json")
        rep, page = self.page(self.fx.request(result=None), current=False)
        self.assertIn(b"No current verification (at the time of writing)", page)
        self.assertIsNone(rep["claim"]["result"])

    def test_a_stale_tab_exports_what_it_shows_or_nothing(self):
        body = self.fx.request()
        C.replace(self.fx.B, self.fx.A.read_bytes())                             # another result under the same name
        self.assertIn("B.json", self.refused(body, "result_changed")["message"])
        self.fx.reset()
        C.link("../rev/designer_revA.step", self.fx.part)                   # the tab still shows B; the design moved on
        rep, page = self.page(body, current=False)
        self.assertIn(b"NOT THE CURRENT VERIFICATION", page)

    def test_copied_pages_and_records_never_gain_current(self):
        rep, page = self.page(self.fx.request(), current=True)
        src = Path(rep["path"])
        away = self.fx.w / "other" / "results" / src.name
        for a, b in ((src, away), (Path(str(src) + ".claim.json"), Path(str(away) + ".claim.json"))):
            shutil.copy(a, b)
        st, hd, body = self.fx.serve(away)
        self.assertEqual((st, body), (200, page))
        self.assertIn("copied_or_moved", hd["x-mc-report-live"])
        renamed = self.fx.results / "renamed-report.html"
        shutil.copy(src, renamed)
        shutil.copy(str(src) + ".claim.json", str(renamed) + ".claim.json")
        self.assertEqual(self.fx.serve(renamed)[0], 409)
        edited = page.replace(b"custody gadget", b"custody gadge7")
        src.write_bytes(edited)
        self.assertEqual(self.fx.serve(src)[0], 409)


class Interruptions(Custody):
    """R5: whatever stops an export, no record is left without its page, and no page that says current without it."""

    def leftovers(self, before):
        """What a stopped export left behind that anybody could read as a report."""
        from workbench.server import provenance, report
        out = []
        for p in sorted(C.exports(self.fx) - before):
            if p.endswith(".claim.json"):
                continue
            if not os.stat(p).st_mode & 0o777:                          # killed before it was complete: nobody can read it
                self.assertRaises(PermissionError, Path(p).read_bytes)
                out.append((False, False, self.fx.serve(p)[0], Path(p)))
                continue
            data = Path(p).read_bytes()
            vouched = provenance.check_file(p, data, schema=report.REPORT_SCHEMA)
            out.append((vouched, b"WAS CURRENT WHEN WRITTEN" in data, self.fx.serve(p)[0], Path(p)))
        return out

    def test_an_exception_at_every_line_of_the_publication(self):
        from workbench.server import provenance, report

        class Stop(BaseException):
            pass
        fns = [report._publish, report._confirm, provenance.sign_bytes] + \
            [getattr(m, n) for m, n in ((provenance, "create_file"), (provenance, "write_all"), (report, "_record_now"))
             if hasattr(m, n)]
        codes = {f.__code__ for f in fns}
        points = C.run(self.fx, self.fx.request(), None, None, "lines", codes)[0].points
        self.assertGreater(len(points), 30)
        text = {}
        for f in fns:
            src, start = inspect.getsourcelines(f)
            text.update({(f.__name__, start + i): x.strip() for i, x in enumerate(src)})
        # an exception a trace function raises on a bare `try:` line leaves by no handler at all (CPython); real ones
        # cannot be raised there. The next line is the same moment.
        ats = [i for i, p in enumerate(points) if text[p] != "try:"]
        stopped = 0
        for at in ats:
            before = C.exports(self.fx)

            def stop():
                raise Stop()
            s = C.Schedule(self.fx, self.fx.request(), C.Change("stop", stop, lambda: None, []), at)
            try:
                s.lines(codes)
            except Stop:
                stopped += 1
            for vouched, says_current, served, p in self.leftovers(before):
                where = s.points[at]
                if vouched:                       # stopped after the last look: a finished export, and a consistent one
                    page = p.read_bytes()
                    rep = {"path": str(p), "claim": C.recorded_claim(p), "sha256": hashlib.sha256(page).hexdigest()}
                    self.assertEqual(C.judge(self.fx, 200, rep, before), [], where)
                else:
                    self.assertFalse(says_current, where)
                    self.assertNotEqual(served, 200, where)
            self.fx.reset()
        self.assertEqual(stopped, len(ats))

    KILLED = r"""
import json, os, signal, sys
sys.path.insert(0, sys.argv[1])
from workbench.server import provenance, report
project, result, digest, runtime = json.loads(sys.argv[2])
codes = {f.__code__ for f in (report._publish, report._confirm, provenance.sign_bytes)}
n, at = 0, 0
def local(frame, event, arg):
    global n
    if event == "line":
        if n == at:
            os.kill(os.getpid(), signal.SIGKILL)
        n += 1
    return local
while True:
    pid = os.fork()
    if pid == 0:
        sys.settrace(lambda f, e, a: local if f.f_code in codes else None)
        report.build(project, [result], runtime=runtime, expect_sha256=digest)
        os._exit(0)
    if os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) != -signal.SIGKILL:
        break
    at += 1
print(at)
"""

    def test_a_kill_at_every_line_of_the_publication(self):
        """No cleanup runs after SIGKILL. What is left is a page nobody vouches for (never served) or a finished one."""
        before = C.exports(self.fx)
        p = subprocess.run([sys.executable, "-B", "-c", self.KILLED, str(ROOT), json.dumps(
            [str(self.fx.toml), str(self.fx.B), C.sha(self.fx.B), self.fx.runtime])], capture_output=True, text=True,
            timeout=600, cwd=str(ROOT))
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        kills = int(p.stdout.split()[-1])
        self.assertGreater(kills, 25)
        left = self.leftovers(before)
        self.assertGreater(len(left), 5)
        for vouched, _, served, page in left:
            if vouched:
                data = page.read_bytes()
                rep = {"path": str(page), "claim": C.recorded_claim(page), "sha256": hashlib.sha256(data).hexdigest()}
                self.assertEqual(C.judge(self.fx, 200, rep, before), [])
            else:
                self.assertEqual(served, 409 if os.stat(page).st_mode & 0o777 else 403)

    def test_a_folder_moved_away_during_the_publication_takes_no_current_page_with_it(self):
        for c in C.folder_changes(self.fx):
            n = len(C.run(self.fx, self.fx.request(), affects=c.affects)[0].points)
            for at in range(n):
                s, st, rep, wrong = C.run(self.fx, self.fx.request(), c, at)
                self.assertEqual(wrong, [], (c.name, s.fired, rep))

    def test_evidence_that_never_stands_still(self):
        """Another program redirects, edits, removes and restores evidence as fast as it can during the exports, and now and
        then rests for a while: nothing is published in between, and something is when it rests."""
        cs = [c for t in ("input a (a link)", "input b (through a folder alias)", "run record", "baseline")
              for c in C.changes(self.fx, restore=True)[t]]
        stop, count = threading.Event(), [0]

        def churn():
            while not stop.is_set():
                c = cs[count[0] % len(cs)]
                c.fire()
                time.sleep(0.0007 * (count[0] % 5))
                c.undo()
                time.sleep(0.0011 * (count[0] % 7) if count[0] % 150 else 1.5)
                count[0] += 1
        t = threading.Thread(target=churn)
        t.start()
        seen, body = {}, self.fx.request()
        try:
            end = time.time() + 6
            while time.time() < end or not {200, 409} <= set(seen):
                st, rep = self.fx.export(body)
                seen[st] = seen.get(st, 0) + 1
                self.assertIn(st, (200, 409), rep)
                if st == 200:
                    page = Path(rep["path"]).read_bytes()
                    ev = C.rows(page)
                    self.assertEqual(C.stamp(page), C.on_a_page(rep["claim"]))
                    if rep["claim"]["current"]:
                        self.assertFalse([r for r in ev if r[4] or r[3] == "missing"])
                if time.time() > end + 60:
                    break
        finally:
            stop.set()
            t.join()
        self.assertGreater(count[0], 20)
        self.assertIn(200, seen, seen)


class OneRead(Custody):
    """R1 and W3: "read once" is literal."""

    def _opened(self, body):
        s = C.run(self.fx, body)[0]
        return [p[5:-1] for p in s.points if p.startswith("open(")]

    def test_every_file_is_read_once_and_compared_twice(self):
        for body in (self.fx.request(), self.fx.request(result=None), self.fx.request(dfma=self.fx.D)):
            opened = self._opened(body)
            for n in ("gadget.toml", "gadget.dfma.toml", "gadget.lock.json", "designer_revB.step", "plate.step",
                      "B.json", "B.json.run.json", "A.json", "A.json.run.json"):
                self.assertEqual(opened.count(n), 3, (n, opened))   # the snapshot, and two comparisons with the disk
            self.assertNotIn("part.step", opened)                       # a link is resolved, never read through

    def test_nothing_is_read_between_the_snapshot_and_the_publication(self):
        from workbench.server import report
        seen, on = [], []
        freeze, publish = report._Identities.freeze, report._publish
        real = os.open, os.lstat, os.stat, os.listdir

        def watch(fn):
            def call(*a, **k):
                if on:
                    seen.append((fn.__name__, a[:1]))
                return fn(*a, **k)
            return call

        def frozen(self_):
            freeze(self_)
            on.append(1)

        def pub(*a, **k):
            on.clear()
            return publish(*a, **k)
        report._Identities.freeze, report._publish = frozen, pub
        os.open, os.lstat, os.stat, os.listdir = map(watch, real)
        try:
            st, rep = self.fx.export(self.fx.request(dfma=self.fx.D))
        finally:
            os.open, os.lstat, os.stat, os.listdir = real
            report._Identities.freeze, report._publish = freeze, publish
        self.assertEqual(st, 200, rep)
        folders = {str(self.fx.proj), str(self.fx.results)}                  # the results folder is made sure of
        self.assertEqual([x for x in seen if str(self.fx.w) in str(x) and str(x[1][0]) not in folders], [])

    def test_the_evidence_and_its_claim_come_from_one_read(self):
        """The result a tab opens: whatever happens to the file meanwhile, the claim is of the document shown."""
        body = {"path": str(self.fx.B), "project": str(self.fx.toml)}
        for c in C.changes(self.fx)["result"][:2]:
            for at in range(200):
                s = C.Schedule(self.fx, None, c, at)
                s._export = lambda: self.fx.wire("POST", "/api/evidence/load", body)
                try:
                    st, _, data = s.looks()
                finally:
                    self.fx.reset()
                if not s.fired:
                    break
                d = json.loads(data)
                self.assertEqual(st, 200, d)
                self.assertEqual(d["document"]["source"]["sha256"], d["claim"]["sha256"], s.fired)
            self.assertGreater(at, 3)

    def test_the_results_listing_reads_each_file_once(self):
        s = C.Schedule(self.fx, None)
        s._export = lambda: self.fx.wire("GET", "/api/authoring/results?path=" + str(self.fx.toml))
        st, _, data = s.looks([str(self.fx.w)])
        d = json.loads(data)
        self.assertEqual({Path(k).name: v["current"] for k, v in d["claims"].items()},
                         {"A.json": False, "B.json": True})
        opened = [p[5:-1] for p in s.points if p.startswith("open(")]
        self.assertEqual({n: opened.count(n) for n in set(opened)}, dict.fromkeys(set(opened), 1))


class SnapshotRules(unittest.TestCase):
    """custody.Snapshot by itself."""

    def setUp(self):
        from workbench.server import custody
        self.K = custody
        self.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p17s-")))
        self.addCleanup(shutil.rmtree, self.d, True)
        for n in "abc":
            (self.d / n).write_text(n)
        os.symlink("a", self.d / "l")
        self.s = custody.Snapshot()

    def p(self, n):
        return str(self.d / n)

    def test_one_declared_path_one_file_one_digest(self):
        s, h = self.s, hashlib.sha256(b"a").hexdigest()
        self.assertEqual((s.digest(self.p("l")), s.resolve(self.p("l"))), (h, self.p("a")))
        C.link("b", self.p("l"))
        (self.d / "a").write_text("other")
        self.assertEqual((s.digest(self.p("l")), s.digest(self.p("a"))), (h, h))  # also under a name asked for later
        self.assertEqual(s.read(self.p("c")), b"c")
        (self.d / "c").write_text("other")
        self.assertEqual(s.read(self.p("c")), b"c")
        out = " | ".join(s.differences())
        for says in ("l leads to another file now (b, it was a)", "a changed", "c changed"):
            self.assertIn(says, out)

    def test_every_way_a_path_can_stop_being_the_same(self):
        for name, change, says in (
                ("same bytes, another file", lambda: C.replace(self.d / "a", b"a"), "a was replaced by another file"),
                ("gone", lambda: os.unlink(self.d / "a"), "a no longer exists"),
                ("appeared", lambda: (self.d / "none").write_text("x"), "none appeared"),
                ("became a folder", lambda: [os.unlink(self.d / "a"), (self.d / "a").mkdir()],
                 "a cannot be read any more"),
                ("became a link", lambda: C.link("b", self.d / "a"), "a leads to another file now")):
            with self.subTest(name):
                self.setUp()
                self.s.digest(self.p("a"))
                self.assertIsNone(self.s.digest(self.p("none")))
                self.assertEqual(self.s.differences(), [])
                change()
                self.assertIn(says, " | ".join(self.s.differences()))

    def test_new_metadata_with_the_same_bytes_is_no_difference(self):
        self.s.digest(self.p("a"))
        real, calls = self.K.observe, []

        def touched(path, *a, **k):
            f = real(path, *a, **k)
            if not calls:
                calls.append(path)
                os.utime(path)                                       # between the hash and the last pass
            return f
        self.K.observe = touched
        try:
            self.assertEqual(self.s.differences(), [])
        finally:
            self.K.observe = real

    def test_all_files_at_one_moment(self):
        """b is hashed after a; a is edited in between: neither read of a and b alone sees it, the last pass does."""
        self.s.digest(self.p("a"))
        self.s.digest(self.p("b"))
        real = self.K.observe

        def late(path, *a, **k):
            if path == self.p("b"):
                (self.d / "a").write_text("other")
            return real(path, *a, **k)
        self.K.observe = late
        try:
            self.assertEqual(self.s.differences(), ["a changed"])
        finally:
            self.K.observe = real

    def test_a_frozen_snapshot_never_looks(self):
        self.s.digest(self.p("a"))
        self.s.freeze()
        os.unlink(self.d / "a")
        self.assertEqual(self.s.digest(self.p("a")), hashlib.sha256(b"a").hexdigest())
        for ask in (self.s.digest, self.s.resolve, self.s.read):
            with self.assertRaises(self.K.LateObservation):
                ask(self.p("b"))
        with self.assertRaises(self.K.LateObservation):
            self.s.read(self.p("a"))                                 # its bytes were never kept

    def test_a_second_version_never_enters(self):
        self.s.digest(self.p("b"))
        self.assertIsNone(self.s.read(self.p("b"), limit=0))          # too large to be a document: its digest stays
        self.assertEqual(self.s.digest(self.p("b")), hashlib.sha256(b"b").hexdigest())
        self.s.digest(self.p("a"))
        (self.d / "a").write_text("other")
        with self.assertRaises(self.K.Changed):
            self.s.read(self.p("a"))
        with self.assertRaises(self.K.Changed):
            self.s.adopt(self.p("a"), b"other")

    def test_only_regular_files_named_by_absolute_paths(self):
        os.mkfifo(self.d / "pipe")
        for n in (self.p("pipe"), self.p(""), "a", "~/a", "", None, 7, self.p("a\0b")):
            self.assertIsNone(self.s.digest(n), n)                    # and no hang on a pipe nobody writes to
        with self.assertRaises(AttributeError):
            self.s.file(self.p("a")).sha256 = "x"


class ModuleRecords(Custody):
    """The module adapters' records and reviews (advisory, never current): signed for the bytes that were read, too."""

    def _finish(self, race):
        from workbench.server.modules import base
        rd = Path(tempfile.mkdtemp(prefix="run-", dir=self.fx.w))
        self.addCleanup(shutil.rmtree, rd, True)
        res = rd / "result.json"
        res.write_text('{"kind": "x", "n": 1}')

        class Adapter(base.ModuleAdapter):
            name = "fake"

            def classify(self, exit_code, outputs, started_at, job=None):
                race(res)                                            # between the classification and the record
                return {"status": "complete", "reason": None}

            def produces_review(self, job):
                return False
        job = base.Job("fake", {}, rd)
        job.exit_code = 0
        job.plan = base.JobPlan(argv=["x"], cwd=str(rd), env={}, outputs={"result": str(res)}, timeout_s=1)
        Adapter().finish(job, None)
        data = res.read_bytes()
        return job, base.provenance_of(res, hashlib.sha256(data).hexdigest())

    def test_a_record_never_vouches_for_a_later_read(self):
        job, pv = self._finish(lambda p: None)
        self.assertEqual(pv["origin"], "run", pv)
        job, pv = self._finish(lambda p: p.write_text('{"kind": "x", "n": 2}'))
        self.assertEqual(pv["origin"], "altered", pv)
        self.assertEqual(job.result["sha256"], hashlib.sha256(b'{"kind": "x", "n": 1}').hexdigest())

    def test_a_baseline_has_the_digest_and_the_origin_of_one_read(self):
        from workbench.server import jobs, provenance
        good, forged = self.fx.A.read_bytes(), self.fx.A.read_bytes().replace(b"FAIL", b"PASS")
        real = provenance.check

        def swapped_back(path, *a):
            self.fx.A.write_bytes(good)
            return real(path, *a)
        self.fx.A.write_bytes(forged)
        provenance.check = swapped_back
        try:
            b, = jobs._basis("project_check", ["mc", "project", "check", "p", "--baseline", str(self.fx.A)])
        finally:
            provenance.check = real
        self.assertEqual((b["sha256"], b["provenance"]), (hashlib.sha256(good).hexdigest(), "run"))


class HonestHost(unittest.TestCase):
    def test_the_stdio_server_closes_its_own_streams(self):
        """W5."""
        env = dict(os.environ, PYTHONWARNINGS="default::ResourceWarning")
        p = subprocess.run([str(ROOT / "bin" / "motioncheck-app"), "--stdio", "--no-open", "--dev-token", "t"],
                           input=b"", capture_output=True, timeout=180, env=env)
        self.assertEqual(p.returncode, 0, p.stderr[-600:])
        self.assertNotIn(b"ResourceWarning", p.stderr)

    def test_processes_that_cannot_be_listed_are_not_counted_as_none(self):
        """W6."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("host_check_17", ROOT / "tools" / "host_check.py")
        hc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hc)
        try:
            listed = bool(subprocess.run(["ps", "-axo", "pid="], capture_output=True).stdout.strip())
        except OSError:
            listed = False                                      # this host does not let processes be listed
        self.assertEqual(hc._sweep("no process carries this token 5f2c"), [] if listed else None)
        path = os.environ["PATH"]
        os.environ["PATH"] = "/nowhere"
        try:
            self.assertIsNone(hc._sweep("token"))
        finally:
            os.environ["PATH"] = path


if __name__ == "__main__":
    unittest.main()
