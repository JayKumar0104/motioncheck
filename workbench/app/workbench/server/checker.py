"""Which checker was that, and which Workbench judges it? (Phase 17, contract R1-R3.)

A result is current only for the checker that computed it, and a version number does not say which one that was: a file of
the checker that is edited, or replaced for one run and put back, keeps its version. So the files that a check runs from
this folder are part of what its result rests on, like its project and its STEP files:

- `identity()` is one digest of all of them, names included: the checker's package, what starts it, and what says which
  things the checker did not see (contents.py) or did not prove (prove.py, referee.py, closest.py). The run record keeps it (jobs.py), and a claim compares it with the files as
  they are now (ownership.held);
- during a run, and while a file is surveyed, they are watched like the inputs (`paths()`), and so are the folders where a
  file that is not there now would be loaded, in the place of one of them or of any other module (`places()`);
- the child loads them from their sources only (channel.from_sources): cached bytecode does not say what it was made
  from, and Python prefers a native module to the source beside it.

And nothing is current in a Workbench that is not the one of its release, or not the one that was started:

- `altered()` names what differs in everything that runs here (`installation()`: also the server, its pages and the
  launchers) from MANIFEST.json beside this folder. A release without its manifest is altered, too (it is known by the file
  RELEASE, which the build writes). A development tree has neither, and says so (`unreleased()`);
- `start()` loads every module of the server, compares what was loaded with the files (the loader keeps the digest of the
  text it compiled: channel.from_sources), and remembers them; `moved()` tells whether they are still the same. A release
  that is unpacked over a running or a starting one would otherwise have new files compute and old code judge.

This is a consistency check like the one of motioncheck-core, not a seal: whoever can write here can also change what looks. The
Python environment (interpreter, build123d, the geometry kernel) is compared by path and versions, not by its files.
"""
from __future__ import annotations

import functools
import hashlib
import importlib
import json
import os
import sys

from .custody import Snapshot, observe

APP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
MANIFEST = os.path.join(os.path.dirname(APP), "MANIFEST.json")
RELEASE = "workbench/RELEASE"
PACKAGE = "motioncheck"
STARTS_IT = ("bin/motioncheck", "workbench/__init__.py", "workbench/server/__init__.py", "workbench/server/channel.py",
             "workbench/server/contents.py", "workbench/server/prove.py", "workbench/server/referee.py",
             "workbench/server/closest.py")
RUNS = (PACKAGE, "bin", "workbench/server", "workbench/web/dist")   # all of this is code
_BESIDE = ("workbench", "workbench/server")                     # where a native module would go before the sources above
_NOT_SOURCE = (".so", ".pyc")
_seen = {}                                                      # path -> (its metadata, its SHA-256): `_sha`
_started = None                                                 # digest of installation() when the server was started


def _folders(top):
    """`top` and the folders below it, relative to this app's; caches are no part of them (nothing is loaded from them), and
    a link in the place of a folder is listed as a file, which cannot be read."""
    out, todo = [], [top]
    while todo:
        folder = todo.pop()
        out.append(folder)
        todo += [f"{folder}/{n}" for n in _names(folder) if n != "__pycache__" and _is_folder(f"{folder}/{n}")]
    return sorted(out)


def _names(folder):
    """What is in a folder. Not its hidden files: no module has a name that begins with a dot, and Finder (.DS_Store) and
    volumes without attributes (._*) put such files anywhere."""
    try:
        return sorted(n for n in os.listdir(os.path.join(APP, folder)) if not n.startswith("."))
    except OSError:
        return []


def _is_folder(rel):
    p = os.path.join(APP, rel)
    return os.path.isdir(p) and not os.path.islink(p)


def _below(top):
    return {f"{folder}/{n}" for folder in _folders(top) for n in _names(folder)
            if n != "__pycache__" and not _is_folder(f"{folder}/{n}")}


def files():
    """What a check runs from this folder, relative to it: the package, what starts it, and whatever else Python would load
    from here. This folder is the first one it looks in: a module or a package here goes before any other of its name."""
    out = set(STARTS_IT) | _below(PACKAGE)
    for folder in _BESIDE:
        out.update(f"{folder}/{n}" for n in _names(folder) if n.endswith(_NOT_SOURCE))
    for n in _names(""):
        if n.endswith((".py", *_NOT_SOURCE)):
            out.add(n)
        elif n not in (PACKAGE, "workbench"):
            out.update(f"{n}/{x}" for x in _names(n) if x.startswith("__init__."))
    return sorted(out)


def installation():
    """Everything of this app that runs: `files()`, the server, its pages, the launchers."""
    return sorted(set(files()).union(*map(_below, RUNS)))


def paths():
    """files(), as absolute paths."""
    return [os.path.join(APP, f) for f in files()]


