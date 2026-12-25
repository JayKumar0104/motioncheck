"""Phase 16 (W3) runtime: the portable result channel, its probe, viewer-only mode and the Unix-socket transport.

- The checker's result reaches the server through an INHERITED descriptor written directly by a Workbench-owned child
  (channel.py); nothing reopens /dev/fd/N (denied on the reviewer's host profile, review rc3 W3).
- The channel is probed at start and before each job; without a qualified channel the app is viewer-only: job,
  compare, current-status and report-export surfaces refuse with 503 `viewer_only`; open/inspect keep working.
- Hosts that deny binding 127.0.0.1 get one clear refusal; `--unix-socket` serves the same API on a Unix socket.
Real checker runs use the shipped synthetic cartridge example (rev A FAIL)."""
from __future__ import annotations

import http.client
import io
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path

from workbench.server import channel, jobs
from workbench.tests._again import again

APP = Path(__file__).resolve().parents[2]
CART = APP / "examples" / "cartridge"
DESIGNER = APP / "workbench" / "examples" / "designer"
RESTRICTED_SB = ('(version 1)\n(allow default)\n(deny file-read* file-write* (regex #"^/dev/fd/"))\n'
                 '(deny network-bind (local ip))\n')


def _strip(o, keys=("seconds",)):
    if isinstance(o, dict):
        return {k: _strip(v, keys) for k, v in o.items() if k not in keys}
    if isinstance(o, list):
        return [_strip(v, keys) for v in o]
    return o


def _wait(runner, jid, limit=600):
    t0 = time.time()
    while time.time() - t0 < limit:
        g = runner.get(jid)
        if g["state"] in ("done", "cancelled"):
            return g
        time.sleep(0.1)
    raise AssertionError("job did not finish")


class _SimulatedFailure:
    """Context: the probe child sends nothing (MOTIONCHECK_WB_CHANNEL_PROBE=fail)."""

    def __enter__(self):
        self.old = os.environ.get(channel.SIMULATE_ENV)
        os.environ[channel.SIMULATE_ENV] = "fail"

    def __exit__(self, *a):
        if self.old is None:
            os.environ.pop(channel.SIMULATE_ENV, None)
        else:
            os.environ[channel.SIMULATE_ENV] = self.old


class Probe(unittest.TestCase):
    def test_probe_qualifies_through_an_inherited_descriptor(self):
        r = channel.probe()
        self.assertTrue(r["qualified"], r)
        self.assertEqual(r["method"], "inherited-descriptor")
        self.assertFalse(r["simulated"])

    def test_simulated_unavailable_transport_is_detected_and_named(self):
        with _SimulatedFailure():
            r = channel.probe()
        self.assertFalse(r["qualified"])
        self.assertIn("no bytes", r["reason"])
        self.assertIn("simulated", r["reason"])
        st = channel.ChannelState()
        with _SimulatedFailure():
            st.probe()
        self.assertTrue(st.viewer_only_reason())
        st.probe()                                            # recovers when the channel works again
        self.assertIsNone(st.viewer_only_reason())

    def test_no_child_command_names_a_dev_fd_path(self):
        a = channel.child_argv(sys.executable, [str(APP / "bin" / "motioncheck"), "project", "check", "p.toml",
                                                "--out", "/x/r.json"], 9, tmp="/runs/r1")
        self.assertIn("--in-process", a)
        self.assertNotIn("/dev/fd", " ".join(a))
        self.assertEqual(a[a.index("--fd") + 1], "9")
        b = channel.child_argv(sys.executable, ["/elsewhere/fake", "project", "check", "p.toml", "--out", "/x/r.json"], 9)
        self.assertNotIn("--in-process", b)

    def test_restricted_profile_denies_dev_fd_but_the_channel_qualifies(self):
        from workbench.tests import _hosts
        _hosts.need_sandbox()
        d = Path(tempfile.mkdtemp(prefix="p16-sb-"))
        try:
            prof = d / "restricted.sb"
            prof.write_text(RESTRICTED_SB)
            code = ("import os,socket,json\nfrom workbench.server import channel\nr,w=os.pipe()\nout={}\n"
                    "try:\n open(f'/dev/fd/{w}','w'); out['reopen']='allowed'\n"
                    "except OSError as e: out['reopen']='denied'\n"
                    "try:\n socket.socket().bind(('127.0.0.1',0)); out['bind']='allowed'\n"
                    "except OSError: out['bind']='denied'\n"
                    "out['probe']=channel.probe()['qualified']\nprint(json.dumps(out))\n")
            p = subprocess.run(["sandbox-exec", "-f", str(prof), sys.executable, "-B", "-P", "-c", code],
                               env=channel.child_env(), capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr)
            out = json.loads(p.stdout.strip().splitlines()[-1])
            self.assertEqual(out, {"reopen": "denied", "bind": "denied", "probe": True})   # control + channel
        finally:
            shutil.rmtree(d, ignore_errors=True)


