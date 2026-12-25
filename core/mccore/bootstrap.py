"""Locate the pinned checker and guard which of its modules may load (build allowlist enforced at import time).

Built distribution: <dist>/vendor/motioncheck holds only the allowlisted checker modules, and <dist>/MANIFEST.json
pins every shipped file; the manifest is verified before anything runs, and a module that is loaded after that runs only
from bytes with the digest that was verified (`_Pinned`): a file that is replaced meanwhile, while a large STEP file is read
for instance, stops the run. Development tree: MCCORE_CHECKER_ROOT points at a checker source tree, the run is labelled
`development` and carries no build identity."""
from __future__ import annotations

import hashlib
import importlib.abc
import importlib.machinery
import importlib.util
import json
import os
import sys
from pathlib import Path

from .errors import RuntimeRefused

PKG = Path(__file__).resolve().parent
DIST = PKG.parent
MANIFEST = DIST / "MANIFEST.json"


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class _Pinned(importlib.machinery.SourceFileLoader):
    """Compiles a module from its source text, never from cached bytecode, and only when that is the text of this build."""

    def __init__(self, name, path, sha256):
        super().__init__(name, path)
        self.sha256 = sha256

    def path_stats(self, path):
        raise OSError("cached bytecode is not used")                    # importlib then reads the source, once

    def get_data(self, path):
        return _same(path, super().get_data(path), self.sha256)


def _same(path, data, sha256):
    if hashlib.sha256(data).hexdigest() != sha256:
        raise RuntimeRefused(f"{Path(path).relative_to(DIST)} changed after the installed files were verified: what runs now "
                             "is not this build")
    return data


def text(path):
    """A text file of this build, as it was verified (in a development tree: as it is)."""
    data = Path(path).read_bytes()
    for g in sys.meta_path:
        if isinstance(g, _Guard):
            _same(path, data, g.files.get(str(Path(path).relative_to(DIST))))
    return data.decode("utf-8")


class _Guard(importlib.abc.MetaPathFinder):
    """Finds the modules of this build, and only those: the checker's from the allowlist, all of them as the manifest pins
    them (`files`: its map of paths to digests)."""

    def __init__(self, allowed, files):
        self.allowed, self.files = set(allowed), dict(files)

    def find_spec(self, name, path=None, target=None):
        top = name.partition(".")[0]
        if top not in ("motioncheck", "mccore"):
            return None
        if top == "motioncheck" and name not in self.allowed:
            raise ImportError(f"{name} is not part of the motioncheck-core build allowlist")
        rel = ("vendor/" if top == "motioncheck" else "") + name.replace(".", "/")
        for f, inside in ((f"{rel}/__init__.py", [str(DIST / rel)]), (f"{rel}.py", None)):
            if f in self.files:
                return importlib.util.spec_from_file_location(name, str(DIST / f), submodule_search_locations=inside,
                                                              loader=_Pinned(name, str(DIST / f), self.files[f]))
        raise ImportError(f"{name} is not part of this motioncheck-core build")


# Phase 16 C4: the manifest is validated as a closed record before anything else (every entry point, `--help`
# included): exactly these keys and types, digests recomputed from the file map, the version of this code, the pinned
# checker module list and its pins, the declared target and routes. tools/build_release.py writes exactly this record
# (tests/test_phase16_input.py checks that the two agree). This is a consistency check of the folder, not an
# authentication of its origin.
MANIFEST_KEYS = frozenset({"schema", "name", "version", "status", "build_id", "files_sha256", "files", "executables",
                           "checker_modules", "checker_source_pins", "target", "routes"})
MANIFEST_SCHEMA = "motioncheck.core.manifest/1"
MANIFEST_NAME = "motioncheck-core"
MANIFEST_STATUS = "EXPERIMENTAL - MIT license"
EXPECTED_EXECUTABLES = ("bin/mccore", "install.sh", "tests/install/cold_install.sh", "tools/ci_local.sh", "uninstall.sh")
EXPECTED_TARGET = {"system": "Darwin", "machine": "arm64", "python": "CPython 3.13",
                   "packages": {"build123d": "0.13.0", "cadquery-ocp-novtk": "8.0.1.1.0", "numpy": "2.5.5"}}
