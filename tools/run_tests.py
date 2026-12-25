#!/usr/bin/env python3
"""Run the Python tests, one module per process, side by side (the runner itself needs only the standard library).

    python3 tools/run_tests.py SUITE [--python PATH] [--jobs N] [--out DIR] [--list] [MODULE ...]

SUITE  tools      tests of the scripts in tools/ and of the installers; no CAD packages needed
       core       core/tests, in a release that is built from the copy (some tests need its manifest)
       checker    workbench/app/tests: the checker behind the Workbench
       workbench  workbench/app/workbench/tests: the application's server
       modules    workbench/app/workbench/tests_modules: AutoScan, ECAD and Printability through the application (one process)
       ecad, autoscan, printability     the modules' own tests (one process each)
MODULE names test modules (test_stackcalc, for example); without any the whole suite runs.
--python  the Python with the packages of requirements-lock.txt; default MOTIONCHECK_PYTHON, then MCCORE_PYTHON, then the installers' ones
--jobs    modules at a time (default 2). --out keeps the logs there (it must not exist); else a temporary folder, removed when all is well.

The sources are copied into a temporary folder first, and HOME, TMPDIR and the application's folder are temporary, too: nothing in the
repository or in your home is written. A skipped test is counted apart and printed with its reason: it is not a passed one.
Exit 0 every module passed (skips are listed), 1 a module failed or gave no result, 2 usage or no Python.
"""
from __future__ import annotations

import concurrent.futures as cf
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODS = "workbench/modules/baseline"
SUITES = {"tools": "tools/tests", "core": "core/tests", "checker": "workbench/app/tests", "workbench": "workbench/app/workbench/tests",
          "modules": "workbench/app/workbench/tests_modules", "ecad": f"{MODS}/ecad/tests", "autoscan": f"{MODS}/autoscan/tests",
          "printability": f"{MODS}/printability/tests"}
TOGETHER = {"modules", "ecad", "autoscan", "printability"}
# these start servers, mount disk images or watch for changes all over the volume: alone, after the others
ALONE = {"test_phase17_watch"}
SKIP = shutil.ignore_patterns("node_modules", "__pycache__", ".DS_Store", ".git", ".venv", "venv")


def find_python(given):
    home = Path.home()
    for p in (given, os.environ.get("MOTIONCHECK_PYTHON"), os.environ.get("MCCORE_PYTHON"),
              home / ".motioncheck-workbench-preview/venv/bin/python", home / ".motioncheck-core/venv/bin/python"):
        if p and os.access(p, os.X_OK):
            r = subprocess.run([str(p), "-I", "-B", "-c", "import importlib.util as u, sys; sys.exit(not (u.find_spec('build123d') and u.find_spec('OCP')))"])
            if r.returncode == 0:
                return os.path.abspath(p)
            if p == given:
                sys.exit(f"{p} has no build123d and OCP")
    print("no Python with build123d and OCP: run core/install.sh or workbench/install.sh, or give --python", file=sys.stderr)
    sys.exit(2)


def base_temp():
    """A temporary folder without a hidden part in its path: the application refuses to serve hidden folders."""
    d = Path(os.path.realpath(tempfile.gettempdir()))
    return d if not any(x.startswith(".") for x in d.parts) else Path("/private/tmp")


