"""Runtime qualification (Release.md C2): one validated platform, pinned packages, pinned native artifacts, a numerical
preflight, and no child processes. A runtime that does not qualify is refused with exit 5 before any CAD work."""
from __future__ import annotations

import builtins
import hashlib
import importlib.metadata as md
import json
import os
import platform
import sys
from pathlib import Path

from . import bootstrap
from .errors import RuntimeRefused

HERE = Path(__file__).resolve().parent
PIN_FILE = HERE / "RUNTIME_PIN.json"

QUALIFIED = {
    "system": "Darwin",
    "machine": "arm64",
    "implementation": "cpython",
    "python_minor": [3, 13],
    "packages": {"build123d": "0.13.0", "cadquery-ocp-novtk": "8.0.1.1.0", "numpy": "2.5.5"},
    "ocp_version": "8.0.1.1",
    # a second OCP provider (cadquery-ocp next to cadquery-ocp-novtk) is refused (rc6 Assurance A3)
    "forbidden_packages": ["cadquery-ocp", "OCP"],
}


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def native_files(dist_name):
    """Native files (.so/.dylib) installed by a distribution, from its RECORD."""
    try:
        d = md.distribution(dist_name)
    except md.PackageNotFoundError:
        return []
    out = []
    for f in d.files or []:
        s = str(f)
        if s.endswith((".so", ".dylib")):
            out.append(Path(d.locate_file(f)).resolve())
    return sorted(out)


def observe():
    """What this interpreter is (no judgement)."""
    pk = {}
    for n in set(QUALIFIED["packages"]) | set(QUALIFIED["forbidden_packages"]):
        try:
            pk[n] = md.version(n)
        except md.PackageNotFoundError:
            pk[n] = None
    return {"system": platform.system(), "machine": platform.machine(),
            "implementation": sys.implementation.name, "python": platform.python_version(),
            "executable": sys.executable, "packages": pk}


LOCK_FILE = HERE.parent / "requirements-lock.txt"


def lock_pins():
    """{normalized name: version} of every `name==version` in requirements-lock.txt (hashes and comments ignored), or
    None when the lock is missing or unreadable. Phase 15: the whole locked set must be installed at its versions."""
    import re
    try:
        text = bootstrap.text(LOCK_FILE)
    except OSError:
        return None
    pins = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*==\s*([^\s;\\]+)", line)
        if m:
            pins[re.sub(r"[-_.]+", "-", m.group(1)).lower()] = m.group(2)
    return pins or None


def missing_or_other(pins):
    """[(name, wanted, installed or None)] for every locked package that is absent or at another version."""
    bad = []
    for n, v in sorted(pins.items()):
        try:
            got = md.version(n)
        except md.PackageNotFoundError:
            got = None
        if got != v:
            bad.append((n, v, got))
    return bad


def load_pin():
    try:
        return json.loads(bootstrap.text(PIN_FILE))
    except (OSError, ValueError):
        return None