EXPECTED_ROUTES = ["step.inventory", "motion.clearance", "motion.move", "motion.replay"]
_HEX = frozenset("0123456789abcdef")


def _hex(v, n):
    return isinstance(v, str) and len(v) == n and set(v) <= _HEX


def _relpath(v):
    if not isinstance(v, str) or not v or v.startswith("/") or "\\" in v or v == "MANIFEST.json":
        return False
    parts = v.split("/")
    return all(x not in ("", ".", "..") for x in parts)


def _module_file(m):
    return m.replace(".", "/") + ("/__init__.py" if m == "motioncheck" else ".py")


def _closed(man):
    """None when `man` is exactly the record tools/build_release.py writes for this code, else the first problem."""
    from . import VERSION
    if not isinstance(man, dict):
        return "not a JSON object"
    keys = set(man)
    if keys != MANIFEST_KEYS:
        diff = sorted(keys - MANIFEST_KEYS) + [f"missing {k}" for k in sorted(MANIFEST_KEYS - keys)]
        return "unexpected fields: " + ", ".join(diff[:6])
    if man["schema"] != MANIFEST_SCHEMA:
        return "schema"
    if man["name"] != MANIFEST_NAME:
        return "name"
    if not isinstance(man["version"], str) or man["version"] != VERSION:
        return f"version (this code is {VERSION})"
    if man["status"] != MANIFEST_STATUS:
        return "status"
    files = man["files"]
    if not isinstance(files, dict) or not files:
        return "files"
    for rel, h in files.items():
        if not _relpath(rel) or not _hex(h, 64):
            return "files: malformed entry"
    canon = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(canon).hexdigest()
    if not _hex(man["files_sha256"], 64) or man["files_sha256"] != digest:
        return "files_sha256 (not the digest of the file map)"
    if not _hex(man["build_id"], 16) or man["build_id"] != digest[:16]:
        return "build_id (not derived from the file map)"
    ex = man["executables"]
    # Phase 16 rc2 (review rc1 C4): exactly the list the builder derives (every expected executable that ships)
    if not isinstance(ex, list) or ex != sorted(e for e in EXPECTED_EXECUTABLES if e in files):
        return "executables (not the list the build derives)"
    mods = man["checker_modules"]
    if not isinstance(mods, list) or not mods or not all(isinstance(m, str) for m in mods) or \
            len(set(mods)) != len(mods) or not all(m == "motioncheck" or (m.startswith("motioncheck.") and
                                                   m[12:].isidentifier()) for m in mods):
        return "checker_modules"
    try:
        listed = json.loads((DIST / "release" / "CHECKER_MODULES.json").read_text())
    except (OSError, ValueError):
        listed = None
    if mods != listed:
        return "checker_modules (differs from release/CHECKER_MODULES.json)"
    pins = man["checker_source_pins"]
    want = {_module_file(m) for m in mods}
    if not isinstance(pins, dict) or set(pins) != want or not all(_hex(v, 64) for v in pins.values()):
        return "checker_source_pins"
    for rel, h in pins.items():
        if files.get("vendor/" + rel) != h:
            return f"checker_source_pins ({rel} differs from the file map)"
    if man["target"] != EXPECTED_TARGET:
        return "target"
    if man["routes"] != EXPECTED_ROUTES:
        return "routes"
    return None


class _DuplicateKey(ValueError):
    pass


def _unique_keys(pairs):
    """Phase 16 rc2 (review rc1 C4): JSON objects with a repeated key are ambiguous (json keeps the last): refused at
    every depth."""
    out = {}
    for k, v in pairs:
        if k in out:
            raise _DuplicateKey(k)
        out[k] = v
    return out


def verify_manifest():
    """Return the build record, or None in a development tree. Raises RuntimeRefused on any mismatch."""
    man = _verified()
    return man and {"build_id": man["build_id"], "version": man["version"], "manifest_sha256": man["manifest_sha256"]}


