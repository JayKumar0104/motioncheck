#!/usr/bin/env python3
"""Build both products twice and compare (standard library only).

    python3 tools/build_all.py OUT_DIR

OUT_DIR must not exist. Written: OUT_DIR/core.zip, OUT_DIR/workbench.zip, OUT_DIR/SHA256SUMS, OUT_DIR/BUILD.txt. Exit 1 when a build is refused, when
two builds of the same tree differ, when the core does not rebuild itself from its own zip to the same bytes, or when a file that both
products carry differs between them. The zlib of the Python that runs this decides the compressed bytes: compare zips made with the same
zlib, and build ids (they come from the files alone) otherwise.
"""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHARED = ("contents.py", "closest.py")            # core/mccore and workbench/app/workbench/server have the same text


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main(argv):
    if len(argv) != 2 or argv[1].startswith("-"):
        print(__doc__, file=sys.stderr)
        return 2
    out = Path(argv[1]).resolve()
    if out.exists():
        sys.exit(f"{out} exists")
    lines = []

    def say(s):
        print(s, flush=True)
        lines.append(s)

    def run(*a):
        r = subprocess.run([sys.executable, "-I", "-B", *map(str, a)], capture_output=True, text=True)
        for ln in (r.stdout + r.stderr).splitlines():
            if not ln.startswith("source "):
                say("  " + ln)
        if r.returncode:
            sys.exit(f"refused (exit {r.returncode}): {Path(a[0]).name}")

    for f in SHARED:
        if (ROOT / "core/mccore" / f).read_bytes() != (ROOT / "workbench/app/workbench/server" / f).read_bytes():
            sys.exit(f"{f} differs between core/mccore and workbench/app/workbench/server")
    run(ROOT / "tools/update_pins.py", "--check")
    with tempfile.TemporaryDirectory(prefix="mcbuild-") as tmp:
        t = Path(tmp)
        say("core")
        run(ROOT / "core/tools/build_release.py", t / "core1", "--zip")
        a = next((t / "core1").glob("*.zip"))
        with zipfile.ZipFile(a) as z:
            bad = z.testzip()
            z.extractall(t / "x")
        if bad:
            sys.exit(f"damaged member: {bad}")
        run(next((t / "x").iterdir()) / "tools/build_release.py", t / "core2", "--zip")
        b = next((t / "core2").glob("*.zip"))
        say("workbench")
        for n in "12":
            run(ROOT / "tools/build_workbench.py", t / f"wb{n}", "--zip")
        c, d = (next((t / f"wb{n}").glob("*.zip")) for n in "12")
        with zipfile.ZipFile(c) as z:
            if z.testzip():
                sys.exit("damaged member in the Workbench zip")
        for name, x, y in (("core: rebuilt from its own zip", a, b), ("workbench: built twice", c, d)):
            if x.read_bytes() != y.read_bytes():
                sys.exit(f"NOT REPRODUCIBLE: {name}: {sha(x)} and {sha(y)}")
            say(f"identical   {name}")
        out.mkdir(parents=True)
        shutil.copyfile(a, out / "core.zip")
        shutil.copyfile(c, out / "workbench.zip")
    sums = "".join(f"{sha(out / n)}  {n}\n" for n in ("core.zip", "workbench.zip"))
    (out / "SHA256SUMS").write_text(sums)
    say(sums.rstrip())
    (out / "BUILD.txt").write_text("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
