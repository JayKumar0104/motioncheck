"""Module adapter base (contract `motioncheck.workbench-module-review/1`, contracts/MODULE_ADAPTERS.md). Stdlib only.

The Workbench runs the three pinned v1 modules (AutoScan, ECAD, Printability) as they are, each in its own subprocess
with the CAD interpreter passed explicitly. This file holds what the three adapters share:

- configuration from explicit settings only (`MC_MODULES_ROOT`, `MOTIONCHECK_PYTHON`, `MOTIONCHECK_REPO`,
  `MC_MODULES_PIN`, `MOTIONCHECK_APP_HOME`, `MC_READONLY_ROOTS`); nothing is guessed from HOME;
- `source_digest(root)` and the pin check (a module whose recomputed digest differs from the pin is `unavailable`);
- `runtime_identity(python)` (executed once per interpreter, cached);
- `ModuleJobRunner`: one job at a time per module, `subprocess.Popen(start_new_session=True)`, SIGTERM then SIGKILL of
  the whole process group on cancel or timeout, exit code, timings and log tail; never shares state with the checker's
  JobRunner;
- owned run directories `<app home>/modules/<module>/<stamp>-<nonce>/` (unique for same-second submissions), `job.json`,
  the module's raw output and a signed run record (the Workbench's own `provenance.sign`, same key, same rules);
- review helpers: provenance of a result file read once, staleness of its inputs.

Adapters never compute engineering results, never fall back silently, never fabricate output and never write a
MotionCheck verdict: no review, job or job.json produced here has a `verdict` key (the run record's mandatory
`verdict` field from `provenance.sign` is always null for module jobs).
"""
from __future__ import annotations

import collections
import datetime as _dt
import hashlib
import json
import os
import secrets
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

try:                                   # installed as workbench/server/modules
    from .. import custody, provenance          # type: ignore[no-redef]
    from ..watch import UNTOLD, Watch, unseen           # type: ignore[no-redef]
except (ImportError, ValueError):      # lane tests: the MotionCheck repository is on sys.path
    from workbench.server import custody, provenance  # type: ignore[no-redef]
    from workbench.server.watch import UNTOLD, Watch, unseen  # type: ignore[no-redef]

REVIEW_SCHEMA = "motioncheck.workbench-module-review/1"
JOB_SCHEMA = "motioncheck.workbench-module-job/1"
MODULES = ("autoscan", "ecad", "printability")
TERMINAL = ("complete", "partial", "cancelled", "error", "unavailable")
ACTIVE = ("queued", "running")
MAX_RESULT_BYTES = 512 * 1024 * 1024
LOG_TAIL_BYTES = 6000

# the same file selection rules as staging/import_modules.py (the script that wrote the pin)
SKIP_DIRS = {"__pycache__", ".ruff_cache", ".pytest_cache", "node_modules", "evidence", "review", "qa", "scratch",
             ".venv", "venv"}
SKIP_SUFFIX = {".pyc", ".pyo", ".zip", ".gz", ".zst", ".tgz", ".tar"}


class ModuleError(ValueError):
    """A request the adapter refuses (the server maps it to 4xx)."""

    def __init__(self, message, code="module_error"):
        super().__init__(message)
        self.code = code


def utc_now():
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def write_json_atomic(path, obj):
    """Write `obj` and return the SHA-256 of exactly the bytes written (what a record of this file may vouch for)."""
    path = Path(path)
    data = json.dumps(obj, indent=1, allow_nan=False, default=str).encode("utf-8")
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return sha256_bytes(data)


# =============================================================================================
# configuration (explicit only)
# =============================================================================================

def _env_path(env, key):
    v = (env.get(key) or "").strip()
    return Path(v).expanduser().resolve() if v else None


