"""Phase 16 report custody (review rc3 W1) and snapshot wording (W2). Lane `report` (Workbench).

Real checker runs through the Workbench job runner (the Phase 14 `Runs` fixtures: sensor pod rev A FAIL, owned run),
plus an owned rev B run (PASS) of a second project and imported copies. Deterministic, test-only injections: module
attributes replaced for the duration of one export (monkeypatched hooks) and sys.settrace over the real HTTP handler
driven in this thread through an in-memory transport (no network), as the reviewer's harness does. Product code has
no hook of its own. The sealed expectation matrix is lanes/report/EXPECTED.md (ids S1..P3, V1..V6, L1)."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path

from workbench.tests.test_phase14 import Runs, _sha

REFUSED = {"report_publication_mismatch", "report_record_exists", "report_record_changed", "result_changed", "exists"}


def _h(b):
    return hashlib.sha256(b).hexdigest()


class _Wire:
    """In-memory socket: the real Handler parses the request and writes the response here (no network)."""

    def __init__(self, req):
        self.req, self.res = req, b""

    def makefile(self, *a, **k):
        return io.BytesIO(self.req)

    def sendall(self, d):
        self.res += bytes(d)

    def setsockopt(self, *a):
        pass

    def settimeout(self, *a):
        pass


class Report16(Runs):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from workbench.tests import _hosts
        cls.srv = _hosts.handler_server("t16")              # these tests call the handler themselves: no socket
        cls.srv.tool_info = (cls.rt["version"], cls.rt["kernel"])
        # an owned PASS run of the second project (rev B adopted), and imported copies (no run record)
        cls.P = cls.d2 / "results" / "P.json"
        g = cls.run_job({"kind": "project_check", "project": cls.proj2, "out": str(cls.P)})
        assert g["verdict"] == "PASS", g
        cls.IA = cls.d / "results" / "imported_fail.json"
        shutil.copy(cls.A, cls.IA)
        cls.IP = cls.d2 / "results" / "imported_pass.json"
        shutil.copy(cls.P, cls.IP)

    @classmethod
    def tearDownClass(cls):
        cls.srv.server_close()
        super().tearDownClass()

    # ---- transport (same thread: sys.settrace and patched module attributes apply to the real handler)
    def wire(self, method, route, body=None):
        from workbench.server import app
        b = json.dumps(body).encode() if body is not None else b""
        req = (f"{method} {route} HTTP/1.0\r\nHost: 127.0.0.1\r\nX-MC-Token: t16\r\nContent-Type: application/json\r\n"
               f"Content-Length: {len(b)}\r\n\r\n").encode() + b
        w = _Wire(req)
        app.Handler(w, ("127.0.0.1", 1), self.srv)
        head, data = w.res.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        status = int(lines[0].split()[1])
        headers = {k.strip().lower(): v.strip() for k, v in (ln.split(":", 1) for ln in lines[1:] if ":" in ln)}
        return status, headers, data

    def export(self, project, result=None, historical=None, sha="auto"):
        body = {"project": str(project)}
        if result is not None:
            body["result"] = str(result)
            if sha == "auto":
                body["result_sha256"] = _sha(result)
            elif sha is not None:
                body["result_sha256"] = sha
        if historical is not None:
            body["historical"] = historical
        st, _, data = self.wire("POST", "/api/report/bundle", body)
        return st, json.loads(data)

    def serve(self, path):
        return self.wire("GET", "/api/file?path=" + urllib.parse.quote(str(path)))

    @staticmethod
    def record(path):
        try:
            return json.loads(Path(str(path) + ".claim.json").read_text())
        except (OSError, ValueError):
            return None

    @staticmethod
    def overall(page):
        m = re.search(rb" \xc2\xb7 overall (.*?)<span class='muted'>", page)
        return re.sub(rb"<[^>]*>", b"", m.group(1)).strip().decode() if m else None

    def assert_custody(self, rep, verdict):
        """K3 + K4 for an export the API answered with 200."""
        p = Path(rep["path"])
        disk = p.read_bytes()
        rec = self.record(p)
        self.assertIsNotNone(rec)
        self.assertEqual(_h(disk), rep["sha256"])                         # disk = response
        self.assertEqual(rec["sha256"], rep["sha256"])                    # record = response
        st, hd, body = self.serve(p)
        self.assertEqual(st, 200, body[:300])
        self.assertEqual(body, disk)                                      # served = recorded bytes exactly
        self.assertEqual(hd.get("x-mc-report-sha256"), rep["sha256"])
        self.assertIn(verdict, self.overall(body))
        self.assert_snapshot_wording(body)
        return body

    def assert_snapshot_wording(self, page):
        self.assertIn(b"Snapshot written ", page)
        self.assertNotIn(b"CURRENT.", page)
        self.assertNotIn(b"as they are now", page)
        self.assertNotIn(b"as it is now", page)
        self.assertNotIn(b"the files as they are", page.replace(b"the files as they were", b""))


class PositiveControls(Report16):
    def test_p1_ordinary_fail_export_is_served_fail_as_recorded(self):
        st, rep = self.export(self.proj, self.IA, historical=True)
        self.assertEqual(st, 200, rep)
        body = self.assert_custody(rep, "FAIL (as recorded)")
        self.assertIn(b"HISTORICAL EXPORT", body)
        self.assertIn(("sha256 <span class='mono'>" + _sha(self.IA)).encode(), body)

    def test_p2_ordinary_pass_export_owned_current_run(self):
        st, rep = self.export(self.proj2, self.P)
        self.assertEqual(st, 200, rep)
        body = self.assert_custody(rep, "PASS")
        self.assertIn(b"WAS CURRENT WHEN WRITTEN", body)
        self.assertTrue(rep["claim"]["current"])
        st, rep = self.export(self.proj2, self.IP, historical=True)       # imported PASS, historical
        self.assertEqual(st, 200, rep)
        self.assert_custody(rep, "PASS (as recorded)")

    def test_p3_current_fail_automatic_selection(self):
        st, rep = self.export(self.proj)
        self.assertEqual(st, 200, rep)
        body = self.assert_custody(rep, "FAIL")
        self.assertIn(b"WAS CURRENT WHEN WRITTEN", body)
        self.assertEqual(rep["claim"]["result"], str(self.A))
        self.assertEqual(rep["claim"]["wording"], "snapshot/1")


class ResultBoundary(Report16):
    def test_s1_result_replaced_before_the_single_read_refuses(self):
        work = self.d / "results" / "s1.json"
        shutil.copy(self.IA, work)
        want = _sha(work)
        doc = json.loads(work.read_text())
        doc["verdict"]["overall"] = "PASS"
        work.write_text(json.dumps(doc))
        before = set((self.d / "results").glob("*.html"))
        st, rep = self.export(self.proj, work, historical=True, sha=want)
        self.assertEqual(st, 409, rep)
        self.assertEqual(rep["error"]["code"], "result_changed")
        self.assertEqual(set((self.d / "results").glob("*.html")), before)    # nothing written
        for bad in ("", "0" * 63, "Z" * 64):
            st, rep = self.export(self.proj, work, historical=True, sha=bad)
            self.assertEqual((st, rep["error"]["code"]), (409, "result_changed"))

    def test_s3_a_named_result_that_is_gone_is_never_replaced_by_another_selection(self):
        work = self.d / "results" / "s3.json"
        shutil.copy(self.IA, work)
        want = _sha(work)
        work.unlink()
        st, rep = self.export(self.proj, work, historical=True, sha=want)
        self.assertEqual((st, rep["error"]["code"]), (404, "not_found"))         # the route: no such file
        from workbench.server import report                                     # build(): never another selection
        with self.assertRaises(report.ReportRefused) as cm:
            report.build(self.proj, [str(work)], [], runtime=self.rt, expect_sha256=want, historical=True)
        self.assertEqual(cm.exception.code, "result_changed")

    def test_s2_result_replaced_after_the_single_read_refuses(self):
        # rc2 (EXPECTED_rc2.md, "Changes to earlier expectations"): was harmless (page bound to the bytes read); the
        # result is now an identity re-checked to the end of the export, so a replacement refuses the export
        from workbench.server import ownership
        work = self.d / "results" / "s2.json"
        shutil.copy(self.IA, work)
        want = _sha(work)
        real = ownership.read_snapshot

        def read_then_swap(path, *snapshot):
            # Phase 17 adjudication (2026-12-21): build() passes its snapshot along; the schedule and what is expected
            # of it are unchanged
            import inspect
            out = real(path, *snapshot)
            if str(path) == str(work) and inspect.stack()[1].function == "build":     # build()'s single read
                doc = json.loads(work.read_text())
                doc["verdict"]["overall"] = "PASS"
                work.write_text(json.dumps(doc))
            return out
        ownership.read_snapshot = read_then_swap
        try:
            st, rep = self.export(self.proj, work, historical=True, sha=want)
        finally:
            ownership.read_snapshot = real
        self.assertEqual((st, rep["error"]["code"]), (409, "inputs_changed"), rep)
        for p in (self.d / "results").glob("*.html"):            # nothing that names the replaced bytes is served
            st2, _, body = self.serve(p)
            if st2 == 200:
                self.assertNotIn("PASS", self.overall(body) or "")


class PublicationBoundaries(Report16):
    """W1..W4, R1..R4: module attributes replaced for one export (test-only hooks)."""

    def _patched(self, mod, name, make):
        real = getattr(mod, name)
        setattr(mod, name, make(real))
        try:
            return self.export(self.proj, self.IA, historical=True)
        finally:
            setattr(mod, name, real)

    def _assert_refused(self, st, rep, code):
        self.assertEqual(st, 409, rep)
        self.assertEqual(rep["error"]["code"], code)
        # no record anywhere vouches for a page that says PASS for this FAIL source; nothing PASS is served
        for p in (self.d / "results").glob("*.html"):
            st2, _, body = self.serve(p)
            if st2 == 200:
                self.assertNotIn("PASS", self.overall(body) or "")
                self.assertEqual(self.record(p)["sha256"], _h(p.read_bytes()))

    @staticmethod
    def _edit(p):
        p = Path(p)
        p.write_bytes(p.read_bytes().replace(b"FAIL", b"PASS"))

    def test_w1_destination_created_first_is_never_overwritten(self):
        from workbench.server import report
        seen = {}

        def make(real):
            def pub(out, page, stamp, *rest):
                Path(out).write_bytes(b"someone else's file")
                seen["out"] = out
                return real(out, page, stamp, *rest)
            return pub
        st, rep = self._patched(report, "_publish", make)
        self.assertEqual((st, rep["error"]["code"]), (409, "exists"))
        self.assertEqual(Path(seen["out"]).read_bytes(), b"someone else's file")
        self.assertIsNone(self.record(seen["out"]))

    def test_w2_planted_link_at_the_destination_is_refused(self):
        from workbench.server import report
        target = self.d / "link_target.html"
        target.write_bytes(b"target")
        seen = {}

        def make(real):
            def pub(out, page, stamp, *rest):
                os.symlink(target, out)
                seen["out"] = out
                return real(out, page, stamp, *rest)
            return pub
        st, rep = self._patched(report, "_publish", make)
        try:
            self.assertEqual((st, rep["error"]["code"]), (409, "exists"))
            self.assertEqual(target.read_bytes(), b"target")
            self.assertIsNone(self.record(seen["out"]))
        finally:
            os.unlink(seen["out"])

    def test_w3_in_place_edit_after_the_write_refuses_before_any_record(self):
        from workbench.server import report

        def make(real):
            calls = []

            def confirm(out, page, mine, when):
                if not calls:
                    calls.append(out)
                    self._edit(out)
                return real(out, page, mine, when)
            return confirm
        st, rep = self._patched(report, "_confirm", make)
        self._assert_refused(st, rep, "report_publication_mismatch")

    def test_w4_rename_replacement_with_identical_bytes_refuses(self):
        from workbench.server import report

        def make(real):
            calls = []

            def confirm(out, page, mine, when):
                if not calls:
                    calls.append(out)
                    tmp = out + ".swap"
                    Path(tmp).write_bytes(Path(out).read_bytes())
                    os.replace(tmp, out)                                    # same bytes, another inode
                return real(out, page, mine, when)
            return confirm
        st, rep = self._patched(report, "_confirm", make)
        self._assert_refused(st, rep, "report_publication_mismatch")

    def test_w5_changed_and_put_back_before_it_is_watched_refuses(self):
        """Phase 17, lane QA (X10): in the instant between its last byte and the start of its watch. The bytes are right again; its
        date is not."""
        from workbench.server import report

        def make(real):
            def hold(ids, path):
                if str(path).endswith(".html"):
                    good = Path(path).read_bytes()
                    self._edit(path)
                    Path(path).write_bytes(good)
                return real(ids, path)
            return hold
        st, rep = self._patched(report._Identities, "hold", make)
        self._assert_refused(st, rep, "report_publication_mismatch")
        self.assertIn("put back", rep["error"]["message"])

    def test_w6_nobody_can_open_it_before_it_is_dated(self):
        """Phase 17, lane QA (X10, once more): between its last byte and the look at its date, when the export's thread has to wait for
        the processor. No date tells a change from then. So the page has no permissions until it has its date; nor has its record."""
        from unittest import mock
        from workbench.server import provenance
        tried, results, edit = [], self.d / "results", self._edit

        class Slow:
            """The system calls of provenance.py. Whenever it looks at a file that it has written, somebody tries to change it first."""
            def __getattr__(self, name):
                return getattr(os, name)

            def fstat(self, fd):
                now = os.fstat(fd)
                for p in results.glob("*.html*"):
                    if p.stat().st_ino == now.st_ino and now.st_size:
                        good = None
                        try:
                            good = p.read_bytes()
                            edit(p)
                            p.write_bytes(good)
                        except PermissionError:
                            pass
                        tried.append(("".join(p.suffixes[-1:]), good is not None))
                return os.fstat(fd)
        with mock.patch.object(provenance, "os", Slow()):
            st, rep = self.export(self.proj, self.IA, historical=True)
        # (Phase 19: a report is called by its design, verdict and date; the page ends in .html, its record in .json)
        self.assertEqual(tried[0], (".html", False))                         # while it had no date
        self.assertIn((".html", True), tried)                                # the second look came when it was open
        self._assert_refused(st, rep, "report_publication_mismatch")
        umask = os.umask(0o022)
        os.umask(umask)
        st, rep = self.export(self.proj, self.IA, historical=True)
        self.assertEqual(st, 200, rep)
        for p in (rep["path"], rep["path"] + ".claim.json"):
            self.assertEqual(os.stat(p).st_mode & 0o777, 0o644 & ~umask, p)

    def test_w7_a_page_that_was_never_finished_says_so(self):
        """The disk is full after half of it: what is left can be read, says that nothing was published, and is not served."""
        from workbench.server import provenance
        seen = {}

        def make(real):
            def write_all(fd, data):
                os.write(fd, data[:len(data) // 2])
                seen["mode"] = os.fstat(fd).st_mode & 0o777
                raise OSError(28, "No space left on device")
            return write_all
        before = set((self.d / "results").glob("*.html"))
        st, rep = self._patched(provenance, "write_all", make)
        self._assert_refused(st, rep, "report_not_written")
        self.assertEqual(seen["mode"], 0)
        left, = set((self.d / "results").glob("*.html")) - before
        self.assertIn(b"report was not published", left.read_bytes())
        self.assertEqual(self.serve(left)[0], 409)

    def test_r1_edit_before_the_record_is_created_refuses_and_leaves_no_record(self):
        from workbench.server import provenance
        seen = {}

        def make(real):
            def sign(path, data, **kw):
                seen["out"] = path
                self._edit(path)
                return real(path, data, **kw)
            return sign
        st, rep = self._patched(provenance, "sign_bytes", make)
        self._assert_refused(st, rep, "report_publication_mismatch")
        self.assertIsNone(self.record(seen["out"]))                          # withdrawn
        self.assertEqual(self.serve(seen["out"])[0], 409)

    def test_r2_a_record_planted_at_the_record_name_refuses(self):
        from workbench.server import provenance
        seen = {}
        forged = json.dumps({"schema": "motioncheck.workbench-report/1", "file": "x", "sha256": "0" * 64,
                             "hmac": "0" * 64}).encode()

        def make(real):
            def sign(path, data, **kw):
                seen["out"] = path
                Path(str(path) + ".claim.json").write_bytes(forged)
                return real(path, data, **kw)
            return sign
        st, rep = self._patched(provenance, "sign_bytes", make)
        self._assert_refused(st, rep, "report_record_exists")
        self.assertEqual(Path(str(seen["out"]) + ".claim.json").read_bytes(), forged)   # never replaced
        self.assertEqual(self.serve(seen["out"])[0], 409)

    def test_r3_record_replaced_after_creation_refuses(self):
        from workbench.server import provenance
        seen = {}

        def make(real):
            def sign(path, data, **kw):
                rp, rec = real(path, data, **kw)
                seen["out"] = path
                doc = json.loads(rec)
                doc["sha256"] = "1" * 64
                Path(rp).write_text(json.dumps(doc))
                return rp, rec
            return sign
        st, rep = self._patched(provenance, "sign_bytes", make)
        self._assert_refused(st, rep, "report_record_changed")
        self.assertEqual(self.serve(seen["out"])[0], 409)

    def test_r4_page_edited_after_the_record_before_the_answer_refuses(self):
        from workbench.server import provenance
        seen = {}

        def make(real):
            def sign(path, data, **kw):
                out = real(path, data, **kw)
                seen["out"] = path
                self._edit(path)
                return out
            return sign
        st, rep = self._patched(provenance, "sign_bytes", make)
        self._assert_refused(st, rep, "report_publication_mismatch")
        self.assertIsNone(self.record(seen["out"]))                          # this export's record withdrawn
        self.assertEqual(self.serve(seen["out"])[0], 409)


class ServeBoundaries(Report16):
    def _fresh(self):
        st, rep = self.export(self.proj, self.IA, historical=True)
        self.assertEqual(st, 200, rep)
        return rep

    def test_o1_late_edit_is_not_served(self):
        rep = self._fresh()
        p = Path(rep["path"])
        p.write_bytes(p.read_bytes().replace(b"FAIL", b"PASS"))
        st, _, body = self.serve(p)
        self.assertEqual(st, 409)
        self.assertEqual(json.loads(body)["error"]["code"], "unstamped_html")

    def test_o2_replacement_after_the_routes_single_read_is_harmless(self):
        rep = self._fresh()
        p = Path(rep["path"])
        real = Path.read_bytes

        def read_then_swap(self_):
            data = real(self_)
            if str(self_) == str(p):
                p.write_bytes(data.replace(b"FAIL", b"PASS"))
            return data
        Path.read_bytes = read_then_swap
        try:
            st, hd, body = self.serve(p)
        finally:
            Path.read_bytes = real
        self.assertEqual(st, 200)
        self.assertEqual(_h(body), rep["sha256"])
        self.assertEqual(hd["x-mc-report-sha256"], rep["sha256"])
        self.assertIn("FAIL", self.overall(body))
        self.assertEqual(self.serve(p)[0], 409)                            # the swapped page itself never is served

    def test_o3_record_replaced_before_the_route_reads_it(self):
        rep = self._fresh()
        p = Path(rep["path"])
        rp = Path(str(p) + ".claim.json")
        doc = json.loads(rp.read_text())
        doc["sha256"] = _h(p.read_bytes().replace(b"FAIL", b"PASS"))
        rp.write_text(json.dumps(doc))
        self.assertEqual(self.serve(p)[0], 409)


class Sweep(Report16):
    """L1: one export per traced line event inside the publication (report.py and provenance.py frames from the call
    of _publish to the end of the request), with a replacement of the destination at exactly that event."""

    def _run(self, inject_at, mode):
        from workbench.server import report as R
        ctx = {"n": 0, "on": False, "out": None, "page": None, "done": False, "closed": False, "events": []}
        files = ("/server/report.py", "/server/provenance.py", "/server/app.py")

        def tracer(frame, event, arg):
            co = frame.f_code
            if event == "call" and co is R._publish.__code__ and ctx["out"] is None:
                ctx["on"], ctx["out"], ctx["page"] = True, frame.f_locals["out"], frame.f_locals["page"]
            if ctx["on"] and event == "line" and co.co_filename.endswith(files):
                i = ctx["n"]
                ctx["n"] += 1
                ctx["events"].append((os.path.basename(co.co_filename), co.co_name, frame.f_lineno))
                if i == inject_at and os.path.exists(ctx["out"]):
                    p, other = Path(ctx["out"]), ctx["page"].replace(b"FAIL", b"PASS")
                    if mode == "edit":
                        try:
                            p.write_bytes(other)
                        except PermissionError:                            # not complete yet: nobody can (Phase 17)
                            ctx["closed"] = True
                    else:
                        tmp = Path(str(p) + ".swap")
                        tmp.write_bytes(other)
                        os.replace(tmp, p)
                    ctx["done"] = not ctx["closed"]
            return tracer
        sys.settrace(tracer)
        try:
            st, rep = self.export(self.proj, self.IA, historical=True)
        finally:
            sys.settrace(None)
        return st, rep, ctx

    def test_l1_every_line_of_the_publication(self):
        st, rep, ctx = self._run(-1, "edit")                               # dry run: the event sequence
        self.assertEqual(st, 200, rep)
        n = ctx["n"]
        self.assertGreater(n, 20)
        outcomes, closed = {}, []
        for mode in ("edit", "swap"):
            for i in range(n):
                st, rep, c = self._run(i, mode)
                where = c["events"][i] if i < len(c["events"]) else None
                if c["closed"]:
                    closed.append(where[1])
                    self.assertEqual(st, 200, (where, rep))
                page = c["page"]
                out = Path(c["out"])
                rec = self.record(out)
                # never a record for bytes other than the rendered page B
                if rec is not None:
                    self.assertEqual(rec["sha256"], _h(page), (mode, i, where))
                sst, _, body = self.serve(out)
                if sst == 200:                                             # whatever is served is exactly B: FAIL
                    self.assertEqual(body, page, (mode, i, where))
                    self.assertIn("FAIL", self.overall(body))
                if st == 200:
                    self.assertEqual(rep["sha256"], _h(page), (mode, i, where))
                    if c["done"] and out.read_bytes() != page:
                        kind = "post-publication (route refuses)"
                        self.assertEqual(sst, 409, (mode, i, where))
                    else:
                        kind = "harmless"
                        self.assertEqual(sst, 200, (mode, i, where))
                else:
                    self.assertEqual(st, 409, (mode, i, where, rep))
                    self.assertIn(rep["error"]["code"], REFUSED)
                    self.assertNotEqual(sst, 200, (mode, i, where))
                    kind = "refused:" + rep["error"]["code"]
                outcomes[(mode, i)] = (where, kind)
        Sweep.outcomes = outcomes
        out = os.environ.get("WB_P16_SWEEP_OUT")
        if out:
            with open(out, "w") as fh:
                for (mode, i), (where, kind) in sorted(outcomes.items()):
                    fh.write(f"{mode}\t{i}\t{where}\t{kind}\n")
        kinds = {k for _, k in outcomes.values()}
        self.assertTrue(any(k.startswith("refused") for k in kinds), kinds)
        self.assertIn("write_all", closed)


class Overlap(Report16):
    """C1..C3: a second export runs entirely inside the first one's publication window."""

    def _inside(self, second):
        from workbench.server import report
        real = report._confirm
        got = {}

        def confirm(out, page, mine, when):
            if "second" not in got:
                got["second"] = None
                got["second"] = second()
            return real(out, page, mine, when)
        report._confirm = confirm
        try:
            first = self.export(self.proj, self.IA, historical=True)
        finally:
            report._confirm = real
        return first, got["second"]

    def test_c1_same_project_same_result(self):
        (st1, r1), (st2, r2) = self._inside(lambda: self.export(self.proj, self.IA, historical=True))
        self.assertEqual((st1, st2), (200, 200), (r1, r2))
        self.assertNotEqual(r1["path"], r2["path"])
        self.assert_custody(r1, "FAIL (as recorded)")
        self.assert_custody(r2, "FAIL (as recorded)")
        self.assertNotEqual(self.record(r1["path"])["file"], self.record(r2["path"])["file"])   # one record per page
        self.assertNotEqual(self.record(r1["path"])["nonce"], self.record(r2["path"])["nonce"])

    def test_c2_fail_and_pass_exports_interleaved(self):
        (st1, r1), (st2, r2) = self._inside(lambda: self.export(self.proj2, self.P))
        self.assertEqual((st1, st2), (200, 200), (r1, r2))
        self.assert_custody(r1, "FAIL (as recorded)")
        self.assert_custody(r2, "PASS")
        self.assertNotEqual(r1["sha256"], r2["sha256"])

    def test_c3_same_explicit_destination(self):
        from workbench.server import report
        dest = self.d / "results" / "c3-report.html"
        real = report._confirm
        got = {}

        def confirm(out, page, mine, when):
            if "second" not in got:
                got["second"] = None
                try:
                    got["second"] = report.build(self.proj2, [str(self.P)], [], out=str(dest), runtime=self.rt)
                except FileExistsError as e:
                    got["second"] = e
            return real(out, page, mine, when)
        report._confirm = confirm
        try:
            first = report.build(self.proj, [str(self.IA)], [], out=str(dest), runtime=self.rt, historical=True)
        finally:
            report._confirm = real
        self.assertIsInstance(got["second"], FileExistsError)
        self.assertEqual(first["sha256"], _h(dest.read_bytes()))
        self.assertEqual(self.record(dest)["sha256"], first["sha256"])
        self.assertIn("FAIL (as recorded)", self.overall(dest.read_bytes()))
        # and the other order: the second export takes the name first, the first one is refused
        dest2 = self.d / "results" / "c3b-report.html"
        real_pub = report._publish

        def pub(out, page, stamp, *rest):
            if "late" not in got:
                got["late"] = None
                got["late"] = report.build(self.proj2, [str(self.P)], [], out=str(dest2), runtime=self.rt)
            return real_pub(out, page, stamp, *rest)
        report._publish = pub
        try:
            with self.assertRaises(FileExistsError):
                report.build(self.proj, [str(self.IA)], [], out=str(dest2), runtime=self.rt, historical=True)
        finally:
            report._publish = real_pub
        self.assertEqual(got["late"]["sha256"], _h(dest2.read_bytes()))
        self.assertIn("PASS", self.overall(dest2.read_bytes()))