def _verified():
    """The manifest after everything in it has been compared with this folder, and its own digest; None in a development tree.
    Phase 15 rc3 (review rc2 C-E): a folder without MANIFEST.json is a development tree only when MCCORE_CHECKER_ROOT
    says so; otherwise every command, help included, is refused (5). A malformed manifest is refused (5), never an
    internal error. Phase 16 C4: closed validation (_closed) of every field before the file map is compared."""
    if not MANIFEST.exists():
        if os.environ.get("MCCORE_CHECKER_ROOT"):
            return None
        raise RuntimeRefused("MANIFEST.json is missing: this folder is not a verified motioncheck-core build (a "
                             "development checkout runs only with MCCORE_CHECKER_ROOT set)")
    try:
        raw = MANIFEST.read_bytes()
        man = json.loads(raw, object_pairs_hook=_unique_keys)
    except _DuplicateKey as e:
        raise RuntimeRefused(f"MANIFEST.json is malformed: duplicate key {str(e)[:40]!r}; not this motioncheck-core "
                             "build's manifest")
    except (ValueError, OSError, RecursionError) as e:
        raise RuntimeRefused(f"MANIFEST.json is unreadable: {type(e).__name__}")
    try:
        problem = _closed(man)
    except Exception as e:  # noqa: BLE001 - a malformed record is a refusal, never an internal error
        problem = f"unreadable structure ({type(e).__name__})"
    if problem:
        raise RuntimeRefused(f"MANIFEST.json is malformed: {problem}; not this motioncheck-core build's manifest")
    bad = []
    for rel, h in man["files"].items():
        p = DIST / rel
        if not p.is_file() or _sha(p) != h:
            bad.append(rel)
    # Finder writes .DS_Store into any folder a user opens, and on a volume without attributes (exFAT) macOS keeps those of
    # each file in one named ._FILE; both are metadata, never loaded, and never shipped (the build refuses hidden files), so
    # they are no "extra files". Every other extra file stays a refusal (exit 5).
    shipped = {str(p.relative_to(DIST)) for p in DIST.rglob("*")
               if p.is_file() and p.name != ".DS_Store" and not p.name.startswith("._")
               and not ("__pycache__" in p.parts and p.suffix == ".pyc")}
    extra = sorted(shipped - set(man["files"]) - {"MANIFEST.json"})
    # Phase 15 (QA F-13, review rc1 C7): the only approved exceptions are Finder's .DS_Store and Python bytecode caches
    # (__pycache__/*.pyc). bin/mccore never reads bytecode from this folder (it runs Python with -X pycache_prefix
    # pointing elsewhere), so a stale or planted .pyc cannot run in place of the verified source; refusing caches would
    # break the folder after a test run without -B. Any other file, also inside __pycache__, is an extra file.
    if bad or extra:
        raise RuntimeRefused("the installed files do not match the build manifest: " +
                             ", ".join((bad + [f"+{e}" for e in extra])[:8]), reasons=bad + extra)
    return {**man, "manifest_sha256": hashlib.sha256(raw).hexdigest()}


def install(alone=False):
    """Verify the folder and take over the import of its modules. Returns the build record. `alone`: nothing else will be
    imported from this folder (the command itself): it leaves the path, so that no file put there later is found first."""
    man = _verified()
    if man is not None:
        vendor = DIST / "vendor"
        build = {k: man[k] for k in ("build_id", "version", "manifest_sha256")}
    else:
        root = os.environ.get("MCCORE_CHECKER_ROOT")
        if not root or not Path(root, "motioncheck", "project.py").is_file():
            raise RuntimeRefused("development tree: set MCCORE_CHECKER_ROOT to a MotionCheck checker source tree")
        vendor = Path(root)
        build = {"build_id": "development", "version": None, "manifest_sha256": None}
    if str(vendor) not in sys.path:
        sys.path.insert(0, str(vendor))
    if man is not None and not any(isinstance(f, _Guard) for f in sys.meta_path):
        sys.meta_path.insert(0, _Guard(man["checker_modules"], man["files"]))
    if man is not None and alone:
        sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() not in (DIST, vendor)]
    return build
