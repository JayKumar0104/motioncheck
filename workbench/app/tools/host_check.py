#!/usr/bin/env python3
"""MotionCheck Workbench supported-host integration runner (Phase 16, W3). Standard library only.

Starts the ordinary installed Workbench (the release launcher `MotionCheck Workbench.command`, else
`app/bin/motioncheck-app`) in a temporary HOME, drives it over its own HTTP API, and checks the real job path on
synthetic fixtures only (the shipped sensor-cartridge example, rev A and rev B):

    launch, health (result channel qualified), working copy, job A FAIL, job B PASS (baseline A), comparison A -> B,
    cancellation (queued and running), stale results (result edited after the job; project edited, then restored),
    report ownership (export; copied report and moved result never current), wrong results (foreign project; swapped
    bytes), real WebGL in a headless Chromium where possible (the shipped dist renders the cartridge into a WebGL canvas
    with non-blank pixels), and unavailable transport (the app restarted with a simulated result-channel failure: it
    must be viewer-only, refuse jobs/compare/claims/report export with 503 viewer_only, keep opening and inspecting,
    and show the banner with Run disabled in the browser).

Usage (from anywhere; nothing is written outside --work and --out):
    python3 app/tools/host_check.py --python /path/to/venv/bin/python [--out DIR] [--work DIR]
           [--sandbox-profile FILE] [--browser auto|none|PATH] [--executed-by TEXT] [--keep]

  --python           the qualified interpreter (CPython 3.13, build123d 0.13.0, OCP 8.0.1.1) the app should use
  --sandbox-profile  start the app under `sandbox-exec -f FILE` (macOS; a profile may only ADD restrictions). The
                     runner first checks that a plain loopback launch is either served or refused with one clear
                     message; when loopback binding is denied it reaches the same app over a Unix socket
                     (--unix-socket), so the job path is still exercised. A browser cannot reach a Unix socket, so the
                     WebGL and UI checks are then `unavailable` (with the reason).
  --transport        auto (default: 127.0.0.1; a Unix socket when binding 127.0.0.1 is refused; the app's own
                     stdin/stdout (--stdio, no socket) when binding a Unix socket is refused too) | loopback | unix | stdio
  --work             parent of the temporary run folder. Never inside a hidden folder (the Workbench refuses to serve
                     hidden paths): default the system temp folder when ordinary, else /tmp; a hidden --work is refused
  --browser          auto (Playwright's chromium headless shell or Chromium in ~/Library/Caches/ms-playwright, else
                     Google Chrome), none, or an executable path. Driven over --remote-debugging-pipe (no port).
  --executed-by      who ran it, copied into the summary (e.g. "IMPLEMENTER EXECUTION" or "independent reviewer").

Output: OUT/host_check.json and OUT/host_check.txt (every step: pass / fail / unavailable, with details), the app's
server logs, and PNG captures of the WebGL canvas and the viewer-only page. Exit 0 only when every step passed; 1 when
any step failed; 2 when none failed but some could not run (each with its reason); 9 on a runner error.
Processes: the app and the browser are started in their own process groups, recorded by PID and stopped by PID; a
final sweep stops only processes whose command line carries this run's unique token. Where the host does not let
processes be listed the sweep cannot look: the summary then says that leftover processes were not counted, never that
there are none.
"""
from __future__ import annotations

import argparse
import base64
import fcntl
import glob
import hashlib
import http.client
import json
import os
import platform
import re
import secrets
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import traceback
import zlib
from pathlib import Path

HERE = Path(__file__).resolve()
APP = HERE.parents[1]
SCHEMA = "motioncheck.workbench-host-check/1"
SNAPSHOT_MARKERS = ("NO LONGER CURRENT", "Snapshot written", "SNAPSHOT", "not re-verified")
# What the two browser steps look for in the page. test_phase16_runtime holds every entry against the shipped page: after a
# change of its words these steps would fail on a Mac that is all right.
PAGE = {"example": ".mc-example__main", "sample": "Open sample", "tool": ".mc-tool", "fit": "Fit", "title": ".mc-docname",
        "no_3d": ".mc-viewport__unavailable", "banner": "[data-testid=viewer-only-banner]", "run": "Run checks"}
js = json.dumps
OPEN_SAMPLE = ("(() => { const e = [...document.querySelectorAll('button')].find(x => x.textContent.trim() === " + js(PAGE["sample"])
               + ") || [...document.querySelectorAll(" + js(PAGE["example"]) + ")].find(x => /cartridge/i.test(x.textContent)); "
               "if (!e) return null; e.click(); return e.textContent.trim().slice(0, 80); })()")


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


class StepFailed(Exception):
    pass


class Unavailable(Exception):
    pass


def need(cond, msg):
    if not cond:
        raise StepFailed(msg)


