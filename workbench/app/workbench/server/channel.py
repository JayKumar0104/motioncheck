"""The job result channel (Phase 16, W3): how a check's result bytes reach the server, and whether that works here.

Phase 15 gave the checker `--out /dev/fd/N` for a pipe the server held. Reopening /dev/fd/N is a filesystem open, and
some hosts deny it (a sandbox profile observed on the reviewer's Mac: the checker exited 4, no result). The channel
no longer opens anything by path:

- The server creates a pipe and passes its write end to a Workbench-owned child wrapper as an INHERITED descriptor
  (subprocess pass_fds). The wrapper writes the result bytes to that descriptor number directly (os.write semantics:
  no path, no reopen). The server reads the pipe to its end, keeps exactly those bytes (one snapshot) and publishes
  them itself (jobs._publish: exclusive create, never through a link), as in Phase 15.
- In-process mode (the app's own pinned checker, `bin/motioncheck`): the wrapper runs the `motioncheck` package in its
  own process (runpy, the argv the checker would get, the same interpreter), and answers the checker's one
  `open(<--out>, "w")` of its result with a file object over a duplicate of the inherited descriptor. The checker's
  bytes are unchanged (same text layer, same encoding); no result file exists anywhere, so there is no window in which
  a file could be swapped before the server's read. The substituted `--out` names a file in a fresh private, empty
  folder; if anything bypassed the redirection and created it, the child exits 4 (no verdict).
- Subprocess mode (any other checker executable, e.g. a test double): the wrapper runs it with `--out` in a private
  0700 folder it created (never the project folder), reads that file once (O_NOFOLLOW, regular file only), writes the
  bytes to the inherited descriptor and removes the folder.

Probe (startup and before each job): the same wrapper, spawned the same way, in `probe` mode writes a nonce the server
chose to the inherited descriptor; the channel is qualified only if exactly that nonce arrives, the child exits 0 in
time, and the pinned checker package resolves inside this app tree. Without a qualified channel the server runs
viewer-only (app.py): job, compare, current-status and report-export surfaces refuse with 503 `viewer_only`.
`MOTIONCHECK_WB_CHANNEL_PROBE=fail` simulates an unavailable transport (the probe child sends nothing); the reason then
says it was simulated.

Phase 17: the pinned checker runs with one thread of the geometry kernel (`_one_kernel_thread`). The child takes nothing
from the environment of whoever started the server (-I: no PYTHONPATH, no user site-packages: a module found there could
stand in the place of the checker's or the kernel's), and what it loads from this app's folder it loads from the sources,
whose digest its run record keeps (checker.py): no cached bytecode (`_NO_CACHE` until `from_sources` has taken over) and no
native module. The server itself is started in the same way (bin/motioncheck-app, `server_main`). `survey(path)` looks at a
STEP file (contents.py) in such a child, too: the importer does not come back from every file, and a server that waits for a
child can answer meanwhile. So does `prove(result)`: the same check once more, with every answer of the kernel proven (prove.py).

The wrapper's command line (`_wrapper`; standard library only; before a check the kernel's thread pool is set, and nothing
else is imported before the checker):
    python -I -B -X pycache_prefix=... -c START APP run --fd N [--tmp RUN_DIR] [--in-process] -- CHECKER ARGS...
    python -I -B -X pycache_prefix=... -c START APP probe --fd N --nonce HEX
    python -I -B -X pycache_prefix=... -c START APP survey --fd N FILE
    python -I -B -X pycache_prefix=... -c START APP prove --fd N RESULT
"""
from __future__ import annotations

import os
import sys

METHOD = "inherited-descriptor"
SIMULATE_ENV = "MOTIONCHECK_WB_CHANNEL_PROBE"
PROBE_TIMEOUT_S = 60.0
_MAGIC = b"MCCHANNEL1 "
_NO_CACHE = "pycache_prefix=/dev/null/no-bytecode"             # a place where no bytecode is, and none can be put
_START = ("import sys; sys.path.insert(0, sys.argv.pop(1)); from workbench.server.channel import child_main; "
          "sys.exit(child_main())")