def places():
    """One path that leads to nothing in each folder where another file would be loaded: whatever is written there counts. (A
    file that is there for a moment cannot be told from one that Finder writes beside it.)"""
    return [os.path.join(APP, folder, "another module") for folder in ("", *_BESIDE, *_folders(PACKAGE))]


def _digest(shas):
    """SHA-256 over names and digests, or None when a file cannot be read."""
    return None if None in shas.values() else hashlib.sha256(json.dumps(shas, sort_keys=True).encode()).hexdigest()


def identity(snap=None):
    """One digest of files(), None when one of them cannot be read."""
    snap = snap if snap is not None else Snapshot()
    return _digest({f: snap.digest(os.path.join(APP, f)) for f in
                    snap.listing("the checker's folder", files, lambda f: True)})


def _sha(path):
    """SHA-256 of a file of this app. Not read again while its metadata stay the same: whatever writes to a file also sets its
    change time, which programs cannot set back. (But a volume without one, exFAT, shows the modification time in its place,
    which they can: where the two are the same, the file is read each time.)"""
    try:
        s = os.stat(path)
        meta = s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns
    except OSError:
        return None
    if s.st_ctime_ns == s.st_mtime_ns or _seen.get(path, (None, None))[0] != meta:
        _seen[path] = meta, observe(os.path.realpath(path)).sha256
    return _seen[path][1]


@functools.lru_cache(maxsize=2)
def _released(data):
    """{file: SHA-256} of a manifest, or None when it is not one that the build writes (tools: build_workbench.py)."""
    try:
        man = json.loads(data.decode("utf-8"))
        canon = json.dumps(man["files"], sort_keys=True, separators=(",", ":")).encode()
        return man["files"] if man["files_sha256"] == hashlib.sha256(canon).hexdigest() else None
    except (AttributeError, KeyError, RecursionError, TypeError, ValueError):
        return None


def unreleased():
    """Is this a development tree: neither a manifest nor the mark of a release?"""
    return not os.path.lexists(MANIFEST) and not os.path.lexists(os.path.join(APP, RELEASE))


def altered(snap=None):
    """[names] of what runs here and is not as the release wrote it: changed, missing or not from it. [] when all of it is, and
    in a development tree. `snap`: the snapshot of the answer that rests on this. It asks once, however many results the
    answer is about, and an export asks again before it is published."""
    if snap is not None:
        if not unreleased():
            snap.file(MANIFEST, True)
        return snap.listing("the files that are not the release's", altered, lambda f: True)
    if unreleased():
        return []
    man = observe(MANIFEST, True)
    known = _released(man.data) if man.data is not None else None
    if known is None:
        return ["MANIFEST.json"]
    here = installation()
    return sorted({f for f in here if known.get(f"app/{f}") != (_sha(os.path.join(APP, f)) or "unreadable")} |
                  {f[4:] for f in known if f.startswith(tuple(f"app/{top}/" for top in RUNS)) and f[4:] not in here})


def _state():
    return _digest({f: _sha(os.path.join(APP, f)) for f in installation()})


def _loaded():
    """{file: SHA-256 of the text it was compiled from, None when its loader does not know} for the modules of this app that
    are loaded here. Without the few lines that start the server when Python is told to run the package (`-m`)."""
    out = {}
    for module in list(sys.modules.values()):
        spec = getattr(module, "__spec__", None)
        file = os.path.realpath(spec.origin) if isinstance(getattr(spec, "origin", None), str) else ""
        if file.startswith(APP + os.sep) and os.path.basename(file) != "__main__.py":
            out[os.path.relpath(file, APP)] = getattr(spec.loader, "compiled", None)
    return out


def _runs_its_files():
    """Is what was loaded what the files hold? A file can be another one just while the server is starting. (Nothing is known
    about a server that a program of its own loads, as the tests do: then nothing is said.)"""
    loaded = _loaded()
    return not any(loaded.values()) or all(sha is not None and sha == _sha(os.path.join(APP, f)) for f, sha in loaded.items())


def start():
    """Called once, when the server starts: load everything it may need from this folder, and remember what the files are.
    What is loaded later would be whatever stands there then."""
    global _started
    before = _state()
    for f in installation():
        folder, name = os.path.split(f)
        if name.endswith(".py") and name != "__main__.py" and folder.startswith((PACKAGE, "workbench/server")) and \
                "/runners" not in folder:                       # those are started as processes, each from its file
            module = f[:-3].removesuffix("/__init__").replace("/", ".")
            try:
                importlib.import_module(module)
            except Exception:  # noqa: BLE001 - whoever needs it says what is wrong with it
                pass
    _started = before if _runs_its_files() and before == _state() else "changed while it was started"


def moved(snap=None):
    """Did what runs here change since this server was started? (Never without a server.) `snap`: as in `altered`."""
    if snap is not None:
        return bool(snap.listing("the files that changed since the start", lambda: ["a file of this Workbench"] * moved(),
                                 lambda f: True))
    return _started is not None and _state() != _started