# ------------------------------------------------------------------------------------------------ the app
class App:
    """The installed app in one transport: "tcp" (127.0.0.1), "unix" (a Unix socket whose path is given RELATIVE to the
    app's working folder, so it stays short whatever the work folder) or "stdio" (the app's own stdin/stdout pipes:
    length-framed HTTP messages; no socket at all)."""

    def __init__(self, launcher, python, work, name, token, profile=None, mode="tcp", sock=None, extra_env=None):
        self.launcher, self.python, self.work, self.name, self.token = launcher, python, work, name, token
        self.profile, self.mode, self.extra_env = profile, mode, extra_env or {}
        self.sock = sock                       # unix: the socket's name inside work/s (e.g. "wb.sock")
        self.unix = mode == "unix"
        self.proc = None
        self.port = None
        self.log = work / f"{name}.server.log"

    def argv(self):
        a = [str(self.launcher), "--python", self.python, "--no-open", "--port", "0", "--dev-token", self.token]
        if self.mode == "unix":
            a += ["--unix-socket", f"../s/{self.sock}"]           # relative to the app's cwd (work/cwd): short
        elif self.mode == "stdio":
            a += ["--stdio"]
        return (["sandbox-exec", "-f", str(self.profile)] if self.profile else []) + a

    def env(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("PYTHONPATH", "PYTHONHOME", "MOTIONCHECK_PYTHON", "MOTIONCHECK_APP_HOME",
                            "MOTIONCHECK_WB_CHANNEL_PROBE", "MC_MODULES_ROOT", "MC_MODULES_PIN")}
        env.update({"HOME": str(self.work / "home"), "TMPDIR": str(self.work / "tmp") + "/", "PYTHONNOUSERSITE": "1"})
        env.update(self.extra_env)
        return env

    def start(self, timeout=240):
        """Start; return ("ready", None), ("exited", code) or ("timeout", None)."""
        self.fh = open(self.log, "wb")
        pipes = self.mode == "stdio"
        self.proc = subprocess.Popen(self.argv(), cwd=str(self.work / "cwd"), env=self.env(),
                                     stdin=subprocess.PIPE if pipes else subprocess.DEVNULL,
                                     stdout=subprocess.PIPE if pipes else self.fh,
                                     stderr=self.fh if pipes else subprocess.STDOUT, start_new_session=True)
        t0 = time.time()
        while time.time() - t0 < timeout:
            text = self.text()
            if self.mode == "unix":
                if f"unix:../s/{self.sock}" in text and (self.work / "s" / self.sock).exists():
                    return "ready", None
            elif self.mode == "stdio":
                if re.search(r"^  (result channel: |VIEWER-ONLY)", text, re.M):
                    return "ready", None
            else:
                m = re.search(r"http://127\.0\.0\.1:(\d+)/", text)
                if m:
                    self.port = int(m.group(1))
                    return "ready", None
            code = self.proc.poll()
            if code is not None:
                return "exited", code
            time.sleep(0.2)
        return "timeout", None

    def text(self):
        try:
            return self.log.read_text("utf-8", "replace")
        except OSError:
            return ""

    def connection(self, timeout=300):
        if self.mode == "unix":
            c = http.client.HTTPConnection("localhost", timeout=timeout)
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(timeout)
            s.connect(f"s/{self.sock}")                  # the runner's cwd is the work folder: short and relative
            c.sock = s
            return c
        return http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)

    def _stdio(self, method, path, data, timeout=600):
        body = data or b""
        req = (f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nX-MC-Token: {self.token}\r\n"
               f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n"
               ).encode() + body
        self.proc.stdin.write(b"MCWB1" + struct.pack(">I", len(req)) + req)
        self.proc.stdin.flush()
        fd = self.proc.stdout.fileno()

        def exact(n):
            buf = b""
            t0 = time.time()
            while len(buf) < n:
                if time.time() - t0 > timeout:
                    raise TimeoutError(f"no stdio answer in {timeout} s")
                rd, _, _ = select.select([fd], [], [], 1.0)
                if rd:
                    chunk = os.read(fd, n - len(buf))
                    if not chunk:
                        raise ConnectionError("the app closed its stdout")
                    buf += chunk
            return buf
        head = exact(9)
        if head[:5] != b"MCWB1":
            raise ConnectionError("not a Workbench stdio frame")
        resp = exact(struct.unpack(">I", head[5:])[0])
        top, _, rbody = resp.partition(b"\r\n\r\n")
        return int(top.split(b" ", 2)[1]), rbody

    def call(self, method, path, body=None, raw=False):
        data = json.dumps(body).encode() if body is not None else None
        if self.mode == "stdio":
            status, b = self._stdio(method, path, data)
        else:
            c = self.connection()
            try:
                c.request(method, path, body=data, headers={"X-MC-Token": self.token,
                                                            "Content-Type": "application/json",
                                                            "Host": "127.0.0.1" if self.mode == "tcp" else "localhost"})
                r = c.getresponse()
                status, b = r.status, r.read()
            finally:
                c.close()
        if raw:
            return status, b
        try:
            return status, (json.loads(b) if b else None)
        except ValueError:
            return status, {"_raw": b[:400].decode("utf-8", "replace")}

    def url(self):
        return f"http://127.0.0.1:{self.port}/" if self.mode == "tcp" else None

    def stop(self):
        if self.proc is None:
            return
        if self.mode == "stdio":
            try:
                self.proc.stdin.close()               # end of input stops the server
                self.proc.wait(10)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if self.proc.poll() is None:
            _stop_group(self.proc)
        for fh in (self.proc.stdout, self.fh):        # stdio: the reader of the app's frames is this runner's to close
            try:
                if fh is not None:
                    fh.close()
            except Exception:  # noqa: BLE001
                pass
        self.proc = None
        _sweep(self.token)


def _stop_group(proc, grace=10):
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proc.wait(grace)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        proc.wait(5)


def _sweep(token):
    """Stop only leftover processes whose command line carries this run's unique token. Returns their PIDs, or None when
    this host does not let processes be listed (then nothing is known about them)."""
    try:
        p = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    out = p.stdout
    if p.returncode != 0 or not out.strip():
        return None
    hit = []
    for line in out.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        if token in cmd and pid.isdigit() and int(pid) != os.getpid():
            try:
                os.kill(int(pid), signal.SIGTERM)
                hit.append(int(pid))
            except OSError:
                pass
    return hit


# ------------------------------------------------------------------------------------------------ the browser
def find_browser(choice):
    if choice == "none":
        return None
    if choice not in ("auto", None):
        return choice if os.access(choice, os.X_OK) else None
    cache = Path.home() / "Library" / "Caches" / "ms-playwright"
    cands = sorted(glob.glob(str(cache / "chromium_headless_shell-*" / "chrome-headless-shell-*" / "chrome-headless-shell")),
                   reverse=True)
    cands += sorted(glob.glob(str(cache / "chromium-*" / "chrome-mac*" / "*.app" / "Contents" / "MacOS" / "*")),
                    reverse=True)
    cands += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
    for c in cands:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


