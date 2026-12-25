#!/usr/bin/env python3
"""Start a built Workbench the way a user does and run one real check through its API (standard library only).

    python3 tools/smoke_workbench.py WORKBENCH_ZIP_OR_FOLDER --python PATH [--out DIR]

The zip is unpacked into a temporary folder whose path has spaces, HOME is empty, and the launcher runs from another folder. Then, over
127.0.0.1: health, the example list, a working copy of the designer example, a check of revision A (FAIL) and, after the revised STEP is put in its
place, of revision B (PASS), the claim that each result is current, a refused write into a shipped example, and a refused write into a folder of
read_only_folders.txt. --out keeps the server's log and the answers. Exit 0 when every step is as expected.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path


def main(argv):
    args = argv[1:]
    opt = {}
    for k in ("--python", "--out"):
        if k in args:
            i = args.index(k)
            opt[k] = args[i + 1]
            del args[i:i + 2]
    if len(args) != 1 or "--python" not in opt:
        print(__doc__, file=sys.stderr)
        return 2
    base = Path(os.path.realpath(tempfile.gettempdir()))
    if any(p.startswith(".") for p in base.parts):
        base = Path("/private/tmp")                         # the application serves no hidden folders
    work = Path(tempfile.mkdtemp(prefix="mcsmoke-", dir=base))
    out = Path(opt["--out"]).resolve() if "--out" in opt else work / "out"
    out.mkdir(parents=True, exist_ok=True)
    rows, server = [], None

    def row(name, ok, got=""):
        rows.append(bool(ok))
        print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"   [{got}]" if got != "" else ""), flush=True)

    try:
        home, place = work / "home", work / "Motion Check Preview"
        (home / "neutral").mkdir(parents=True)
        place.mkdir()
        src = Path(args[0]).resolve()
        if src.is_file():
            with zipfile.ZipFile(src) as z:
                z.extractall(place)
                for i in z.infolist():
                    os.chmod(place / i.filename, (i.external_attr >> 16) & 0o777 or 0o644)
            top = next(place.iterdir())
        else:
            top = place / src.name
            shutil.copytree(src, top, ignore=shutil.ignore_patterns("node_modules", "__pycache__", ".DS_Store"))
        guarded = work / "released design"
        guarded.mkdir()
        app_home = home / ".motioncheck-workbench-preview"
        app_home.mkdir()
        (app_home / "read_only_folders.txt").write_text(f"{guarded} | the released design\nnot an absolute folder\n")
        env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(home), "TMPDIR": str(work) + "/", "OMP_NUM_THREADS": "1", "LANG": "en_US.UTF-8"}
        r = subprocess.run([str(top / "MotionCheck Workbench.command"), "--no-open", "--port", "0"], env=env, cwd=home / "neutral",
                           stdin=subprocess.DEVNULL, capture_output=True, text=True)
        row("without a Python the launcher stops with 3 and says what to do", r.returncode == 3 and "--python" in r.stderr, r.returncode)
        token = "smoke-" + os.urandom(8).hex()
        log = open(out / "server.log", "wb")
        server = subprocess.Popen([str(top / "MotionCheck Workbench.command"), "--python", os.path.abspath(opt["--python"]), "--no-open", "--port", "0",
                                   "--dev-token", token], env=env, cwd=home / "neutral", stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                  start_new_session=True)
        t0, port = time.time(), None
        while time.time() - t0 < 240 and server.poll() is None:
            m = re.search(r"http://127\.0\.0\.1:(\d+)/", (out / "server.log").read_text("utf-8", "replace"))
            if m:
                port = int(m[1])
                break
            time.sleep(0.3)
        row("the launcher starts the server on 127.0.0.1", port, f"{time.time() - t0:.0f} s" if port else "no address printed")
        if not port:
            print((out / "server.log").read_text("utf-8", "replace")[-2000:])
            return 1

        def call(path, body=None, tok=token):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=None if body is None else json.dumps(body).encode(),
                                         headers={"X-MC-Token": tok, "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=180) as a:
                    return a.status, json.loads(a.read() or b"null")
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"{}")

        st, h = call("/api/health")
        row("health: full mode", st == 200 and h.get("mode") == "full", h.get("version"))
        ro = h.get("read_only_folders") or {}
        row("read_only_folders.txt: one folder, and the wrong line is reported", ro.get("folders") == 1 and len(ro.get("problems") or []) == 1)
        row("another token is refused", call("/api/health", tok="x")[0] == 403)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=30) as a:
            page = a.read().decode()
        row("the page of the web client", "MotionCheck Workbench" in page and 'type="module"' in page)
        st, ex = call("/api/examples")
        ids = [e["id"] for e in (ex if isinstance(ex, list) else ex["examples"])]
        row("examples", {"designer", "cartridge", "enclosure", "sensor_pod", "field_logger", "quickstart"} == set(ids), ", ".join(ids))
        st, cp = call("/api/examples/copy", {"id": "designer"})
        project = Path((cp.get("files") or {}).get("project") or "/")
        row("a working copy of an example", st == 200 and project.is_file())

        def check(verdict):
            st, j = call("/api/jobs", {"kind": "project_check", "project": str(project)})
            t = time.time()
            while st == 200 and time.time() - t < 600:
                _s, g = call(f"/api/jobs/{j['id']}")
                if g.get("state") in ("done", "cancelled"):
                    res = (g.get("outputs") or {}).get("result")
                    _s, c = call("/api/claim", {"path": res, "project": str(project)})
                    row(f"a real check: {verdict}, current", g.get("verdict") == verdict and c.get("current") is True, f"{g.get('verdict')}, {time.time() - t:.0f} s")
                    return
                time.sleep(0.4)
            row(f"a real check: {verdict}", False, j)
        check("FAIL")
        shutil.copyfile(project.parent / "designer_revB.step", project.parent / "designer_revA.step")
        check("PASS")
        st, e = call("/api/jobs", {"kind": "project_check", "project": str(top / "app/examples/designer/designer.toml"),
                                   "out": str(top / "app/examples/designer/x.json")})
        row("a shipped example is not written into", st in (400, 403, 409) and not (top / "app/examples/designer/x.json").exists(), st)
        st, e = call("/api/preflight/destination", {"project": str(project), "out": str(guarded / "x.json")})
        row("a folder of read_only_folders.txt is refused", "the released design" in json.dumps(e) and os.listdir(guarded) == [], st)
        bad = [p for p in top.rglob("*") if p.name in ("__pycache__", ".DS_Store") or p.suffix == ".pyc"]
        row("nothing was written into the program's folder", not bad, len(bad))
        return 0 if all(rows) else 1
    finally:
        if server and server.poll() is None:
            os.killpg(server.pid, signal.SIGTERM)
            try:
                server.wait(15)
            except subprocess.TimeoutExpired:
                os.killpg(server.pid, signal.SIGKILL)
        shutil.rmtree(work, ignore_errors=True)
        print(f"smoke: {sum(rows)} of {len(rows)} steps ok")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
