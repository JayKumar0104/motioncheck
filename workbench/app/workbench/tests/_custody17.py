"""Phase 17 report custody: the shared fixture, the ways a file can change, the schedules and the judge (not a test
module).

The fixture is one small project whose evidence is reached in every way a path can be declared, with real checker runs
of the shipped synthetic examples (designer rev A FAIL, rev B PASS; quick example lid and card):

    w/proj/gadget.toml        a = "part.step"          a link -> ../rev/designer_revB.step (rev A for the baseline)
                              b = "shared/plate.step"  through a folder alias: shared -> ../store1
    w/proj/gadget.lock.json   a lock file (it pins nothing)
    w/proj/gadget.dfma.toml   the DFMA project beside it
    w/proj/results/A.json     run on rev A: FAIL;   B.json   run on rev B with baseline A: PASS, credited comparison
    w/alias -> proj           the whole project folder through an alias;  w/links/*  links to the project and to B.json
    w/other/...               another project folder of the same shape: what aliases and links are redirected to

`Change` is one thing that can happen to one of these files. `Schedule` runs one export through the real HTTP handler,
in this thread and without a network, and makes a change happen at one chosen point of it:
  - `lines`: before the first execution of each line of chosen functions (sys.settrace);
  - `looks`: before each file-system call of the export that touches a path the change affects (os and open wrapped
    for the duration of one export). Between two such calls nothing the export does can depend on those paths, so this
    covers every moment at which the change could happen, not only the known ones.
A schedule also notes at which point an affected path was taken under watch (`attended`) and at which one the page was
published (`published`, the return of the last `_Identities.check`; None when the export was refused). A change in between has to refuse the export, whether
it stays or is put back (review rc1, W2); one before is no change of what was read, one after is a later event.
`judge` says what any answer must satisfy (contract R1-R3, R5): a page that agrees with itself, its record, its headers,
the API answer and the files on disk when the export looked at them last; or a refusal that leaves nothing that says
"current".
"""
from __future__ import annotations

import atexit
import builtins
import hashlib
import html
import inspect
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import tomllib
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DESIGNER = ROOT / "workbench" / "examples" / "designer"
QUICK = ROOT / "examples" / "quickstart" / "quickstart.step"
DFMA_AUDIT = Path(__file__).resolve().parent / "fixtures" / "dfma_audit" / "U1.json"
TOKEN = "t17"
REFUSALS = {"inputs_changed", "files_not_watched", "result_changed", "report_publication_mismatch", "report_record_exists",
            "report_record_changed", "report_not_written", "report_inconsistent", "dfma_result_unreadable", "exists",
            "not_found", "read_only"}
PROJECT = """[project]
name = "custody gadget"
units = "mm"

[inputs]
a = "part.step"
b = "shared/plate.step"

[parts]
housing    = { input = "a", select = "housing" }
cable_clip = { input = "a", select = "cable_clip" }
module     = { input = "a", select = "module" }
lid        = { input = "b", select = "lid" }
card       = { input = "b", select = "card" }

[[requirement]]
id = "lid_card"
kind = "clearance"
parts = ["lid"]
against = ["card"]
min_clearance_mm = 1.0
basis = "declared test value"

[[requirement]]
id = "card_lid"
kind = "clearance"
parts = ["card"]
against = ["lid"]
min_clearance_mm = 2.0
basis = "declared test value: the same pair with another floor, so a swapped row would show"

[[state]]
id = "assembled"
present = "*"

[[procedure]]
id = "fit_module"
basis = "designer example"

[[procedure.operation]]
id = "lower_module"
state = "assembled"
kind = "move"
moving = "module"
direction = [0, 0, -1]
from_mm = -27.0
to_mm = 0.0
min_clearance_mm = 0.3
obstacles = ["housing", "cable_clip"]
basis = "declared test values"
"""


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def link(target, name):
    """(Re)point a link, as `ln -sfn` does."""
    if os.path.lexists(name):
        os.unlink(name)
    os.symlink(target, name)


def replace(path, data):
    """Put other bytes at a name the way editors and exporters do: a new file renamed over it."""
    tmp = Path(str(path) + ".new~")
    tmp.write_bytes(data)
    os.replace(tmp, path)