class SnapshotWording(Report16):
    """W2 V1..V6 and legacy pages."""

    def test_v1_save_as_of_the_served_page_is_the_dated_snapshot(self):
        st, rep = self.export(self.proj)
        st, hd, body = self.serve(rep["path"])
        self.assertEqual(st, 200)
        self.assertTrue(hd["x-mc-report-live"].startswith("verified-current-at="), hd)
        saved = Path(tempfile.mkdtemp(prefix="wb-p16-save-")) / "Saved report.html"
        try:
            saved.write_bytes(body)
            data = saved.read_bytes()
            self.assertEqual(_h(data), rep["sha256"])
            self.assert_snapshot_wording(data)
            written = rep["claim"]["written_at"]
            self.assertIn(f"Snapshot written {written}:".encode(), data)
            self.assertIn(rep["claim"]["sha256"].encode(), data)
            self.assertIn(b"verdict FAIL;", data)
            self.assertIn(b"WAS CURRENT WHEN WRITTEN.", data)
            self.assertIn(b"at the time of writing it was the current verification of this project", data)
            self.assertIn(b"not re-verified since then", data)
            dates = set(re.findall(rb"\d{4}-\d\d-\d\d \d\d:\d\d:\d\dZ", data))
            self.assertEqual(dates, {written.encode()})          # one date: when the snapshot was written
        finally:
            shutil.rmtree(saved.parent, ignore_errors=True)

    def test_v2_stale_tab_reserve_keeps_the_bytes_and_dates_the_headers(self):
        st, rep = self.export(self.proj)
        st, h1, b1 = self.serve(rep["path"])
        self.assertTrue(h1["x-mc-report-live"].startswith("verified-current-at="))
        t = Path(self.proj).read_text()
        try:
            Path(self.proj).write_text(t + "\n# changed after the report\n")
            st, h2, b2 = self.serve(rep["path"])
            self.assertEqual(st, 200)
            self.assertEqual(b1, b2)                                          # the page never changes
            self.assertTrue(h2["x-mc-report-live"].startswith("not-current; checked-at="), h2)
            self.assert_snapshot_wording(b2)
        finally:
            Path(self.proj).write_text(t)

    def test_v3_disconnected_direct_read(self):
        st, rep = self.export(self.proj)
        self.assert_snapshot_wording(Path(rep["path"]).read_bytes())

    def test_v4_copied_directory(self):
        from workbench.tests.test_phase15_integrity import _copy_root
        st, rep = self.export(self.proj)
        root2 = Path(tempfile.mkdtemp(prefix="wb-p16-root2-")) / "copied project"
        try:
            _copy_root(self.d, root2)
            p2 = root2 / "results" / Path(rep["path"]).name
            self.assert_snapshot_wording(p2.read_bytes())
            st, hd, body = self.serve(p2)
            self.assertEqual(st, 200)
            self.assertEqual(body, Path(rep["path"]).read_bytes())
            self.assertIn("copied_or_moved", hd["x-mc-report-live"])
        finally:
            shutil.rmtree(root2.parent, ignore_errors=True)

    def test_v5_replacement(self):
        st, rep = self.export(self.proj2, self.P)
        p = Path(rep["path"])
        orig = self.P.read_bytes()
        try:
            self.P.write_bytes(self.A.read_bytes())                            # the result replaced
            st, hd, body = self.serve(p)
            self.assertEqual(st, 200)
            self.assertEqual(_h(body), rep["sha256"])
            self.assertTrue(hd["x-mc-report-live"].startswith("not-current"), hd)
        finally:
            self.P.write_bytes(orig)
        page = p.read_bytes()
        try:
            p.write_bytes(page.replace(b"PASS", b"FAIL"))                     # the page replaced
            self.assertEqual(self.serve(p)[0], 409)
        finally:
            p.write_bytes(page)
        self.assertEqual(self.serve(p)[0], 200)

    def test_v6_revisions_a_then_b(self):
        st, ra = self.export(self.proj)
        st, rb = self.export(self.proj2, self.P)
        a, b = Path(ra["path"]).read_bytes(), Path(rb["path"]).read_bytes()
        self.assertIn(_sha(self.A).encode(), a)
        self.assertIn(b"verdict FAIL;", a)
        self.assertIn(_sha(self.P).encode(), b)
        self.assertIn(b"verdict PASS;", b)
        for x in (a, b):
            self.assert_snapshot_wording(x)

    def test_withheld_and_empty_pages_are_snapshots_too(self):
        from workbench.server import report
        r = report.build(self.proj2, [str(self.A)], [], runtime=self.rt)          # foreign, not historical: withheld
        data = Path(r["path"]).read_bytes()
        self.assert_snapshot_wording(data)
        self.assertIn(b"verdict withheld", data)
        d = Path(tempfile.mkdtemp(prefix="wb-p16-empty-"))
        try:
            shutil.copy(self.proj, d / "sensor_pod.toml")
            for n in ("sensor_pod_revA.step",):
                shutil.copy(self.d / n, d / n)
            r = report.build(str(d / "sensor_pod.toml"), [], [], runtime=self.rt)
            data = Path(r["path"]).read_bytes()
            self.assert_snapshot_wording(data)
            self.assertIn(b"no MotionCheck result is printed", data)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_legacy_current_pages_are_not_served_legacy_history_is(self):
        from workbench.server import provenance, report
        st, rep = self.export(self.proj)
        page = Path(rep["path"]).read_bytes()
        for current in (True, False):
            stamp = dict(rep["claim"], current=current)
            stamp.pop("wording")
            stamp.pop("written_at")
            import html as _html
            meta = _html.escape(json.dumps(stamp, separators=(",", ":"), sort_keys=True), quote=True).encode()
            legacy = re.sub(rb"<meta name='motioncheck-claim' content=\"[^\"]*\">",
                            b"<meta name='motioncheck-claim' content=\"" + meta.replace(b"\\", b"\\\\") + b"\">", page,
                            count=1)
            legacy = legacy.replace(b"WAS CURRENT WHEN WRITTEN", b"CURRENT. An owned run on the files as they are now")
            lp = self.d / "results" / f"legacy-{current}-report.html"
            lp.write_bytes(legacy)
            provenance.sign_file(lp, schema=report.REPORT_SCHEMA, extra={"claim": stamp})
            st, _, body = self.serve(lp)
            if current:
                self.assertEqual((st, json.loads(body)["error"]["code"]), (409, "legacy_report_wording"))
            else:
                self.assertEqual(st, 200)
                self.assertEqual(body, legacy)


