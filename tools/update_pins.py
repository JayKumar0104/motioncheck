#!/usr/bin/env python3
"""Pins and hash lists that follow from other files of the repository (standard library only).

    python3 tools/update_pins.py             write them
    python3 tools/update_pins.py --check     only compare; exit 1 when one is stale

  workbench/MODULES_PIN.sha256                       SHA-256 of every module file; the Workbench compares them before every module job
  workbench/app/examples/**/MANIFEST.sha256, *.sha256  hash lists of the examples (only files that exist are listed)
Always compared, never written:
  core/release/CHECKER_PINS.json    the checker modules in core/vendor. They change only on purpose: docs/MAINTAINERS.md, "The checker"
  the checker in core/vendor and in workbench/app    has to be the same, byte for byte
  the two requirements-lock.txt     have to name the same versions and hashes
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import build_workbench as B  # noqa: E402


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pins_of(lock):
    text = lock.read_text("utf-8").replace("\\\n", " ")
    return sorted(" ".join(x.split()) for x in text.splitlines() if x.strip() and not x.startswith("#"))


def main(argv):
    if argv[1:] not in ([], ["--check"]):
        print(__doc__, file=sys.stderr)
        return 2
    check = len(argv) > 1
    stale, bad = [], []

    def put(path, text):
        if path.exists() and path.read_bytes() == text:
            return
        stale.append(path.relative_to(ROOT).as_posix())
        if not check:
            path.write_bytes(text)

    app = ROOT / "workbench" / "app"
    for p in sorted((app / "examples").rglob("*.sha256")):
        rows = re.findall(r"^([0-9a-f]{64})  (.+)$", p.read_text("utf-8"), re.M)
        base = next((d for d in (p.parent, app) if all((d / f).is_file() for _h, f in rows[:1])), None)
        if base is None:
            base = next((d for d in (p.parent, app) if any((d / f).is_file() for _h, f in rows)), p.parent)
        put(p, "".join(f"{sha(base / f)}  {f}\n" for _h, f in rows if (base / f).is_file()).encode())
    put(ROOT / "workbench" / "MODULES_PIN.sha256", B.module_pin(B.collect()))

    vendor, mine = ROOT / "core" / "vendor", app
    pins = json.loads((ROOT / "core" / "release" / "CHECKER_PINS.json").read_text())["sha256"]
    for rel, h in pins.items():
        a, b = vendor / rel, mine / rel
        if not a.is_file() or sha(a) != h:
            bad.append(f"core/vendor/{rel} is not the pinned one")
        if not b.is_file() or a.is_file() and a.read_bytes() != b.read_bytes():
            bad.append(f"workbench/app/{rel} differs from core/vendor/{rel}")
    if pins_of(ROOT / "core" / "requirements-lock.txt") != pins_of(app / "requirements-lock.txt"):
        bad.append("core/requirements-lock.txt and workbench/app/requirements-lock.txt name different packages or hashes")
    for s in stale:
        print(("stale: " if check else "written: ") + s)
    for b in bad:
        print("WRONG: " + b)
    print(f"pins: {len(pins)} checker modules, {'nothing stale' if not stale else str(len(stale)) + (' stale' if check else ' written')}, {len(bad)} wrong")
    return 1 if bad or (check and stale) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
