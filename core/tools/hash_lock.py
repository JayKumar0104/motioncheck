#!/usr/bin/env python3
"""Hash-lock the tested dependency set from PyPI's own published digests (stdlib only).

usage:
  python3 tools/hash_lock.py make   LOCK WHEEL_DIR OUT_LOCK [--json RECORD.json]
  python3 tools/hash_lock.py verify LOCK WHEEL_DIR

make    For every `name==version` pin in LOCK (comments and existing --hash options are ignored; versions are never
        changed), find the one wheel for that pin in WHEEL_DIR (the files pip actually selected for this interpreter,
        e.g. `pip download --no-deps --only-binary=:all: -r LOCK -d WHEEL_DIR`), read PyPI's published SHA-256 for that
        exact file name from https://pypi.org/pypi/<name>/<version>/json, require the local file to have the same
        digest, and write OUT_LOCK with `--hash=sha256:<digest>` per pin (same order, same spelling of every pin).
        Refuses (exit 1) when a pin has no wheel, more than one wheel, a file PyPI does not publish, or a digest
        mismatch. Network: pypi.org only.
verify  Offline: every pin in LOCK has exactly one wheel in WHEEL_DIR whose SHA-256 is one of the pin's hashes.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path

HEADER = """\
# motioncheck-core 0.1.0 (experimental): the tested dependency set, hash-locked.
# Platform: Darwin arm64, CPython 3.13 (tested 3.13.9). Direct: build123d==0.13.0, cadquery-ocp-novtk==8.0.1.1.0,
# numpy==2.5.5; the rest is the transitive set observed in the qualified environment (versions unchanged since
# 0.1.0.dev14). Each hash is PyPI's published SHA-256 of the one wheel pip selects on that platform (cp313 macOS arm64
# or a pure-Python wheel), verified against the downloaded file by tools/hash_lock.py. Install (see docs/INSTALL.md):
#   python -m pip install --require-hashes --only-binary=:all: --index-url https://pypi.org/simple -r requirements-lock.txt
"""


def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def pins(lock):
    out = []
    text = Path(lock).read_text().replace("\\\n", " ")
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        spec = line.split()[0]
        m = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9.+!_-]+)", spec)
        if not m:
            sys.exit(f"not an exact pin: {line!r}")
        hashes = re.findall(r"--hash=sha256:([0-9a-f]{64})", line)
        out.append((m.group(1), m.group(2), hashes))
    return out


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def wheel_for(wheels, name, version):
    found = []
    for p in sorted(Path(wheels).iterdir()):
        if p.suffix != ".whl":
            continue
        parts = p.name[:-4].split("-")
        if len(parts) >= 5 and norm(parts[0]) == norm(name) and parts[1] == version:
            found.append(p)
    return found


def tag_kind(fname):
    tags = fname[:-4].split("-")[-3:]
    py, abi, plat = tags
    if plat == "any":
        return "pure (py3-none-any)" if abi == "none" else f"{py}-{abi}-any"
    return f"{py}-{abi}-{plat}"


def make(lock, wheels, out, record=None):
    rows, bad = [], []
    for name, ver, _ in pins(lock):
        files = wheel_for(wheels, name, ver)
        if len(files) != 1:
            bad.append(f"{name}=={ver}: {len(files)} wheels in {wheels} (need exactly one)")
            continue
        f = files[0]
        url = f"https://pypi.org/pypi/{name}/{ver}/json"
        with urllib.request.urlopen(url, timeout=60) as r:
            meta = json.load(r)
        pub = {u["filename"]: u["digests"]["sha256"] for u in meta.get("urls", [])}
        local = sha256(f)
        if f.name not in pub:
            bad.append(f"{name}=={ver}: PyPI does not publish {f.name}")
            continue
        if pub[f.name] != local:
            bad.append(f"{name}=={ver}: {f.name} sha256 {local} != PyPI {pub[f.name]}")
            continue
        has_sdist = any(u.get("packagetype") == "sdist" for u in meta.get("urls", []))
        rows.append({"name": name, "version": ver, "file": f.name, "sha256": local, "pypi_sha256": pub[f.name],
                     "kind": tag_kind(f.name), "size": f.stat().st_size, "wheels_published":
                     sum(1 for u in meta.get("urls", []) if u.get("packagetype") == "bdist_wheel"),
                     "sdist_published": has_sdist})
        print(f"ok  {name}=={ver}  {f.name}  {local[:16]}", flush=True)
    if bad:
        print("\n".join("REFUSED " + b for b in bad), file=sys.stderr)
        return 1
    lines = [HEADER.rstrip("\n")]
    for r in rows:
        lines.append(f"{r['name']}=={r['version']} \\\n    --hash=sha256:{r['sha256']}")
    Path(out).write_text("\n".join(lines) + "\n")
    if record:
        Path(record).write_text(json.dumps({"schema": "motioncheck.core.hash-lock-record/1", "source":
                                            "https://pypi.org/pypi/<name>/<version>/json digests.sha256",
                                            "pins": rows}, indent=1) + "\n")
    print(f"wrote {out}: {len(rows)} pins, each with the PyPI-published sha256 of the selected wheel")
    return 0


def verify(lock, wheels):
    bad, n = [], 0
    for name, ver, hashes in pins(lock):
        n += 1
        files = wheel_for(wheels, name, ver)
        if len(files) != 1:
            bad.append(f"{name}=={ver}: {len(files)} wheels")
        elif not hashes:
            bad.append(f"{name}=={ver}: no --hash in the lock")
        elif sha256(files[0]) not in hashes:
            bad.append(f"{name}=={ver}: {files[0].name} does not match the locked hash")
    for b in bad:
        print("MISMATCH " + b)
    print(f"verify: {n - len(bad)}/{n} pins match")
    return 1 if bad else 0


def main(argv):
    if len(argv) >= 5 and argv[1] == "make":
        rec = argv[argv.index("--json") + 1] if "--json" in argv else None
        return make(argv[2], argv[3], argv[4], rec)
    if len(argv) == 4 and argv[1] == "verify":
        return verify(argv[2], argv[3])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