class Fixture:
    """Real runs, made once per process; `reset()` puts every file back (and empties results/ of what exports wrote)."""
    _one = None

    @classmethod
    def get(cls):
        if cls._one is None:
            cls._one = cls()
        return cls._one

    def __init__(self):
        from workbench.server import jobs
        from workbench.tests import _hosts
        self.w = w = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p17-")))
        for d in ("proj/results", "rev", "store1", "store2", "store3", "links", "other/results"):
            (w / d).mkdir(parents=True)
        for n in ("designer_revA.step", "designer_revB.step"):
            shutil.copy(DESIGNER / n, w / "rev" / n)
        shutil.copy(DESIGNER / "designer_revB.step", w / "rev" / "copy_of_B.step")
        shutil.copy(QUICK, w / "store1" / "plate.step")
        shutil.copy(QUICK, w / "store3" / "plate.step")
        (w / "store2" / "plate.step").write_bytes(QUICK.read_bytes() + b"\n")
        self.proj, self.toml = w / "proj", w / "proj" / "gadget.toml"
        self.results = self.proj / "results"
        self.toml.write_text(PROJECT)
        self.lock = self.proj / "gadget.lock.json"
        self.lock.write_text('{"schema": 1, "pinned_at": "2026-12-21T00:00:00Z", "inputs": {}, "parts": {}}\n')
        self.dfma = self.proj / "gadget.dfma.toml"
        self.dfma.write_text("[project]\nname = \"gadget\"\n")
        self.part, self.shared = self.proj / "part.step", self.proj / "shared"
        os.symlink("../store1", self.shared)
        os.symlink("../rev/designer_revA.step", self.part)
        self.A, self.B = self.results / "A.json", self.results / "B.json"
        self.runner = jobs.JobRunner(runs_root=w / "runs")
        a = self.run({"kind": "project_check", "project": str(self.toml), "out": str(self.A)})
        assert a["verdict"] == "FAIL", a
        link("../rev/designer_revB.step", self.part)
        b = self.run({"kind": "project_check", "project": str(self.toml), "out": str(self.B), "baseline": str(self.A)})
        assert b["verdict"] == "PASS", b
        t = json.loads(self.B.read_text())["tool"]
        self.runtime = {"version": t["version"], "kernel": t["kernel"], "python": sys.executable}
        # an mcdfma result (synthetic, from the shipped audit fixtures) of this DFMA project; kept outside results/
        d = json.loads(DFMA_AUDIT.read_text())["result"]
        d["input"] = {"path": str(self.dfma), "sha256": sha(self.dfma)}
        d["cad"] = {"files": [{"path": str(self.proj / "part.step"), "sha256": sha(self.part)}]}
        self.D = self.proj / "D.json"
        self.D.write_text(json.dumps({**{k: d[k] for k in ("tool", "schema", "command")}, **d}))
        # another project folder of the same shape
        (w / "other" / "gadget.toml").write_text(PROJECT.replace("custody gadget", "REVISION X"))
        for n in ("A.json", "B.json", "A.json.run.json", "B.json.run.json"):
            shutil.copy(self.results / n, w / "other" / "results" / n)
        shutil.copy(self.D, w / "other" / "D.json")
        os.symlink("../rev/designer_revA.step", w / "other" / "part.step")
        os.symlink("../store2", w / "other" / "shared")
        os.symlink("proj", w / "alias")
        for n, t in (("gadget.toml", "../proj/gadget.toml"), ("B.json", "../proj/results/B.json"),
                     ("D.json", "../proj/D.json")):
            os.symlink(t, w / "links" / n)
        self.srv = _hosts.handler_server(TOKEN)
        self.srv.tool_info = (self.runtime["version"], self.runtime["kernel"])
        self.good = self._state()
        atexit.register(self.close)

    def close(self):
        self.srv.server_close()
        shutil.rmtree(self.w, ignore_errors=True)

    def run(self, req, limit=900):
        """One check; again when, on a busy machine, a volume of somebody else's came and went unseen (watch.UNTOLD)."""
        from workbench.server.watch import UNTOLD
        j, t0 = self.runner.submit(req), time.time()
        while time.time() - t0 < limit:
            g = self.runner.get(j.id)
            if g["state"] in ("done", "cancelled"):
                if UNTOLD not in (g["error_reason"] or ""):
                    return g
                j = self.runner.submit(req)
            time.sleep(0.05)
        raise AssertionError("job did not finish")

    def _state(self):
        out, known = {}, self.__dict__.setdefault("known", {})
        for dp, dns, fns in os.walk(self.w):
            if dp == str(self.w / "runs"):
                dns[:] = []
                continue
            for n in fns + [d for d in dns if os.path.islink(os.path.join(dp, d))]:
                p = os.path.join(dp, n)
                st = os.lstat(p)
                key = p, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns
                if key not in known:
                    known[key] = ("link", os.readlink(p)) if os.path.islink(p) else ("neither",) if not os.path.isfile(p) \
                        else ("file", Path(p).read_bytes() if st.st_mode & 0o777 else None, st.st_mtime_ns)      # (never finished)
                out[p] = known[key]
        return out

    def reset(self):
        """Exactly the files of the finished fixture. A file that is still right keeps its inode."""
        for d in ("proj/results", "proj", "other"):                      # folders a change moved aside
            a, p = self.w / (d + ".aside"), self.w / d
            if os.path.lexists(a):
                if os.path.lexists(p):
                    shutil.rmtree(p)
                os.rename(a, p)
        now = self._state()
        for p in now:
            if p not in self.good:
                os.unlink(p)
        for p, want in self.good.items():
            if now.get(p) == want:
                continue
            if want[0] == "link":
                os.makedirs(os.path.dirname(p), exist_ok=True)
                if os.path.isdir(p) and not os.path.islink(p):
                    shutil.rmtree(p)
                link(want[1], p)
            else:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                if now.get(p, ("",))[0] != "file" and os.path.lexists(p):
                    os.unlink(p)
                Path(p).write_bytes(want[1])
                os.utime(p, ns=(want[2], want[2]))

    def signed(self, name, edit=None, data=None, verdict="as stated", of=None):
        """A result in results/ with a genuine run record: what the signature covers can still contradict itself."""
        from workbench.server import provenance
        doc = json.loads((of or self.B).read_text())
        if edit:
            edit(doc)
        data = json.dumps(doc, indent=1).encode() if data is None else data
        p = self.results / name
        p.write_bytes(data)
        rec = json.loads(Path(str(of or self.B) + ".run.json").read_text())
        v = doc.get("verdict") if isinstance(doc.get("verdict"), dict) else {}
        provenance.sign(str(p), job_id="j-signed", argv=rec["argv"], project=str(self.toml), basis=rec["basis"],
                        verdict=v.get("overall") if verdict == "as stated" else verdict, python=sys.executable,
                        result_sha256=hashlib.sha256(data).hexdigest(), **{k: rec[k] for k in ("held",) if k in rec})
        return p

    # ---- the real handler, in this thread, over an in-memory connection
    def wire(self, method, route, body=None):
        from workbench.server import app
        b = json.dumps(body).encode() if body is not None else b""
        w = _Wire((f"{method} {route} HTTP/1.0\r\nHost: 127.0.0.1\r\nX-MC-Token: {TOKEN}\r\nContent-Type: "
                   f"application/json\r\nContent-Length: {len(b)}\r\n\r\n").encode() + b)
        app.Handler(w, ("127.0.0.1", 1), self.srv)
        head, data = w.res.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        return (int(lines[0].split()[1]),
                {k.strip().lower(): v.strip() for k, v in (x.split(":", 1) for x in lines[1:] if ":" in x)}, data)

    def request(self, project=None, result="B", historical=None, dfma=None, digest="auto"):
        """The body of an export request; `result`: "B" or a path, None for the automatic selection."""
        body = {"project": str(project or self.toml)}
        if result is not None:
            r = self.B if result == "B" else Path(result)
            body["result"] = str(r)
            if digest is not None:
                body["result_sha256"] = sha(r) if digest == "auto" else digest
        if historical is not None:
            body["historical"] = historical
        if dfma:
            body["dfma_results"] = [str(dfma)]
        return body

    def export(self, body):
        st, _, data = self.wire("POST", "/api/report/bundle", body)
        return st, json.loads(data)

    def serve(self, path):
        return self.wire("GET", "/api/file?path=" + urllib.parse.quote(str(path)))

    def claim(self, result=None, project=None, digest=None):
        return json.loads(self.wire("POST", "/api/claim", {"path": str(result or self.B), "project": str(project or
                                                                                                         self.toml),
                                                           **({"sha256": digest} if digest else {})})[2])


