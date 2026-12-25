#!/usr/bin/env python3
"""The exact list of the files of this repository (standard library only).

    python3 tools/public_files.py check      exit 1 when a file is missing, not listed, generated, or has the wrong mode
    python3 tools/public_files.py write      list the files that are there now (look at the difference before you commit it)

tools/public_files.txt holds one line per file: `x` for a program (mode 755) or `-`, a space, and the path. A file that nobody listed cannot get
into a release or a commit unseen. In a git checkout the files are the ones that git tracks or would add; elsewhere every file counts.
What the list cannot know, private content, is what tools/scan_public.py looks for.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIST = ROOT / "tools" / "public_files.txt"
GENERATED = (".tsbuildinfo", ".pyc", ".pyo")
LOCAL = {"node_modules", "__pycache__", ".venv", "venv", ".pytest_cache", ".ruff_cache", ".DS_Store"}


def files():
    if (ROOT / ".git").exists():
        r = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"], capture_output=True, check=True)
        return sorted(x for x in r.stdout.decode().split("\0") if x and os.path.lexists(ROOT / x))
    out = []
    for dp, dns, fns in os.walk(ROOT):
        dns[:] = [d for d in dns if d not in LOCAL]
        out += [(Path(dp) / f).relative_to(ROOT).as_posix() for f in fns if f not in LOCAL and not f.endswith((".pyc", ".pyo"))]
    return sorted(out)


def line(rel):
    return ("x " if os.lstat(ROOT / rel).st_mode & 0o100 else "- ") + rel


def main(argv):
    if argv[1:] not in (["check"], ["write"]):
        print(__doc__, file=sys.stderr)
        return 2
    have = files()
    rel_list = LIST.relative_to(ROOT).as_posix()
    if argv[1] == "write":
        LIST.write_text("".join(line(r) + "\n" for r in sorted({*have, rel_list} - set()) if r != rel_list) + f"- {rel_list}\n", "utf-8")
        print(f"listed {len(set(have) | {rel_list})} files")
        return 0
    want = {x[2:]: x[0] for x in LIST.read_text("utf-8").splitlines() if x.strip()}
    bad = [f"missing: {r}" for r in sorted(set(want) - set(have))] + [f"not listed: {r}" for r in have if r not in want]
    for r in have:
        name = r.rsplit("/", 1)[-1]
        if os.path.islink(ROOT / r):
            bad.append(f"a link: {r}")
        elif r in want and line(r)[0] != want[r]:
            bad.append(f"mode: {r} is {'a program' if line(r)[0] == 'x' else 'no program'}, listed as the other")
        if r in ("core/MANIFEST.json", "workbench/MANIFEST.json", "workbench/app/workbench/RELEASE") or name.endswith(GENERATED) or set(r.split("/")) & LOCAL:
            bad.append(f"generated: {r}")
    for b in bad[:60]:
        print(b)
    print(f"public files: {len(have)} files, {len(want)} listed, {len(bad)} problems")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