class CDP:
    """Chrome DevTools Protocol over --remote-debugging-pipe (fd 3 in, fd 4 out; messages end with NUL)."""

    def __init__(self, exe, work, token):
        self.work = work
        r1, w1 = os.pipe()
        r2, w2 = os.pipe()
        dupfd = getattr(fcntl, "F_DUPFD_CLOEXEC", None)
        a = fcntl.fcntl(r1, dupfd or fcntl.F_DUPFD, 100)          # high, non-inheritable copies
        b = fcntl.fcntl(w2, dupfd or fcntl.F_DUPFD, 100)
        if dupfd is None:
            os.set_inheritable(a, False)
            os.set_inheritable(b, False)
        os.close(r1)
        os.close(w2)

        def pre():                                               # in the child: the pipe ends become fds 3 and 4
            os.dup2(a, 3)
            os.dup2(b, 4)
        prof = work / "browser-profile"
        prof.mkdir(parents=True, exist_ok=True)
        args = [exe, "--remote-debugging-pipe", f"--user-data-dir={prof}", "--no-first-run",
                "--no-default-browser-check", "--disable-extensions", "--use-angle=swiftshader",
                "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--window-size=1400,900",
                f"--mc-host-check-token={token}"]
        if "headless-shell" not in exe:
            args.append("--headless=new")
        env = dict(os.environ, HOME=str(work / "browser-home"))
        (work / "browser-home").mkdir(exist_ok=True)
        # close_fds=False: only inheritable descriptors pass (PEP 446: every descriptor this runner opens is not),
        # i.e. stdio and the two dup2'ed pipe ends
        self.proc = subprocess.Popen(args + ["about:blank"], preexec_fn=pre, close_fds=False, env=env,
                                     stdin=subprocess.DEVNULL, stdout=open(work / "browser.log", "wb"),
                                     stderr=subprocess.STDOUT, start_new_session=True)
        os.close(a)
        os.close(b)
        self.w, self.r = w1, r2
        self.buf = b""
        self.n = 0
        self.events = []

    def send(self, method, params=None, session=None, timeout=60):
        self.n += 1
        msg = {"id": self.n, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        data = json.dumps(msg).encode() + b"\0"
        while data:
            k = os.write(self.w, data)
            data = data[k:]
        t0 = time.time()
        while time.time() - t0 < timeout:
            while b"\0" in self.buf:
                one, _, self.buf = self.buf.partition(b"\0")
                m = json.loads(one)
                if m.get("id") == self.n:
                    if "error" in m:
                        raise RuntimeError(f"{method}: {m['error']}")
                    return m.get("result", {})
                self.events.append(m)
            rd, _, _ = select.select([self.r], [], [], 1.0)
            if rd:
                chunk = os.read(self.r, 1 << 20)
                if not chunk:
                    raise RuntimeError("the browser closed the DevTools pipe")
                self.buf += chunk
        raise TimeoutError(f"{method}: no answer in {timeout} s")

    def page(self):
        t = self.send("Target.createTarget", {"url": "about:blank"})
        s = self.send("Target.attachToTarget", {"targetId": t["targetId"], "flatten": True})["sessionId"]
        self.send("Page.enable", session=s)
        self.send("Emulation.setDeviceMetricsOverride", {"width": 1400, "height": 900, "deviceScaleFactor": 1,
                                                          "mobile": False}, session=s)
        return s

    def eval(self, s, expr, timeout=60):
        r = self.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True},
                      session=s, timeout=timeout)
        if r.get("exceptionDetails"):
            raise RuntimeError(f"page script failed: {json.dumps(r['exceptionDetails'])[:300]}")
        return (r.get("result") or {}).get("value")

    def wait(self, s, expr, timeout=120, every=0.5):
        t0 = time.time()
        last = None
        while time.time() - t0 < timeout:
            last = self.eval(s, expr)
            if last:
                return last
            time.sleep(every)
        return last

    def shot(self, s, clip=None):
        p = {"format": "png"}
        if clip:
            p["clip"] = dict(clip, scale=1)
        return base64.b64decode(self.send("Page.captureScreenshot", p, session=s, timeout=120)["data"])

    def close(self):
        try:
            self.send("Browser.close", timeout=5)
        except Exception:  # noqa: BLE001
            pass
        _stop_group(self.proc, grace=5)
        for fd in (self.w, self.r):
            try:
                os.close(fd)
            except OSError:
                pass


def png_pixels(data):
    """Decode an 8-bit RGB/RGBA PNG (standard library): (width, height, list of rows of (r, g, b))."""
    pos, chunks = 8, {}
    idat = b""
    while pos < len(data):
        n, typ = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if typ == b"IDAT":
            idat += body
        else:
            chunks[typ] = body
        pos += 12 + n
    w, h, depth, ctype = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    if depth != 8 or ctype not in (2, 6):
        raise ValueError(f"unsupported PNG (depth {depth}, colour type {ctype})")
    bpp = 3 if ctype == 2 else 4
    raw = zlib.decompress(idat)
    stride = w * bpp
    rows, prev, i = [], bytearray(stride), 0
    for _ in range(h):
        f = raw[i]
        line = bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0
            b = prev[x]
            c = prev[x - bpp] if x >= bpp else 0
            if f == 1:
                line[x] = (line[x] + a) & 255
            elif f == 2:
                line[x] = (line[x] + b) & 255
            elif f == 3:
                line[x] = (line[x] + ((a + b) >> 1)) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append([tuple(line[k:k + 3]) for k in range(0, stride, bpp)])
        prev = line
    return w, h, rows


def pixel_stats(png):
    w, h, rows = png_pixels(png)
    counts = {}
    for row in rows[::2]:
        for px in row[::2]:
            counts[px] = counts.get(px, 0) + 1
    total = sum(counts.values())
    mode = max(counts.values()) if counts else 0
    return {"width": w, "height": h, "distinct_colors": len(counts),
            "non_background_fraction": round(1 - mode / total, 4) if total else 0.0}


def hidden(p):
    return any(part.startswith(".") and part not in (".", "..") for part in Path(p).resolve().parts)


