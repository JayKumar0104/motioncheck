"""Did these files stay what they are while a run or an export read them? (Phase 17, contract R1-R3.)

A checker opens its files more than once: it loads a STEP file in one read and hashes it in another. Digests taken
before and after the run are equal even when another file stood at the path in between, so a result could carry the
verdict of one file and the digest of another: a CURRENT PASS for a design that fails. Digests cannot tell; time stamps
move for harmless reasons (a Finder label, a sync client) and can be put back.

`Watch(files)` asks the kernel instead (kqueue, EVFILT_VNODE). From before the run it holds a descriptor (events only)
on every component of every declared path: each folder, each link, what each link leads to, and the file. To make a path
lead elsewhere one of them must be renamed, deleted or replaced; to change the content somebody must write to the file.
Both are reported for the component itself, whoever does it, under whatever name, however short it lasts, and nothing of
it is lost before the next look. So silence after the last digest means: every path led to the same file, with the
content that was digested, for the whole run.

What does not count: labels, extended attributes, permissions, dates (NOTE_ATTRIB) and anything that happens to other
files in the same folders. Found by experiment (macOS 26, APFS, HFS+, exFAT, FAT; tests/test_phase17_watch.py):

- a volume mounted over a folder of the path is not reported for that folder. The kernel does announce mounts, which
  ends a `wait()` at once: every path is then followed again, while the volume is still there. One that is gone before
  that has marked the folder above its mount point as written, but so does any other change in that folder, and nothing
  tells them apart afterwards. So a volume that came and went between two looks counts together with anything written
  into a folder above another folder of the path meanwhile, although the two may have nothing to do with each other
  (macOS mounts and unmounts its own assets all the time);
- on HFS+ two files can exchange their contents (exchangedata) with nothing but NOTE_ATTRIB, and a compressed file has
  its content in an attribute: for these files an attribute counts as a change;
- removing or renaming ANOTHER hard link of the file is reported like removing the file: it counts, although nothing
  changed;
- not reported in time: a change through a shared writable memory mapping that is put back the same way. A change that
  stays is found by the digest.

No watch (another system, a file system that is not local, a folder that cannot be opened, too few descriptors) is said
in `why`: such a run proves nothing about its files, and its result is never current.

An export of a report learns only while it reads which files it rests on. It opens an empty watch and calls `add(path)` for
each path just before it looks at it for the first time; from there on the same holds. A path that leads nowhere is held
as far as it goes: whatever is written into the folder where the rest would appear counts, because it may have been there
for a moment (not in `ours`, the folder the export writes into: there only a file that stays is noticed).

`unseen()` finds what no watch can. An assembly saved as several STEP files: the reader opens the others by itself; the
checker does not say so and records nothing of them, so a result cannot show that one of them is another. A body or a use
of a part that the reader does not hand over (contents.py): the checker does not mention that either, and a move through
it would PASS. And components without a solid, which no check covers.
"""
from __future__ import annotations

import errno
import os
import re
import select
import stat
import time

EVERY_S = 0.05                                  # how long a run in progress goes on between two looks, at most
KINDS = ("apfs", "hfs", "exfat", "msdos")       # local file systems whose every change passes through this kernel
_EVTONLY = getattr(os, "O_EVTONLY", 0)          # opened for events only: never in the way of an unmount
_FS, _MOUNT, _UNMOUNT = -9, 0x8, 0x10           # <sys/event.h> EVFILT_FS; <sys/mount.h> VQ_MOUNT, VQ_UNMOUNT
_COMPRESSED = 0x20                              # <sys/stat.h> UF_COMPRESSED
_MNT_LOCAL = 0x1000                             # <sys/mount.h>
_ROUNDS, _LINKS = 5, 40
UNTOLD = ("a volume came and went in an instant, and something was written into a folder above these files meanwhile: nothing "
          "tells whether it covered one of them for that moment")


class Unwatchable(Exception):
    """Why these files cannot be watched."""


def _notes(*names):
    return sum(getattr(select, "KQ_NOTE_" + n, 0) for n in names)


_GONE, _WRITTEN = _notes("DELETE", "RENAME", "REVOKE"), _notes("WRITE", "EXTEND")
_ATTRIB, _REVOKED = _notes("ATTRIB"), _notes("REVOKE")
_OTHER = 1 << 40                                # no note of the kernel: found at its place was another one