def qualify(*, check_native=True):
    """Return the runtime record, or raise RuntimeRefused naming every reason."""
    ob = observe()
    why = []
    q = QUALIFIED
    if ob["system"] != q["system"] or ob["machine"] != q["machine"]:
        why.append(f"platform {ob['system']} {ob['machine']} is not the validated {q['system']} {q['machine']}")
    if ob["implementation"] != q["implementation"] or list(sys.version_info[:2]) != q["python_minor"]:
        why.append(f"interpreter {ob['implementation']} {ob['python']} is not the validated CPython "
                   f"{q['python_minor'][0]}.{q['python_minor'][1]}")
    for n, v in q["packages"].items():
        if ob["packages"].get(n) != v:
            why.append(f"{n} {ob['packages'].get(n) or 'missing'} is not the validated {v}")
    for n in q["forbidden_packages"]:
        if ob["packages"].get(n):
            why.append(f"a second OCP provider is installed ({n} {ob['packages'][n]}); exactly one is allowed")
    # Phase 15: a missing or substituted dependency of the locked set is a runtime refusal (5), never a later
    # internal error (4) when the checker first imports it
    pins = lock_pins()
    if pins is None:
        why.append("requirements-lock.txt is missing or unreadable: the dependency set cannot be verified")
    else:
        bad = missing_or_other(pins)
        for n, v, got in bad[:6]:
            why.append(f"locked dependency {n}=={v} is {'not installed' if got is None else 'installed as ' + got}")
        if len(bad) > 6:
            why.append(f"... and {len(bad) - 6} more locked dependencies missing or at other versions "
                       "(install requirements-lock.txt into a new environment)")
    native = {}
    if not why:
        try:
            import OCP  # noqa: F401 - the kernel must import from the pinned distribution
            ver = getattr(OCP, "__version__", None)
            if ver != q["ocp_version"]:
                why.append(f"OCP reports {ver}, not the validated {q['ocp_version']}")
            ocp_dir = Path(OCP.__file__).resolve().parent
            mine = [p for p in native_files("cadquery-ocp-novtk")]
            if not any(str(p).startswith(str(ocp_dir)) for p in mine):
                why.append("the imported OCP module is not the one cadquery-ocp-novtk installed")
        except Exception as e:  # noqa: BLE001
            why.append(f"OCP cannot be imported: {type(e).__name__}: {e}")
    if not why and check_native:
        pin = load_pin()
        if pin is None:
            why.append("RUNTIME_PIN.json is missing or unreadable: native artifacts cannot be verified")
        else:
            for dist, files in pin.get("native", {}).items():
                got = {str(p.name): _sha(p) for p in native_files(dist)}
                for name, h in files.items():
                    native[f"{dist}:{name}"] = got.get(name)
                    if got.get(name) != h:
                        why.append(f"native artifact {dist}:{name} differs from the pinned build "
                                   f"({(got.get(name) or 'missing')[:12]} != {h[:12]})")
                extra = sorted(set(got) - set(files))
                if extra:
                    why.append(f"unpinned native artifacts in {dist}: {', '.join(extra[:5])}")
    if why:
        raise RuntimeRefused("unqualified runtime: " + "; ".join(why), reasons=why, observed=ob)
    return {**ob, "native": native, "kernel_threads": one_kernel_thread(), "qualified": True}


def one_kernel_thread():
    """Give the kernel's thread pool one thread for this process, before anything is measured (Phase 17). The checker asks
    the kernel for distances on all its threads (one per processor by default). On one hard input the pinned kernel then
    crashed now and then, in the checker's phase and in the core's: 6 of 60 runs, against none of 60 on one thread. And which
    of several equally near points it named depended on the thread that finished first. No distance changes."""
    from OCP.OSD import OSD_ThreadPool
    pool = OSD_ThreadPool.DefaultPool_s(1)
    if pool.NbThreads() != 1:                    # something used the pool before
        pool.Init(1)
    if pool.NbThreads() != 1:
        raise RuntimeRefused(f"the kernel's thread pool cannot be set to one thread (it has {pool.NbThreads()})")
    return pool.NbThreads()


def loaded_native():
    """Native extension modules loaded in this process, with hashes (recorded in every result)."""
    out = {}
    for name, m in list(sys.modules.items()):
        f = getattr(m, "__file__", None) or ""
        if f.endswith((".so", ".dylib")):
            try:
                out[name] = {"file": os.path.basename(f), "sha256": _sha(f)}
            except OSError:
                out[name] = {"file": os.path.basename(f), "sha256": None}
    return dict(sorted(out.items()))


def check_loaded(pin):
    """Every loaded OCP/numpy native module must be a pinned artifact (no stray provider loaded at runtime)."""
    allowed = {h for files in (pin or {}).get("native", {}).values() for h in files.values()}
    bad = []
    for name, rec in loaded_native().items():
        top = name.split(".")[0]
        if top in ("OCP", "numpy") and rec["sha256"] not in allowed:
            bad.append(f"{name} ({rec['file']})")
    if bad:
        raise RuntimeRefused("loaded native modules are not the pinned artifacts: " + ", ".join(bad[:5]),
                             reasons=bad)