# ======================================================================================================================
# Phase 16 rc2 (review Phase 16 rc1 W1/W2): one consistent identity set per export; dated selection and comparison
# wording; no struck "verified fix" text. Sealed ids J1..J11, T1..T3 (lanes/report/EXPECTED_rc2.md).

def _text(page):
    import html as _html
    return " ".join(_html.unescape(re.sub(r"<[^>]*>", " ", page.decode("utf-8"))).split())


class _IdentityFixture(Report16):
    """A FAIL (rev A project), PB = rev B project run against baseline A (PASS, current), valid alternates."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.PB = cls.d2 / "results" / "PB.json"
        g = cls.run_job({"kind": "project_check", "project": cls.proj2, "out": str(cls.PB), "baseline": str(cls.A)})
        assert g["verdict"] == "PASS", g
        cls.step = cls.d2 / "sensor_pod_revB.step"                 # PB's working STEP
        cls.alt = (cls.d / "sensor_pod_revA.step").read_bytes()    # a valid alternate STEP

    def setUp(self):
        self.keep = {p: p.read_bytes() for p in (self.step, Path(self.proj2), self.A, self.PB)}

    def tearDown(self):
        for p, b in self.keep.items():
            p.write_bytes(b)

    def _after(self, hook_name, swap, auto=False):
        """Run one export of PB with `swap` applied right after report.<hook> ran; restore after the export."""
        from workbench.server import report
        cls_hook = hook_name.startswith("_Identities.")
        owner = report._Identities if cls_hook else report
        name = hook_name.split(".")[-1]
        real = getattr(owner, name)
        fired = []

        def wrapped(*a, **k):
            out = real(*a, **k)
            if not fired:
                fired.append(1)
                swap()
            return out
        setattr(owner, name, wrapped)
        try:
            return (self.export(self.proj2) if auto else self.export(self.proj2, self.PB)), fired
        finally:
            setattr(owner, name, real)
            for p, b in self.keep.items():
                p.write_bytes(b)

    def _swap_step(self):
        self.step.write_bytes(self.alt)

    def _refused(self, res):
        (st, rep), fired = res
        self.assertTrue(fired)
        self.assertEqual((st, rep.get("error", {}).get("code")), (409, "inputs_changed"), rep)

class Identities(_IdentityFixture):
    def test_j11_positive_controls_print_recorded_and_disk_digests(self):
        st, rep = self.export(self.proj2, self.PB)
        self.assertEqual(st, 200, rep)
        body = self.assert_custody(rep, "PASS")
        self.assertTrue(rep["claim"]["current"])
        txt = _text(body)
        sha_step = _sha(self.step)
        self.assertIn(f"SHA-256 on disk when written ({rep['claim']['written_at']})", txt)
        # the used input row: recorded by the run = on disk when written
        self.assertIn(f"input a used by the result sensor_pod_revB.step {sha_step} {sha_step}", txt)
        self.assertNotIn("differs", txt)
        st, rep = self.export(self.proj, self.A)
        self.assertEqual(st, 200, rep)
        self.assert_custody(rep, "FAIL")
        st, rep = self.export(self.proj2)                                   # automatic selection
        self.assertEqual(st, 200, rep)
        self.assertEqual(rep["claim"]["result"], str(self.PB))

    def test_j1_step_replaced_after_the_claim(self):
        self._refused(self._after("_Identities.agrees_with", self._swap_step))

    def test_j2_same_with_automatic_selection(self):
        self._refused(self._after("_Identities.agrees_with", self._swap_step, auto=True))

    def test_j3_step_replaced_after_the_evidence_table(self):
        self._refused(self._after("_evidence_table", self._swap_step))

    def test_j4_project_edited_after_the_claim(self):
        self._refused(self._after("_Identities.agrees_with",
                                  lambda: Path(self.proj2).write_text(Path(self.proj2).read_text() + "\n# edit\n")))

    def test_j5_baseline_replaced_after_the_claim(self):
        self._refused(self._after("_Identities.agrees_with", lambda: self.A.write_bytes(self.A.read_bytes() + b"\n")))

    def test_j6_aba_swap_only_while_the_claim_runs(self):
        from workbench.server import ownership
        real = ownership.claim
        fired = []

        def during(path, **kw):
            if not fired and str(path) == str(self.PB) and kw.get("_data") is not None:
                fired.append(1)
                old = self.step.read_bytes()
                self.step.write_bytes(self.alt)
                try:
                    return real(path, **kw)
                finally:
                    self.step.write_bytes(old)
            return real(path, **kw)
        ownership.claim = during
        try:
            res = self.export(self.proj2, self.PB)
        finally:
            ownership.claim = real
        self._refused((res, fired))

    def test_j7_change_before_any_observation_is_consistent_not_current(self):
        self.step.write_bytes(self.alt)
        try:
            st, rep = self.export(self.proj2, self.PB)
        finally:
            self.step.write_bytes(self.keep[self.step])
        self.assertEqual(st, 200, rep)
        self.assertFalse(rep["claim"]["current"])
        page = Path(rep["path"]).read_bytes()
        self.assertIn(hashlib.sha256(self.alt).hexdigest().encode(), page)   # what was on disk, said as such
        self.assertNotIn(b"WAS CURRENT WHEN WRITTEN", page)
        self.assertIsNone(re.search(rb'class="v PASS"', page))

    def test_j8_sweep_every_line_of_build_and_publication(self):
        from workbench.server import report as R
        files = ("/server/report.py", "/server/provenance.py", "/server/app.py")
        alt_sha = hashlib.sha256(self.alt).hexdigest()

        def run(at):
            ctx = {"n": 0, "on": False, "swapped": False, "where": None}

            def tracer(frame, event, arg):
                co = frame.f_code
                if event == "call" and co is R.build.__code__:
                    ctx["on"] = True
                if ctx["on"] and event == "line" and co.co_filename.endswith(files):
                    if ctx["n"] == at:
                        self.step.write_bytes(self.alt)
                        ctx["swapped"] = True
                        ctx["where"] = (os.path.basename(co.co_filename), co.co_name, frame.f_lineno)
                    ctx["n"] += 1
                return tracer
            sys.settrace(tracer)
            try:
                st, rep = self.export(self.proj2, self.PB)
            finally:
                sys.settrace(None)
                self.step.write_bytes(self.keep[self.step])
            return st, rep, ctx
        st, rep, c = run(-1)
        self.assertEqual(st, 200, rep)
        n = c["n"]
        outcomes = []
        for i in range(n):                                                 # every traced line event
            st, rep, c = run(i)
            if st == 200:
                page = Path(rep["path"]).read_bytes()
                self.assertEqual(_h(page), rep["sha256"])
                if rep["claim"]["current"]:
                    # current only when every identity on the page is the original: the swap came after the last check
                    self.assertNotIn(alt_sha.encode(), page, (i, c["where"]))
                    kind = "post-publication" if c["swapped"] else "harmless"
                else:
                    self.assertIn(alt_sha.encode(), page, (i, c["where"]))          # consistent: says what it saw
                    kind = "consistent-not-current"
            else:
                self.assertEqual(st, 409, (i, c["where"], rep))
                self.assertIn(rep["error"]["code"], REFUSED | {"inputs_changed"})
                kind = "refused:" + rep["error"]["code"]
            outcomes.append((i, c["where"], kind))
        out = os.environ.get("WB_P16_SWEEP_OUT")
        if out:
            with open(out.replace(".tsv", "") + "_rc2_identities.tsv", "w") as fh:
                for i, where, kind in outcomes:
                    fh.write(f"{i}\t{where}\t{kind}\n")
        kinds = {k for _, _, k in outcomes}
        self.assertIn("refused:inputs_changed", kinds)

    def test_j10_regressions_kept(self):
        st, rep = self.export(self.proj2, self.PB, sha="0" * 64)              # result digest mismatch
        self.assertEqual((st, rep["error"]["code"]), (409, "result_changed"))
        st, rep = self.export(self.proj2, self.PB)
        p = Path(rep["path"])
        t0 = Path(self.proj2).read_text()
        Path(self.proj2).write_text(t0 + "\n# later\n")
        st, hd, body = self.serve(p)                                          # stale page: same bytes, dated header
        self.assertEqual((st, body), (200, p.read_bytes()))
        self.assertTrue(hd["x-mc-report-live"].startswith("not-current; checked-at="), hd)
        Path(self.proj2).write_text(t0)
        p.write_bytes(p.read_bytes().replace(b"PASS", b"FAIL"))                # late edit
        self.assertEqual(self.serve(p)[0], 409)


class SelectionAndComparisonWording(_IdentityFixture):
    def test_t1_automatic_selection_is_dated_past_tense(self):
        st, rep = self.export(self.proj2)
        self.assertEqual(st, 200, rep)
        txt = _text(Path(rep["path"]).read_bytes())
        w = rep["claim"]["written_at"]
        self.assertIn("selected automatically: the newest owned run that was this project's current verification "
                      f"when this snapshot was written, {w}", txt)
        self.assertNotIn("(the current verification of this project)", txt)
        self.assertEqual(rep["claim"]["selection"], "automatic")

    def test_t2_comparison_is_dated_and_never_struck(self):
        st, rep = self.export(self.proj2, self.PB)
        self.assertEqual(st, 200, rep)
        page = Path(rep["path"]).read_bytes()
        self.assertNotIn(b"<s>", page)
        txt = _text(page)
        self.assertIn("Revision comparison", txt)
        self.assertIn(f"at the time of writing, {rep['claim']['written_at']}", txt)
        rest = txt
        for ok in ("verified-fix claims are disabled", "no verified fix", "never a verified fix"):
            rest = rest.replace(ok, "")
        self.assertNotIn("verified fix", rest.lower())
        st, rep = self.export(self.proj, self.PB, historical=True)            # foreign, historical: as recorded
        txt = _text(Path(rep["path"]).read_bytes())
        self.assertNotIn("verified fix", txt.replace("verified-fix claims are disabled", "").lower())

    def test_t3_after_the_result_is_removed(self):
        from workbench.tests.test_phase15_integrity import _copy_root
        st, rep = self.export(self.proj2)
        p = Path(rep["path"])
        b = p.read_bytes()
        moved = self.PB.with_name("PB.moved")
        os.replace(self.PB, moved)
        root2 = Path(tempfile.mkdtemp(prefix="wb-p16-t3-")) / "copy"
        try:
            for page in (p.read_bytes(),):                                    # direct read
                self.assert_snapshot_wording(page)
            st, hd, served = self.serve(p)                                    # served, saved
            self.assertEqual((st, served), (200, b))
            self.assertTrue(hd["x-mc-report-live"].startswith("not-current"), hd)
            self.assertIn("missing", hd["x-mc-report-live"])
            saved = root2.parent / "saved.html"
            saved.write_bytes(served)
            self.assert_snapshot_wording(saved.read_bytes())
            _copy_root(self.d2, root2)                                        # copied folder
            self.assert_snapshot_wording((root2 / "results" / p.name).read_bytes())
            self.assertIn("selected automatically", _text((root2 / "results" / p.name).read_bytes()))
        finally:
            os.replace(moved, self.PB)
            shutil.rmtree(root2.parent, ignore_errors=True)


# ======================================================================================================================
# Phase 16 rc3 (review Phase 16 rc2 W1/W2; QA R2-W1-01, R2-W2-01). Sealed ids P1..P5, Q1..Q3 (EXPECTED_rc3.md).

def _build_line(marker):
    """Line number of the first line of report.build whose source contains `marker` (no hard-coded line numbers)."""
    import inspect
    from workbench.server import report
    src, start = inspect.getsourcelines(report.build)
    for k, line in enumerate(src):
        if marker in line:
            return start + k
    raise AssertionError(marker)


class ProjectSnapshot(_IdentityFixture):
    MARK = b"REVISION A - DO NOT USE"

    def _other(self):
        b = self.keep[Path(self.proj2)]
        o = b.replace(b'name = "Sensor pod"', b'name = "' + self.MARK + b'"').replace(b"sensor_pod_revB.step",
                                                                                   b"sensor_pod_revA.step")
        assert o != b and self.MARK in o
        return o

    def _schedule(self, at, restore_at, persistent=False):
        """the reviewer's schedule: replace the project when build() reaches line `at`, restore on line `restore_at`."""
        from workbench.server import report
        proj, other, orig = Path(self.proj2), self._other(), self.keep[Path(self.proj2)]
        state = {"swapped": False}

        def tracer(f, e, a):
            if e == "line" and f.f_code is report.build.__code__:
                if f.f_lineno == at and not state["swapped"]:
                    proj.write_bytes(other)
                    state["swapped"] = True
                elif f.f_lineno == restore_at and state["swapped"] and not persistent:
                    proj.write_bytes(orig)
            return tracer
        before = set((self.d2 / "results").glob("*.html"))
        sys.settrace(tracer)
        try:
            st, rep = self.export(self.proj2, self.PB)
        finally:
            sys.settrace(None)
            proj.write_bytes(orig)
        return st, rep, state, set((self.d2 / "results").glob("*.html")) - before

    def _assert_all_b(self, page):
        self.assertNotIn(self.MARK, page)
        # Phase 19: the file that was checked stands first in the title. The project's name is still that of the one reading, B
        self.assertIn(b"<h1>sensor_pod_revB.step, with the requirements of project Sensor pod</h1>", page)
        txt = _text(page)
        self.assertIn("input a declared by the project sensor_pod_revB.step", txt)
        self.assertNotIn("sensor_pod_revA.step", txt)
        self.assertIn(_sha(self.proj2), txt)

    # Phase 17 adjudication (2026-12-21, contract R1, ledger W3): the project is read once, literally; the second read
    # by open_document(), which these two schedules were made at, is gone. P1 (replaced for the time of one line) is
    # made at the one line that reads the project. P2 (replaced for good) is made at the line after it, because a
    # replacement left in place before the only read is simply the project (test_j7 has that case). Expectations
    # unchanged: 409 inputs_changed.
    READS_THE_PROJECT = "_project_facts(project, ids)"

    def test_p1_astra_schedule_open_document_refuses(self):
        at = _build_line(self.READS_THE_PROJECT)
        st, rep, state, new = self._schedule(at, at + 1)
        self.assertTrue(state["swapped"])
        self.assertEqual((st, rep.get("error", {}).get("code")), (409, "inputs_changed"), rep)
        for p in new:                                                  # nothing servable came of it
            self.assertIsNone(self.record(p))
            self.assertEqual(self.serve(p)[0], 409)

    def test_p2_persistent_replacement_refuses(self):
        at = _build_line(self.READS_THE_PROJECT) + 1
        st, rep, state, _ = self._schedule(at, at + 1, persistent=True)
        self.assertEqual((st, rep.get("error", {}).get("code")), (409, "inputs_changed"), rep)

    def test_p3_replacement_only_while_the_claim_runs(self):
        from workbench.server import ownership
        real, proj, other, orig = ownership.claim, Path(self.proj2), self._other(), self.keep[Path(self.proj2)]
        fired = []

        def during(path, **kw):
            if not fired and kw.get("_data") is not None:
                fired.append(1)
                proj.write_bytes(other)
                try:
                    return real(path, **kw)
                finally:
                    proj.write_bytes(orig)
            return real(path, **kw)
        ownership.claim = during
        try:
            st, rep = self.export(self.proj2, self.PB)
        finally:
            ownership.claim = real
            proj.write_bytes(orig)
        self.assertTrue(fired)
        if st == 200:                                                  # the claim judged the bytes read once: all B
            self.assertTrue(rep["claim"]["current"])
            self._assert_all_b(Path(rep["path"]).read_bytes())
        else:
            self.assertEqual((st, rep["error"]["code"]), (409, "inputs_changed"))

    def test_p4_sweep_every_line_of_build(self):
        from workbench.server import report
        n_lines = len(__import__("inspect").getsourcelines(report.build)[0])
        start = report.build.__code__.co_firstlineno
        outcomes = {}
        for at in range(start, start + n_lines):
            st, rep, state, _ = self._schedule(at, at + 1)
            if not state["swapped"]:
                continue
            if st == 200:
                self._assert_all_b(Path(rep["path"]).read_bytes())
                kind = "consistent-B"
            else:
                self.assertEqual((st, rep["error"]["code"]), (409, "inputs_changed"), (at, rep))
                kind = "refused"
            outcomes[at] = kind
        out = os.environ.get("WB_P16_SWEEP_OUT")
        if out:
            with open(out.replace(".tsv", "") + "_rc3_project.tsv", "w") as fh:
                for at, kind in sorted(outcomes.items()):
                    fh.write(f"{at}\t{kind}\n")
        self.assertIn("refused", outcomes.values())
        self.assertGreater(len(outcomes), 50)

    def test_p5_pristine_and_restored_controls(self):
        for _ in range(2):
            st, rep = self.export(self.proj2, self.PB)
            self.assertEqual(st, 200, rep)
            page = self.assert_custody(rep, "PASS")
            self._assert_all_b(page)
            self.assertIn(b"WAS CURRENT WHEN WRITTEN", page)