def from_sources(root):
    """From here on Python loads whatever is in the folder `root` from its source text, and the loader of a module keeps the
    SHA-256 of that text (`compiled`; checker.start compares it with the file). Everything else (the standard library, the
    geometry kernel) is loaded as ever, cached bytecode included: compiling all of it takes seconds."""
    import hashlib
    from importlib import machinery

    class Source(machinery.SourceFileLoader):
        compiled = None

        def path_stats(self, path):
            raise OSError("cached bytecode is not used")          # the documented way to say so: importlib compiles then

        def source_to_code(self, data, *args, **options):
            self.compiled = hashlib.sha256(data).hexdigest()
            return super().source_to_code(data, *args, **options)

    finder = machinery.FileFinder.path_hook((Source, machinery.SOURCE_SUFFIXES))
    root = os.path.realpath(root)

    def inside(path):
        if not (os.path.realpath(path) + os.sep).startswith(root + os.sep):
            raise ImportError("not in this folder", path=path)
        return finder(path)
    sys.path_hooks.insert(0, inside)
    sys.path_importer_cache.clear()
    if sys.pycache_prefix == _NO_CACHE.split("=")[1]:
        sys.pycache_prefix = None


def server_from_sources():
    """The server's own modules like a child's. Those that were loaded before `from_sources` could take over (this one, and
    its two packages) are dropped: whoever needs them loads them again."""
    from_sources(app_root())
    for name in [n for n in sys.modules if n.split(".")[0] == "workbench"]:
        del sys.modules[name]


def server_main():
    """What bin/motioncheck-app starts."""
    server_from_sources()
    from workbench.server.app import main
    return main()


# ------------------------------------------------------------------------------------------------ child side
def _write_all(fd, data):
    view = memoryview(data)
    while view:
        n = os.write(fd, view)
        view = view[n:]


def _child_probe(fd, nonce):
    if os.environ.get(SIMULATE_ENV) == "fail":
        os.close(fd)                                # simulated unavailable transport: nothing is sent
        return 0
    import importlib.util
    spec = importlib.util.find_spec("motioncheck")
    origin = os.path.realpath(spec.origin) if spec and spec.origin else ""
    _write_all(fd, _MAGIC + nonce.encode("ascii") + b" " + origin.encode("utf-8", "replace"))
    os.close(fd)
    return 0


def _swap_out(argv, path):
    out = list(argv)
    if "--out" not in out or out.index("--out") + 1 >= len(out):
        raise SystemExit("channel: the checker command has no --out")
    out[out.index("--out") + 1] = path
    return out


def _one_kernel_thread():
    """One thread for the geometry kernel in this process (Phase 17). The checker asks it for distances on all its threads
    (one per processor by default). On one hard input the pinned kernel then crashed now and then (6 of 60 runs, against
    none of 60 on one thread): it had written into memory that was already freed. No distance changes."""
    try:
        from OCP.OSD import OSD_ThreadPool
    except ImportError:
        return                                      # the checker says what is missing
    pool = OSD_ThreadPool.DefaultPool_s(1)
    if pool.NbThreads() != 1:
        pool.Init(1)


def _child_in_process(fd, argv, tmp=None):
    """Run the pinned checker in this process; its result goes to `fd` (never to a file)."""
    import builtins
    import io
    import runpy
    import tempfile
    private = tempfile.mkdtemp(prefix="mc-result-", dir=tmp)  # 0700, empty; only the checker's makedirs touches it
    target = os.path.join(private, "result.json")
    real_open = builtins.open
    state = {"opened": 0}

    def channel_open(file, mode="r", buffering=-1, encoding=None, errors=None, newline=None, closefd=True,
                     opener=None):
        if isinstance(file, (str, bytes, os.PathLike)) and any(c in mode for c in "wax+"):
            p = os.fsdecode(os.fspath(file))
            if os.path.abspath(p) == target:
                state["opened"] += 1
                if state["opened"] > 1:
                    raise PermissionError("the result channel accepts one result per run")
                return real_open(os.dup(fd), mode, buffering, encoding, errors, newline, True)
        return real_open(file, mode, buffering, encoding, errors, newline, closefd, opener)

    builtins.open = channel_open
    io.open = channel_open
    sys.argv = ["motioncheck"] + _swap_out(argv[1:], target)
    if argv[1:3] == ["project", "check"]:           # the other commands do not measure
        _one_kernel_thread()
    code = 0
    try:
        runpy.run_module("motioncheck", run_name="__main__", alter_sys=True)
    except SystemExit as e:
        c = e.code
        code = c if isinstance(c, int) else (0 if c is None else 1)
        if not isinstance(c, int) and c is not None:
            print(c, file=sys.stderr)
    finally:
        builtins.open = real_open
        io.open = real_open
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except (OSError, ValueError):
            pass
        os.close(fd)
    if os.path.lexists(target):
        print("channel: a result file was created outside the result channel; no result is accepted", file=sys.stderr)
        return 4
    try:
        os.rmdir(private)
    except OSError:
        print("channel: the private result folder was not empty; no result is accepted", file=sys.stderr)
        return 4
    return code


