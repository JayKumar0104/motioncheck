#!/usr/bin/env python3
"""Build the motioncheck-core source distribution from this source tree, reproducibly (stdlib only).

usage:
  python3 tools/build_release.py OUT_DIR [--zip]     build OUT_DIR/motioncheck-core-<version>/ (+ .zip with --zip)
  python3 tools/build_release.py --list              print the selected files and what is not shipped; build nothing

The source tree is the folder above tools/ (a checkout, or an extracted release: a release rebuilds itself to the same
build id). Nothing is written into the source tree. Exit 0 built; 1 refused (nothing is left in OUT_DIR); 2 usage.

Selection (explicit, reviewable): every regular file under SHIP_DIRS and the TOP_FILES that exist. A top-level entry
that is not selected is listed as "not shipped" (MANIFEST.json of an extracted release is regenerated, never copied).
Refused, for any selected path: hidden files or folders
(.DS_Store, .git, .env, .venv, ...); __pycache__ and *.pyc/*.pyo; environments and caches (venv, env,
site-packages, node_modules, pyvenv.cfg, *cache*); nested archives (by suffix or by magic bytes); key or credential
files; symlinks or other non-regular files anywhere in a selected folder; text naming an absolute user path
(/Users/<name>, /home/<name>, C:\\Users\\<name>); vendored checker files that differ from release/CHECKER_PINS.json,
missing, or extra; a release/CHECKER_MODULES.json that differs from the pinned module list.

Output: MANIFEST.json (schema motioncheck.core.manifest/1: version from mccore/__init__.py, build_id = first 16 hex of
the SHA-256 of the canonical file map {path: sha256}, every file hash, checker modules and pins, target, status);
mccore/bootstrap.py verifies it before every command (changed, missing or extra file: exit 5). File modes: 0755 for
EXECUTABLES, 0644 otherwise. The zip has one top folder, members sorted by path, a fixed timestamp, fixed modes and
no directory entries, so the same tree gives the same build id everywhere and the same zip SHA-256 with the same
zlib (the zlib version is printed).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import sys
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "motioncheck-core"
STATUS = "EXPERIMENTAL - MIT license"
SHIP_DIRS = ("mccore", "vendor", "bin", "examples", "tests", "tools", "docs", "release")
TOP_FILES = ("README.md", "LICENSE", "NOTICE.md", "CHANGELOG.md", "THIRD_PARTY_NOTICES.md", "requirements-lock.txt", "install.sh",
             "uninstall.sh")
REQUIRED = ("README.md", "LICENSE", "NOTICE.md", "requirements-lock.txt", "mccore/__init__.py", "mccore/bootstrap.py", "mccore/RUNTIME_PIN.json",
            "bin/mccore", "release/CHECKER_PINS.json", "release/CHECKER_MODULES.json")
GENERATED = ("MANIFEST.json",)
EXECUTABLES = ("bin/mccore", "install.sh", "tests/install/cold_install.sh", "tools/ci_local.sh", "uninstall.sh")
ZIP_TIME = (2026, 12, 21, 0, 0, 0)
TARGET = {"system": "Darwin", "machine": "arm64", "python": "CPython 3.13",
          "packages": {"build123d": "0.13.0", "cadquery-ocp-novtk": "8.0.1.1.0", "numpy": "2.5.5"}}
ROUTES = ["step.inventory", "motion.clearance", "motion.move", "motion.replay"]

ARCHIVE_SUFFIX = {".zip", ".whl", ".egg", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".zst", ".7z", ".rar", ".jar",
                  ".dmg", ".pkg", ".iso", ".lz", ".lzma", ".cab"}
ARCHIVE_MAGIC = (b"PK\x03\x04", b"PK\x05\x06", b"\x1f\x8b", b"BZh", b"\xfd7zXZ\x00", b"7z\xbc\xaf\x27\x1c",
                 b"\x28\xb5\x2f\xfd", b"Rar!\x1a\x07")
ENV_PARTS = {"venv", "env", "site-packages", "dist-packages", "node_modules", "__pypackages__", "pyvenv.cfg"}
SECRET_NAME = re.compile(r"(^id_(rsa|dsa|ecdsa|ed25519))|(\.(pem|key|p12|pfx|keychain|kdbx)$)|(^\.?netrc$)|"
                         r"(^credentials)|(^secrets?\.)|(^\.env)", re.I)
USER_PATH = re.compile(rb"(/Users/|/home/)[A-Za-z0-9._-]+|[A-Za-z]:\\\\?Users\\\\?[A-Za-z0-9._-]+")


class Refused(Exception):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def version(root):
    m = re.search(r'^VERSION\s*=\s*"([^"]+)"', (root / "mccore" / "__init__.py").read_text(), re.M)
    if not m:
        raise Refused("mccore/__init__.py has no VERSION = \"...\" line")
    return m.group(1)


def path_problems(rel):
    """Why a relative path may not ship (empty list: fine)."""
    why = []
    parts = rel.split("/")
    for i, p in enumerate(parts):
        low = p.lower()
        if p.startswith("."):
            why.append(f"hidden file or folder {p!r}")
        if low == "__pycache__" or low.endswith((".pyc", ".pyo")):
            why.append("Python bytecode cache")
        if low in ENV_PARTS or low.endswith(("-env", ".venv")):
            why.append(f"environment {p!r}")
        if "cache" in low and i < len(parts) - 1 or low.endswith(("_cache", "-cache")) or low == "cache":
            why.append(f"cache {p!r}")
    name = parts[-1]
    if Path(name).suffix.lower() in ARCHIVE_SUFFIX:
        why.append("nested archive (by suffix)")
    if SECRET_NAME.search(name):
        why.append("key or credential file name")
    return sorted(set(why))


def content_problems(rel, data):
    why = []
    if data.startswith(ARCHIVE_MAGIC):
        why.append("nested archive (by magic bytes)")
    m = USER_PATH.search(data)
    if m:
        why.append(f"absolute user path in content: {m.group(0)[:40].decode('latin-1')!r}")
    return why


def walk(root):
    """(selected {rel: bytes}, problems [str], not_shipped [str]) for a source tree; reads every file once."""
    files, problems, skipped = {}, [], []
    for e in sorted(os.listdir(root)):
        p = root / e
        if e in SHIP_DIRS or e in TOP_FILES:
            continue
        if e in GENERATED:
            skipped.append(f"{e} (generated by this build; regenerated, never copied)")
        else:
            skipped.append(e + ("/" if p.is_dir() and not p.is_symlink() else ""))
    candidates = []
    for t in TOP_FILES:
        p = root / t
        if os.path.lexists(p):
            candidates.append((t, p))
    for d in SHIP_DIRS:
        top = root / d
        if not os.path.lexists(top):
            continue
        if top.is_symlink() or not top.is_dir():
            problems.append(f"{d}: selected folder is a symlink or not a folder")
            continue
        for dp, dns, fns in os.walk(top, followlinks=False):
            for dn in sorted(dns):
                q = Path(dp) / dn
                if q.is_symlink():
                    problems.append(f"{q.relative_to(root).as_posix()}: symlinked folder")
            dns[:] = sorted(dn for dn in dns if not (Path(dp) / dn).is_symlink())
            for fn in sorted(fns):
                q = Path(dp) / fn
                candidates.append((q.relative_to(root).as_posix(), q))
    for rel, p in candidates:
        st = os.lstat(p)
        why = path_problems(rel)
        if stat.S_ISLNK(st.st_mode):
            why.append("symlink")
        elif not stat.S_ISREG(st.st_mode):
            why.append("not a regular file")
        else:
            data = p.read_bytes()
            why += content_problems(rel, data)
            files[rel] = data
        for w in why:
            problems.append(f"{rel}: {w}")
    for r in REQUIRED:
        if r not in files:
            problems.append(f"{r}: required file missing")
    return files, problems, skipped


def checker(files):
    """Vendored checker == release/CHECKER_PINS.json (no more, no less); returns (modules, pins)."""
    problems = []
    try:
        pins = json.loads(files["release/CHECKER_PINS.json"])
        mods = json.loads(files["release/CHECKER_MODULES.json"])
    except (KeyError, ValueError) as e:
        raise Refused(f"checker pin files unreadable: {e}")
    if mods != pins.get("modules"):
        problems.append("release/CHECKER_MODULES.json differs from the module list in release/CHECKER_PINS.json")
    want = {}
    for m in pins.get("modules", []):
        rel = m.replace(".", "/") + ("/__init__.py" if m == "motioncheck" else ".py")
        want[rel] = pins["sha256"].get(rel)
    if set(want) != set(pins.get("sha256", {})):
        problems.append("release/CHECKER_PINS.json: sha256 entries do not match its module list")
    have = {r[len("vendor/"):]: sha(b) for r, b in files.items() if r.startswith("vendor/")}
    for rel, h in sorted(want.items()):
        if rel not in have:
            problems.append(f"vendor/{rel}: pinned checker module missing")
        elif have[rel] != h:
            problems.append(f"vendor/{rel}: differs from release/CHECKER_PINS.json")
    for rel in sorted(set(have) - set(want)):
        problems.append(f"vendor/{rel}: not a pinned checker module")
    return mods, {r: want[r] for r in sorted(want)}, problems


def manifest(files, ver, mods, pins):
    hashes = {rel: sha(b) for rel, b in sorted(files.items())}
    canon = json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()
    return {"schema": "motioncheck.core.manifest/1", "name": NAME, "version": ver, "status": STATUS,
            "build_id": sha(canon)[:16], "files_sha256": sha(canon), "files": hashes,
            "executables": sorted(e for e in EXECUTABLES if e in files),
            "checker_modules": mods, "checker_source_pins": pins, "target": TARGET, "routes": ROUTES}


def write_zip(zp, top, entries):
    with zipfile.ZipFile(zp, "x", zipfile.ZIP_DEFLATED) as z:
        for rel, data, mode in sorted(entries):
            info = zipfile.ZipInfo(f"{top}/{rel}", date_time=ZIP_TIME)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data, compresslevel=9)


def build(root, out_dir, want_zip):
    files, problems, skipped = walk(root)
    if problems:
        raise Refused("refused:\n  " + "\n  ".join(problems))
    ver = version(root)
    mods, pins, cp = checker(files)
    if cp:
        raise Refused("refused:\n  " + "\n  ".join(cp))
    man = manifest(files, ver, mods, pins)
    top = f"{NAME}-{ver}"
    dist, zp = out_dir / top, out_dir / f"{top}.zip"
    for p in (dist, zp):
        if os.path.lexists(p):
            raise Refused(f"{p} exists; the build never overwrites")
    mtext = (json.dumps(man, indent=1, sort_keys=True) + "\n").encode()
    entries = [(rel, data, 0o755 if rel in EXECUTABLES else 0o644) for rel, data in files.items()]
    entries.append(("MANIFEST.json", mtext, 0o644))
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        dist.mkdir()
        for rel, data, mode in sorted(entries):
            dp = dist / rel
            dp.parent.mkdir(parents=True, exist_ok=True)
            with open(dp, "xb") as fh:
                fh.write(data)
            os.chmod(dp, mode)
        if want_zip:
            write_zip(zp, top, entries)
    except BaseException:
        shutil.rmtree(dist, ignore_errors=True)
        if zp.exists():
            zp.unlink()
        raise
    print(f"source {root}")
    print(f"built {top}: {len(files)} files + MANIFEST.json, build {man['build_id']}, {len(mods)} checker modules, "
          f"version {ver}")
    print(f"not shipped (top level): {', '.join(skipped) if skipped else 'none'}")
    if want_zip:
        print(f"zip {zp.name} {zp.stat().st_size} bytes sha256 {sha(zp.read_bytes())} (zlib {zlib.ZLIB_VERSION})")
    return man


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    flags = {a for a in argv[1:] if a.startswith("--")}
    if flags - {"--zip", "--list"} or (not args and "--list" not in flags) or len(args) > 1:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        if "--list" in flags:
            files, problems, skipped = walk(ROOT)
            for rel in sorted(files):
                print(f"{'0755' if rel in EXECUTABLES else '0644'}  {sha(files[rel])[:16]}  {rel}")
            print(f"# {len(files)} selected; not shipped (top level): {', '.join(skipped) or 'none'}")
            for p in problems:
                print(f"# REFUSED {p}")
            return 1 if problems else 0
        build(ROOT, Path(args[0]).resolve(), "--zip" in flags)
        return 0
    except Refused as e:
        print(f"build_release: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
