#!/usr/bin/env python3
"""Record the results of the Workbench's examples again (workbench/app/workbench/examples).

    python3 tools/make_example_results.py --python PATH            run the checker in a temporary copy, replace the recorded results
    python3 tools/make_example_results.py --neutral FOLDER          only the second step, on results that are already in FOLDER

1. app/workbench/examples/make_examples.sh runs in a copy of workbench/ (two to three minutes).
2. Results, logs and pages name the folder they were made in. That folder is replaced by a neutral one everywhere, and where a file is named by its
   SHA-256 in another one (a page names its result, a comparison its two results, a run archive its files), the hash is replaced by the new one. No
   other byte is changed: the numbers are the checker's.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EX = ROOT / "workbench/app/workbench/examples"
NEUTRAL = "/opt/motioncheck"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def neutral(folder, old):
    """Replace `old` (a folder's path) in every file below `folder`; then the hashes, until nothing changes any more."""
    files = {p: p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file() and not p.is_symlink()}
    first = {p: sha(b) for p, b in files.items()}
    new = {p: b.replace(old.encode(), NEUTRAL.encode()) for p, b in files.items()}
    done = {}
    for _ in range(20):
        moved = {first[p]: sha(b) for p, b in new.items() if sha(b) != first[p]}
        if moved == done:
            break
        for p in new:                        # from the first bytes each time: a hash that was replaced once is replaced again
            b = files[p].replace(old.encode(), NEUTRAL.encode())
            for a, z in moved.items():
                b = b.replace(a.encode(), z.encode())
                b = re.sub(rb"(?<![0-9a-f])" + a[:16].encode() + rb"(?![0-9a-f])", z[:16].encode(), b)
                b = re.sub(rb"(?<![0-9a-f])" + a[:12].encode() + rb"(?![0-9a-f])", z[:12].encode(), b)
            new[p] = b
        done = moved
    else:
        sys.exit("two files name each other's hash: the results cannot be made neutral")
    n = 0
    for p, b in new.items():
        if b != files[p]:
            p.write_bytes(b)
            n += 1
    print(f"neutral folder in {n} of {len(files)} files")


def main(argv):
    if len(argv) == 3 and argv[1] == "--neutral":
        folder = Path(argv[2]).resolve()
        found = {m.decode() for p in folder.rglob("*") if p.is_file() for m in re.findall(rb"(/[A-Za-z0-9._/-]+?)/app/(?:workbench/)?examples/", p.read_bytes())}
        found.discard(NEUTRAL)
        if len(found) != 1:
            sys.exit(f"the results name {len(found)} folders: {sorted(found)[:5]}")
        neutral(folder, found.pop())
        return 0
    if len(argv) != 3 or argv[1] != "--python":
        print(__doc__, file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="mcexamples-") as tmp:
        tmp = Path(os.path.realpath(tmp))
        shutil.copytree(ROOT / "workbench", tmp / "motioncheck", ignore=shutil.ignore_patterns("node_modules", "__pycache__", ".DS_Store"))
        app = tmp / "motioncheck" / "app"
        env = {**os.environ, "MOTIONCHECK_PYTHON": os.path.abspath(argv[2]), "HOME": str(tmp), "PYTHONDONTWRITEBYTECODE": "1", "OMP_NUM_THREADS": "1"}
        r = subprocess.run(["sh", str(app / "workbench/examples/make_examples.sh")], env=env, cwd=tmp)
        if r.returncode:
            sys.exit("an example did not end as intended")
        for name in ("quickstart", "designer", "enclosure"):
            for p in (app / "workbench/examples" / name).rglob("*"):
                if p.is_symlink():                               # the enclosure's results link to their STEP files
                    q = p.resolve()
                    p.unlink()
                    shutil.copyfile(q, p)
        neutral(app / "workbench/examples", str(tmp / "motioncheck"))
        for name in ("quickstart", "designer", "enclosure"):
            shutil.rmtree(EX / name)
            shutil.copytree(app / "workbench/examples" / name, EX / name)
            shutil.copyfile(app / "workbench/examples" / f"{name}.log", EX / f"{name}.log")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