FAKE_MC = {
    "open": "import sys\na=sys.argv; o=a[a.index('--out')+1]\nopen(o,'w').write('{\"via\":\"open\"}')\nsys.exit(0)\n",
    "pathlib": "import sys,pathlib\na=sys.argv; o=a[a.index('--out')+1]\npathlib.Path(o).write_text('{\"via\":\"path\"}')\n"
               "raise SystemExit(3)\n",
    "bypass": "import sys,os\na=sys.argv; o=a[a.index('--out')+1]\nfd=os.open(o,os.O_WRONLY|os.O_CREAT,0o644)\n"
              "os.write(fd,b'{}'); os.close(fd)\nsys.exit(0)\n",
    "twice": "import sys\na=sys.argv; o=a[a.index('--out')+1]\nopen(o,'w').write('1')\nopen(o,'w').write('2')\n",
}


class InProcessRedirection(unittest.TestCase):
    """The in-process wrapper answers exactly the checker's open(<--out>, write) with the inherited descriptor; any
    other way of creating the result file is detected (exit 4, nothing accepted)."""

    def run_fake(self, body):
        d = Path(tempfile.mkdtemp(prefix="p16-fake-"))
        try:
            (d / "motioncheck").mkdir()
            (d / "motioncheck" / "__init__.py").write_text("")
            (d / "motioncheck" / "__main__.py").write_text(body)
            dest = d / "dest" / "never.json"
            r, w = os.pipe()
            head = channel._wrapper(sys.executable)                      # the fake checker shadows the real one
            head[-2] = head[-2].replace("sys.exit(", f"sys.path.insert(0, {str(d)!r}); sys.exit(")
            p = subprocess.Popen([*head, "run", "--fd", str(w), "--tmp", str(d), "--in-process", "--", "motioncheck",
                                  "project", "check", "p.toml", "--out", str(dest)], env=channel.child_env(),
                                 pass_fds=(w,), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=str(d))
            os.close(w)
            data = b""
            while True:
                b = os.read(r, 65536)
                if not b:
                    break
                data += b
            os.close(r)
            out, _ = p.communicate(timeout=60)
            left = sorted(x.name for x in d.iterdir())
            return p.returncode, data, out.decode(), dest.exists(), left
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_open_and_pathlib_writes_arrive_without_a_file(self):
        code, data, _, made, left = self.run_fake(FAKE_MC["open"])
        self.assertEqual((code, data, made), (0, b'{"via":"open"}', False))
        self.assertEqual(left, ["motioncheck"])                       # the private folder was removed
        code, data, _, made, _ = self.run_fake(FAKE_MC["pathlib"])
        self.assertEqual((code, data, made), (3, b'{"via":"path"}', False))

    def test_a_bypassing_write_is_refused(self):
        code, data, out, made, _ = self.run_fake(FAKE_MC["bypass"])
        self.assertEqual(code, 4, out)
        self.assertEqual(data, b"")
        self.assertIn("outside the result channel", out)
        self.assertFalse(made)

    def test_a_second_result_open_fails(self):
        code, data, out, _, _ = self.run_fake(FAKE_MC["twice"])
        self.assertNotEqual(code, 0)
        self.assertEqual(data, b"1")


FAKE_SH = """#!/bin/sh
out=""; prev=""
for a in "$@"; do [ "$prev" = "--out" ] && out="$a"; prev="$a"; done
case "$FAKE_MODE" in
  pass) printf '{"kind":"motioncheck.project_result","project":{"file":"%s"},"verdict":{"overall":"PASS"}}' "$3" > "$out"; exit 0 ;;
  link) ln -s /etc/hosts "$out"; exit 0 ;;
  slow) sleep 30; exit 0 ;;
esac
"""


