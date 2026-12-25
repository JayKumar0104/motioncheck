"""Working copies of examples, read-only locations and recent projects (phase13/SPEC.md J5, section 4). Lead-owned.

Shipped examples and the folders that you name are read-only for the application: every write route asks
`read_only_reason(path)` first. You name folders in `<app home>/read_only_folders.txt` (ReadOnlyRoots) or, for one start, in the
variable MC_READONLY_ROOTS (separated by `:`). Opening an example creates a working copy under <app home>/projects/, so runs, saves,
stacks and reports land in the copy. The recent list is kept by the server (<app home>/recent.json), so it survives a
browser change and can say which entries no longer exist.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import shutil
import threading
from collections.abc import Sequence
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# `~` in read_only_folders.txt is the account's real home (and $HOME too, where tests or launchers set another one)
try:
    import pwd as _pwd
    REAL_HOME = Path(_pwd.getpwuid(os.getuid()).pw_dir)
except (ImportError, KeyError):
    REAL_HOME = Path.home()
APP_HOME = Path(os.environ.get("MOTIONCHECK_APP_HOME", Path.home() / ".motioncheck-app"))
RECENT = APP_HOME / "recent.json"
MAX_RECENT = 30
SKIP = {"results", "history", "__pycache__", ".DS_Store"}

_HOMES = [REAL_HOME] + ([Path.home()] if Path.home() != REAL_HOME else [])
READ_ONLY_FILE = "read_only_folders.txt"
_FIXED = [
    (REPO / "examples", "a shipped example"),
    (REPO / "workbench" / "examples", "a shipped example"),
    (REPO / "phase12" / "dfma_snapshot", "the frozen DFMA snapshot"),
    (REPO / "bin", "the application's own programs"),
    (REPO / "motioncheck", "the checker's source"),
    (REPO / "workbench" / "server", "the application's source"),
    (REPO.parent / "modules", "the pinned module sources"),
] + [(Path(x).expanduser(), "a configured read-only folder (MC_READONLY_ROOTS)")
     for x in os.environ.get("MC_READONLY_ROOTS", "").split(os.pathsep) if x.strip()]


def parse_read_only(text, homes=None):
    """([(folder, description)], [problem]) of the text of read_only_folders.txt: one absolute folder per line (`~/` allowed),
    ` | description` after it if you like, `#` at the start of a line for a comment. A folder that does not exist now is kept: it is
    protected as soon as it is there (a disk that is not mounted yet). A line that names no absolute folder is a problem."""
    roots, problems = [], []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        cut = [i for i in range(len(line)) if line.startswith(" | ", i)]
        # " | " can be part of a name: the longest beginning of the line that is a folder now, else what stands before the first one
        name = next((line[:i] for i in [len(line)] + cut[::-1] if _is_dir(line[:i].strip())), line[:cut[0]] if cut else line).strip()
        what = line[len(name):].strip().removeprefix("|").strip() or "a folder you marked as read-only"
        if "\0" in name or not (name.startswith("/") or name == "~" or name.startswith("~/")):
            problems.append(f"line {n} names no absolute folder: {raw.strip()[:120]!r}")
            continue
        if name.startswith("~"):
            roots += [(Path(h, name[2:]), what) for h in (homes or _HOMES)]
        else:
            roots.append((Path(name), what))
    return roots, problems


def _is_dir(name):
    try:
        return any(os.path.isdir(p) for p in ([os.path.join(h, name[2:]) for h in _HOMES] if name.startswith("~/") else [name])
                   if os.path.isabs(p))
    except ValueError:
        return False


class ReadOnlyRoots(Sequence):
    """Every (folder, what it is) that the application never writes into: its own folders, MC_READONLY_ROOTS (`fixed`), and the folders
    of <app home>/read_only_folders.txt, which is looked at on every use and read again when it has changed.

    Protection is never dropped in silence: a file that is there and cannot be read makes everything read-only, with that reason, until it
    can be read or is gone; a line that cannot be understood is reported at start, by /api/health and in `problems`."""

    def __init__(self, fixed, path):
        self.fixed, self.path = list(fixed), Path(path)
        self._lock, self._key, self._state = threading.Lock(), None, ([], [], None)

    def _read(self):
        """(folders, problems, why the file cannot be read or None)"""
        try:
            st = os.stat(self.path)
            key = (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        except (FileNotFoundError, NotADirectoryError):
            if os.path.islink(self.path):
                return [], [], "it is a link that leads nowhere"
            key = "none"
        except OSError as e:
            return [], [], f"{e.strerror or e}"
        with self._lock:
            if key != self._key:
                try:
                    self._state = ([], [], None) if key == "none" else (*parse_read_only(self.path.read_text("utf-8-sig")), None)
                except OSError as e:
                    self._state = ([], [], f"{e.strerror or e}")
                except UnicodeDecodeError:
                    self._state = ([], [], "it is not a UTF-8 text file")
                # a file that could not be read is tried again on the next use, not only when it has changed
                self._key = key if self._state[2] is None else None
            return self._state

    @property
    def unreadable(self):
        """None, or the sentence that says why nothing may be written now."""
        why = self._read()[2]
        return None if why is None else (f"the list of your read-only folders, {self.path}, cannot be read ({why}). Until it can, the Workbench "
                                         "writes nowhere. Correct the file, or delete it if no folder needs protection.")

    @property
    def problems(self):
        _roots, problems, why = self._read()
        return [self.unreadable] if why is not None else [f"{self.path}, {p}" for p in problems]

    def _all(self):
        roots, _problems, why = self._read()
        return self.fixed + roots + ([(Path("/"), "a place that cannot be judged while your list of read-only folders cannot be read")] if why else [])

    def __len__(self):
        return len(self._all())

    def __getitem__(self, i):
        return self._all()[i]

    def __iter__(self):
        return iter(self._all())

    def to_json(self):
        roots, _problems, _why = self._read()
        return {"file": str(self.path), "folders": len({str(p) for p, _w in roots}), "problems": self.problems}


READ_ONLY_ROOTS = ReadOnlyRoots(_FIXED, APP_HOME / READ_ONLY_FILE)


class WorkspaceError(ValueError):
    def __init__(self, message, code="workspace_error"):
        super().__init__(message)
        self.code = code


def _within(p, root):
    try:
        q, r = Path(p).resolve(), Path(root).resolve()
    except (ValueError, OSError):
        return False
    if q.is_relative_to(r):
        return True
    try:                       # the same folder under another spelling (macOS volumes usually ignore upper and lower case)
        st = os.stat(r)
    except OSError:
        return False
    for a in (q, *q.parents):
        try:
            if os.path.samestat(os.stat(a), st):
                return True
        except OSError:
            continue
    return False


def read_only_reason(path):
    """None when the application may write at `path`; else why not (J5)."""
    if path is None:
        return None
    blocked = READ_ONLY_ROOTS.unreadable
    if blocked:
        return blocked
    for root, what in READ_ONLY_ROOTS:
        if _within(path, root):
            return (f"{Path(path).name} is inside {what}, which the Workbench never modifies. Open a working copy "
                    "(Examples \u2192 the example opens as a copy) or save the project elsewhere.")
    return None


def _stamp():
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _copytree(src, dst):
    def ignore(d, names):
        return {n for n in names if n in SKIP or n.startswith(".")}
    shutil.copytree(src, dst, ignore=ignore)
    # Phase 14 (visual review F3): a working copy is the user's, even when the shipped example is read-only on disk
    for dp, dns, fns in os.walk(dst):
        os.chmod(dp, os.stat(dp).st_mode | 0o700)
        for f in fns:
            q = os.path.join(dp, f)
            if not os.path.islink(q):
                os.chmod(q, os.stat(q).st_mode | 0o600)


def copy_example(eid, catalogue):
    """Copy the example's project folder into <app home>/projects/<id>-<stamp>/ and remap its files."""
    entry = next((e for e in catalogue if e.get("id") == eid), None)
    if entry is None:
        raise WorkspaceError(f"no example {eid!r}", "unknown_example")
    files = entry["files"]
    anchor = files.get("project") or (files.get("step") or [None])[0]
    if files.get("folder"):
        src = Path(files["folder"]).resolve()
    elif anchor:
        src = Path(anchor).resolve().parent
    else:
        raise WorkspaceError("the example has no project or model to copy", "nothing_to_copy")
    dst_root = APP_HOME / "projects"
    dst_root.mkdir(parents=True, exist_ok=True)
    dst = dst_root / f"{eid}-{_stamp()}"
    n = 2
    while dst.exists():
        dst = dst_root / f"{eid}-{_stamp()}-{n}"
        n += 1
    _copytree(src, dst)

    def remap(p):
        if p is None:
            return None
        pp = Path(p).resolve()
        try:
            rel = pp.relative_to(src)
        except ValueError:
            return str(pp)                    # outside the example folder: read from the original, never written
        q = dst / rel
        return str(q) if q.exists() else str(pp)

    out = dict(entry)
    out["files"] = {"step": [remap(s) for s in files.get("step", [])],
                    "project": remap(files.get("project")),
                    "results": [remap(r) for r in files.get("results", [])],
                    "comparison": remap(files.get("comparison")),
                    "folder": str(dst)}
    out["copy_of"] = str(src)
    out["folder"] = str(dst)
    # results stay readable in the copy, but a result that names the original project must not reopen it
    out["note"] = ("Working copy: runs, saves, stacks and reports are written here; the shipped example is "
                   "unchanged.")
    return out