def work_parent(arg):
    """The parent of the run folder: never inside a hidden folder (the Workbench refuses to serve hidden paths by
    design, so a hidden work folder would fail steps that test something else). --work if given (refused if hidden),
    else the system temp folder when it is ordinary, else /tmp."""
    if arg:
        p = Path(arg).expanduser().resolve()
        if hidden(p):
            raise SystemExit(f"host_check: --work {p} has a hidden folder in its path; the Workbench refuses hidden "
                             "paths by design: choose an ordinary folder")
        p.mkdir(parents=True, exist_ok=True)
        return p
    for c in (tempfile.gettempdir(), "/tmp"):
        p = Path(c).resolve()
        if p.is_dir() and not hidden(p) and os.access(p, os.W_OK | os.X_OK):
            return p
    raise SystemExit("host_check: no ordinary (non-hidden) writable temporary folder: pass --work")


# ------------------------------------------------------------------------------------------------ the run
class Runner:
    def __init__(self, a):
        self.a = a
        self.token = f"mc-hostcheck-{secrets.token_hex(6)}"
        base = work_parent(a.work)
        self.work = Path(tempfile.mkdtemp(prefix="hc-", dir=str(base)))
        (self.work / "s").mkdir(mode=0o700)
        for d in ("home", "tmp", "cwd", "elsewhere"):
            (self.work / d).mkdir()
        self.out = Path(a.out).resolve() if a.out else self.work / "out"
        self.out.mkdir(parents=True, exist_ok=True)
        rel = APP.parent
        cmd = rel / "MotionCheck Workbench.command"
        self.launcher = cmd if cmd.is_file() else APP / "bin" / "motioncheck-app"
        self.steps = []
        self.app = None
        self.ctx = {}
        self.browser = None

    def record(self, name, status, detail):
        self.steps.append({"step": name, "status": status, "detail": detail})
        print(f"  {status.upper():11s} {name}: {detail.get('summary', '')}", flush=True)

    def step(self, name, fn):
        t0 = time.time()
        try:
            d = fn() or {}
            d["seconds"] = round(time.time() - t0, 2)
            self.record(name, "pass", d)
        except Unavailable as e:
            self.record(name, "unavailable", {"summary": str(e), "seconds": round(time.time() - t0, 2)})
        except StepFailed as e:
            self.record(name, "fail", {"summary": str(e), "seconds": round(time.time() - t0, 2)})
        except Exception as e:  # noqa: BLE001 - a runner problem is a failed step, with its traceback
            self.record(name, "fail", {"summary": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc()[-2000:],
                                       "seconds": round(time.time() - t0, 2)})

    # ---- helpers
    def job(self, body, timeout=900):
        st, j = self.app.call("POST", "/api/jobs", body)
        need(st == 200, f"job submission answered {st}: {j}")
        return self.wait_job(j["id"], timeout)

    def wait_job(self, jid, timeout=900):
        t0 = time.time()
        while time.time() - t0 < timeout:
            st, g = self.app.call("GET", f"/api/jobs/{jid}")
            if g.get("state") in ("done", "cancelled"):
                return g
            time.sleep(0.25)
        raise StepFailed(f"job {jid} did not finish in {timeout} s")

    def claim(self, path, project=None, sha=None):
        st, c = self.app.call("POST", "/api/claim", {"path": str(path), "project": project, "sha256": sha})
        need(st == 200, f"claim answered {st}: {c}")
        return c

    # ---- steps
    def launch(self):
        """Serve the app: 127.0.0.1, else (when binding it is refused, clearly) a Unix socket, else (when that is
        refused too) the app's own stdin/stdout. Each refusal must be the app's one clear exit-3 message."""
        profile = self.a.sandbox_profile
        d = {"attempts": []}
        order = {"auto": ["tcp", "unix", "stdio"], "loopback": ["tcp"], "unix": ["unix"], "stdio": ["stdio"]}
        for mode in order[self.a.transport]:
            app = App(self.launcher, self.a.python, self.work, f"launch_{mode}", self.token, profile=profile,
                      mode=mode, sock="wb.sock")
            state, code = app.start()
            att = {"transport": mode, "state": state, "exit": code, "pid": app.proc.pid if app.proc else None}
            d["attempts"].append(att)
            if state == "ready":
                self.app = app
                self.mode = mode
                d["startup"] = [ln for ln in app.text().splitlines() if ln.strip()][:7]
                refused = [x["transport"] for x in d["attempts"][:-1]]
                d["summary"] = (f"{', '.join(refused)} refused clearly (exit 3); " if refused else "") + \
                    {"tcp": f"served on 127.0.0.1:{app.port}", "unix": "served on a Unix socket",
                     "stdio": "served over the app's stdin/stdout (no socket)"}[mode] + f" (pid {att['pid']})"
                return d
            text = app.text()
            app.stop()
            clear = state == "exited" and code == 3 and ("is impossible on this host" in text or
                                                          "is denied on this host" in text)
            att["message"] = [ln for ln in text.splitlines() if "denied" in ln or "impossible" in ln][:2]
            if not clear:
                raise StepFailed(f"the {mode} launch neither served nor refused clearly ({state}, exit {code}): "
                                 f"{text.strip().splitlines()[-1:] if text.strip() else 'no output'}")
        raise StepFailed(f"every transport was refused: {d['attempts']}")

    def health(self):
        need(self.app, "no app")
        st, h = self.app.call("GET", "/api/health")
        need(st == 200, f"health {st}")
        rc = h.get("result_channel") or {}
        d = {"mode": h.get("mode"), "transport": h.get("transport"), "result_channel": rc, "version": h.get("version"),
             "tool_version": h.get("tool_version"), "kernel": h.get("kernel"), "python": h.get("python")}
        need(h.get("mode") == "full", f"mode {h.get('mode')}: {h.get('viewer_only')}")
        need(rc.get("qualified") is True and rc.get("method") == "inherited-descriptor", f"result channel {rc}")
        d["summary"] = f"mode full, result channel qualified ({rc.get('method')}), transport {h.get('transport')}"
        return d

    def fixtures(self):
        need(self.app, "no app")
        st, cp = self.app.call("POST", "/api/examples/copy", {"id": "cartridge"})
        need(st == 200, f"working copy of the cartridge example answered {st}: {cp}")
        folder = Path(cp["folder"])
        a = Path(cp["files"]["project"])
        revb = folder / "cartridge_revB.step"
        need(a.is_file() and revb.is_file(), "the working copy lacks cartridge.toml or cartridge_revB.step")
        b = folder / "cartridge_B.toml"
        text = a.read_text("utf-8")
        need("cartridge_revA.step" in text, "cartridge.toml does not name cartridge_revA.step")
        b.write_text(text.replace("cartridge_revA.step", "cartridge_revB.step"), "utf-8")
        self.ctx.update(folder=folder, A=str(a), B=str(b))
        return {"summary": f"working copy {folder.name}: A = cartridge.toml (rev A), B = cartridge_B.toml (rev B)",
                "folder": str(folder)}

    def job_a(self):
        g = self.job({"kind": "project_check", "project": self.ctx["A"]})
        need(g["state"] == "done" and g["verdict"] == "FAIL", f"job A {g['state']} {g['verdict']}: {g.get('error_reason')}")
        res = g["outputs"]["result"]
        c = self.claim(res, self.ctx["A"], sha256(res))
        need(c.get("current") is True, f"A's claim is not current: {c.get('status')} {c.get('reasons')}")
        log = Path(g["outputs"]["log"]).read_text("utf-8", "replace") if os.path.exists(g["outputs"]["log"]) else ""
        need("/dev/fd/" not in log, "the job's command or log names a /dev/fd path")
        self.ctx["resA"] = res
        return {"summary": f"FAIL, published and current ({os.path.basename(res)})", "verdict": g["verdict"],
                "exit_code": g["exit_code"], "sha256": sha256(res), "elapsed_s": g.get("elapsed_s"),
                "channel_log_line": (log.splitlines()[1] if len(log.splitlines()) > 1 else "")[:300]}

    def job_b(self):
        need("resA" in self.ctx, "job A did not complete")
        g = self.job({"kind": "project_check", "project": self.ctx["B"], "baseline": self.ctx["resA"]})
        need(g["state"] == "done" and g["verdict"] == "PASS", f"job B {g['state']} {g['verdict']}: {g.get('error_reason')}")
        res = g["outputs"]["result"]
        c = self.claim(res, self.ctx["B"], sha256(res))
        need(c.get("current") is True, f"B's claim is not current: {c.get('status')} {c.get('reasons')}")
        self.ctx["resB"] = res
        return {"summary": "PASS against baseline A, published and current", "verdict": g["verdict"],
                "exit_code": g["exit_code"], "sha256": sha256(res), "elapsed_s": g.get("elapsed_s")}

    def compare(self):
        need("resA" in self.ctx and "resB" in self.ctx, "A or B missing")
        g = self.job({"kind": "compare", "before": self.ctx["resA"], "after": self.ctx["resB"]})
        need(g["state"] == "done" and g["verdict"] != "ERROR", f"compare {g['state']} {g['verdict']}: {g.get('error_reason')}")
        res = g["outputs"]["result"]
        need(os.path.isfile(res), "no comparison file was published")
        doc = json.loads(Path(res).read_text("utf-8"))
        need(doc.get("kind") == "motioncheck.comparison", f"kind {doc.get('kind')}")
        return {"summary": f"done: {g.get('outcome')}", "outcome": g.get("outcome"), "sha256": sha256(res),
                "new_failures": (doc.get("summary") or {}).get("new_failures")}

    def cancel(self):
        need("A" in self.ctx, "no fixture")
        st, j1 = self.app.call("POST", "/api/jobs", {"kind": "project_check", "project": self.ctx["A"]})
        need(st == 200, f"submit 1: {st} {j1}")
        st, j2 = self.app.call("POST", "/api/jobs", {"kind": "project_check", "project": self.ctx["A"]})
        need(st == 200, f"submit 2: {st} {j2}")
        st, c2 = self.app.call("POST", f"/api/jobs/{j2['id']}/cancel", {})
        need(st == 200, f"cancel queued: {st}")
        t0 = time.time()
        while time.time() - t0 < 120:
            st, g1 = self.app.call("GET", f"/api/jobs/{j1['id']}")
            if g1["state"] != "queued":
                break
            time.sleep(0.05)
        need(g1["state"] == "running", f"job 1 was {g1['state']} before it could be cancelled while running")
        st, _ = self.app.call("POST", f"/api/jobs/{j1['id']}/cancel", {})
        need(st == 200, f"cancel running: {st}")
        g1 = self.wait_job(j1["id"], 120)
        g2 = self.wait_job(j2["id"], 60)
        out = {}
        for tag, g in (("running", g1), ("queued", g2)):
            res = g["outputs"]["result"]
            out[tag] = {"state": g["state"], "verdict": g["verdict"], "file": os.path.exists(res),
                        "record": os.path.exists(res + ".run.json")}
            need(g["state"] == "cancelled" and g["verdict"] is None and not out[tag]["file"] and not out[tag]["record"],
                 f"{tag} job: {out[tag]}")
        out["summary"] = "queued and running jobs cancelled: no verdict, no file, no record"
        return out

    def stale(self):
        need("A" in self.ctx, "no fixture")
        g = self.job({"kind": "project_check", "project": self.ctx["A"]})
        need(g["verdict"] == "FAIL", f"fresh A run: {g['verdict']} {g.get('error_reason')}")
        res = g["outputs"]["result"]
        need(self.claim(res, self.ctx["A"], sha256(res)).get("current") is True, "fresh A run not current")
        doc = json.loads(Path(res).read_text("utf-8"))
        doc["host_check_edit_mm"] = 1.234                      # an edit after the job (verdict unchanged)
        Path(res).write_text(json.dumps(doc, indent=1), "utf-8")
        c1 = self.claim(res, self.ctx["A"], sha256(res))
        need(c1.get("current") is False, f"an edited result still reads current: {c1.get('status')}")
        proj = Path(self.ctx["A"])
        before = proj.read_bytes()
        proj.write_bytes(before + b"\n# host check: a project edit after the run\n")
        try:
            c2 = self.claim(self.ctx["resA"], self.ctx["A"], sha256(self.ctx["resA"]))
        finally:
            proj.write_bytes(before)
        need(c2.get("current") is False, f"A's result still reads current after its project changed: {c2.get('status')}")
        c3 = self.claim(self.ctx["resA"], self.ctx["A"], sha256(self.ctx["resA"]))
        need(c3.get("current") is True, f"A's result is not current again after the project bytes were restored: "
                                         f"{c3.get('status')}")
        return {"summary": f"edited result: {c1.get('status')}; project edited: {c2.get('status')}; restored: current",
                "edited_result_status": c1.get("status"), "project_edit_status": c2.get("status")}

    def report(self):
        need("resB" in self.ctx, "no B result")
        resB = self.ctx["resB"]
        st, r = self.app.call("POST", "/api/report/bundle", {"project": self.ctx["B"], "result": resB,
                                                              "result_sha256": sha256(resB)})
        need(st == 200, f"export answered {st}: {r}")
        rep = Path(r["path"])
        need(rep.is_file(), "no report file")
        from urllib.parse import urlencode
        st, body = self.app.call("GET", "/api/file?" + urlencode({"path": str(rep)}), raw=True)
        need(st == 200, f"serving the report answered {st}")
        other = self.work / "elsewhere" / "copied"
        other.mkdir(parents=True, exist_ok=True)
        rcopy = other / rep.name
        shutil.copy2(rep, rcopy)
        st2, body2 = self.app.call("GET", "/api/file?" + urlencode({"path": str(rcopy)}), raw=True)
        if st2 == 403 and b"hidden_path" in body2:
            raise Unavailable(f"the app's path policy refused the runner's own test folder ({rcopy.parent}: a hidden "
                              "folder in its path); choose an ordinary folder with --work")
        served_copy_ok = st2 != 200 or any(m.encode() in body2 for m in SNAPSHOT_MARKERS)
        need(served_copy_ok, f"the copied report was served ({st2}) without a snapshot / no-longer-current statement")
        moved = self.work / "elsewhere" / "moved"
        moved.mkdir(parents=True, exist_ok=True)
        mres = moved / Path(resB).name
        shutil.move(resB, mres)
        for ext in (".run.json",):
            if os.path.exists(resB + ext):
                shutil.move(resB + ext, str(mres) + ext)
        try:
            c = self.claim(mres, self.ctx["B"], sha256(mres))
            need(c.get("current") is False, f"a moved result reads current: {c.get('status')}")
        finally:
            shutil.move(str(mres), resB)
            if os.path.exists(str(mres) + ".run.json"):
                shutil.move(str(mres) + ".run.json", resB + ".run.json")
        back = self.claim(resB, self.ctx["B"], sha256(resB))
        need(back.get("current") is True, f"B is not current again in its own place: {back.get('status')}")
        copy_word = "served as a dated snapshot" if st2 == 200 else f"refused by the file route ({st2})"
        return {"summary": f"exported and served; copied report {copy_word}; moved result "
                           f"{c.get('status')}; back in place: current",
                "report_sha256": r.get("sha256"), "served_sha256": hashlib.sha256(body).hexdigest(),
                "copy_status": st2, "moved_claim_status": c.get("status")}

    def wrong(self):
        need("resA" in self.ctx and "resB" in self.ctx, "A or B missing")
        c1 = self.claim(self.ctx["resB"], self.ctx["A"], sha256(self.ctx["resB"]))
        need(c1.get("current") is False, f"B's result under project A reads current: {c1.get('status')}")
        resA = Path(self.ctx["resA"])
        orig = resA.read_bytes()
        resA.write_bytes(Path(self.ctx["resB"]).read_bytes())           # A's path and run record, B's bytes
        try:
            c2 = self.claim(resA, self.ctx["A"], sha256(resA))
        finally:
            resA.write_bytes(orig)
        need(c2.get("current") is False, f"swapped bytes read current: {c2.get('status')}")
        c3 = self.claim(resA, self.ctx["A"], sha256(resA))
        need(c3.get("current") is True, f"A is not current again after its own bytes were restored: {c3.get('status')}")
        a_codes = sorted({r.get("code") for r in c1.get("reasons") or []})
        return {"summary": f"foreign project: {c1.get('status')}; swapped bytes: {c2.get('status')}",
                "foreign_status": c1.get("status"), "foreign_codes": a_codes, "swapped_status": c2.get("status")}

    def webgl(self):
        if not self.app or not self.app.url():
            raise Unavailable(f"a browser cannot reach this app: it is served over {self.app.mode if self.app else '?'} "
                              "(binding 127.0.0.1 is denied on this host)")
        exe = find_browser(self.a.browser)
        if not exe:
            raise Unavailable("no headless Chromium or Chrome found (--browser)")
        b = CDP(exe, self.work, self.token)
        try:
            s = b.page()
            b.send("Page.navigate", {"url": self.app.url()}, session=s)
            ok = b.wait(s, "document.readyState === 'complete' && !!document.querySelector(" + js(PAGE["example"]) + ")", 90)
            need(ok, "the shipped app did not load its example list")
            title = b.eval(s, OPEN_SAMPLE)
            need(title, "the page offers no sample to open")
            loaded = b.wait(s, "[...document.querySelectorAll(" + js(PAGE["tool"]) + ")].some(x => x.textContent.trim() === "
                               + js(PAGE["fit"]) + " && x.getAttribute('aria-disabled') !== 'true') && !document.querySelector("
                               + js(PAGE["no_3d"]) + ")", 180)
            unavailable = b.eval(s, "(() => { const u = document.querySelector(" + js(PAGE["no_3d"]) + "); "
                                    "return u ? u.textContent : null; })()")
            if unavailable:
                raise Unavailable(f"the app reports its 3D viewer unavailable in this browser: {unavailable[:200]}")
            need(loaded, "the cartridge model did not load into the viewer")
            opened = b.wait(s, "(document.querySelector(" + js(PAGE["title"]) + ") || {}).textContent || null", 30)
            need("cartridge" in str(opened).lower(), f"another project is open: {opened!r}")
            time.sleep(3)
            info = b.eval(s, """(() => {
  const host = document.querySelector('.mc-viewport__host'); if (!host) return null;
  const out = []; for (const c of host.querySelectorAll('canvas')) {
    const gl = c.getContext('webgl2') || c.getContext('webgl'); const r = c.getBoundingClientRect();
    let renderer = null; if (gl) { const e = gl.getExtension('WEBGL_debug_renderer_info');
      renderer = e ? gl.getParameter(e.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER); }
    out.push({webgl: !!gl, lost: gl ? gl.isContextLost() : null, renderer, x: r.x, y: r.y, w: r.width, h: r.height,
              version: gl ? gl.getParameter(gl.VERSION) : null}); }
  return out; })()""")
            need(info, "no viewport host")
            gls = [c for c in info if c.get("webgl") and not c.get("lost") and c["w"] > 50 and c["h"] > 50]
            need(gls, f"no live WebGL canvas in the viewport: {info}")
            c = gls[0]
            png = b.shot(s, {"x": c["x"], "y": c["y"], "width": c["w"], "height": c["h"]})
            (self.out / "webgl_canvas.png").write_bytes(png)
            stats = pixel_stats(png)
            need(stats["distinct_colors"] >= 16 and stats["non_background_fraction"] >= 0.01,
                 f"the WebGL canvas looks blank: {stats}")
            return {"summary": f"{os.path.basename(exe)}: WebGL ({c.get('renderer')}) rendered the cartridge; "
                               f"{stats['distinct_colors']} colours, {stats['non_background_fraction']:.1%} "
                               "non-background", "browser": exe, "canvas": c, "pixels": stats,
                    "example": title, "opened": opened, "capture": "webgl_canvas.png"}
        finally:
            b.close()

    def unavailable(self):
        need(self.app, "no app")
        mode = self.app.mode
        self.app.stop()
        app = App(self.launcher, self.a.python, self.work, "viewer_only", self.token, profile=self.a.sandbox_profile,
                  mode=mode, sock="wb2.sock", extra_env={"MOTIONCHECK_WB_CHANNEL_PROBE": "fail"})
        state, code = app.start()
        need(state == "ready", f"the restarted app did not come up ({state}, exit {code}): {app.text()[-300:]}")
        self.app = app
        st, h = app.call("GET", "/api/health")
        need(st == 200 and h.get("mode") == "viewer_only", f"health {st} mode {h.get('mode')}")
        reason = (h.get("viewer_only") or {}).get("reason") or ""
        need(reason, "viewer-only without a reason")
        d = {"health_reason": reason, "startup": [ln for ln in app.text().splitlines() if "VIEWER-ONLY" in ln][:1]}
        refused = {}
        for path, body in (("/api/jobs", {"kind": "project_check", "project": self.ctx.get("A")}),
                           ("/api/jobs", {"kind": "compare", "before": self.ctx.get("resA"), "after": self.ctx.get("resB")}),
                           ("/api/claim", {"path": self.ctx.get("resA"), "project": self.ctx.get("A")}),
                           ("/api/stale", {"path": self.ctx.get("resA")}),
                           ("/api/report/bundle", {"project": self.ctx.get("B"), "result": self.ctx.get("resB")}),
                           ("/api/modules/autoscan/jobs", {"files": [str(Path(self.ctx["folder"]) / "cartridge_revA.step")]}),
                           ("/api/modules/ecad/jobs", {"project": self.ctx.get("A")}),
                           ("/api/modules/printability/jobs", {"files": [str(Path(self.ctx["folder"]) / "cartridge_revA.step")]}),
                           ("/api/modules/ecad/scene", {"project": self.ctx.get("A")}),
                           ("/api/modules/printability/review_bundle", {"model_id": "x", "solid": "y"})):
            st, e = app.call("POST", path, body)
            key = path + (":" + body["kind"] if "kind" in body else "")
            refused[key] = [st, ((e or {}).get("error") or {}).get("code")]
            need(st == 503 and refused[key][1] == "viewer_only", f"{key} answered {st} {e}")
        d["refused"] = refused
        kept = {}
        for method, path, body in (("GET", "/api/examples", None), ("GET", "/api/jobs", None),
                                   ("POST", "/api/model/load", {"files": [str(Path(self.ctx["folder"]) /
                                                                             "cartridge_revA.step")]}),
                                   ("POST", "/api/evidence/load", {"path": self.ctx.get("resA"),
                                                                   "project": self.ctx.get("A")})):
            st, r = app.call(method, path, body)
            kept[path] = st
            need(st == 200, f"{path} answered {st} in viewer-only mode: {str(r)[:200]}")
            if path == "/api/evidence/load":
                cl = r["claim"]
                need(cl.get("current") is False and (cl.get("reasons") or [{}])[0].get("code") == "viewer_only",
                     f"evidence claim in viewer-only mode: {cl.get('status')} {cl.get('reasons', [])[:1]}")
        d["kept"] = kept
        ui = "not checked"
        if app.url():
            exe = find_browser(self.a.browser)
            if exe:
                b = CDP(exe, self.work, self.token)
                try:
                    s = b.page()
                    b.send("Page.navigate", {"url": app.url()}, session=s)
                    banner = b.wait(s, "(() => { const e = document.querySelector(" + js(PAGE["banner"]) + ");"
                                       " return e ? e.textContent : null; })()", 60)
                    need(banner and "Viewer-only" in banner, f"no viewer-only banner in the page: {banner}")
                    # (there is nothing to run before a project is open: the start page has no such button)
                    need(b.wait(s, OPEN_SAMPLE, 60), "the page offers no sample to open")
                    run = b.wait(s, "(() => { const r = [...document.querySelectorAll('button')].find(x => "
                                    "x.textContent.trim() === " + js(PAGE["run"]) + "); return r ? {disabled: r.getAttribute("
                                    "'aria-disabled'), tip: r.getAttribute('data-tip')} : null; })()", 120)
                    need(run and run.get("disabled") == "true" and (run.get("tip") or "").startswith("Viewer-only:"),
                         f"the Run control is not disabled with the reason: {run}")
                    (self.out / "viewer_only_page.png").write_bytes(b.shot(s))
                    ui = {"banner": banner[:240], "run": run, "capture": "viewer_only_page.png"}
                finally:
                    b.close()
            else:
                ui = "no browser found"
        else:
            ui = f"{app.mode} transport: no browser can reach it"
        d["ui"] = ui
        d["summary"] = (f"viewer-only ({reason[:90]}...); jobs, compare, module jobs (3 adapters + scene + review), "
                        f"claim, stale, report refused 503 viewer_only;"
                        f" examples, model load, evidence load kept; UI: "
                        f"{'banner + Run disabled' if isinstance(ui, dict) else ui}")
        return d

    def run(self):
        here = os.getcwd()
        os.chdir(self.work)                       # the Unix socket is addressed relative to the work folder
        try:
            return self._run()
        finally:
            os.chdir(here)

    def _run(self):
        print(f"MotionCheck Workbench host check ({SCHEMA}); executed by: {self.a.executed_by}", flush=True)
        print(f"  launcher {self.launcher}\n  work {self.work}\n  out {self.out}", flush=True)
        t0 = time.time()
        try:
            self.step("launch", self.launch)
            plan = [("health", self.health), ("fixtures", self.fixtures), ("job_a_fail", self.job_a),
                    ("job_b_pass", self.job_b), ("compare", self.compare), ("cancel_queued_and_running", self.cancel),
                    ("stale_results", self.stale), ("report_ownership", self.report), ("wrong_results", self.wrong),
                    ("webgl", self.webgl), ("unavailable_transport", self.unavailable)]
            for name, fn in plan:
                if self.app is None:
                    self.record(name, "fail", {"summary": "the app is not running"})
                    continue
                self.step(name, fn)
        finally:
            logs = []
            if self.app:
                self.app.stop()
            left = _sweep(self.token)
            for f in self.work.glob("*.server.log"):
                shutil.copy2(f, self.out / f.name)
                logs.append(f.name)
            if (self.work / "browser.log").exists():
                shutil.copy2(self.work / "browser.log", self.out / "browser.log")
        n = {k: sum(1 for s in self.steps if s["status"] == k) for k in ("pass", "fail", "unavailable")}
        code = 1 if n["fail"] else 2 if n["unavailable"] else 0
        summary = {"schema": SCHEMA, "executed_by": self.a.executed_by, "exit": code, "counts": n,
                   "seconds": round(time.time() - t0, 1), "profile": self.a.sandbox_profile,
                   "transport_requested": self.a.transport, "launcher": str(self.launcher), "python": self.a.python,
                   "host": {"system": platform.system(), "machine": platform.machine(), "release": platform.release()},
                   "token": self.token, "leftover_processes_stopped": left, "steps": self.steps, "logs": logs,
                   "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        (self.out / "host_check.json").write_text(json.dumps(summary, indent=1), "utf-8")
        lines = [f"MotionCheck Workbench host check: exit {code} ({n['pass']} pass, {n['fail']} fail, "
                 f"{n['unavailable']} unavailable); executed by: {self.a.executed_by}",
                 f"profile: {self.a.sandbox_profile or 'none (this host as it is)'}; transport: "
                 f"{getattr(self.app, 'mode', 'none') if self.app else 'none'}; {summary['utc']}"]
        lines += [f"{s['status'].upper():11s} {s['step']}: {s['detail'].get('summary', '')}" for s in self.steps]
        lines.append("leftover processes: " + ("not counted (this host does not let processes be listed)"
                                               if left is None else f"{len(left)} found and stopped"))
        (self.out / "host_check.txt").write_text("\n".join(lines) + "\n", "utf-8")
        print("\n".join(lines[:1]), flush=True)
        if not self.a.keep:
            subprocess.run(["chmod", "-R", "u+w", str(self.work)], capture_output=True)
            shutil.rmtree(self.work, ignore_errors=True)
        return code


def main(argv=None):
    ap = argparse.ArgumentParser(prog="host_check.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--python", required=True, help="the qualified interpreter the app uses")
    ap.add_argument("--out", default=None, help="folder for the summary, logs and captures (default: inside --work)")
    ap.add_argument("--work", default=None, help="parent of the temporary run folder; must not be inside a hidden "
                                                 "folder (default: the system temp folder if ordinary, else /tmp)")
    ap.add_argument("--sandbox-profile", default=None, help="run the app under sandbox-exec -f FILE (restrictions)")
    ap.add_argument("--transport", choices=("auto", "loopback", "unix", "stdio"), default="auto",
                    help="auto: 127.0.0.1, else a Unix socket, else stdin/stdout (each only after a clear refusal)")
    ap.add_argument("--browser", default="auto", help="auto, none, or a Chromium/Chrome executable")
    ap.add_argument("--executed-by", default="unspecified", help="who ran this (copied into the summary)")
    ap.add_argument("--keep", action="store_true", help="keep the temporary run folder")
    a = ap.parse_args(argv)
    if os.sep in a.python:
        a.python = os.path.abspath(a.python)
    if a.out:
        a.out = os.path.abspath(a.out)
    if not os.access(a.python, os.X_OK):
        print(f"host_check: --python {a.python} is not executable", file=sys.stderr)
        return 9
    if a.sandbox_profile:
        if not shutil.which("sandbox-exec"):
            print("host_check: sandbox-exec is not available on this host", file=sys.stderr)
            return 9
        a.sandbox_profile = str(Path(a.sandbox_profile).resolve())
    try:
        return Runner(a).run()
    except SystemExit as e:
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr)
            return 9
        raise
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return 9


if __name__ == "__main__":
    sys.exit(main())