def components(path, missing=False):
    """{physical path: (device, inode, "folder" | "link" | "file")} of everything `path` passes through, from the root
    to the file, as the kernel follows it: links and `..` included. Where it ends too early: raises OSError, or with
    `missing` the last folder there is becomes the "place" where the rest is missing."""
    st = os.lstat("/")
    out, at, todo, links = {"/": (st.st_dev, st.st_ino, "folder")}, "/", path.split("/")[::-1], 0
    while todo:
        name = todo.pop()
        if name in ("", "."):
            continue
        if name == "..":
            at = os.path.dirname(at)
            continue
        p = os.path.join(at, name)
        try:
            st = os.lstat(p)
        except (FileNotFoundError, NotADirectoryError):
            if not missing:
                raise
            out[at] = (*out[at][:2], "place" if out[at][2] == "folder" else out[at][2])
            return out
        kind = "link" if stat.S_ISLNK(st.st_mode) else "folder" if stat.S_ISDIR(st.st_mode) else "file"
        out[p] = (st.st_dev, st.st_ino, kind)
        if kind == "link":
            links += 1
            if links > _LINKS:
                raise OSError(errno.ELOOP, os.strerror(errno.ELOOP), path)
            to = os.readlink(p)
            at = "/" if to.startswith("/") else at
            todo.extend(to.split("/")[::-1])
        else:
            at = p
    return out


def other_files(files):
    """None, or which of these STEP files refer to further files (ISO 10303-21 entity DOCUMENT_FILE; the reader looks for its
    first text as a file beside the STEP file, and takes parts from it; that it is a drawing cannot be told for certain)."""
    mark, out = b"DOCUMENT_FILE", []
    for f in files:
        try:
            with open(f, "rb") as fh:
                last, found = b"", False
                while not found and (b := fh.read(1 << 20)):
                    found, last = mark in last + b, b[-len(mark):]
                fh.seek(0)
                names = re.findall(mark + rb"[^';]*'([^']*)'", fh.read()) if found else []
        except OSError:
            continue                                                    # unreadable: the run says so itself
        if found:
            more = ", ".join(sorted({n.decode("utf-8", "replace") for n in names})[:6])
            out.append(f"{os.path.basename(f)} refers to other files{f' ({more})' if more else ''}")
    return "; ".join(out) + (", which no result records, and a part may be in one of them: export it as one STEP file, without "
                             "references to other files or documents") if out else None


def unseen(files):
    """None, or what is in these files and in no result of a check of them (one sentence). `files`: exactly the ones a
    check has read as STEP. Each is looked at by the importer the check used, whatever it looks like: how a file begins
    says nothing about what the importer makes of it (review rc1, W1: 4100 blanks before the first word)."""
    files = list(files)
    out = other_files(files)
    if out:
        return out
    said = []
    for f in files:
        name = os.path.basename(f)
        try:
            from .contents import few
            from .geometry import contents_of                           # once per content, in a child process
            c = contents_of(f)
        except Exception as e:  # noqa: BLE001 - not knowing is a reason, too
            said.append(f"whether the checker saw everything in {name} is not known ({type(e).__name__}: {e})")
            continue
        if c is None:
            said.append(f"whether the checker saw everything in {name} is not known (it could not be read a second time)")
            continue
        said.extend(f"{name} {what}" for _, what in c.left_over())
        for names, what in ((c.empty, "without any geometry that could be read, or of curves and points alone"),
                            (c.surfaces, "of surfaces alone")):
            if names:
                said.append(f"{name} has components {what}, which no check covers ({few(names)}): leave them out of the "
                            "export")
    return "; ".join(said) or None


def file_system(fd):
    """(name of the file system an open file is on, is it local)."""
    import ctypes

    class Statfs(ctypes.Structure):             # struct statfs with 64-bit inodes, <sys/mount.h>
        _fields_ = [("bsize", ctypes.c_uint32), ("iosize", ctypes.c_int32), ("counts", ctypes.c_uint64 * 5),
                    ("fsid", ctypes.c_int32 * 2), ("owner", ctypes.c_uint32), ("type", ctypes.c_uint32),
                    ("flags", ctypes.c_uint32), ("subtype", ctypes.c_uint32), ("name", ctypes.c_char * 16),
                    ("names", ctypes.c_char * 2048), ("rest", ctypes.c_uint32 * 8)]
    libc, out = ctypes.CDLL(None, use_errno=True), Statfs()
    if (getattr(libc, "fstatfs$INODE64", None) or libc.fstatfs)(fd, ctypes.byref(out)) != 0:
        raise Unwatchable(f"its file system cannot be identified ({os.strerror(ctypes.get_errno())})")
    return out.name.decode("ascii", "replace"), bool(out.flags & _MNT_LOCAL)