class SubprocessMode(unittest.TestCase):
    """A substituted checker executable runs with --out in a private folder (never the project folder); the wrapper
    forwards a regular file once and refuses a link."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="p16-sub-"))
        fake = self.d / "fake_mc"
        fake.write_text(FAKE_SH)
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        self._orig = jobs.MOTIONCHECK
        jobs.MOTIONCHECK = fake
        self.proj = self.d / "p.toml"
        self.proj.write_text("[project]\nname='x'\n")
        self.state = channel.ChannelState()
        self.runner = jobs.JobRunner(runs_root=self.d / "runs", channel=self.state)

    def tearDown(self):
        jobs.MOTIONCHECK = self._orig
        os.environ.pop("FAKE_MODE", None)
        shutil.rmtree(self.d, ignore_errors=True)

    def run_mode(self, mode):
        os.environ["FAKE_MODE"] = mode
        return again(lambda: _wait(self.runner, self.runner.submit({"kind": "project_check", "project": str(self.proj)}).id))

    def test_forwarded_and_published(self):
        g = self.run_mode("pass")
        self.assertEqual(g["verdict"], "PASS", g)
        log = Path(g["outputs"]["log"]).read_text()
        self.assertIn("inherited descriptor", log)
        self.assertIn("(subprocess)", log)
        self.assertNotIn("/dev/fd", log)
        self.assertEqual(sorted(os.listdir(g["run_dir"])), ["job.json", "log.txt"])   # private folder removed

    def test_a_link_at_the_private_output_is_never_followed(self):
        g = self.run_mode("link")
        self.assertEqual(g["verdict"], "ERROR", g)
        self.assertFalse(os.path.exists(g["outputs"]["result"]))

    def test_a_failed_probe_before_the_start_ends_error_with_the_reason_and_no_child(self):
        os.environ["FAKE_MODE"] = "pass"
        with _SimulatedFailure():
            j = self.runner.submit({"kind": "project_check", "project": str(self.proj)})
            g = _wait(self.runner, j.id)
        self.assertEqual(g["verdict"], "ERROR")
        self.assertIn("result channel failed its probe", g["error_reason"])
        self.assertIn("no checker was started", g["error_reason"])
        self.assertIsNone(g["exit_code"])
        self.assertFalse(os.path.exists(g["outputs"]["result"]))
        self.assertTrue(self.state.viewer_only_reason())

    def test_cancel_running_subprocess_child(self):
        os.environ["FAKE_MODE"] = "slow"
        j = self.runner.submit({"kind": "project_check", "project": str(self.proj)})
        for _ in range(1200):
            if self.runner.get(j.id)["state"] == "running" and self.runner.jobs[j.id].proc is not None:
                break
            time.sleep(0.05)
        self.runner.cancel(j.id)
        g = _wait(self.runner, j.id, 60)
        self.assertEqual((g["state"], g["verdict"]), ("cancelled", None))
        self.assertFalse(os.path.exists(g["outputs"]["result"]))


class RealChecker(unittest.TestCase):
    """The pinned checker run in-process through the channel writes the same result as the command line, and the server publishes exactly the received bytes. Two things
    differ: the timing fields; and, since the independent review of rc2 (W2), the bare command line writes a proven number in a sentence no higher than what was proven,
    while a run of the Workbench keeps the checker's own words. With that one rule applied (words.texts) the two are the same."""

    def test_in_process_result_equals_the_command_line_result(self):
        d = Path(tempfile.mkdtemp(prefix="p16-real-"))
        try:
            for n in ("cartridge.toml", "cartridge_revA.step"):
                shutil.copy(CART / n, d / n)
            runner = jobs.JobRunner(runs_root=d / "runs", channel=channel.ChannelState())
            g = again(lambda: _wait(runner, runner.submit({"kind": "project_check", "project": str(d / "cartridge.toml"),
                                                           "out": str(d / "results" / "A.json")}).id))
            self.assertEqual(g["verdict"], "FAIL", g)
            log = Path(g["outputs"]["log"]).read_text()
            self.assertIn("(in-process)", log)
            self.assertIn("pipe held by the Workbench", log)
            cli = d / "cli.json"
            p = subprocess.run([str(APP / "bin" / "motioncheck"), "project", "check", str(d / "cartridge.toml"),
                                "--out", str(cli)], capture_output=True, timeout=600,
                               env=dict(os.environ, MOTIONCHECK_PYTHON=jobs.CHILD_PYTHON))
            self.assertEqual(p.returncode, 1)
            a = json.loads((d / "results" / "A.json").read_text())
            from motioncheck import words
            was, words._bare = words._bare, True
            try:
                lowered = words.texts(a)
            finally:
                words._bare = was
            self.assertNotEqual(lowered, a)                                              # (the rule has something to do here)
            self.assertEqual(_strip(lowered), _strip(json.loads(cli.read_text())))
            rec = json.loads((d / "results" / "A.json.run.json").read_text())
            import hashlib
            self.assertEqual(rec.get("result_sha256") or json.loads(rec.get("body", "{}") or "{}").get("result_sha256"),
                             hashlib.sha256((d / "results" / "A.json").read_bytes()).hexdigest())
        finally:
            shutil.rmtree(d, ignore_errors=True)


class _Client:
    def __init__(self, port=None, sock=None, token="t16"):
        self.port, self.sock, self.token = port, sock, token

    def call(self, method, path, body=None):
        if self.sock:
            c = http.client.HTTPConnection("localhost", timeout=120)
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.connect(self.sock)
            c.sock = s
        else:
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        data = json.dumps(body).encode() if body is not None else None
        c.request(method, path, body=data, headers={"X-MC-Token": self.token, "Content-Type": "application/json"})
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, (json.loads(raw) if raw else None)