def _child_subprocess(fd, argv, tmp=None):
    """Run any checker executable with --out in a private folder; forward the file's bytes to `fd` once."""
    code = _forward(fd, argv, tmp)
    if code < 0:                                     # killed by a signal: end the same way, so the server sees it
        import signal
        if -code not in (signal.SIGKILL, signal.SIGSTOP):               # these two cannot be handled in the first place
            signal.signal(-code, signal.SIG_DFL)
        os.kill(os.getpid(), -code)
    return code


def _forward(fd, argv, tmp):
    import shutil
    import stat
    import subprocess
    import tempfile
    private = tempfile.mkdtemp(prefix="mc-result-", dir=tmp)
    target = os.path.join(private, "result.json")
    try:
        code = subprocess.call(_swap_out(argv, target), stdin=subprocess.DEVNULL)
        try:
            rfd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            rfd = None
        except OSError as e:                         # a link (ELOOP) or anything else unreadable: nothing forwarded
            print(f"channel: the checker's output could not be read safely ({e}); not forwarded", file=sys.stderr)
            return 4
        if rfd is not None:
            try:
                if not stat.S_ISREG(os.fstat(rfd).st_mode):
                    print("channel: the checker's output is not a regular file; not forwarded", file=sys.stderr)
                    return 4
                with os.fdopen(rfd, "rb") as fh:
                    rfd = None
                    data = fh.read()
            finally:
                if rfd is not None:
                    os.close(rfd)
            _write_all(fd, data)
        return code
    finally:
        os.close(fd)
        shutil.rmtree(private, ignore_errors=True)


def _child_prove(fd, path):
    import json
    _one_kernel_thread()                                                 # as in the run that it repeats
    try:
        from workbench.server import prove
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        with open(os.devnull, "w") as null:                          # the importer writes to the standard output
            os.dup2(null.fileno(), 1)
        out = prove.check(doc)
    except (Exception, SystemExit) as e:  # noqa: BLE001 - the server says it
        out = {"error": f"{type(e).__name__}: {e}"}
    _write_all(fd, json.dumps(out).encode())
    os.close(fd)
    return 0


def _child_survey(fd, path):
    import json
    try:
        from workbench.server import contents
        c = contents.look(path)
        out = {"contents": None if c is None else {k: getattr(c, k) for k in c.__slots__}}
    except Exception as e:  # noqa: BLE001 - the server says it
        out = {"error": f"{type(e).__name__}: {e}"}
    _write_all(fd, json.dumps(out).encode())
    os.close(fd)
    return 0


def child_main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="workbench.server.channel")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("probe")
    p.add_argument("--fd", type=int, required=True)
    p.add_argument("--nonce", required=True)
    r = sub.add_parser("run")
    r.add_argument("--fd", type=int, required=True)
    r.add_argument("--in-process", action="store_true")
    r.add_argument("--tmp", default=None, help="parent folder of the private result folder (the job's run folder)")
    r.add_argument("checker", nargs=argparse.REMAINDER)
    for name in ("survey", "prove"):
        s = sub.add_parser(name)
        s.add_argument("--fd", type=int, required=True)
        s.add_argument("file")
    a = ap.parse_args(argv)
    from_sources(app_root())
    if a.cmd == "probe":
        return _child_probe(a.fd, a.nonce)
    if a.cmd in ("survey", "prove"):
        return (_child_survey if a.cmd == "survey" else _child_prove)(a.fd, a.file)
    cmd = a.checker[1:] if a.checker[:1] == ["--"] else a.checker
    if not cmd:
        ap.error("run: no checker command")
    return _child_in_process(a.fd, cmd, a.tmp) if a.in_process else _child_subprocess(a.fd, cmd, a.tmp)


# ------------------------------------------------------------------------------------------------ server side
def app_root():
    from pathlib import Path
    return Path(__file__).resolve().parents[2]


def in_process_checker(argv0):
    """True when argv0 is this app tree's own pinned checker launcher (bin/motioncheck)."""
    try:
        return os.path.realpath(argv0) == os.path.realpath(app_root() / "bin" / "motioncheck")
    except (OSError, TypeError, ValueError):
        return False