def copy_project(path):
    """A working copy of a read-only project (J5): its whole folder, results and history excluded."""
    p = Path(path).resolve()
    if not p.is_file():
        raise WorkspaceError("no such project file", "not_found")
    src = p.parent
    dst_root = APP_HOME / "projects"
    dst_root.mkdir(parents=True, exist_ok=True)
    base = re.sub(r"[^A-Za-z0-9_.-]+", "_", p.stem)[:40] or "project"
    dst = dst_root / f"{base}-{_stamp()}"
    n = 2
    while dst.exists():
        dst = dst_root / f"{base}-{_stamp()}-{n}"
        n += 1
    _copytree(src, dst)
    return {"project": str(dst / p.name), "folder": str(dst), "copy_of": str(src)}


# ------------------------------------------------------------------------------------------------ recent projects

def _load():
    try:
        d = json.loads(RECENT.read_text("utf-8"))
        return [x for x in d if isinstance(x, dict) and isinstance(x.get("path"), str)]
    except (OSError, ValueError):
        return []


def _save(items):
    APP_HOME.mkdir(parents=True, exist_ok=True)
    import secrets as _secrets
    tmp = RECENT.with_name(f".recent.json.{os.getpid()}.{_secrets.token_hex(4)}.tmp")   # F17: no shared temp name
    tmp.write_text(json.dumps(items[:MAX_RECENT], indent=1), "utf-8")
    os.replace(tmp, RECENT)


def recent_list():
    items = _load()
    for x in items:
        x["exists"] = Path(x["path"]).exists()
        x["read_only"] = read_only_reason(x["path"]) is not None
    return {"items": items}


def recent_add(path, kind="project", name=None):
    items = [x for x in _load() if x["path"] != path]
    items.insert(0, {"path": path, "kind": kind, "name": name or Path(path).name,
                     "at": _dt.datetime.now(_dt.timezone.utc).isoformat()})
    _save(items)
    return recent_list()


def recent_clear(path=None):
    items = [] if path in (None, "*") else [x for x in _load() if x["path"] != path]
    _save(items)
    return recent_list()