@dataclass
class Config:
    modules_root: Path | None
    pin_file: Path | None
    python: Path | None
    repo: Path | None
    app_home: Path
    extra_read_only: list = field(default_factory=list)
    problems: list = field(default_factory=list)

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        problems = []
        root = _env_path(env, "MC_MODULES_ROOT")
        if root is None:
            problems.append("MC_MODULES_ROOT is not set: the module sources are configured explicitly, never found "
                            "by guessing")
        pin = _env_path(env, "MC_MODULES_PIN")
        if pin is None and root is not None:
            cand = root.parent.parent / "MODULES_PIN.sha256"      # staging/modules/baseline -> staging/MODULES_PIN
            pin = cand if cand.is_file() else None
        if pin is None:
            problems.append("no module pin file (set MC_MODULES_PIN, or keep MODULES_PIN.sha256 two levels above "
                            "MC_MODULES_ROOT)")
        # never resolve the interpreter's symlinks: a venv's python is a link whose target lacks the venv's packages
        pyv = (env.get("MOTIONCHECK_PYTHON") or "").strip()
        py = Path(os.path.abspath(os.path.expanduser(pyv))) if pyv else None
        if py is None:
            problems.append("MOTIONCHECK_PYTHON is not set: the CAD interpreter is passed explicitly")
        repo = _env_path(env, "MOTIONCHECK_REPO")
        if repo is None:
            here = Path(__file__).resolve()
            # installed as <repo>/workbench/server/modules/base.py: the repository this server runs from
            if here.parent.parent.name == "server" and here.parent.parent.parent.name == "workbench":
                repo = here.parents[3]
        if repo is None or not (repo / "motioncheck" / "step_loader.py").is_file():
            problems.append(f"the MotionCheck repository is not usable ({repo}); set MOTIONCHECK_REPO")
        app_home = _env_path(env, "MOTIONCHECK_APP_HOME")
        if app_home is None:
            app_home = Path(provenance._home()).resolve()        # the Workbench's own app home rule
        extra = [Path(p).expanduser().resolve() for p in (env.get("MC_READONLY_ROOTS") or "").split(os.pathsep)
                 if p.strip()]
        return cls(root, pin, py, repo, app_home, extra, problems)

    def module_root(self, name):
        return (self.modules_root / name) if self.modules_root else None


# =============================================================================================
# source digest and pin
# =============================================================================================

def source_files(root):
    """{relative path: sha256} of a module tree, selected exactly as staging/import_modules.py selected the pin."""
    root = Path(root)
    out, links = {}, []
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(x for x in dns if x not in SKIP_DIRS and not x.startswith("."))
        for fn in sorted(fns):
            fp = Path(dp) / fn
            if fn.startswith(".") or fp.suffix.lower() in SKIP_SUFFIX:
                continue
            rel = str(fp.relative_to(root))
            if fp.is_symlink():
                links.append(rel)
                continue
            out[rel] = sha256_file(fp)
    return out, links


def digest_of(files):
    """SHA-256 of the sorted manifest lines `<sha256>  <relative path>\\n` (the pin file's line format)."""
    blob = "".join(f"{files[r]}  {r}\n" for r in sorted(files)).encode("utf-8")
    return sha256_bytes(blob)


def source_digest(root):
    files, _links = source_files(root)
    return digest_of(files)


def pinned_files(pin_file, name):
    files = {}
    for line in Path(pin_file).read_text("utf-8").splitlines():
        if not line.strip():
            continue
        h, rel = line.split("  ", 1)
        if rel.startswith(name + "/"):
            files[rel[len(name) + 1:]] = h
    return files


def verify_module(cfg, name):
    """Recompute the module's source digest now and compare it with the pin. Never cached: run before every job."""
    out = {"name": name, "available": False, "reason": None, "root": None, "pin_file": None,
           "pinned_source_sha256": None, "actual_source_sha256": None, "changed": [], "missing": [], "added": []}
    if cfg.problems:
        out["reason"] = "; ".join(cfg.problems)
        if cfg.modules_root is None or cfg.pin_file is None:
            return out
    root = cfg.module_root(name)
    out["root"] = str(root)
    out["pin_file"] = str(cfg.pin_file)
    if not root.is_dir():
        out["reason"] = f"module source {root} does not exist"
        return out
    try:
        pin = pinned_files(cfg.pin_file, name)
    except (OSError, ValueError) as e:
        out["reason"] = f"the pin file cannot be read: {e}"
        return out
    if not pin:
        out["reason"] = f"the pin file lists no {name} files"
        return out
    live, links = source_files(root)
    out["pinned_source_sha256"] = digest_of(pin)
    out["actual_source_sha256"] = digest_of(live)
    out["changed"] = sorted(r for r in pin if r in live and live[r] != pin[r])[:20]
    out["missing"] = sorted(r for r in pin if r not in live)[:20]
    out["added"] = sorted(r for r in live if r not in pin)[:20]
    if links:
        out["reason"] = f"symlinks in the module tree are refused: {', '.join(links[:5])}"
        return out
    if out["pinned_source_sha256"] != out["actual_source_sha256"]:
        parts = [f"{k} {', '.join(out[k][:5])}" for k in ("changed", "missing", "added") if out[k]]
        out["reason"] = ("module source differs from the pin (pinned " + out["pinned_source_sha256"][:16] +
                         ", actual " + out["actual_source_sha256"][:16] + "): " + "; ".join(parts))
        return out
    if cfg.problems:                      # digest fine, but the interpreter or the repository is not configured
        return out
    if not (cfg.python and os.path.isfile(cfg.python) and os.access(cfg.python, os.X_OK)):
        out["reason"] = f"the CAD interpreter {cfg.python} is not an executable file"
        return out
    out["available"] = True
    return out