def child_env(base=None):
    """The environment of a channel child: the checker launcher's own settings (bin/motioncheck), so in-process runs see
    what the launcher would set. The child itself does not look at PYTHONPATH (`_wrapper`); an executable it starts in the
    place of the checker finds this app there, and nothing else."""
    env = dict(os.environ if base is None else base)
    env["PYTHONPATH"] = str(app_root())
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["MOTIONCHECK_RUN_TWICE"] = "1"                   # a second run proves what this one measures: its log keeps the checker's words (words.py)
    tmp = env.get("TMPDIR") or "/tmp"
    env["MPLCONFIGDIR"] = os.path.join(tmp, "motioncheck-mpl")
    env["XDG_CACHE_HOME"] = os.path.join(tmp, "motioncheck-cache")
    return env


def _wrapper(python):
    """How each of these children begins (module docstring): isolated, and with this app's folder first on its path."""
    return [python, "-I", "-B", "-X", _NO_CACHE, "-c", _START, str(app_root())]


def child_argv(python, argv, fd, tmp=None):
    """The wrapper command for checker argv `argv` whose result goes to inherited descriptor `fd`."""
    head = [*_wrapper(python), "run", "--fd", str(fd)]
    if tmp:
        head += ["--tmp", str(tmp)]
    if in_process_checker(argv[0]):
        head.append("--in-process")
    return head + ["--"] + list(argv)


def survey(path, python=None):
    """contents.look(path) in a child. A file that crashes the importer is a damaged one, and only the child goes with it.
    Where no process can be started (then nothing is checked either: viewer-only) this process looks itself."""
    import json
    import signal
    import subprocess
    from . import contents
    rfd, wfd = os.pipe()
    try:
        proc = subprocess.Popen([*_wrapper(python or sys.executable), "survey", "--fd", str(wfd), str(path)],
                                cwd=str(app_root()), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, env=child_env(), pass_fds=(wfd,))
    except OSError:
        os.close(rfd)
        return contents.look(path)
    finally:
        os.close(wfd)
    with os.fdopen(rfd, "rb") as fh:
        data = fh.read()
    code = proc.wait()
    if code in (-signal.SIGKILL, -signal.SIGTERM):                          # somebody ended it: that says nothing about the file
        raise RuntimeError(f"the process that looked at it was ended by signal {-code}")
    if code < 0:
        return contents.Contents(damaged=[f"the importer crashes on it, signal {-code}"])
    try:
        out = json.loads(data)
    except ValueError:
        out = {"error": f"the process that looked at it ended with {code}"}
    if "error" in out:
        raise RuntimeError(out["error"])
    if out["contents"] is None:
        return None
    c = contents.Contents()
    for k, v in out["contents"].items():
        setattr(c, k, v)
    return c


def prove(data, python=None, started=None):
    """prove.check(result) in a child, for the bytes of a project result. RuntimeError when it gave no answer. `started` gets the
    child, which has a process group of its own like a check."""
    import json
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory(prefix="mcwb-") as d:
        path = os.path.join(d, "result.json")
        with open(path, "xb") as fh:
            fh.write(data)
        rfd, wfd = os.pipe()
        try:
            proc = subprocess.Popen([*_wrapper(python or sys.executable), "prove", "--fd", str(wfd), path], cwd=str(app_root()),
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=child_env(),
                                    start_new_session=True, pass_fds=(wfd,))
        except OSError as e:
            os.close(rfd)
            raise RuntimeError(f"no process could be started for it: {e}")
        finally:
            os.close(wfd)
        if started:
            started(proc)
        with os.fdopen(rfd, "rb") as fh:
            got = fh.read()
        code = proc.wait()
    try:
        out = json.loads(got)
    except ValueError:
        out = {"error": f"the process that looked at it ended with {code}"}
    if "error" in out:
        raise RuntimeError(out["error"])
    return out


