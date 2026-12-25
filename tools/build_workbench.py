#!/usr/bin/env python3
"""Build the MotionCheck Workbench release from workbench/, reproducibly (standard library only).

    python3 tools/build_workbench.py OUT_DIR [--zip] [--list]

OUT_DIR must not exist; OUT_DIR/MotionCheck-Workbench-preview/ is written, with --zip also OUT_DIR/MotionCheck-Workbench-preview.zip (one
top folder, sorted members, a fixed timestamp, modes 0755 for programs and 0644 else): the same tree gives the same build id everywhere, and
the same zip bytes with the same zlib. --list prints what would be shipped and builds nothing.

Shipped is every file of workbench/ but what NOT_SHIPPED names; environments, caches and node_modules are passed over, links, archives and keys are
refused. The build refuses a tree whose MODULES_PIN.sha256 is not the one of its module files (tools/update_pins.py writes it): the Workbench
compares them before every module job. It adds MANIFEST.json (version, build id, SHA-256 of every file) and app/workbench/RELEASE, which marks the
folder as a release: from then on the Workbench judges nothing as current when one of its files differs from the manifest.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "workbench"
TOP = "MotionCheck-Workbench-preview"
VERSION = "0.19.0-preview"
ZIP_TIME = (2026, 12, 21, 0, 0, 0)
STATUS = "EXPERIMENTAL PREVIEW - MIT license; local use on 127.0.0.1 only"
NOT_SHIPPED = {}          # path below workbench/ (a file or a folder) -> reason
REQUIRED = ("README.md", "LICENSE", "KNOWN_ISSUES.md", "NOTICE.md", "THIRD_PARTY_NOTICES.md", "CHANGELOG.md", "MODULES_PIN.sha256", "MotionCheck Workbench.command", "install.sh",
            "uninstall.sh", "app/requirements-lock.txt", "app/bin/motioncheck-app", "app/motioncheck/project.py", "app/workbench/server/app.py",
            "app/workbench/web/dist/index.html")
GENERATED = ("MANIFEST.json", "app/workbench/RELEASE")
SKIP_PARTS = {"__pycache__", ".ruff_cache", ".pytest_cache", "node_modules", ".venv", "venv", ".git", ".DS_Store"}
SKIP_SUFFIX = {".pyc", ".pyo", ".tsbuildinfo"}
REFUSE_SUFFIX = {".zip", ".gz", ".zst", ".tgz", ".tar", ".key", ".pem"}
MOD_SKIP_DIRS = {"__pycache__", ".ruff_cache", ".pytest_cache", "node_modules", "evidence", "review", "qa", "scratch", ".venv", "venv"}
MOD_SKIP_SUFFIX = {".pyc", ".pyo", ".zip", ".gz", ".zst", ".tgz", ".tar"}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def left_out(rel):
    return next((why for k, why in NOT_SHIPPED.items() if rel == k or rel.startswith(k + "/")), None)


def collect(src=SRC):
    """{path below workbench/: Path} of what is shipped, in no particular order."""
    files = {}
    for dp, dns, fns in os.walk(src):
        for d in list(dns):
            p = Path(dp, d)
            if p.is_symlink():
                sys.exit(f"link refused: {p.relative_to(src)}")
            if d in SKIP_PARTS:
                dns.remove(d)
        for f in fns:
            p = Path(dp, f)
            rel = p.relative_to(src).as_posix()
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                sys.exit(f"link refused: {rel}")
            if not stat.S_ISREG(st.st_mode) or f in SKIP_PARTS or p.suffix in SKIP_SUFFIX or rel in GENERATED or left_out(rel):
                continue
            if p.suffix.lower() in REFUSE_SUFFIX:
                sys.exit(f"archive or key refused in the release: {rel}")
            files[rel] = p
    return files


def module_pin(files):
    """The text of MODULES_PIN.sha256 for these files, selected as app/workbench/server/modules/base.py source_files selects them."""
    lines = []
    for rel, p in files.items():
        if not rel.startswith("modules/baseline/"):
            continue
        sub = rel[len("modules/baseline/"):]
        parts = sub.split("/")
        if any(x in MOD_SKIP_DIRS or x.startswith(".") for x in parts[1:-1]):
            continue
        if parts[-1].startswith(".") or Path(sub).suffix.lower() in MOD_SKIP_SUFFIX:
            continue
        lines.append(f"{sha(p.read_bytes())}  {sub}")
    return "".join(x + "\n" for x in sorted(lines, key=lambda s: s[66:])).encode()


def mode_of(rel, p):
    return 0o755 if os.lstat(p).st_mode & 0o111 or Path(rel).suffix in (".sh", ".command") else 0o644


def build(out, want_zip, src=SRC):
    files = collect(src)
    missing = [r for r in REQUIRED if r not in files]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    if files["MODULES_PIN.sha256"].read_bytes() != module_pin(files):
        sys.exit("MODULES_PIN.sha256 is not the one of modules/baseline: look at what changed there, then run tools/update_pins.py")
    data = {r: p.read_bytes() for r, p in files.items()}
    modes = {r: mode_of(r, p) for r, p in files.items()}
    data["app/workbench/RELEASE"] = f"MotionCheck Workbench {VERSION}. This folder is a release: see MANIFEST.json beside app/.\n".encode()
    hashes = {r: sha(b) for r, b in sorted(data.items())}
    canon = json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()
    man = {"schema": "motioncheck.workbench.manifest/1", "name": "MotionCheck Workbench (preview)", "version": VERSION,
           "build_id": sha(canon)[:16], "files_sha256": sha(canon), "status": STATUS,
           "target": {"system": "Darwin", "machine": "arm64", "python": "CPython 3.13",
                      "packages": {"build123d": "0.13.0", "cadquery-ocp-novtk": "8.0.1.1.0"}},
           "off": ["verified-fix claims", "calculator authority", "DFMA integration, selection and export (quarantined, engine not included)",
                   "purchasing recommendations", "manufacturing approval"],
           "not_shipped": dict(sorted(NOT_SHIPPED.items())), "files": hashes}
    data["MANIFEST.json"] = (json.dumps(man, indent=1, sort_keys=True) + "\n").encode()
    root = out / TOP
    root.mkdir(parents=True)
    for r, b in sorted(data.items()):
        d = root / r
        d.parent.mkdir(parents=True, exist_ok=True)
        d.write_bytes(b)
        os.chmod(d, modes.get(r, 0o644))
    print(f"built {TOP} {VERSION}: {len(hashes)} files + MANIFEST.json, build {man['build_id']}")
    if want_zip:
        zp = out / f"{TOP}.zip"
        with zipfile.ZipFile(zp, "x", zipfile.ZIP_DEFLATED) as z:
            for r in sorted(data):
                info = zipfile.ZipInfo(f"{TOP}/{r}", date_time=ZIP_TIME)
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | modes.get(r, 0o644)) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, data[r], compresslevel=9)
        print(f"zip {zp.name} {zp.stat().st_size} bytes sha256 {sha(zp.read_bytes())} (zlib {zlib.ZLIB_VERSION})")
    return man


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    flags = {a for a in argv[1:] if a.startswith("--")}
    if flags - {"--zip", "--list"} or ("--list" in flags) == bool(args) or len(args) > 1:
        print(__doc__, file=sys.stderr)
        return 2
    if "--list" in flags:
        files = collect()
        for r in sorted(files):
            print(f"{mode_of(r, files[r]):o}  {sha(files[r].read_bytes())[:16]}  {r}")
        return 0
    out = Path(args[0]).resolve()
    if out.exists():
        sys.exit(f"{out} exists")
    build(out, "--zip" in flags)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