class _Wire:
    def __init__(self, req):
        self.req, self.res = req, b""

    def makefile(self, *a, **k):
        return io.BytesIO(self.req)

    def sendall(self, d):
        self.res += bytes(d)

    def setsockopt(self, *a):
        pass

    settimeout = close = setsockopt


# ================================================================================================ what can happen
class Change:
    """`fire()` makes it happen, `undo()` puts it back; `affects`: every path whose meaning it changes; `lasting`: the
    disk no longer holds what was declared, for good (an export that looks once more must notice). `counts`: it changes a
    file the export rests on, or the way to one, so no export may be published over it."""

    def __init__(self, name, fire, undo, affects, restore=False, counts=True):
        self.name, self.fire, self.undo, self.restore = name + (" and put back" if restore else ""), fire, undo, restore
        self.affects = [str(a) for a in affects]
        self.lasting, self.counts = not restore, counts


def changes(fx, restore=False):
    """{target: [Change]} for every kind of file an export rests on."""
    w = fx.w
    good = {p: v for p, v in fx.good.items()}

    def put_back(*paths):
        def undo():
            for p in map(str, paths):
                want = good.get(p)
                if want is None:
                    if os.path.lexists(p):
                        os.unlink(p)
                elif want[0] == "link":
                    link(want[1], p)
                elif os.path.islink(p) or not os.path.exists(p) or Path(p).read_bytes() != want[1]:
                    if os.path.islink(p):
                        os.unlink(p)
                    Path(p).write_bytes(want[1])
        return undo

    def edited(p, edit=lambda b: b + b"\n"):
        p = Path(p)
        return (lambda: p.write_bytes(edit(p.read_bytes()))), put_back(p), [p]

    def renamed_over(p, data):
        return (lambda: replace(p, data)), put_back(p), [p]

    def deleted(p):
        return (lambda: os.unlink(p)), put_back(p), [p]

    def retargeted(name, target):
        return (lambda: link(target, name)), put_back(name), [name]
    revA, revB = (w / "rev" / "designer_revA.step"), (w / "rev" / "designer_revB.step")
    run = lambda p: Path(str(p) + ".run.json")                                                            # noqa: E731
    other_toml = (w / "other" / "gadget.toml").read_bytes()
    out = {
        "input a (a link)": [
            ("link retargeted to rev A", *retargeted(fx.part, "../rev/designer_revA.step")),
            ("link retargeted to a copy of the same bytes", *retargeted(fx.part, "../rev/copy_of_B.step")),
            ("link replaced by a file", *renamed_over(fx.part, revA.read_bytes())),
            ("link deleted", *deleted(fx.part)),
            ("target edited in place", *edited(revB)),
            ("target replaced", *renamed_over(revB, revA.read_bytes())),
            ("target replaced by the same bytes", *renamed_over(revB, revB.read_bytes())),
            ("target deleted", *deleted(revB))],
        "input b (through a folder alias)": [
            ("alias retargeted to other bytes", *retargeted(fx.shared, "../store2")),
            ("alias retargeted to the same bytes", *retargeted(fx.shared, "../store3")),
            ("alias deleted", *deleted(fx.shared)),
            ("file edited in place", *edited(w / "store1" / "plate.step"))],
        "project": [
            ("edited in place", *edited(fx.toml)),
            ("replaced", *renamed_over(fx.toml, other_toml)),
            ("deleted", *deleted(fx.toml))],
        "result": [
            ("edited in place", *edited(fx.B, lambda b: b.replace(b'"PASS"', b'"FAIL"', 1))),
            ("replaced by result A", *renamed_over(fx.B, fx.A.read_bytes())),
            ("deleted", *deleted(fx.B))],
        "run record": [
            ("edited in place", *edited(run(fx.B), lambda b: b.replace(b'"nonce": "', b'"nonce": "0', 1))),
            ("replaced by the record of A", *renamed_over(run(fx.B), run(fx.A).read_bytes())),
            ("deleted", *deleted(run(fx.B)))],
        "baseline": [
            ("edited in place", *edited(fx.A)),
            ("replaced by result B", *renamed_over(fx.A, fx.B.read_bytes())),
            ("deleted", *deleted(fx.A))],
        "baseline's record": [
            ("edited in place", *edited(run(fx.A), lambda b: b.replace(b'"nonce": "', b'"nonce": "0', 1))),
            ("deleted", *deleted(run(fx.A)))],
        "lock file": [
            ("edited in place", *edited(fx.lock)),
            ("replaced by the same bytes", *renamed_over(fx.lock, fx.lock.read_bytes())),
            ("deleted", *deleted(fx.lock))],
        "DFMA project": [
            ("edited in place", *edited(fx.dfma)),
            ("deleted", *deleted(fx.dfma))],
    }
    return {t: [Change(n, f, u, a, restore) for n, f, u, a in xs] for t, xs in out.items()}