class ViewerOnly(unittest.TestCase):
    """The viewer-only matrix over HTTP (contracts: lanes/runtime/EXPECTED.md E2)."""

    @classmethod
    def setUpClass(cls):
        from workbench.server import app
        from workbench.tests import _hosts
        _hosts.need_loopback()
        cls.app = app
        cls.srv = app.make_server(port=0, token="t16")
        cls.srv.channel = channel.ChannelState()                      # private to this test server
        cls.srv.runner.channel = cls.srv.channel
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.c = _Client(port=cls.port)
        app.APP_HOME.mkdir(parents=True, exist_ok=True)
        cls.tmp = Path(tempfile.mkdtemp(prefix="p16-vo-", dir=app.APP_HOME))
        (cls.tmp / "p").mkdir()
        for n in ("cartridge.toml", "cartridge_revA.step"):
            shutil.copy(CART / n, cls.tmp / "p" / n)
        cls.toml = cls.tmp / "p" / "cartridge.toml"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_matrix(self):
        c = self.c
        st, h = c.call("GET", "/api/health")
        self.assertEqual((st, h["mode"], h["result_channel"]["qualified"], h["transport"]), (200, "full", True,
                                                                                           "loopback"))
        with _SimulatedFailure():
            st, m = c.call("POST", "/api/channel/probe", {})
            self.assertEqual((st, m["mode"]), (200, "viewer_only"))
            self.assertIn("simulated", m["viewer_only"]["reason"])
            runs = set(os.listdir(self.srv.runner.runs_root)) if self.srv.runner.runs_root.exists() else set()
            for body in ({"kind": "project_check", "project": str(self.toml)},
                         {"kind": "compare", "before": str(DESIGNER / "revA.json"), "after": str(DESIGNER / "revB.json")},
                         {"kind": "replay", "result": str(DESIGNER / "revA.json")}):
                st, e = c.call("POST", "/api/jobs", body)
                self.assertEqual((st, e["error"]["code"]), (503, "viewer_only"), body)
                self.assertIn("Reason:", e["error"]["message"])
            now = set(os.listdir(self.srv.runner.runs_root)) if self.srv.runner.runs_root.exists() else set()
            self.assertEqual(now, runs)                                 # no run folder, no child
            for path, body in (("/api/claim", {"path": str(DESIGNER / "revA.json")}),
                               ("/api/stale", {"path": str(DESIGNER / "revA.json")}),
                               ("/api/report/bundle", {"project": str(self.toml)})):
                st, e = c.call("POST", path, body)
                self.assertEqual((st, e["error"]["code"]), (503, "viewer_only"), path)
            st, ev = c.call("POST", "/api/evidence/load", {"path": str(DESIGNER / "revA.json")})
            self.assertEqual(st, 200)
            self.assertTrue(ev["document"]["findings"] is not None)
            cl = ev["claim"]
            self.assertEqual((cl["current"], cl["credit"], cl["status"], cl["reasons"][0]["code"]),
                             (False, False, "unavailable", "viewer_only"))
            st, pf = c.call("POST", "/api/preflight/destination", {"project": str(self.toml)})
            self.assertEqual((st, pf["ok"], pf["reasons"][0]["code"]), (200, False, "viewer_only"))
            for path in ("/api/examples", "/api/jobs", f"/api/project?path={self.toml}"):
                st, _ = c.call("GET", path)
                self.assertEqual(st, 200, path)
            st, mdl = c.call("POST", "/api/model/load", {"files": [str(self.tmp / "p" / "cartridge_revA.step")]})
            self.assertEqual(st, 200, mdl)
            st, h = c.call("GET", "/api/health")
            self.assertEqual(h["mode"], "viewer_only")
        st, m = c.call("POST", "/api/channel/probe", {})                # transport back: full again
        self.assertEqual(m["mode"], "full")
        st, cl = c.call("POST", "/api/claim", {"path": str(DESIGNER / "revA.json")})
        self.assertEqual(st, 200)

    def test_a_job_submission_reprobes_and_refuses_when_the_probe_fails(self):
        self.srv.channel.probe()
        with _SimulatedFailure():
            st, e = self.c.call("POST", "/api/jobs", {"kind": "project_check", "project": str(self.toml)})
        self.assertEqual((st, e["error"]["code"]), (503, "viewer_only"))
        self.srv.channel.probe()


class _MemSock:
    def __init__(self, req):
        self.req, self.res = req, b""

    def makefile(self, *a, **k):
        return io.BytesIO(self.req) if "r" in (a[0] if a else k.get("mode", "r")) else self

    def write(self, d):
        self.res += bytes(d)
        return len(d)

    def flush(self):
        pass

    def close(self):
        pass

    def sendall(self, d):
        self.res += bytes(d)

    def setsockopt(self, *a):
        pass

    def settimeout(self, *a):
        pass