class RecordedAndStrikeFree(_IdentityFixture):
    def test_q1_withheld_page_still_shows_what_the_run_recorded(self):
        step_a = self.d / "sensor_pod_revA.step"
        old = step_a.read_bytes()
        rec_step, rec_proj = _sha(step_a), _sha(self.proj)
        try:
            step_a.write_bytes(self.step.read_bytes())                     # A's STEP replaced by the B bytes
            st, rep = self.export(self.proj, self.A)
            self.assertEqual(st, 200, rep)
            self.assertFalse(rep["claim"]["current"])
            txt = _text(Path(rep["path"]).read_bytes())
        finally:
            step_a.write_bytes(old)
        self.assertIn("verdict withheld", txt)
        self.assertIn(f"input a used by the result sensor_pod_revA.step {rec_step} {_sha(self.step)} differs", txt)
        self.assertIn(f"project (MotionCheck) sensor_pod.toml {rec_proj} {rec_proj}", txt)
        self.assertIn("MotionCheck result (verdicts withheld)", txt)

    def _no_strike(self, page):
        self.assertNotIn(b"line-through", page)
        self.assertNotIn(b"<s>", page)
        self.assertNotIn(b"asrec", page)
        txt = _text(page)
        self.assertNotRegex(txt, r"(?i)\bfix(?:es)? as recorded|\bverified fix")                 # (rc3: a comparison names no fix at all)
        if "Revision comparison" in txt:
            self.assertIn("This comparison verifies no repair.", txt)

    def test_q2_no_strike_through_and_every_fix_cell_not_verified(self):
        for args in ((self.proj2, self.PB, None), (self.proj, self.PB, True), (self.proj, self.IA, True)):
            st, rep = self.export(*args[:2], historical=args[2])
            self.assertEqual(st, 200, rep)
            self._no_strike(Path(rep["path"]).read_bytes())
        st, rep = self.export(self.proj, self.IA, historical=True)          # historical FAIL: plain "FAIL as recorded"
        self.assertIn("FAIL as recorded", _text(Path(rep["path"]).read_bytes()))

    def test_q3_no_credit_note_is_one_past_tense_sentence(self):
        # (rc3, W3) PB is a run of proj2, another project file than proj: a report asked for in proj does not call it "this project". An own
        # result (a copy of PB without its run record, asked for in proj2) keeps the sentence as it was.
        self.assertNotEqual(_sha(self.proj), _sha(self.proj2))
        own = self.PB.with_name("PB_copy.json")
        self.addCleanup(own.unlink)
        shutil.copy(self.PB, own)
        note = "At the time of writing, this result was not the current verification of {}; its comparison is printed as recorded, and it verified no repair."
        mine, asked = note.format("this project"), note.format("the project this report was asked for")
        for project, result, said, other in ((self.proj2, own, mine, asked), (self.proj, self.PB, asked, mine)):
            with self.subTest(result=result.name):
                st, rep = self.export(project, result, historical=True)
                self.assertEqual(st, 200, rep)
                txt = _text(Path(rep["path"]).read_bytes())
                self.assertEqual((txt.count("At the time of writing, this result was not"), txt.count(said), txt.count(other)), (1, 1, 0))
                for bad in ("is not current", "as it is now", "the result itself is not current", "None of these rows"):
                    self.assertNotIn(bad, txt)


if __name__ == "__main__":
    unittest.main()