def request_changes(fx, restore=False):
    """Paths of the request itself: {what: (request body, [Change])}."""
    w = fx.w

    def retarget(name, target, back):
        return Change(f"{Path(name).name} retargeted", lambda: link(target, name), lambda: link(back, name), [name],
                      restore)
    return {
        "project through a folder alias": (fx.request(project=w / "alias" / "gadget.toml"),
                                           [retarget(w / "alias", "other", "proj")]),
        "project through a link": (
            fx.request(project=w / "links" / "gadget.toml"),
            [retarget(w / "links" / "gadget.toml", "../other/gadget.toml", "../proj/gadget.toml")]),
        "result through a link": (
            fx.request(result=w / "links" / "B.json"),
            [retarget(w / "links" / "B.json", "../proj/results/A.json", "../proj/results/B.json")]),
        "result through a folder alias": (fx.request(result=w / "alias" / "results" / "B.json"),
                                          [retarget(w / "alias", "other", "proj")]),
        "DFMA result through a link": (fx.request(dfma=w / "links" / "D.json"),
                                       [retarget(w / "links" / "D.json", "../other/D.json", "../proj/D.json")]),
    }


def folder_changes(fx, restore=False):
    """The folder the report is written into, or the whole project folder, is moved away and another one put there."""
    def aside(d, put):
        def fire():
            os.rename(d, str(d) + ".aside")
            put()

        def undo():
            shutil.rmtree(d)
            os.rename(str(d) + ".aside", d)
        return fire, undo
    return [Change("results folder replaced", *aside(fx.results, lambda: fx.results.mkdir()), [fx.results], restore),
            Change("project folder replaced", *aside(fx.proj, lambda: shutil.copytree(
                fx.w / "other", fx.proj, symlinks=True)), [fx.proj], restore)]


