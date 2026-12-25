"""File custody (Phase 17, contract R1-R3): one immutable snapshot of every file an answer rests on.

A claim, a report and a page speak about files by the paths somebody DECLARED: the caller, the project, the result, a
run record. A declared path may be a link, may lead through an aliased folder, and can be made to lead elsewhere at any
time. Phase 16 keyed the identities of an export by the resolved path, so a declared input whose link was redirected
during the export became a second identity beside the first one instead of a change of it: the page said "current" and
PASS above an evidence row that said "differs" (independent review of rc3, W2).

`Snapshot` is keyed by the path as declared:

    declared path  --resolved once-->  one file  --read once-->  one SHA-256 (and the bytes, for documents)

Every later question about a declared path is answered from memory, so two statements computed from one snapshot cannot
disagree about a file, and a file that is reached by two declared paths has one digest. `freeze()` ends the observation:
after it a question about a path that was never observed is an error, not a read.

`differences()` says whether the disk still matches: every declared path must lead to the same file (same resolved path,
same inode) with the same bytes; a path that was missing must still be missing. Link targets, folder aliases, renames,
replacements and edits all count. When it returns nothing there was one instant at which all of it held together (see
there), which reads made one after the other do not give by themselves. What was changed and put back between two looks it
cannot know: an export asks the kernel, from just before each path is looked at for the first time (`attend`, report.py).

Standard library only; nothing here decides what is current (ownership.claim does).
"""
from __future__ import annotations

import hashlib
import os
import stat
import time

MAX_DOCUMENT_BYTES = 64 * 1024 * 1024
_FLAGS = (os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0))
_CHUNK = 1 << 20
_ROUNDS = 4


class Changed(Exception):
    """A file was not the same in two observations that had to agree."""


class LateObservation(RuntimeError):
    """A frozen snapshot was asked for a path it never observed (a programming error: rendering must not read)."""


class File:
    """What one read of one file found. `state`: file | missing | unreadable | too_large. Immutable."""
    __slots__ = ("path", "state", "sha256", "size", "ident", "data", "error", "limit")

    def __init__(self, path, state, sha256=None, size=None, ident=None, data=None, error=None, limit=None):
        for k, v in zip(self.__slots__, (path, state, sha256, size, ident, data, error, limit)):
            object.__setattr__(self, k, v)

    def __setattr__(self, k, v):
        raise AttributeError("an observation is immutable")

    def same(self, other):
        """The same file (inode) with the same bytes, or the same reason why there are none."""
        return (self.state, self.sha256) == (other.state, other.sha256) and \
            (self.state != "file" or self.ident == other.ident)


def kind_of(x):
    """What a JSON or TOML value is, in words (not the name that Python has for it)."""
    return ("nothing (null)" if x is None else "true or false" if isinstance(x, bool) else "a number" if isinstance(x, (int, float)) else "a text" if isinstance(x, str) else
            "a list" if isinstance(x, (list, tuple)) else "an object" if isinstance(x, dict) else "a value of an unknown kind")


def absolute(path):
    """A path this server's own code or its caller names, made absolute without touching its links or `..` (which only
    the file system can follow). Paths recorded in files are never completed like this: see `_resolved`."""
    p = str(path)
    return p if os.path.isabs(p) else os.path.abspath(p)


def observe(path, keep=False, limit=None):
    """One read of the regular file at `path` (already resolved: a link found there now is not followed). The digest is
    of exactly the bytes read, through one descriptor, and `ident` is that descriptor's file. Never raises."""
    try:
        fd = os.open(path, _FLAGS)
    except (FileNotFoundError, NotADirectoryError):
        return File(path, "missing", error="it does not exist", limit=limit)
    except (OSError, ValueError) as e:                             # ValueError: an embedded NUL in an edited path
        return File(path, "unreadable", error=getattr(e, "strerror", None) or str(e), limit=limit)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return File(path, "unreadable", error="not a regular file", limit=limit)
        if limit is not None and st.st_size > limit:
            return File(path, "too_large", size=st.st_size, error=f"larger than {limit} bytes", limit=limit)
        h, chunks, n = hashlib.sha256(), [], 0
        while True:
            b = os.read(fd, _CHUNK)
            if not b:
                break
            h.update(b)
            n += len(b)
            if keep:
                chunks.append(b)
        return File(path, "file", h.hexdigest(), n, (st.st_dev, st.st_ino), b"".join(chunks) if keep else None,
                    limit=limit)
    except OSError as e:
        return File(path, "unreadable", error=e.strerror or str(e), limit=limit)
    finally:
        os.close(fd)


def _resolved(declared):
    """The file a declared path leads to now, or None when it is not an absolute path (nothing is ever looked up
    relative to the server's own folder)."""
    try:
        return os.path.realpath(declared) if os.path.isabs(declared) else None
    except (OSError, ValueError):
        return None


def _meta(path):
    """What the file system says about `path` now. The same answer before and after a read: nothing was edited, put
    there or taken away in between (each of these sets the inode's change time, which programs cannot set back; the
    resolution is that of the file system's clock)."""
    try:
        s = os.lstat(path)
    except (OSError, ValueError) as e:
        return type(e).__name__, getattr(e, "errno", None)
    return s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns


class Snapshot:
    """The one set of observations behind an answer (module docstring)."""

    def __init__(self):
        self.began = time.time()        # nothing in it is older than this
        self._names = {}                # path as declared -> resolved path, or None
        self._files = {}                # resolved path -> File
        self._lists = {}                # label -> (function, what it returned, which new entries matter)
        self._frozen = False

    # ---- observing: each declared path once, each file once
    def resolve(self, declared):
        """The one file `declared` leads to in this snapshot (its resolved path), or None."""
        if not isinstance(declared, str) or not declared:
            return None
        if declared not in self._names:
            self._late(declared)
            self.attend(declared)
            self._names[declared] = _resolved(declared)
        return self._names[declared]

    def attend(self, declared):
        """Called just before a declared path is looked at for the first time."""

    def disregard(self, declared):
        """Called when a path that was attended to turns out not to matter."""

    def file(self, declared, keep=False, limit=None):
        """The one observation of the file `declared` leads to. `keep`: with its bytes (a document)."""
        path = self.resolve(declared)
        if path is None:
            return File(declared, "unreadable", error="not an absolute path to a file")
        if keep and limit is None:
            limit = MAX_DOCUMENT_BYTES
        f = self._files.get(path)
        if f is None:
            self._late(declared)
            f = self._files[path] = observe(path, keep, limit)
        elif keep and f.state == "file" and f.data is None:
            # only its digest was asked for so far (or its bytes were released): the bytes read now must be the ones
            # digested then, so a second version never enters the snapshot
            self._late(declared)
            g = observe(path, True, limit)
            if g.state == "too_large":
                return g                                               # not a document; its digest stays what it was
            if not g.same(f):
                raise Changed(f"{os.path.basename(declared)} changed while it was read")
            f = self._files[path] = g
        return f

    def adopt(self, declared, data):
        """Bytes the caller has already read from `declared` are this snapshot's observation of it."""
        path, sha = self.resolve(declared), hashlib.sha256(data).hexdigest()
        if path is None:
            return
        f = self._files.get(path)
        if f is None:
            self._late(declared)
            m = _meta(path)
            self._files[path] = File(path, "file", sha, len(data), m[:2] if len(m) > 2 else None, data)
        elif f.sha256 != sha:
            raise Changed(f"{os.path.basename(declared)} changed while it was read")

    def consider(self, declared, wanted):
        """Look at a file the answer may turn out not to rest on. True when `wanted(its bytes)`: that look is then the
        snapshot's observation of it. A file that is not wanted leaves no trace."""
        new = declared not in self._names
        if new:
            self.attend(declared)
        path = self._names.get(declared) or _resolved(declared)
        f = path and (self._files.get(path) or observe(path, True, MAX_DOCUMENT_BYTES))
        if f is None or f.data is None or not wanted(f.data):
            if new:
                self.disregard(declared)
            return False
        self._late(declared)
        self._names[declared] = path
        self._files[path] = f
        return True

    def digest(self, declared):
        """SHA-256 of the file `declared` leads to, or None (missing or unreadable)."""
        return self.file(declared).sha256

    def read(self, declared, limit=None):
        """The bytes read once, or None (missing, unreadable or too large)."""
        return self.file(declared, True, limit).data

    def listing(self, label, fn, matters):
        """The files of a folder an answer chooses from (`fn()`), listed once. Later a new file for which
        `matters(path)` holds is a difference; the files that were looked at are compared as files, the others did not
        matter."""
        if label not in self._lists:
            self._late(label)
            self._lists[label] = (fn, fn(), matters)
        return self._lists[label][1]

    def release(self, declared):
        """Forget the bytes of a document that is not needed any more; its digest stays (many results, one snapshot)."""
        f = self._files.get(self._names.get(declared))
        if f is not None and f.data is not None:
            self._files[f.path] = File(f.path, f.state, f.sha256, f.size, f.ident, None, f.error, f.limit)

    def freeze(self):
        """No more observations: whatever is computed from here on rests on this snapshot alone."""
        self._frozen = True

    def _late(self, declared):
        if self._frozen:
            raise LateObservation(f"{declared!r} was not observed before the snapshot was frozen")

    # ---- comparing with the disk
    def differences(self):
        """[] when the disk matches this snapshot, else one sentence per declared path that does not.

        One instant for all of it, the moment the declared paths are resolved again: before it the metadata of each file
        is taken and the file is hashed, after it the metadata of each file is taken once more. Equal metadata before
        and after mean that the bytes hashed were that file's bytes the whole time in between. A file whose metadata
        moved is hashed again (new metadata with the same bytes is no difference). Not seen: a link or a folder alias
        redirected and put back between two looks, and anything after the last look."""
        seen = {}
        for _ in range(_ROUNDS):
            bad = {}
            for path, f in self._files.items():
                m = _meta(path)
                if seen.get(path) != m:
                    now = observe(path, limit=f.limit)
                    if not now.same(f):
                        bad[path] = _why(f, now)
                    seen[path] = m
            out = [f"{os.path.basename(n)} {bad[p]}" for n, p in self._names.items() if p in bad]
            for n, p in self._names.items():
                now = _resolved(n)
                if now != p:
                    out.append(f"{os.path.basename(n)} leads to another file now ({_short(now)}, it was {_short(p)})")
            for label, (fn, was, matters) in self._lists.items():
                out += [f"{_short(x)} appeared in {label}" for x in fn() if x not in was and matters(x)]
            if out:
                return sorted(set(out))
            if all(_meta(p) == m for p, m in seen.items()):
                return []
        return ["a file kept changing while it was compared"]


def _short(p):
    return os.path.basename(str(p)) if p else "no file"


def _why(was, now):
    if was.state == "missing":
        return "appeared"
    if now.state == "missing":
        return "no longer exists"
    if now.state != "file":
        return f"cannot be read any more ({now.error})"
    if was.state != "file" or now.sha256 != was.sha256:
        return "changed"
    return "was replaced by another file"