class Watch:
    """Watches `files` (absolute paths as declared) from `with` to the end of it. `why` is None while they are watched,
    else why nothing is known about them. `wait()` during the run, again and again; `changes()` once after the last digest.
    Never raises."""

    def __init__(self, files=()):
        self.files = list(dict.fromkeys(files))
        self.why = "they were not watched"
        self.ours = set()                       # physical folders this program itself writes into meanwhile
        self._kq, self._mounts = None, None     # what the kernel reports; and of that, only volumes that come and go
        self._fds = {}                          # descriptor -> (component, notes that count for it)
        self._above = set()                     # folders in which another folder of a path is
        self._held, self._systems = {}, {}      # component -> (device, inode, descriptor); device -> its file system
        self._start = {}                        # declared path -> its components at the start
        self._seen = {}                         # component -> what happened to it

    def __enter__(self):
        return self.open()

    def open(self):
        """Hold every component of every path. Whatever happens from here on is seen."""
        try:
            if not hasattr(select, "kqueue"):
                raise Unwatchable("this system does not report changes of files")
            if not all(os.path.isabs(f) for f in self.files):
                raise Unwatchable("a path is not absolute")
            for _ in range(_ROUNDS):
                self._start = {f: components(f) for f in self.files}
                held = self._hold(self._parts())
                self._take()
                self._seen = {}                 # before the run: only what is there from here on matters
                if held and {f: components(f) for f in self.files} == self._start:
                    self.why = None             # held and still the same: whatever moves from here on is reported
                    return self
                self.close()
            raise Unwatchable("the folders on their paths kept changing")
        except Exception as e:  # noqa: BLE001 - a run is never lost to its watch; its result is not current then
            self._lost(e)
        return self

    def add(self, path):
        """Watch one more path from here on, as it leads now, or as far as it leads."""
        if self._kq is None or path in self._start:
            return
        try:
            if not os.path.isabs(path):
                raise Unwatchable("a path is not absolute")
            self._take()                        # what was written so far into a folder it is missing in does not matter
            for _ in range(_ROUNDS):
                walk = components(path, True)
                if self._hold(walk) and components(path, True) == walk:
                    self._start[path] = walk
                    self.files.append(path)
                    return
            raise Unwatchable(f"the folders on the path of {os.path.basename(path)} kept changing")
        except Exception as e:  # noqa: BLE001 - as above
            self._lost(e)

    def drop(self, path):
        """What happens to this path does not matter after all."""
        if self._start.pop(path, None) is not None:
            self.files.remove(path)

    def _lost(self, e):
        """From here on nothing is known about any of them, and why."""
        if isinstance(e, Unwatchable):
            self.why = str(e)
        elif isinstance(e, OSError):
            what = os.path.basename(str(e.filename or "")) or "a file"
            self.why = (f"too many files at once ({len(self.files)})" if e.errno in (errno.EMFILE, errno.ENFILE) else
                        f"{what} cannot be opened ({e.strerror or e})")
        else:
            self.why = f"{type(e).__name__}: {e}"
        self.close()

    def __exit__(self, *exc):
        self.close()

    def close(self):
        """Give every descriptor back."""
        fds, kqs = list(self._fds), [self._kq, self._mounts]
        self._fds, self._held, self._above, self._kq, self._mounts = {}, {}, set(), None, None
        for fd in fds:
            os.close(fd)
        for kq in kqs:
            if kq is not None:
                kq.close()

    __del__ = close

    def _parts(self):
        return {p: c for walk in self._start.values() for p, c in walk.items()}

    def _hold(self, parts):
        """Register these components, too. False when one was already another file than the one just looked at."""
        self._room(len(self._fds) + len(parts))
        on = select.KQ_EV_ADD | select.KQ_EV_CLEAR
        if self._kq is None:
            self._kq, self._mounts = select.kqueue(), select.kqueue()
            for kq in (self._kq, self._mounts):
                kq.control([select.kevent(1, _FS, on, _MOUNT | _UNMOUNT)], 0)
        self._above |= {os.path.dirname(p) for p, (_, _, kind) in parts.items() if kind in ("folder", "place") and p != "/"}
        for p, (dev, ino, kind) in parts.items():
            if p in self._held:
                was, fd = self._held[p][:2], self._held[p][2]
                if was != (dev, ino):
                    self._seen[p] = self._seen.get(p, 0) | _OTHER       # another one than the one held for the others
                elif kind == "place":
                    self._fds[fd] = (p, self._fds[fd][1] | _WRITTEN)
                continue
            try:
                fd = os.open(p, _EVTONLY | os.O_CLOEXEC | os.O_NONBLOCK | (
                    os.O_SYMLINK if kind == "link" else os.O_NOFOLLOW))
            except OSError as e:
                if e.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
                    return False                                        # it went, or became a link, just now
                raise
            self._fds[fd] = (p, 0)
            st = os.fstat(fd)
            if (st.st_dev, st.st_ino) != (dev, ino):
                del self._fds[fd]
                os.close(fd)
                return False
            if dev not in self._systems:
                self._systems[dev] = file_system(fd)
            fs, local = self._systems[dev]
            if fs not in KINDS or not local:
                raise Unwatchable(f"{os.path.basename(p)} is on a file system that does not report every change ({fs})")
            count = _GONE | (_WRITTEN if kind in ("file", "place") else 0)
            if kind == "file" and (fs == "hfs" or getattr(st, "st_flags", 0) & _COMPRESSED):
                count |= _ATTRIB
            self._fds[fd], self._held[p] = (p, count), (dev, ino, fd)
            self._kq.control([select.kevent(fd, select.KQ_FILTER_VNODE, on, count | _WRITTEN)], 0)
        return True

    @staticmethod
    def _room(n):
        """Descriptors for `n` components: a server started from the Finder may open only 256 files."""
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        need = n + 256
        if soft != resource.RLIM_INFINITY and soft < need:
            try:
                resource.setrlimit(resource.RLIMIT_NOFILE, (
                    need if hard == resource.RLIM_INFINITY else min(need, hard), hard))
            except (ValueError, OSError):
                pass                                                    # opening them says whether it is enough

    def wait(self, seconds):
        """Let `seconds` pass, and look. A volume that comes or goes ends the wait at once: what is mounted is then still
        there to be found, and one that has nothing to do with these files is known to have nothing to do with them."""
        if self._mounts is None:
            time.sleep(seconds)
            return
        try:
            self._mounts.control(None, 1, seconds)
        except Exception as e:  # noqa: BLE001 - as in look()
            self.why = f"the reports of the system could not be read ({type(e).__name__}: {e})"
        self.look()

    def look(self):
        """Take in what the kernel has reported since the last look."""
        if self._kq is None:
            return
        try:
            self._take()
        except Exception as e:  # noqa: BLE001 - what it reported is lost: from here on nothing is known
            self.why = f"the reports of the system could not be read ({type(e).__name__}: {e})"

    def _take(self):
        mounts, marked = 0, False
        while True:
            new = 0
            for e in self._kq.control(None, len(self._fds) + 1, 0):
                if e.filter == _FS:
                    new |= e.fflags & (_MOUNT | _UNMOUNT)
                    continue
                p, count = self._fds[e.ident]
                if e.fflags & count:
                    self._seen[p] = self._seen.get(p, 0) | (e.fflags & count)
                marked |= bool(e.fflags & _WRITTEN) and p in self._above       # by a file, or by a volume over a folder
            if not new:
                break
            mounts |= new
            self._follow()                                              # is a volume mounted over a folder now?
        if mounts == _MOUNT | _UNMOUNT and marked:
            self._seen.setdefault(None, 0)                              # it was somewhere, and went since the last look

    def _follow(self):
        """Is every component still at its place? (A link that is still the same link leads where it led.)"""
        for p, (dev, ino, _) in self._parts().items():
            try:
                st = os.lstat(p)
            except OSError:
                st = None
            if st is None or (st.st_dev, st.st_ino) != (dev, ino):
                self._seen[p] = self._seen.get(p, 0) | _OTHER

    def changes(self):
        """{declared path: what happened to it or on its way} since the start; {} when nothing did, and {the first path:
        UNTOLD} when that is not known. The last look: the question to the kernel is the last thing done, so {} is the
        state of all of them at that one moment."""
        if self._kq is None:
            return {}
        self._follow()
        self.look()
        out = {}
        for f, walk in self._start.items():
            for p, notes in self._seen.items():
                if p in walk:
                    kind = walk[p][2]
                    if kind in ("folder", "link") and not notes & (_GONE | _OTHER):
                        continue                                        # what was written into it matters to others
                    if kind == "place" and not notes & (_GONE | _OTHER):
                        if os.path.exists(f):
                            out.setdefault(f, "it appeared")
                        elif p not in self.ours:
                            out.setdefault(f, f"it is missing, and something was written into the folder "
                                              f"{os.path.basename(p) or p} where it would be")
                        continue
                    out.setdefault(f, _say(p, kind, notes))
        return out or ({next(iter(self._start)): UNTOLD} if None in self._seen and self._start else {})


def _say(p, kind, notes):
    what = "it" if kind == "file" else f"the {'link' if kind == 'link' else 'folder'} {os.path.basename(p) or p} on its path"
    if notes & _REVOKED:
        return "its volume was unmounted"
    if notes & _GONE:
        return f"{what} was renamed, replaced or deleted"
    if notes & _WRITTEN:
        return f"{what} was written to"
    if notes & _ATTRIB:
        return "its attributes changed, which can hide other content in this kind of file"
    return f"{what} was another one for a time"