def listing_changes(fx, restore=False):
    """A newer run of this project appears while a report is made (a job that ends during the export)."""
    def fire():
        os.utime(fx.signed("C.json", lambda d: d.update(seconds=1.23)), (time.time() + 60,) * 2)

    def undo():
        os.unlink(fx.results / "C.json")
        os.unlink(fx.results / "C.json.run.json")
    return [Change("a newer run appears", fire, undo, [fx.results], restore, counts=False)]


def dfma_changes(fx, restore=False):
    def back():
        fx.D.write_bytes(fx.good[str(fx.D)][1])
    return [Change("DFMA result edited", lambda: fx.D.write_bytes(fx.D.read_bytes() + b"\n"), back, [fx.D], restore),
            Change("DFMA result replaced by something else", lambda: replace(fx.D, b"{}"), back, [fx.D], restore),
            Change("DFMA result deleted", lambda: os.unlink(fx.D), back, [fx.D], restore)]


# ================================================================================================ when it happens
class Schedule:
    """One export with one change at one point. `at=None` only counts the points. A change with `restore` is undone at
    the next point (or after the export)."""

    def __init__(self, fx, body, change=None, at=None):
        self.fx, self.body, self.change, self.at = fx, body, change, at
        self.points, self.fired, self.undone, self.busy = [], None, False, False
        self.attended = self.published = None               # points, see the top of this file

    def point(self, where):
        if self.busy:
            return
        n = len(self.points)
        self.points.append(where)
        if self.change is None or self.at is None:
            return
        self.busy = True
        try:
            if n == self.at:
                self.change.fire()
                self.fired = where
            elif self.fired and self.change.restore and not self.undone:
                self.change.undo()
                self.undone = True
        finally:
            self.busy = False

    def _export(self):
        from workbench.server import report, watch
        add, check, affects = watch.Watch.add, report._Identities.check, set(self.change.affects if self.change else ())

        def added(w, path):
            add(w, path)
            busy, self.busy = self.busy, True               # what the schedule looks at is no look of the export
            try:
                if self.attended is None and affects & set(w._start.get(path, ())):
                    self.attended = len(self.points)
            finally:
                self.busy = busy

        def checked(ids, when):
            check(ids, when)
            if when.endswith("published"):                  # the last one, and it had nothing to report
                self.published = len(self.points)
        watch.Watch.add, report._Identities.check = added, checked
        try:
            return self.fx.export(self.body)
        finally:
            watch.Watch.add, report._Identities.check = add, check

    # ---- before each line
    def lines(self, codes, every=False):
        """`codes`: the code objects whose lines count; `every`: every execution, not only the first of each line."""
        seen = set()

        def local(frame, event, arg):
            if event == "line":
                k = (frame.f_code.co_name, frame.f_lineno)
                if every or k not in seen:
                    seen.add(k)
                    self.point(k)
            return local

        def tracer(frame, event, arg):
            return local if frame.f_code in codes else None
        old = sys.gettrace()
        sys.settrace(tracer)
        try:
            return self._export()
        finally:
            sys.settrace(old)

    # ---- before each file-system call on an affected path
    def looks(self, affects=None):
        roots = [os.path.join(p, "") for p in (affects or (self.change.affects if self.change else [str(self.fx.w)]))]
        fds, inside = {}, str(self.fx.w)                    # a real path, and every link of the fixture is inside it
        links = tuple(p for p, v in self.fx.good.items() if v[0] == "link")

        def touched(p):
            try:
                p = os.fsdecode(os.fspath(p))
            except TypeError:
                return False
            if not p.startswith(inside):
                return False
            q = os.path.join(p, "")
            r = os.path.join(real(p), "") if p.startswith(links) else q
            return any(q.startswith(x) or r.startswith(x) for x in roots)

        saved = {}

        def wrap(mod, name, after=None):
            fn = saved[(mod, name)] = getattr(mod, name)

            def call(*a, **k):
                p = a[0] if a else None
                if not self.busy:
                    hit = p in fds if isinstance(p, int) else (p is not None and k.get("dir_fd") is None and touched(p))
                    if hit:
                        holds = name == "open" and len(a) > 1 and isinstance(a[1], int) and a[1] & os.O_EVTONLY
                        self.point(f"{'hold' if holds else name}("
                                   f"{os.path.basename(fds[p] if isinstance(p, int) else str(p))})")
                out = fn(*a, **k)
                if after and not self.busy:
                    after(out, p, k)
                return out
            setattr(mod, name, call)
        real_lstat, real_readlink = os.lstat, os.readlink

        def real(p):
            """realpath without the wrapped functions."""
            keep = os.lstat, os.readlink
            os.lstat, os.readlink = real_lstat, real_readlink
            try:
                return os.path.realpath(p)
            finally:
                os.lstat, os.readlink = keep

        def opened(fd, p, k):
            if isinstance(p, (str, os.PathLike)) and k.get("dir_fd") is None and touched(p):
                fds[fd] = str(p)

        def closed(_, fd, k):
            fds.pop(fd, None)
        for name in ("lstat", "stat", "readlink", "read", "fstat", "listdir", "scandir", "access"):
            wrap(os, name)
        wrap(os, "open", opened)
        wrap(os, "close", closed)
        wrap(builtins, "open")
        wrap(io, "open")
        try:
            return self._export()
        finally:
            for (mod, name), fn in saved.items():
                setattr(mod, name, fn)