def probe(python=None, timeout=PROBE_TIMEOUT_S):
    """Spawn the wrapper in probe mode exactly as a job is spawned. Returns {"qualified", "reason", ...}."""
    import secrets
    import subprocess
    import threading
    import time
    python = python or sys.executable
    nonce = secrets.token_hex(16)
    t0 = time.time()
    simulated = os.environ.get(SIMULATE_ENV) == "fail"
    out = {"qualified": False, "method": METHOD, "checked_at": t0, "python": python, "simulated": simulated,
           "reason": None, "seconds": None}
    try:
        rfd, wfd = os.pipe()
    except OSError as e:
        out["reason"] = f"no pipe could be created for the result channel: {e}"
        return out
    chunks = []
    try:
        try:
            proc = subprocess.Popen([*_wrapper(python), "probe", "--fd", str(wfd), "--nonce", nonce],
                                    cwd=str(app_root()), stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=child_env(),
                                    start_new_session=True, pass_fds=(wfd,))
        except OSError as e:
            out["reason"] = f"the result-channel child could not be started: {e}"
            return out
        finally:
            os.close(wfd)

        def drain():
            while True:
                try:
                    b = os.read(rfd, 65536)
                except OSError:
                    return
                if not b:
                    return
                chunks.append(b)
        th = threading.Thread(target=drain, daemon=True)
        th.start()
        try:
            text, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, 9)
            except OSError:
                pass
            proc.wait()
            proc.stdout.close()
            out["reason"] = f"the result-channel probe did not finish within {timeout:.0f} s"
            return out
        th.join(5)
        data = b"".join(chunks)
        out["seconds"] = round(time.time() - t0, 3)
        tail = (text or b"").decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
        if proc.returncode != 0:
            out["reason"] = f"the result-channel probe child exited {proc.returncode}: {tail[0][:300]}"
            return out
        if not data.startswith(_MAGIC + nonce.encode()):
            why = "no bytes" if not data else "unexpected bytes"
            out["reason"] = (f"the result-channel probe received {why} through the inherited descriptor"
                             + (f" (simulated unavailable transport: {SIMULATE_ENV}=fail)" if simulated else ""))
            return out
        origin = data[len(_MAGIC) + len(nonce) + 1:].decode("utf-8", "replace")
        root = os.path.realpath(str(app_root()))
        if not origin or not origin.startswith(root + os.sep):
            out["reason"] = (f"the pinned checker package does not resolve inside this app tree (found "
                             f"{origin or 'nothing'})")
            return out
        out["qualified"] = True
        return out
    finally:
        try:
            os.close(rfd)
        except OSError:
            pass


class ChannelState:
    """The server's view of its result channel: the last probe, and whether the app is viewer-only."""

    def __init__(self, python=None):
        import threading
        self.python = python or sys.executable
        self.lock = threading.Lock()
        self.last = None

    def probe(self):
        r = probe(self.python)
        with self.lock:
            self.last = r
        return r

    def status(self):
        """The last probe (probing once if there was none)."""
        with self.lock:
            last = self.last
        return last if last is not None else self.probe()

    def viewer_only_reason(self):
        s = self.status()
        return None if s.get("qualified") else (s.get("reason") or "the result channel is not qualified")

    def to_json(self):
        s = dict(self.status())
        return {"qualified": bool(s.get("qualified")), "method": s.get("method"), "checked_at": s.get("checked_at"),
                "reason": s.get("reason"), "simulated": bool(s.get("simulated")), "seconds": s.get("seconds")}


_default = None


def default():
    """The process-wide channel state (a server object without its own, e.g. an in-memory harness, uses this)."""
    global _default
    if _default is None:
        _default = ChannelState()
    return _default


def is_job_route(method, parts):
    """Every route that creates work in a child process (Phase 16 rc2, review rc1 W3): checker jobs of every kind
    (POST /api/jobs) and every module adapter's job routes (POST /api/modules/<name>/jobs, the ECAD scene and the
    Printability review of the open model, both of which create a module job). `parts`: the path after /api/."""
    if method != "POST" or not parts:
        return False
    if parts == ["jobs"]:
        return True
    if parts[0] == "modules" and len(parts) == 3 and parts[2] == "jobs":
        return True
    return parts[0] == "modules" and parts[1:] in (["ecad", "scene"], ["printability", "review_bundle"])


def is_status_route(method, parts):
    """Current-status and report-export routes (refused in viewer-only, rc1)."""
    return method == "POST" and (parts in (["claim"], ["stale"]) or parts == ["report", "bundle"])


VIEWER_ONLY_NOTE = ("Viewer-only: running checks, comparisons and module jobs, current-status claims and report export "
                    "are disabled because this Workbench has no qualified result channel here. Opening, inspecting and "
                    "measuring still work.")


def withheld_claim(claim, reason):
    """A claim as shown in viewer-only mode: never current, never credit, with the reason first."""
    c = dict(claim or {})
    c["current"] = False
    c["credit"] = c["comparison_owned"] = False
    c["status"] = "unavailable"
    c["reasons"] = [{"code": "viewer_only", "status": "unavailable",
                     "message": f"viewer-only mode: current status is not available ({reason})"}] + \
        list(c.get("reasons") or [])
    return c


if __name__ == "__main__":
    sys.exit(child_main())