# =============================================================================================
# runtime identity (executed once per interpreter, cached)
# =============================================================================================

_RUNTIME_PROBE = r"""
import importlib.metadata as md, importlib.util as iu, json, platform, sys
pk = {}
for n in ("build123d", "cadquery-ocp-novtk", "cadquery-ocp", "numpy", "scipy", "trimesh"):
    try:
        pk[n] = md.version(n)
    except md.PackageNotFoundError:
        pk[n] = None
print(json.dumps({"python": sys.executable, "version": platform.python_version(), "implementation":
                  platform.python_implementation(), "platform": platform.platform(), "machine": platform.machine(),
                  "packages": pk, "ocp_importable": iu.find_spec("OCP") is not None}))
"""
_RUNTIME_CACHE = {}
_RUNTIME_LOCK = threading.Lock()


def runtime_identity(python):
    """Interpreter path, version and key package versions of the CAD interpreter (one short subprocess, cached)."""
    key = str(python)
    with _RUNTIME_LOCK:
        if key in _RUNTIME_CACHE:
            return _RUNTIME_CACHE[key]
        try:
            st = os.stat(python)
            p = subprocess.run([key, "-B", "-I", "-c", _RUNTIME_PROBE], capture_output=True, text=True, timeout=60,
                               env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1"},
                               stdin=subprocess.DEVNULL)
            if p.returncode != 0:
                ident = {"python": key, "error": f"exit {p.returncode}: {p.stderr.strip()[-400:]}"}
            else:
                ident = json.loads(p.stdout.strip().splitlines()[-1])
                ident["python"] = key                     # the configured path (sys.executable may resolve links)
                ident["python_resolved"] = os.path.realpath(key)
                ident["mtime"] = st.st_mtime
        except (OSError, subprocess.SubprocessError, ValueError, IndexError) as e:
            ident = {"python": key, "error": f"{type(e).__name__}: {e}"}
        _RUNTIME_CACHE[key] = ident
        return ident


# =============================================================================================
# module spec and plans
# =============================================================================================

@dataclass
class ModuleSpec:
    name: str
    adapter_version: str
    root: Path
    source_sha256: str | None
    python: Path | None


@dataclass
class JobPlan:
    """What `build_job` returns: the contract's (argv, cwd, env, outputs, timeout_s) plus the recorded inputs."""
    argv: list
    cwd: str
    env: dict
    outputs: dict
    timeout_s: float
    inputs: list = field(default_factory=list)          # [{role, path, sha256, units?}] hashed at submission
    project: str | None = None
    action: str = "run"
    stdout_to: str | None = None                        # capture stdout into this output file (module CLIs that print)
    stop_grace_s: float = 5.0                           # SIGTERM -> SIGKILL grace
    meta: dict = field(default_factory=dict)

    def __iter__(self):                                  # (argv, cwd, env, outputs, timeout_s) unpacking
        return iter((self.argv, self.cwd, self.env, self.outputs, self.timeout_s))


def base_env(cfg, run_dir, extra=None):
    """A small explicit environment: nothing from the server's environment except PATH and HOME."""
    tmp = Path(run_dir) / "tmp"
    tmp.mkdir(exist_ok=True)
    env = {"PATH": os.environ.get("PATH") or "/usr/bin:/bin:/usr/sbin:/sbin",
           "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": str(tmp) + "/", "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8",
           "MOTIONCHECK_APP_HOME": str(cfg.app_home), "OPENBLAS_NUM_THREADS": "1"}
    if os.environ.get("HOME"):
        env["HOME"] = os.environ["HOME"]
    env.update(extra or {})
    return env


def input_record(role, path, units=None):
    p = Path(path).expanduser().resolve()
    rec = {"role": role, "path": str(p), "sha256": sha256_file(p) if p.is_file() else None}
    if units is not None:
        rec["units"] = units
    return rec


def require_file(path, what):
    if not isinstance(path, str) or not path.strip():
        raise ModuleError(f"{what} must be a non-empty path string", "bad_request")
    p = Path(path).expanduser()
    if not p.is_absolute():
        raise ModuleError(f"{what} must be an absolute path: {path}", "bad_request")
    if not p.is_file():
        raise ModuleError(f"{what} does not exist: {path}", "not_found")
    return str(p.resolve())