# ================================================================================================ what must hold
_ROW = re.compile(r"<tr><td>([^<]*)</td><td class='mono small'>([^<]*)</td><td class='mono small'>([^<]*)</td>"
                  r"<td class='mono small'>([^<]*?)( <span class='tag'>differs</span>)?</td></tr>")


def rows(page):
    """The evidence table: [(role, file, recorded, on disk, says differs)]."""
    t = page.decode("utf-8")
    t = t[t.index("<h2>Evidence files"):]
    return [tuple(html.unescape(x or "") for x in m) for m in _ROW.findall(t)]


def stamp(page):
    m = re.search(rb"<meta name='motioncheck-claim' content=\"([^\"]*)\">", page)
    return json.loads(html.unescape(m.group(1).decode()))


def named_file(rep, role, shown):
    """The one file that a row of the evidence table is about, by its full path: from the answer's claim, the project and the result, never guessed from the name. The page names
    a file inside the project's folder by its way from there and any other by its name alone (Phase 19): checked here too, so that a row cannot name something else."""
    from workbench.server import report
    s, name = rep["claim"], shown.removesuffix(report.ANOTHER)
    base = os.path.dirname(s["project"])
    doc = json.loads(Path(s["result"]).read_text()) if s["result"] else {}
    m = re.fullmatch(r"input (\w+) (declared by the project|used by the result)", role)
    if m and m[2].startswith("declared"):
        files = [os.path.join(base, tomllib.loads(Path(s["project"]).read_text())["inputs"][m[1]])]
    elif m:
        files = [i["file"] for i in doc["inputs"] if i["role"] == m[1]]       # (a result that contradicts itself has two)
    elif role.startswith("MotionCheck result"):
        files = [s["result"]]
    elif role == "project of the result":                                       # (of another project than the one that the page was asked for)
        files = [doc["project"]["file"]]
    elif role.startswith("lock file"):
        files = [json.loads(Path(s["result"] + ".run.json").read_text())["held"]["lock"]["file"]]
    else:
        files = [os.path.join(base, name)]
    ways = {p: os.path.relpath(p, base) for p in files}
    ways = {p: os.path.basename(p) if way.startswith("..") else way for p, way in ways.items()}
    if name not in ways.values():
        raise ValueError(f"the row of {role} names {name}, and not {sorted(ways.values())}")
    return next(p for p, way in ways.items() if way == name)


