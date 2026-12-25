"""Shared setup for the backend adapter tests (not a test module).

Run with run_tests.sh beside this file (it sets the isolated HOME, app home and temporary folder that are checked below).

Real module runs are cached for the whole process (one scan of rev A serves several tests). Process-control tests
use a fake slow child (allowed: no engineering output is mocked).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent          # Phase 14 integration: workbench/tests_modules
OUT = HERE                                      # fixtures live in tests_modules/fixtures


def _need(key):
    v = os.environ.get(key)
    if not v:
        raise SystemExit(f"tests need {key} (explicit configuration; see run_tests.sh)")
    return v


MODULES_ROOT = Path(_need("MC_MODULES_ROOT"))
CAD_PY = _need("MOTIONCHECK_PYTHON")
REPO = Path(os.environ.get("MOTIONCHECK_REPO") or HERE.parents[1])
os.environ.setdefault("MOTIONCHECK_REPO", str(REPO))
APP_HOME = Path(_need("MOTIONCHECK_APP_HOME")).resolve()
SCRATCH = Path(_need("MC_TEST_SCRATCH")).resolve()     # explicit isolation root (never inside the source tree)
if SCRATCH not in APP_HOME.parents:
    raise SystemExit(f"MOTIONCHECK_APP_HOME must be inside {SCRATCH} (isolation), not {APP_HOME}")
if SCRATCH not in Path(os.environ.get("HOME", "/")).resolve().parents:
    raise SystemExit(f"HOME must be inside {SCRATCH} (isolation)")
WORK = APP_HOME / "work"                    # per-test scratch files (copies, drafts, tampered inputs)
WORK.mkdir(parents=True, exist_ok=True)

for p in (str(REPO),):
    if p not in sys.path:
        sys.path.insert(0, p)
sys.dont_write_bytecode = True

from workbench.server.modules import api, base  # noqa: E402


def _stop_on_signal(signum, _frame):
    """SIGTERM/SIGHUP (e.g. mc-validate cancelling the run) skips atexit: stop the module jobs first. Module processes
    run in their own sessions, so a signal to the test's process group does not reach them by itself."""
    try:
        api.shutdown()
    finally:
        os._exit(128 + signum)


import signal as _signal  # noqa: E402

for _s in (_signal.SIGTERM, _signal.SIGHUP):
    _signal.signal(_s, _stop_on_signal)

FIELD_LOGGER = REPO / "examples" / "phase13" / "field_logger"
REV_A = str(FIELD_LOGGER / "field_logger_revA.step")
REV_B = str(FIELD_LOGGER / "field_logger_revB.step")
FIXTURES = OUT / "fixtures"
PIN_STEP = str(FIXTURES / "pin_in_bore_rotated.step")
VARIANTS_STEP = str(FIXTURES / "variants.step")
BOX_3MF = str(FIXTURES / "box_item_transform.3mf")
ECAD = MODULES_ROOT / "ecad"
PRINT = MODULES_ROOT / "printability"
AUTOSCAN = MODULES_ROOT / "autoscan"

_CACHE = {}
_LOCK = threading.Lock()


def reg():
    return api.registry()


def cached(key, fn):
    with _LOCK:
        if key not in _CACHE:
            _CACHE[key] = fn()
        return _CACHE[key]


def run_job(name, request, timeout_s=1800):
    j = api.submit(name, request)
    return api.wait(j["job_id"], timeout_s)


def scan(files, key=None, timeout_s=1800, **kw):
    req = {"files": files if isinstance(files, list) else [files], **kw}
    if key is None:
        return run_job("autoscan", req, timeout_s)
    return cached(("autoscan", key), lambda: run_job("autoscan", req, timeout_s))


def ecad_check(project, key=None, timeout_s=3600, **kw):
    req = {"action": "check", "project": str(project), **kw}
    if key is None:
        return run_job("ecad", req, timeout_s)
    return cached(("ecad", key), lambda: run_job("ecad", req, timeout_s))


def load(path):
    with open(path, "rb") as fh:
        return json.loads(fh.read().decode("utf-8"))


def pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # a zombie still answers kill(0): look at its state
    st = _ps("-o", "stat=", "-p", str(pid))
    return True if st is None else bool(st.strip()) and not st.strip().startswith("Z")


def _ps(*args):
    """ps output, or None where this host does not let processes be listed (Phase 17, W6: a census that could not be
    taken is never reported as "none found")."""
    try:
        p = subprocess.run(["ps", *args], capture_output=True, text=True)
    except OSError:
        return None
    return p.stdout if p.returncode == 0 or p.stdout.strip() else (None if p.stderr.strip() else "")


def group_members(pgid):
    listed = _ps("-A", "-o", "pid=,pgid=,stat=")
    if listed is None:                       # no listing: the kernel still says whether the group has a process left
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return []
        except PermissionError:
            pass
        return ["at least one (not listed on this host)"]
    out = []
    for line in listed.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1] == str(pgid) and not parts[2].startswith("Z"):
            out.append(int(parts[0]))
    return out


def processes_mentioning(text):
    """Command lines that contain `text`, or None where processes cannot be listed: then nothing is known."""
    listed = _ps("-A", "-o", "pid=,command=")
    if listed is None:
        return None
    me = os.getpid()
    return [line.strip() for line in listed.splitlines()
            if text in line and int(line.split()[0]) != me and "ps -A" not in line]


def find(rv, **kw):
    out = []
    for f in rv["findings"]:
        if all((f.get(k) == v) if not callable(v) else v(f.get(k)) for k, v in kw.items()):
            out.append(f)
    return out


def solids_of(f):
    return set(f["where"]["solids"])