def number(v, what, lo=0.0, hi=1e9, allow_none=True):
    if v is None and allow_none:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not (lo < float(v) <= hi):
        raise ModuleError(f"{what} must be a number in ({lo}, {hi}]", "bad_request")
    return float(v)


# =============================================================================================
# run directories and jobs
# =============================================================================================

def make_run_dir(app_home, module):
    parent = Path(app_home) / "modules" / module
    parent.mkdir(parents=True, exist_ok=True)
    for _ in range(64):
        stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        d = parent / f"{stamp}-{secrets.token_hex(4)}"
        try:
            d.mkdir()                                     # exclusive: two same-second submissions never share it
            return d
        except FileExistsError:
            continue
    raise ModuleError("could not create a unique run directory", "internal")


class Job:
    def __init__(self, module, request, run_dir, action="run"):
        self.id = f"mj-{secrets.token_hex(8)}"
        self.module = module
        self.action = action
        self.request = request
        self.run_dir = Path(run_dir)
        self.status = "queued"
        self.reason = None
        self.plan: JobPlan | None = None
        self.submitted_at = utc_now()
        self.started_at = None
        self.finished_at = None
        self.started_mono = None
        self.exit_code = None
        self.signal = None
        self.pid = None
        self.pgid = None
        self.cancel_requested = False
        self.timed_out = False
        self.killed = False
        self.orphans_killed = 0                 # None: not known (processes could not be enumerated on this host)
        self.orphans_unknown = False
        self.log_tail = ""
        self.raw = None                         # the module's raw result: the bytes read once after it ended (finish)
        self.watch = Watch()                    # Phase 17: what the kernel says about the inputs while the module runs
        self.moved = None                       # one sentence when an input did not stay the same file meanwhile
        self.beyond = None                      # one sentence when an input holds something no reader mentions (unseen)
        self.source = None                      # verify_module() at submission / start
        self.runtime = None
        self.result = None                      # {path, sha256, record}
        self.review = None                      # normalized review (dict) when the job produced a result
        self.extra = {}
        self.done = threading.Event()

    @property
    def job_json(self):
        return self.run_dir / "job.json"

    def to_dict(self, with_review=True):
        p = self.plan
        d = {"schema": JOB_SCHEMA, "job_id": self.id, "module": self.module, "action": self.action,
             "status": self.status, "reason": self.reason, "run_dir": str(self.run_dir),
             "request": self.request, "submitted_at": self.submitted_at, "started_at": self.started_at,
             "finished_at": self.finished_at, "exit_code": self.exit_code, "signal": self.signal,
             "pid": self.pid, "cancel_requested": self.cancel_requested, "timed_out": self.timed_out,
             "killed_process_group": self.killed, "orphans_killed": self.orphans_killed,
             "orphans_unknown": self.orphans_unknown,
             "argv": p.argv if p else None, "cwd": p.cwd if p else None,
             "timeout_s": p.timeout_s if p else None, "inputs": p.inputs if p else [],
             "project": p.project if p else None,
             "outputs": {k: v for k, v in (p.outputs.items() if p else [])},
             "source": self.source, "runtime": self.runtime, "result": self.result,
             "held": self.held(),
             "log_tail": self.log_tail, "extra": self.extra}
        if with_review:
            d["review"] = self.review
        return d

    def held(self):
        """Did every input stay one file with one content while the module ran, and if that is not known, why."""
        why = self.moved or self.watch.why or self.beyond
        return {"unchanged": why is None, "why": why}

    def save(self):
        try:
            return write_json_atomic(self.job_json, self.to_dict(with_review=False))
        except OSError:
            return None

    def seal(self):
        """Final save of job.json, then its signed run record, of exactly the bytes written here (Phase 17: never of a
        later read of the path). A later edit reads `altered`."""
        sha = self.save()
        if sha is None:
            return
        try:
            provenance.sign(self.job_json, job_id=self.id, argv=self.plan.argv if self.plan else [], verdict=None,
                            project=self.plan.project if self.plan else None, result_sha256=sha, held=self.held())
        except OSError:
            pass


def _tail(path, n=LOG_TAIL_BYTES):
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - n))
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _signal_group(pgid, sig):
    try:
        os.killpg(pgid, sig)
        return True
    except (ProcessLookupError, PermissionError):
        return False