class Harness(unittest.TestCase):
    """A server object without a channel (the reviewer's in-memory harness: SimpleNamespace + Handler) still works:
    the process-wide channel state is used."""

    def test_simplenamespace_server(self):
        from workbench.server import app
        S = types.SimpleNamespace(token="local", verbose=False, runner=jobs.JobRunner(), tool_info=app._tool_version(),
                                  app_version="x", started_at=time.time())
        w = _MemSock(b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\nX-MC-Token: local\r\n\r\n")
        app.Handler(w, ("127.0.0.1", 1111), S)
        head, _, body = w.res.partition(b"\r\n\r\n")
        self.assertIn(b" 200 ", head.split(b"\r\n")[0])
        h = json.loads(body)
        self.assertEqual((h["mode"], h["transport"]), ("full", "in-memory"))


class Transport(unittest.TestCase):
    def test_loopback_denied_is_one_clear_refusal(self):
        from workbench.server import app
        orig = app.Server

        def denied(*a, **k):
            raise PermissionError(1, "Operation not permitted")
        app.Server = denied
        try:
            with self.assertRaises(app.LoopbackDenied) as e:
                app.make_server(port=0, token="x")
            self.assertIn("loopback serving is impossible", str(e.exception))
            err = io.StringIO()
            old = sys.stderr
            sys.stderr = err
            try:
                code = app.main(["--no-open", "--port", "0"])
            finally:
                sys.stderr = old
            self.assertEqual(code, 3)
            self.assertIn("loopback serving is impossible", err.getvalue())
        finally:
            app.Server = orig

    def test_unix_socket_serves_the_same_api_owner_only(self):
        from workbench.server import app
        # (a socket's name has at most 103 bytes. Phase 19: where the temporary folder has a longer one, a short folder is made instead of a skip)
        d = tempfile.mkdtemp(prefix="p16-ux-", dir=None if len(tempfile.gettempdir().encode()) < 80 else "/private/tmp")
        sock = os.path.join(d, "wb.sock")
        srv = app.make_server(token="t16u", unix_socket=sock)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            self.assertEqual(stat.S_IMODE(os.stat(sock).st_mode) & 0o077, 0)
            st, h = _Client(sock=sock, token="t16u").call("GET", "/api/health")
            self.assertEqual((st, h["transport"], h["mode"]), (200, "unix", "full"))
            st, _ = _Client(sock=sock, token="wrong").call("GET", "/api/health")
            self.assertEqual(st, 403)
        finally:
            srv.shutdown()
            srv.server_close()
            self.assertFalse(os.path.exists(sock))
            shutil.rmtree(d, ignore_errors=True)


# ================================================================================================ Phase 16 rc2
class ViewerOnlyEveryJobRoute(unittest.TestCase):
    """review rc1 W3: in viewer-only every job-producing route (checker jobs of every kind, every module adapter's job
    routes) refuses with 503 viewer_only BEFORE anything is created; after the channel qualifies again they are open."""

    @classmethod
    def setUpClass(cls):
        from workbench.server import app
        from workbench.tests import _hosts
        _hosts.need_loopback()
        cls.srv = app.make_server(port=0, token="t16m")
        cls.srv.channel = channel.ChannelState()
        cls.srv.runner.channel = cls.srv.channel
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.c = _Client(port=cls.srv.server_address[1], token="t16m")
        app.APP_HOME.mkdir(parents=True, exist_ok=True)
        cls.tmp = Path(tempfile.mkdtemp(prefix="p16-vm-", dir=app.APP_HOME))
        for n in ("cartridge.toml", "cartridge_revA.step"):
            shutil.copy(CART / n, cls.tmp / n)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    ROUTES = (("/api/jobs", "project_check"), ("/api/jobs", "compare"), ("/api/jobs", "replay"),
              ("/api/jobs", "dfma_check"), ("/api/jobs", "dfma_fdm"),
              ("/api/modules/autoscan/jobs", None), ("/api/modules/ecad/jobs", None),
              ("/api/modules/printability/jobs", None), ("/api/modules/ecad/scene", None),
              ("/api/modules/printability/review_bundle", None))

    def test_every_job_route_refuses_before_creation_and_reopens(self):
        from workbench.server import app
        from workbench.server.modules import api as M
        step = str(self.tmp / "cartridge_revA.step")
        toml = str(self.tmp / "cartridge.toml")
        created = []
        orig_new, orig_submit = M._new_job, self.srv.runner.submit
        M._new_job = lambda *a, **k: created.append(("module", a)) or orig_new(*a, **k)
        self.srv.runner.submit = lambda *a, **k: created.append(("checker", a)) or orig_submit(*a, **k)
        mod_home = app.APP_HOME / "modules"
        before = sorted(p.name for p in mod_home.rglob("*")) if mod_home.exists() else []
        try:
            with _SimulatedFailure():
                st, m = self.c.call("POST", "/api/channel/probe", {})
                self.assertEqual(m["mode"], "viewer_only")
                for route, kind in self.ROUTES:
                    body = {"kind": kind, "project": toml, "result": toml, "before": toml, "after": toml} if kind \
                        else {"files": [step], "project": toml, "model_id": "m", "solid": "s"}
                    st, e = self.c.call("POST", route, body)
                    self.assertEqual((st, (e.get("error") or {}).get("code")), (503, "viewer_only"), (route, kind, e))
                    self.assertIn("module jobs", e["error"]["message"])
            self.assertEqual(created, [])                                        # nothing was created
            now = sorted(p.name for p in mod_home.rglob("*")) if mod_home.exists() else []
            self.assertEqual(now, before)                                        # no module run folder
            st, m = self.c.call("POST", "/api/channel/probe", {})                # the channel qualifies again
            self.assertEqual(m["mode"], "full")
            for name in ("autoscan", "ecad", "printability"):
                st, e = self.c.call("POST", f"/api/modules/{name}/jobs", {"files": [], "action": "definitely-not-an-action"})
                self.assertNotEqual(st, 503, (name, e))                          # open again (refused for its body only)
        finally:
            M._new_job, self.srv.runner.submit = orig_new, orig_submit

    def test_the_route_table_names_every_job_route(self):
        from workbench.server.channel import is_job_route
        for route, _ in self.ROUTES:
            self.assertTrue(is_job_route("POST", route.split("/")[2:]), route)
        for parts in (["jobs", "j1", "cancel"], ["modules", "jobs", "x", "cancel"], ["modules", "status"],
                      ["modules", "autoscan", "review"]):
            self.assertFalse(is_job_route("POST", parts), parts)


class AtomicCancel(unittest.TestCase):
    """review rc1 W4: a cancel is either accepted (the job ends CANCELLED with nothing published, recorded or current)
    or refused as too late (409, nothing changed, the job ends with its own result); never both."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="p16-cancel-"))
        fake = self.d / "fake_mc"
        fake.write_text(FAKE_SH)
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        self._orig = jobs.MOTIONCHECK
        jobs.MOTIONCHECK = fake
        os.environ["FAKE_MODE"] = "pass"
        self.proj = self.d / "p.toml"
        self.proj.write_text("[project]\nname='x'\n")
        self.runner = jobs.JobRunner(runs_root=self.d / "runs", channel=channel.ChannelState())

    def tearDown(self):
        jobs.MOTIONCHECK = self._orig
        os.environ.pop("FAKE_MODE", None)
        shutil.rmtree(self.d, ignore_errors=True)

    def _held(self, target):
        """Hold the worker at `target` ("publish": inside jobs._publish, where late.py holds it; "commit": after the
        child exited, before the commit point). Returns (gate, release, restore)."""
        gate, release = threading.Event(), threading.Event()
        if target == "publish":
            orig = jobs._publish

            def held(dest, data):
                gate.set()
                release.wait(30)
                return orig(dest, data)
            jobs._publish = held
            return gate, release, lambda: setattr(jobs, "_publish", orig)
        orig = self.runner._commit

        def held_commit(job):
            gate.set()
            release.wait(30)
            return orig(job)
        self.runner._commit = held_commit
        return gate, release, lambda: setattr(self.runner, "_commit", orig)

    def test_cancel_at_publication_is_too_late_and_the_result_stands(self):
        gate, release, restore = self._held("publish")
        try:
            j = self.runner.submit({"kind": "project_check", "project": str(self.proj)})
            self.assertTrue(gate.wait(60))
            g = self.runner.get(j.id)
            self.assertEqual((g["state"], g["cancellable"], g["finished_at"]), ("running", False, None))
            a = self.runner.cancel(j.id)
            self.assertEqual((a["cancel"]["accepted"], a["cancel"]["code"]), (False, "cancel_too_late"))
            self.assertFalse(a["cancel_requested"])
        finally:
            release.set()
            restore()
        g = _wait(self.runner, j.id)
        self.assertEqual((g["state"], g["verdict"]), ("done", "PASS"), g)
        self.assertTrue(os.path.exists(g["outputs"]["result"]))
        self.assertTrue(os.path.exists(g["outputs"]["result"] + ".run.json"))
        self.assertIsNotNone(g["finished_at"])

    def test_cancel_after_the_child_exited_but_before_the_commit_wins_and_nothing_is_credited(self):
        gate, release, restore = self._held("commit")
        try:
            j = self.runner.submit({"kind": "project_check", "project": str(self.proj)})
            self.assertTrue(gate.wait(60))
            self.assertIsNotNone(self.runner.jobs[j.id].proc.returncode)          # the child has exited
            a = self.runner.cancel(j.id)
            self.assertEqual((a["cancel"]["accepted"], a["state"]), (True, "running"))
        finally:
            release.set()
            restore()
        g = _wait(self.runner, j.id)
        self.assertEqual((g["state"], g["verdict"]), ("cancelled", None), g)
        self.assertFalse(os.path.exists(g["outputs"]["result"]))
        self.assertFalse(os.path.exists(g["outputs"]["result"] + ".run.json"))
        self.assertEqual(self.runner.cancel(j.id)["cancel"]["code"], "finished")   # a second cancel changes nothing

    def test_the_cancel_route_answers_409_too_late(self):
        from workbench.server import app
        from workbench.tests import _hosts
        _hosts.need_loopback()
        srv = app.make_server(port=0, token="t16c")
        srv.runner = self.runner
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        c = _Client(port=srv.server_address[1], token="t16c")
        gate, release, restore = self._held("publish")
        try:
            st, j = c.call("POST", "/api/jobs", {"kind": "project_check", "project": str(self.proj)})
            self.assertEqual(st, 200, j)
            self.assertTrue(gate.wait(60))
            st, e = c.call("POST", f"/api/jobs/{j['id']}/cancel", {})
            self.assertEqual((st, e["error"]["code"]), (409, "cancel_too_late"))
            self.assertIn("too late", e["error"]["message"])
        finally:
            release.set()
            restore()
        g = _wait(self.runner, j["id"])
        self.assertEqual((g["state"], g["verdict"]), ("done", "PASS"))
        st, e = c.call("POST", f"/api/jobs/{j['id']}/cancel", {})
        self.assertEqual((st, e["error"]["code"]), (409, "not_cancellable"))
        srv.shutdown()
        srv.server_close()


class CompareOutcome(unittest.TestCase):
    def test_the_outcome_never_claims_a_verified_fix(self):
        d = Path(tempfile.mkdtemp(prefix="p16-cmp-"))
        try:
            f = d / "c.json"
            f.write_text(json.dumps({"kind": "motioncheck.comparison", "summary": {
                "headline": "1 verified fix(es) (a/b); 0 new failure(s), 1 resolved failure(s), 0 reduced margin(s); "
                            "overall FAIL -> PASS", "new_failures": 0, "resolved_failures": 1, "reduced_margins": 0},
                "verdict": {"overall": {"before": "FAIL", "after": "PASS"}}}))
            c = jobs.classify(0, str(f), time.time() - 10, "motioncheck.comparison")
            self.assertEqual(c["verdict"], "PASS")
            self.assertNotIn("verified fix", c["outcome"].lower().replace("verified-fix claims are off", ""))
            self.assertIn("1 FAIL before and PASS after (recorded side by side, nothing verified)", c["outcome"])
            self.assertIn("overall FAIL -> PASS", c["outcome"])
        finally:
            shutil.rmtree(d, ignore_errors=True)


def _frame(req):
    import struct
    return b"MCWB1" + struct.pack(">I", len(req)) + req


def _read_frame(fh):
    import struct
    head = fh.read(9)
    assert head[:5] == b"MCWB1", head
    return fh.read(struct.unpack(">I", head[5:])[0])


class StdioTransport(unittest.TestCase):
    """--stdio: the API over the server process's own stdin/stdout (no socket), for hosts that deny every bind."""

    def _start(self, prefix=()):
        env = dict(os.environ, MOTIONCHECK_PYTHON=jobs.CHILD_PYTHON)
        return subprocess.Popen(list(prefix) + [str(APP / "bin" / "motioncheck-app"), "--stdio", "--no-open",
                                                "--dev-token", "t16s"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=env)

    def _health(self, p, token="t16s"):
        p.stdin.write(_frame(f"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\nX-MC-Token: {token}\r\n"
                             "Connection: close\r\n\r\n".encode()))
        p.stdin.flush()
        resp = _read_frame(p.stdout)
        top, _, body = resp.partition(b"\r\n\r\n")
        return int(top.split()[1]), body

    def test_health_token_and_end_of_input(self):
        p = self._start()
        try:
            st, body = self._health(p)
            self.assertEqual(st, 200)
            h = json.loads(body)
            self.assertEqual((h["transport"], h["mode"]), ("stdio", "full"))
            self.assertEqual(self._health(p, token="wrong")[0], 403)
            p.stdin.close()
            self.assertEqual(p.wait(60), 0)
            self.assertIn(b"result channel: qualified", p.stderr.read())
        finally:
            if p.poll() is None:
                p.kill()
            p.stdout.close()                       # Phase 17 (W5): the test's own pipe readers were left open
            p.stderr.close()

    def test_every_bind_denied_clear_refusals_and_stdio_still_serves(self):
        from workbench.tests import _hosts
        _hosts.need_sandbox()
        # a Unix socket's path has at most 103 bytes: with a long temporary folder that would be the reason, not the sandbox
        d = Path(tempfile.mkdtemp(prefix="p16-nb-", dir="/tmp" if len(os.fsencode(tempfile.gettempdir())) > 80 else None))
        try:
            prof = d / "nobind.sb"
            prof.write_text(RESTRICTED_SB + "(deny network-bind)\n")
            env = dict(os.environ, MOTIONCHECK_PYTHON=jobs.CHILD_PYTHON)
            for extra, phrase in (([], "loopback serving is impossible"),
                                  (["--unix-socket", str(d / "x.sock")], "binding a Unix socket is denied")):
                r = subprocess.run(["sandbox-exec", "-f", str(prof), str(APP / "bin" / "motioncheck-app"), "--no-open",
                                    "--port", "0"] + extra, env=env, capture_output=True, text=True, timeout=180,
                                   stdin=subprocess.DEVNULL)
                self.assertEqual(r.returncode, 3, r.stderr[-500:])
                self.assertIn(phrase, r.stderr)
                self.assertNotIn("Traceback", r.stderr)
            p = self._start(prefix=("sandbox-exec", "-f", str(prof)))
            try:
                st, body = self._health(p)
                self.assertEqual((st, json.loads(body)["result_channel"]["qualified"]), (200, True))
                p.stdin.close()
                self.assertEqual(p.wait(60), 0)
            finally:
                if p.poll() is None:
                    p.kill()
                p.stdout.close()                   # Phase 17 (W5)
                p.stderr.close()
        finally:
            shutil.rmtree(d, ignore_errors=True)


class HostRunnerFolders(unittest.TestCase):
    """The shipped host runner never works inside a hidden folder (the app refuses hidden paths by design)."""

    def _runner(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("host_check_under_test", APP / "tools" / "host_check.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m

    def test_hidden_temp_falls_back_and_hidden_work_is_refused(self):
        hc = self._runner()
        d = Path(tempfile.mkdtemp(prefix="p16-hc-"))
        old = tempfile.tempdir
        try:
            hidden = d / ".hidden-tmp"
            hidden.mkdir()
            tempfile.tempdir = str(hidden)
            got = hc.work_parent(None)
            self.assertFalse(hc.hidden(got), got)                       # not the hidden temp folder
            with self.assertRaises(SystemExit) as e:
                hc.work_parent(str(hidden / "w"))
            self.assertIn("hidden", str(e.exception.code))
            self.assertEqual(hc.work_parent(str(d / "ordinary")), (d / "ordinary").resolve())
        finally:
            tempfile.tempdir = old
            shutil.rmtree(d, ignore_errors=True)

    def test_its_browser_steps_look_for_what_the_page_has(self):
        """Phase 19: the page was rebuilt and the runner still looked for "Run" and a cartridge in the list of examples: two failed steps on a Mac that was all right."""
        import re
        hc = self._runner()
        page = "".join(f.read_text("utf-8") for f in sorted((APP / "workbench" / "web" / "dist" / "assets").glob("*.js")))
        used = set(re.findall(r"\.(mc-[\w-]+)", (APP / "tools" / "host_check.py").read_text("utf-8"))) - {"mc-example"}
        self.assertGreaterEqual(len(used), 4)
        for name in used:
            self.assertRegex(page, rf"(?<![\w-]){re.escape(name)}(?![\w-])")
        for key, x in hc.PAGE.items():
            word = re.sub(r"^\[data-testid=(.*)\]$|^\.(.*)$", lambda m: m[1] or m[2], x)
            self.assertRegex(page, rf"[\"'`]{re.escape(word)}[\"'` ]", key)

    def test_the_unix_socket_is_addressed_relatively(self):
        hc = self._runner()
        app = hc.App(Path("/x/launcher"), "/py", Path("/" + "w" * 150), "n", "tok", mode="unix", sock="wb.sock")
        a = app.argv()
        self.assertEqual(a[a.index("--unix-socket") + 1], "../s/wb.sock")    # short whatever the work folder


class ExamplePrivacy(unittest.TestCase):
    """W2 (Phase 16): the shipped example results were regenerated in a neutral folder; no file under
    workbench/examples names a home folder (any account) or a path naming the account running this test."""

    def test_shipped_example_results_name_no_home_path(self):
        import getpass
        import re
        ex = APP / "workbench" / "examples"
        rx = [re.compile(r"/Users/[^/\s\"'<>]+/"), re.compile(r"/home/[^/\s\"'<>]+/")]
        me = getpass.getuser()
        home = str(Path.home())
        hits = []
        for f in sorted(ex.rglob("*")):
            if not f.is_file() or f.suffix.lower() in (".step", ".stp"):
                continue
            t = f.read_text(errors="replace")
            for r in rx:
                if r.search(t):
                    hits.append(f"{f.relative_to(ex)}: {r.pattern}")
            if home not in ("/", "") and home in t:
                hits.append(f"{f.relative_to(ex)}: this account's home folder")
            if f"/{me}/" in t:
                hits.append(f"{f.relative_to(ex)}: a path naming this account")
        self.assertEqual(hits, [])
        self.assertTrue((ex / "designer" / "revA.json").is_file())       # regenerated, not excluded


if __name__ == "__main__":
    unittest.main()