def on_a_page(claim):
    """The claim of an answer, or of the signed record beside a page, as the page states it: Phase 19, a page names files and no folders, everything else is the same."""
    from workbench.server import report
    return report.public_claim(claim, os.path.dirname(claim["project"]))


def recorded_claim(page):
    """The claim in the signed record beside this page, with its full paths."""
    return json.loads(Path(str(page) + ".claim.json").read_text())["extra"]["claim"]


def before_evidence(page):
    return page.split(b"<h2>Evidence files")[0]


def as_on_disk(fx, body, rep, page):
    """What the page says against the files as they are now: every digest, where the request's own paths lead, and the
    claim (asked again). [] when all of it is true now."""
    s, bad = rep["claim"], []
    if stamp(page) != on_a_page(s):
        bad.append("the claim on the page is not the one of the answer")
    base = os.path.dirname(s["project"])
    for role, f, recorded, disk, _ in rows(page):
        try:
            now = sha(named_file(rep, role, f))
        except OSError:
            now = "missing"
        except (ValueError, KeyError, StopIteration) as e:                    # (the project or the result is another one now)
            bad.append(f"{role} {f}: {type(e).__name__} {e}")
            continue
        if now != disk:
            bad.append(f"{role} {f} is {disk[:8]} on the page and {now[:8]} on disk")
    if os.path.realpath(body["project"]) != s["project"]:
        bad.append("the project of the request is another file than the one on the page")
    if body.get("result") and os.path.realpath(body["result"]) != s["result"]:
        bad.append("the result of the request is another file than the one on the page")
    if s["result"]:
        c = fx.claim(s["result"], s["project"], s["sha256"])
        if any(c[k] != s[k] for k in ("status", "current", "credit", "comparison_owned")) and \
                not (s.get("withheld") and c["status"] == s["status"]):
            bad.append(f"the page says {s['status']} (current {s['current']}, credit {s['credit']}), a claim now says "
                       f"{c['status']} (current {c['current']}, credit {c['credit']})")
    return bad


def exports(fx):
    """Every report page and report record under the fixture, wherever a moved folder took it."""
    return {os.path.join(dp, n) for dp, _, fns in os.walk(fx.w) for n in fns
            if n.endswith((".html", ".claim.json"))}