def run_one(suite, names, py, work, tree, out):
    label = names[0] if suite not in TOGETHER else suite
    box = work / label
    (box / "home").mkdir(parents=True)
    (box / "tmp").mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "MOTIONCHECK_", "MCCORE_", "MC_"))}
    env.update(HOME=str(box / "home"), TMPDIR=str(box / "tmp") + "/", PYTHONDONTWRITEBYTECODE="1", MPLCONFIGDIR=str(box / "tmp" / "mpl"),
               OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MOTIONCHECK_PYTHON=py or "", MCCORE_PYTHON=py or "")
    if suite == "tools":
        cwd, argv = tree, [sys.executable, "-B", "-m", "unittest", "-v", *(f"tools.tests.{n}" for n in names)]
        env["TEST_CAD_PYTHON"] = py or ""
    elif suite == "core":
        if os.access("/usr/bin/python3", os.X_OK):
            env["MCCORE_WRONG_PYTHON"] = "/usr/bin/python3"          # for the test that another Python is refused
        cwd, argv = next(tree.glob("built/motioncheck-core-*")), [py, "-B", "-m", "unittest", "discover", "-v", "-s", "tests", "-p", f"{names[0]}.py"]
    elif suite in ("checker", "workbench"):
        env["MOTIONCHECK_APP_HOME"] = str(box / "home" / "app")
        pkg = "tests" if suite == "checker" else "workbench.tests"
        cwd, argv = tree / "workbench" / "app", ["bin/py", "-m", "unittest", "-v", f"{pkg}.{names[0]}"]
    elif suite == "modules":
        env["MC_TEST_SCRATCH"] = str(box)
        extra = [] if names == ["*"] else ["-v", *names]
        if extra:
            env["PYTHONPATH"] = str(tree / SUITES[suite])
        cwd, argv = tree / "workbench" / "app", ["sh", "workbench/tests_modules/run_tests.sh", *extra]
    else:
        cwd = tree / MODS / suite
        if suite == "autoscan":
            argv = ["sh", "tests/run_tests.sh"]
        elif suite == "ecad":
            argv = ["bin/py", "-m", "unittest", "discover", "-v", "-s", "tests", "-t", "."]
        else:
            argv = [py, "-B", "-m", "unittest", "discover", "-v", "-s", "tests"]
    t = time.time()
    log = out / f"{label}.log"
    with open(log, "wb") as fh:
        rc = subprocess.run(argv, cwd=cwd, env=env, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
    text = log.read_text("utf-8", "replace")
    m = re.search(r"^Ran (\d+) tests? in", text, re.M)
    skips = re.findall(r"skipped (['\"])(.*)\1\s*$", text, re.M)
    n = int(m[1]) if m else 0
    good = rc == 0 and m is not None and (n > 0 or skips)
    return {"label": label, "rc": rc, "ran": n, "skips": [s[1] for s in skips], "ok": good, "seconds": time.time() - t,
            "why": [x for x in re.findall(r"^(?:ERROR|FAIL): .*$", text, re.M)][:8]}


def main(argv):
    args, opt, flags = [], {"--python": None, "--jobs": "2", "--out": None}, set()
    it = iter(argv[1:])
    for a in it:
        if a in opt:
            opt[a] = next(it, None)
        elif a == "--list":
            flags.add(a)
        elif a.startswith("-"):
            args = []
            break
        else:
            args.append(a)
    if not args or args[0] not in SUITES:
        print(__doc__, file=sys.stderr)
        return 2
    suite, wanted = args[0], [a.removesuffix(".py") for a in args[1:]]
    names = sorted(p.stem for p in (ROOT / SUITES[suite]).glob("test_*.py"))
    unknown = [w for w in wanted if w not in names]
    if unknown:
        print(f"no such module in {suite}: {', '.join(unknown)}", file=sys.stderr)
        return 2
    chosen = wanted or names
    if "--list" in flags:
        print("\n".join(chosen))
        return 0
    if suite in ("workbench", "modules"):                 # with a stale pin the application refuses every module job
        r = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "tools/update_pins.py"), "--check"], capture_output=True, text=True)
        if r.returncode:
            print(r.stdout + r.stderr + "run tools/update_pins.py first", file=sys.stderr)
            return 1
    py = None if suite == "tools" else find_python(opt["--python"])
    if suite == "tools" and (opt["--python"] or os.environ.get("MOTIONCHECK_PYTHON")):
        py = opt["--python"] or os.environ["MOTIONCHECK_PYTHON"]
    if opt["--out"] and os.path.exists(opt["--out"]):
        print(f"{opt['--out']} exists", file=sys.stderr)
        return 2
    work = Path(tempfile.mkdtemp(prefix="mctests-", dir=base_temp()))
    out = Path(opt["--out"]).resolve() if opt["--out"] else work / "logs"
    out.mkdir(parents=True)
    tree = work / "tree"
    print(f"{suite}: {len(chosen)} modules" + (f", Python {py}" if py else ""), flush=True)
    try:
        if suite == "tools":
            shutil.copytree(ROOT, tree, ignore=SKIP)
        else:
            top = "core" if suite == "core" else "workbench"
            shutil.copytree(ROOT / top, tree / top, ignore=SKIP)
            if suite == "core":
                r = subprocess.run([sys.executable, "-I", "-B", str(tree / "core/tools/build_release.py"), str(tree / "built")], capture_output=True, text=True)
                if r.returncode:
                    print(r.stdout + r.stderr)
                    return 1
            if suite == "workbench":                      # one test compares the files that the two products share
                shutil.copytree(ROOT / "core" / "mccore", tree / "core" / "mccore", ignore=SKIP)
        groups = [["*"] if not wanted else chosen] if suite in TOGETHER else [[n] for n in chosen]
        first = [g for g in groups if g[0] not in ALONE]
        results = []

        def show(r):
            results.append(r)
            skipped = f", {len(r['skips'])} skipped" if r["skips"] else ""
            print(f"  {'ok  ' if r['ok'] else 'FAIL'}  {r['label']}: {r['ran']} tests{skipped}, {r['seconds']:.0f} s" + ("" if r["ok"] else f", exit {r['rc']}"), flush=True)
            for w in r["why"]:
                print("        " + w)
        with cf.ThreadPoolExecutor(max(1, int(opt["--jobs"]))) as ex:
            for f in cf.as_completed([ex.submit(run_one, suite, g, py, work, tree, out) for g in first]):
                show(f.result())
        for g in groups:
            if g[0] in ALONE:
                show(run_one(suite, g, py, work, tree, out))
        ran, skips = sum(r["ran"] for r in results), [s for r in results for s in r["skips"]]
        bad = [r["label"] for r in results if not r["ok"]]
        print(f"{suite}: {ran} tests ran in {len(results)} processes, {len(skips)} of them skipped, {len(bad)} process(es) failed" + (": " + ", ".join(bad) if bad else ""))
        for s in sorted(set(skips)):
            print(f"  skipped {skips.count(s)}: {s[:200]}")
        if bad and not opt["--out"]:
            keep = base_temp() / f"mctests-logs-{os.getpid()}"
            shutil.copytree(out, keep)
            print(f"logs: {keep}")
        return 1 if bad else 0
    finally:
        for dp, dns, _f in os.walk(work):
            for d in dns:
                p = Path(dp) / d
                if not p.is_symlink():
                    os.chmod(p, 0o700)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