class ModuleJobRunner:
    """One worker thread per module: jobs run one at a time, in submission order."""

    POLL_S = 0.05

    def __init__(self, adapter, cfg):
        self.adapter = adapter
        self.cfg = cfg
        self.queue = collections.deque()
        self.jobs = {}
        self.current = None
        self.lock = threading.Condition()
        self.closed = False
        self.thread = threading.Thread(target=self._loop, name=f"module-jobs-{adapter.name}", daemon=True)
        self.thread.start()

    # -------------------------------------------------------------------------------- public
    def submit(self, job):
        with self.lock:
            if self.closed:
                raise ModuleError("the module job runner is shut down", "unavailable")
            self.jobs[job.id] = job
            if job.status in TERMINAL:                # refused before queueing (unavailable)
                job.done.set()
                job.save()
                return job
            self.queue.append(job)
            job.save()
            self.lock.notify_all()
        return job

    def cancel(self, job):
        with self.lock:
            if job.status in TERMINAL:
                return job
            job.cancel_requested = True
            if job.status == "queued":
                try:
                    self.queue.remove(job)
                except ValueError:
                    pass
                job.status = "cancelled"
                job.reason = "cancelled before it started: the module never ran, no result exists"
                job.finished_at = utc_now()
                job.save()
                job.done.set()
            self.lock.notify_all()
        return job

    def shutdown(self, wait_s=30):
        with self.lock:
            self.closed = True
            for j in list(self.queue):
                j.cancel_requested = True
                j.status = "cancelled"
                j.reason = "the Workbench stopped before this job started"
                j.finished_at = utc_now()
                j.save()
                j.done.set()
            self.queue.clear()
            cur = self.current
            if cur is not None:
                cur.cancel_requested = True
            self.lock.notify_all()
        if cur is not None:
            cur.done.wait(wait_s)
        self.thread.join(wait_s)

    # -------------------------------------------------------------------------------- worker
    def _loop(self):
        while True:
            with self.lock:
                while not self.queue and not self.closed:
                    self.lock.wait()
                if self.closed and not self.queue:
                    return
                job = self.queue.popleft()
                self.current = job
            try:
                self._run(job)
            except Exception as e:  # noqa: BLE001 - an adapter failure is an error job, never a success
                job.status = "error"
                job.reason = f"adapter error: {type(e).__name__}: {e}"
                job.finished_at = job.finished_at or utc_now()
                job.save()
            finally:
                job.watch.close()                       # every descriptor is given back, however the run ends
                with self.lock:
                    self.current = None
                job.done.set()

    def _run(self, job):
        src = self.adapter.verify(self.cfg)                  # before every job, not only at submission
        job.source = _source_brief(src)
        if not src["available"]:
            job.status = "unavailable"
            job.reason = src["reason"]
            job.finished_at = utc_now()
            job.save()
            return
        plan = job.plan
        out_log = job.run_dir / "stdout.log"
        err_log = job.run_dir / "stderr.log"
        stdout_path = Path(plan.stdout_to) if plan.stdout_to else out_log
        # Phase 17: the engines open a STEP file more than once, like the checker: AutoScan and ECAD to load it and to
        # hash it, Printability through the Workbench's geometry service, which does the same
        job.watch = Watch(i["path"] for i in plan.inputs).open()
        with self.lock:
            if job.cancel_requested:                  # cancelled between dequeue and start
                job.status = "cancelled"
                job.reason = "cancelled before it started: the module never ran, no result exists"
                job.finished_at = utc_now()
                job.save()
                return
            job.status = "running"
            job.started_at = utc_now()
            job.started_mono = time.monotonic()
            fo = open(stdout_path, "wb")
            fe = open(err_log, "wb")
            try:
                proc = subprocess.Popen(plan.argv, cwd=plan.cwd, env=plan.env, stdin=subprocess.DEVNULL, stdout=fo,
                                        stderr=fe, start_new_session=True, close_fds=True)
            except OSError as e:
                fo.close()
                fe.close()
                job.status = "error"
                job.reason = f"could not start the module: {e}"
                job.finished_at = utc_now()
                job.save()
                return
            job.pid = proc.pid
            job.pgid = proc.pid                       # start_new_session: the child leads its own group
            job.save()
        try:
            self._supervise(job, proc)
        finally:
            fo.close()
            fe.close()
        job.finished_at = utc_now()
        job.log_tail = _tail(err_log) or _tail(out_log)
        job.beyond = unseen(i["path"] for i in plan.inputs if i["path"].lower().endswith((".step", ".stp")))
        job.moved = _moved(job)
        self.adapter.finish(job, self.cfg)
        job.seal()                                    # the run's job.json gets its own signed record
        _cleanup_tmp(job.run_dir)

    def _supervise(self, job, proc):
        plan = job.plan
        deadline = job.started_mono + plan.timeout_s
        stop_sent_at = None
        killed = False
        while True:
            exited = _exited_without_reaping(proc.pid)
            job.watch.look()
            if exited:
                break
            now = time.monotonic()
            if stop_sent_at is None and (job.cancel_requested or now >= deadline):
                if not job.cancel_requested:
                    job.timed_out = True
                try:
                    self.adapter.request_stop(job)        # the module's own stop mechanism first (cancel file)
                except Exception:  # noqa: BLE001
                    pass
                _signal_group(job.pgid, signal.SIGTERM)
                stop_sent_at = now
            elif stop_sent_at is not None and not killed and now - stop_sent_at >= plan.stop_grace_s:
                _signal_group(job.pgid, signal.SIGKILL)
                job.killed = killed = True
            job.watch.wait(self.POLL_S)
        # the leader has exited but is not reaped yet, so its pid (= the group id) cannot be reused: anything left
        # in its process group is an orphan of this job and is killed before the leader is reaped
        n = _count_group(job.pgid)
        left = None if n is None else n - 1               # minus the leader's own zombie; None: cannot enumerate
        # Phase 15 rc3 (review rc2 W-B): the group is ALWAYS signalled, whether or not processes can be enumerated (the
        # leader is a zombie member, so the group id is still this job's alone); the count is only informational
        _signal_group(job.pgid, signal.SIGKILL)
        if left is None:
            job.orphans_unknown, job.orphans_killed = True, None          # signalled, but nobody could count them
        elif left > 0:
            job.orphans_killed = left
        if left is None or left > 0:
            t0 = time.monotonic()
            while (_count_group(job.pgid) or 0) > 1 and time.monotonic() - t0 < 5:
                time.sleep(0.02)
        rc = proc.wait()
        if rc < 0:
            job.signal = -rc
            job.exit_code = None
        else:
            job.exit_code = rc