def numerical_preflight():
    """Known exact answers through the same kernel calls the checker uses, far from and near the origin."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.GProp import GProp_GProps
    from OCP.BRepGProp import BRepGProp
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    checks = []

    def dist(a, b):
        d = BRepExtrema_DistShapeShape(a, b)
        d.Perform()
        if not d.IsDone():
            raise RuntimeRefused("numerical preflight: a distance query failed")
        return d.Value()

    for off in ((0, 0, 0), (1500.0, -1500.0, 750.0), (-0.123456, 333.3, -1999.5)):
        x, y, z = off
        a = BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), 2.0, 3.0, 3.0).Shape()
        for gap in (0.5, 0.505, 0.006):
            b = BRepPrimAPI_MakeBox(gp_Pnt(x + 2.0 + gap, y, z), 2.0, 3.0, 3.0).Shape()
            got = dist(a, b)
            checks.append(("box_gap", off, gap, got, abs(got - gap)))
        c1 = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z), gp_Dir(0, 0, 1)), 1.5, 4.0).Shape()
        c2 = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x + 3.6, y, z), gp_Dir(0, 0, 1)), 1.5, 4.0).Shape()
        got = dist(c1, c2)
        checks.append(("cylinder_gap", off, 0.6, got, abs(got - 0.6)))
        o = BRepPrimAPI_MakeBox(gp_Pnt(x + 1.5, y, z), 2.0, 3.0, 3.0).Shape()
        com = BRepAlgoAPI_Common(a, o)
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(com.Shape(), props)
        checks.append(("overlap_volume", off, 4.5, props.Mass(), abs(props.Mass() - 4.5)))
    worst = max(c[4] for c in checks)
    if worst > 1e-7:
        bad = [c for c in checks if c[4] > 1e-7]
        raise RuntimeRefused(f"numerical preflight failed: {len(bad)} known answers off by up to {worst:.3g} mm",
                             reasons=[str(c) for c in bad])
    return {"checks": len(checks), "max_abs_error_mm": worst, "tolerance_mm": 1e-7}


class NativeStdoutToStderr:
    """Context manager (QA F4): the STEP reader's native diagnostics go to stderr, never into the report on stdout."""

    def __enter__(self):
        import os
        import sys
        sys.stdout.flush()
        self._saved = os.dup(1)
        os.dup2(2, 1)
        return self

    def __exit__(self, *exc):
        import os
        import sys
        try:
            sys.stdout.flush()
            import ctypes
            ctypes.CDLL(None).fflush(None)      # the native reader's buffered C stdio output goes to stderr too
        except Exception:  # noqa: BLE001
            pass
        os.dup2(self._saved, 1)
        os.close(self._saved)
        return False


class NoChildren:
    """Context manager: no subprocess or exec of any kind while a core run is active (C2: all children pinned; the
    first cut has none). Python-level entry points are disabled; any attempt raises RuntimeRefused."""
    NAMES = [("subprocess", "Popen"), ("os", "system"), ("os", "popen"), ("os", "posix_spawn"),
             ("os", "posix_spawnp"), ("os", "fork"), ("os", "forkpty"), ("os", "execv"), ("os", "execve"),
             ("os", "execvp"), ("os", "execvpe"), ("os", "spawnv"), ("os", "spawnve")]

    def __enter__(self):
        import subprocess  # noqa: F401
        self.saved = []
        for mod, attr in self.NAMES:
            m = sys.modules.get(mod) or builtins.__import__(mod)
            if hasattr(m, attr):
                self.saved.append((m, attr, getattr(m, attr)))
                setattr(m, attr, self._refuse(f"{mod}.{attr}"))
        return self

    @staticmethod
    def _refuse(name):
        def f(*a, **k):
            raise RuntimeRefused(f"{name}: child processes are not allowed in a core run (C2)")
        return f

    def __exit__(self, *exc):
        for m, attr, v in self.saved:
            setattr(m, attr, v)
        return False


def write_pin(path=PIN_FILE):
    """Build step: record the native artifacts of the qualified environment this build was tested on."""
    pin = {"schema": "motioncheck.core.runtime-pin/1", "qualified": QUALIFIED,
           "native": {d: {p.name: _sha(p) for p in native_files(d)} for d in ("cadquery-ocp-novtk", "numpy")}}
    Path(path).write_text(json.dumps(pin, indent=1, sort_keys=True) + "\n")
    return pin
