#!/usr/bin/env python3
"""Check and build the web client of the Workbench (Node 22 or newer with npm; Python standard library).

    python3 tools/web_build.py [--check | --update] [--once]

The sources are copied to a temporary folder, so node_modules never gets into the repository. There: npm ci from the committed
package-lock.json (this needs registry.npmjs.org, or an npm cache with every package: set npm_config_cache and npm_config_offline=true),
the type check, the unit tests, and two builds from two separate installations, which have to be identical (--once: one).
--check (default) compares the build with the committed workbench/app/workbench/web/dist and with the web part of
workbench/THIRD_PARTY_NOTICES.md; exit 1 when one differs. --update writes both.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "workbench/app/workbench/web"
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import web_notices  # noqa: E402


def hashes(d):
    return {p.relative_to(d).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(d.rglob("*")) if p.is_file()}


def main(argv):
    flags = set(argv[1:])
    if flags - {"--check", "--update", "--once"} or {"--check", "--update"} <= flags:
        print(__doc__, file=sys.stderr)
        return 2
    if not shutil.which("npm"):
        sys.exit("npm was not found: install Node.js 22 or newer")
    with tempfile.TemporaryDirectory(prefix="mcweb-") as tmp:
        tmp = Path(os.path.realpath(tmp))
        env = {**os.environ, "npm_config_update_notifier": "false", "npm_config_fund": "false", "npm_config_audit": "false", "CI": "1", "NO_COLOR": "1"}
        env.setdefault("npm_config_cache", str(tmp / "npm-cache"))

        def step(name, cwd, *cmd):
            r = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            tail = [ln for ln in r.stdout.splitlines() if ln.strip()]
            note = next((ln.strip() for ln in reversed(tail) if ln.strip().startswith("Tests ")), "")
            print(f"  {'ok  ' if r.returncode == 0 else 'FAIL'}  {name}  {note}", flush=True)
            if r.returncode:
                print("\n".join(tail[-40:]))
                sys.exit(1)

        dists = []
        for copy in ("a",) if "--once" in flags else ("a", "b"):
            d = tmp / copy
            shutil.copytree(WEB, d, ignore=shutil.ignore_patterns("dist", "node_modules", ".DS_Store"))
            step(f"npm ci ({copy})", d, "npm", "ci", "--no-audit", "--no-fund", "--ignore-scripts")
            if copy == "a":
                step("types", d, "npx", "--no-install", "tsc", "-b", "--pretty", "false")
                step("unit tests", d, "npx", "--no-install", "vitest", "run")
            step(f"build ({copy})", d, "npm", "run", "build")
            dists.append(hashes(d / "dist"))
        if len(dists) == 2:
            if dists[0] != dists[1]:
                sys.exit("NOT REPRODUCIBLE: two builds of the same sources differ")
            print("  ok    two builds are identical")
        notices = web_notices.text(tmp / "a", ROOT / "workbench")
        target = ROOT / "workbench" / "THIRD_PARTY_NOTICES.md"
        if "--update" in flags:
            shutil.rmtree(WEB / "dist", ignore_errors=True)
            shutil.copytree(tmp / "a" / "dist", WEB / "dist")
            target.write_text(notices, "utf-8")
            print(f"  written: dist ({len(dists[0])} files), {target.name}")
            return 0
        have = hashes(WEB / "dist")
        diff = sorted(k for k in have.keys() | dists[0].keys() if have.get(k) != dists[0].get(k))
        bad = bool(diff)
        print("  FAIL  the committed dist is not the build of these sources: " + ", ".join(diff[:6]) if diff else "  ok    the committed dist is the build of these sources")
        if not target.exists() or target.read_text("utf-8") != notices:
            print(f"  FAIL  workbench/{target.name} does not fit the packages: run with --update")
            bad = True
        else:
            print(f"  ok    workbench/{target.name} fits the packages")
        return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