def _moved(job):
    """None, or which inputs were not one file with one content from before the run until now: by digest, then, as the
    last look, by what the kernel has reported in between (watch.py)."""
    snap = custody.Snapshot()
    out = {i["path"]: "its content is another" for i in job.plan.inputs if snap.digest(i["path"]) != i.get("sha256")}
    for f, what in job.watch.changes().items():
        out.setdefault(f, what)
    if list(out.values()) == [UNTOLD]:
        return f"{UNTOLD}: run it again"
    return ("input files changed while the module ran (" + "; ".join(
        f"{os.path.basename(f)}: {what}" for f, what in out.items()) + "): run it again") if out else None


def _exited_without_reaping(pid):
    try:
        r = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    except ChildProcessError:
        return True
    return r is not None and r.si_pid == pid


def _count_group(pgid):
    """Number of processes in a process group (ps; informational, used for the orphan count only), or None when
    processes cannot be enumerated (ps missing or denied): cleanup never depends on it."""
    try:
        p = subprocess.run(["ps", "-A", "-o", "pgid="], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0 or not p.stdout.strip():
        return None
    return sum(1 for x in p.stdout.split() if x.strip() == str(pgid))


def _cleanup_tmp(run_dir):
    import shutil
    shutil.rmtree(Path(run_dir) / "tmp", ignore_errors=True)


def _source_brief(src):
    return {k: src.get(k) for k in ("available", "reason", "root", "pinned_source_sha256", "actual_source_sha256")}


# =============================================================================================
# results: read once, provenance, staleness
# =============================================================================================

def result_doc(outputs, job=None):
    """The module's raw result as parsed JSON, or None: from the bytes finish() read once after the process ended, or,
    without a job, from the file."""
    data = job.raw if job is not None else None
    if job is None and outputs.get("result"):
        data = custody.Snapshot().read(custody.absolute(outputs["result"]), MAX_RESULT_BYTES)
    try:
        return json.loads(data.decode("utf-8")) if data else None
    except ValueError:
        return None


def read_result_once(path):
    """(bytes, sha256, parsed JSON) of one read of a result file, size-capped."""
    f = custody.Snapshot().file(custody.absolute(path), True, MAX_RESULT_BYTES)
    if f.state == "too_large":
        raise ModuleError(f"result file too large ({f.size} bytes)", "too_large")
    if f.state != "file":
        raise ModuleError(f"no such result file: {path}", "not_found")
    try:
        doc = json.loads(f.data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise ModuleError(f"not a JSON result: {e}", "bad_result") from None
    if not isinstance(doc, dict):
        raise ModuleError("not a JSON object", "bad_result")
    return f.data, f.sha256, doc


def provenance_of(path, sha_now, data=None):
    """origin run | imported | altered for the exact bytes read (never an exception). Phase 17: `data` (the bytes whose
    digest is `sha_now`) are judged against the run record read once; without `data` the file is read here and must
    still have that digest. rc3 read file and record twice each and could join halves of two versions."""
    name = custody.absolute(path)
    snap = custody.Snapshot()
    try:
        if data is not None:
            snap.adopt(name, data)
        f = snap.file(name, True, MAX_RESULT_BYTES)
        chk = (provenance.check_bytes(name, f.data, snap) if f.data is not None and f.sha256 == sha_now else
               {"status": "altered", "why": "the file is not the bytes that were read (it changed while reading)"})
        rec = chk.get("record") or json.loads((snap.read(str(provenance.record_path(name))) or b"null").decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        chk, rec = {"status": "altered", "why": f"run record unreadable: {type(e).__name__}"}, None
    origin, why = chk.get("status"), chk.get("why")
    if origin == "run" and rec.get("verdict") is not None:
        origin, why = "altered", "a module run record never carries a verdict"
    return {"origin": origin, "why": why, "result_sha256": sha_now,
            "record": ({k: rec.get(k) for k in ("schema", "job_id", "finished_at", "nonce", "argv", "project",
                                                 "result", "result_sha256")} if isinstance(rec, dict) else None)}


def job_of_result(path):
    """The signed job.json beside an owned result (None when absent or not verifiable)."""
    jp = Path(path).parent / "job.json"
    if not jp.is_file():
        return None, "no job.json beside the result"
    try:
        data, sha, doc = read_result_once(jp)
    except ModuleError as e:
        return None, str(e)
    pv = provenance_of(jp, sha, data)
    if pv["origin"] != "run":
        return None, f"job.json is {pv['origin']}: {pv['why']}"
    return doc, None


def staleness(inputs, job=None):
    """Input hashes now vs recorded. stale null when nothing was recorded, and (Phase 17) for a run of this Workbench
    (`job`, its record) that does not say that its inputs stayed the same files while the module read them."""
    recs = [i for i in inputs or [] if isinstance(i, dict) and i.get("path") and i.get("sha256")]
    if not recs:
        return {"stale": None, "reasons": ["no input hashes recorded: freshness unknown"], "checked": []}
    reasons, checked, snap = [], [], custody.Snapshot()
    for i in recs:
        p = Path(i["path"])
        now = snap.digest(custody.absolute(p))
        checked.append({"path": str(p), "role": i.get("role"), "recorded": i["sha256"], "now": now})
        if now is None:
            reasons.append(f"{i.get('role')} {p} no longer exists")
        elif now != i["sha256"]:
            reasons.append(f"{i.get('role')} {p.name} changed since the run (sha256 {i['sha256'][:12]} -> "
                           f"{now[:12]})")
    held = (job.get("held") or {}) if job else {"unchanged": True}
    if not reasons and held.get("unchanged") is not True:
        return {"stale": None, "checked": checked, "reasons": [
            "freshness unknown: whether the inputs stayed the same while the module ran is not known (" +
            (held.get("why") or "an earlier Workbench ran it") + "): run it again"]}
    return {"stale": bool(reasons), "reasons": reasons, "checked": checked}


def merge_inputs(*lists):
    seen, out = set(), []
    for lst in lists:
        for i in lst or []:
            if not isinstance(i, dict) or not i.get("path"):
                continue
            k = (str(Path(i["path"]).resolve()) if os.path.isabs(str(i["path"])) else str(i["path"]))
            if k in seen:
                continue
            seen.add(k)
            out.append(dict(i, path=k))
    return out


def contains_key(obj, key):
    """True when `key` appears as a dict key anywhere in obj (used to keep `verdict` out of everything we emit)."""
    if isinstance(obj, dict):
        return key in obj or any(contains_key(v, key) for v in obj.values())
    if isinstance(obj, list):
        return any(contains_key(v, key) for v in obj)
    return False


# =============================================================================================
# adapter base class
# =============================================================================================

class ModuleAdapter:
    name = "module"
    default_action = "run"
    adapter_version = "0"
    authority = "advisory"
    default_timeout_s = 1800.0

    def verify(self, cfg):
        """The pin check (recomputed now): a module whose source digest differs from the pin is unavailable."""
        return verify_module(cfg, self.name)

    def spec(self, cfg):
        src = self.verify(cfg)
        return ModuleSpec(self.name, self.adapter_version, cfg.module_root(self.name),
                          src.get("actual_source_sha256") if src.get("available") else None, cfg.python)

    def build_job(self, request, run_dir, cfg) -> JobPlan:   # pragma: no cover - abstract
        raise NotImplementedError

    def request_stop(self, job):
        """The module's own stop mechanism, before SIGTERM (default: none)."""

    def classify(self, exit_code, outputs, started_at, job=None):  # pragma: no cover - abstract
        raise NotImplementedError

    def normalize(self, raw_doc, ctx):  # pragma: no cover - abstract
        raise NotImplementedError

    def detect(self, doc):
        """True when doc is this module's raw output."""
        return False

    # ------------------------------------------------------------------------ shared finish
    def finish(self, job, cfg):
        """After the process: classify, sign the raw result, normalize. Never invents a result. Phase 17: the raw result
        is read once; its classification, its run record and its review are all of those bytes (rc3 signed whatever the
        path held at a later read)."""
        plan = job.plan
        started = job.started_at
        res = plan.outputs.get("result")
        job.raw = custody.Snapshot().read(custody.absolute(res), MAX_RESULT_BYTES) if res else None
        c = self.classify(job.exit_code, plan.outputs, started, job)
        job.status, job.reason = c["status"], c.get("reason")
        if job.moved:                              # evidence for neither version: no record, no review
            if job.status == "complete":
                job.status, job.reason = "error", job.moved
            job.result, job.raw = ({"path": str(res), "error": job.moved} if job.raw else None), None
        if job.raw:
            data, sha = job.raw, sha256_bytes(job.raw)
            try:
                rp = provenance.sign(res, job_id=job.id, argv=plan.argv, verdict=None, project=plan.project,
                                     result_sha256=sha, held=job.held())
                job.result = {"path": str(res), "sha256": sha, "record": rp}
            except OSError as e:
                job.result = {"path": str(res), "error": f"could not sign: {e}"}
            if self.produces_review(job):
                try:
                    job.save()            # the review reads job.json for the job context
                    doc = json.loads(data.decode("utf-8"))
                    if not isinstance(doc, dict):
                        raise ModuleError("not a JSON object", "bad_result")
                    ctx = self.context_for(res, sha, doc, job=job, data=data)
                    job.review = self.normalize(doc, ctx)
                    write_json_atomic(job.run_dir / "review.json", job.review)
                except Exception as e:  # noqa: BLE001 - a normalization failure is reported, never hidden
                    job.extra["review_error"] = f"{type(e).__name__}: {e}"
        job.raw = None
        for k, v in plan.outputs.items():
            if k != "result" and v and Path(v).is_file() and k not in ("cancel_file",):
                job.extra.setdefault("output_sha256", {})[k] = sha256_file(v)

    def produces_review(self, job):
        return True

    def context_for(self, path, sha, doc, job=None, data=None):
        pv = provenance_of(path, sha, data)
        jd, jwhy = (job.to_dict(with_review=False), None) if job is not None else job_of_result(path)
        if job is None and pv["origin"] == "run" and jd is None:
            pv = dict(pv, origin="altered", why=f"owned result without a verifiable job record: {jwhy}")
        if job is None and pv["origin"] == "run" and jd is not None:
            # Phase 14 lead (audit): the result's run record and the job beside it must be one run, in the directory
            # that run wrote: a copied run directory, or a result moved into another run's directory, is a copy
            rec = pv.get("record") or {}
            rd = jd.get("run_dir")
            if rec.get("job_id") != jd.get("job_id"):
                pv = dict(pv, origin="imported", why="the result's run record names another job than the job.json "
                                                      "beside it (a result copied into another run's directory)")
                jd = None
            elif not rd or Path(rd).resolve() != Path(path).resolve().parent:
                pv = dict(pv, origin="imported", why="the run that wrote this result recorded another directory "
                                                      "(a copy of a run directory): shown as recorded")
                jd = None
        return {"path": str(Path(path).resolve()), "sha256": sha, "provenance": pv, "job": jd,
                "adapter": self}

    def review_header(self, ctx, status, exit_code):
        jd = ctx.get("job") or {}
        src = (jd.get("source") or {})
        return {"schema": REVIEW_SCHEMA,
                "module": {"name": self.name, "adapter_version": self.adapter_version, "module_version": None,
                           "source_sha256": src.get("actual_source_sha256")},
                "authority": self.authority, "status": status, "exit_code": exit_code,
                "started_at": jd.get("started_at"), "finished_at": jd.get("finished_at"),
                "job_id": jd.get("job_id"), "run_dir": jd.get("run_dir"),
                "inputs": [], "runtime": jd.get("runtime"),
                "profile": {"name": None, "thresholds": []},
                "coverage": {"checked": None, "unresolved": None, "skipped": None, "notes": []},
                "groups": [], "findings": [], "proposals": [],
                "stale": {"stale": None, "reasons": []},
                "provenance": ctx["provenance"],
                "raw": {"path": ctx["path"], "sha256": ctx["sha256"]}}