def judge(fx, st, rep, before):
    """[] when the answer keeps the contract, else what is wrong. `before`: `exports()` before the export."""
    new = [Path(p) for p in sorted(exports(fx) - before)]
    bad = []
    if st != 200:
        if st not in (403, 404, 409) or (rep.get("error") or {}).get("code") not in REFUSALS:
            bad.append(f"refused in an unexpected way: {st} {rep}")
        for p in new:
            data = p.read_bytes()
            if p.name.endswith(".html"):
                if fx.serve(p)[0] == 200:
                    bad.append("a refused export is served")
                if b"WAS CURRENT WHEN WRITTEN" in data or b'class="v ' in data or b"motioncheck-claim" in data:
                    bad.append("a refused export left its page")
            elif p.name.endswith(".claim.json") and Path(str(p)[:-len(".claim.json")]).exists():
                from workbench.server import provenance, report
                page = Path(str(p)[:-len(".claim.json")])
                if provenance.check_file(page, page.read_bytes(), schema=report.REPORT_SCHEMA):
                    bad.append("a refused export left a record that vouches for a page")
        return bad
    page = Path(rep["path"]).read_bytes()
    s, ev = rep["claim"], rows(page)
    if hashlib.sha256(page).hexdigest() != rep["sha256"]:
        bad.append("the API names another page than the one on disk")
    if stamp(page) != on_a_page(s):
        bad.append("the page states another claim than the API")
    rec = json.loads(Path(rep["path"] + ".claim.json").read_text())
    if rec["sha256"] != rep["sha256"] or rec["extra"]["claim"] != s:
        bad.append("the record is of another page")
    sst, hd, body = fx.serve(rep["path"])
    if (sst, body) != (200, page) or hd.get("x-mc-report-sha256") != rep["sha256"]:
        bad.append("the page served is not the page recorded")
    head, main = before_evidence(page), [r for r in ev if r[0].startswith("MotionCheck result")]
    digests = {}
    for role, f, recorded, disk, says in ev:
        if digests.setdefault(f, disk) != disk:
            bad.append(f"{f} has two digests on one page")
        if bool(says) != (recorded not in ("—", disk)):
            bad.append(f"the row of {f} does not say whether it differs")
    if s["current"]:
        if any(r[4] or r[3] == "missing" for r in ev):
            bad.append("says current above evidence that differs or is missing: " +
                       ", ".join(r[1] for r in ev if r[4] or r[3] == "missing"))
        if b"WAS CURRENT WHEN WRITTEN" not in head:
            bad.append("the claim is current but the page does not say so")
        if not main or main[0][3] != s["sha256"]:
            bad.append("the result is not in the evidence")
    else:
        if b"WAS CURRENT WHEN WRITTEN" in head or b'class="v PASS"' in head or b"verdict PASS;" in head:
            bad.append("not current, but the page says current or gives PASS")
        if s.get("credit") or s.get("comparison_owned"):
            bad.append("credit without a current result")
    return bad


def run_points(fx, body, affects):
    """The looks of one unchanged export."""
    s = Schedule(fx, body)
    s.looks(affects)
    return s.points


def run(fx, body, change=None, at=None, mode="looks", codes=(), affects=None):
    """One scheduled export on a clean fixture: (schedule, status, answer, what is wrong). Leaves the fixture clean.

    A page that is published must be true of the disk from the first look at each file to the publication: a change in
    between refuses it. A change after the publication cannot be on the page, which must then be true of the disk as it was
    before, and must be served as not current wherever the change matters."""
    s = Schedule(fx, body, change, at)
    before = exports(fx)
    try:
        st, rep = s.lines(codes) if mode == "lines" else s.looks(affects)
        if st == 200 and not os.path.exists(rep["path"]) and s.fired:
            change.undo()                    # its folder was moved away after the last look at the page: look there
            s.undone = True
        wrong = judge(fx, st, rep, before)
        if st == 200:
            page = Path(rep["path"]).read_bytes()
            now = as_on_disk(fx, body, rep, page)
            if s.fired and change.counts and s.attended is not None and s.attended <= at < s.published:
                wrong.append("published over a change of its evidence")
            if now and s.fired and at >= s.published and not s.undone:
                live = fx.serve(rep["path"])[1].get("x-mc-report-live", "")
                if fx.claim(rep["claim"]["result"], rep["claim"]["project"], rep["claim"]["sha256"])["current"] != \
                        live.startswith("verified-current-at="):
                    wrong.append(f"served as {live} after the change")
                change.undo()
                s.undone, now = True, as_on_disk(fx, body, rep, page)
            wrong += now
    finally:
        fx.reset()
    return s, st, rep, wrong
