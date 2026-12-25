"""Run provenance of checker results (phase 13, lane Q D1; brief Milestone 7: "imported results cannot impersonate
current verification"). Lead-owned.

A result file says what it checked (project and input hashes) but nothing binds its own content: a hand-edited or
imported result whose input hashes still match looked current. Every result written by a Workbench job now gets a run
record next to it, `<result>.run.json`, holding the result's SHA-256, the job, a nonce and an HMAC-SHA256 under a
per-installation key (`<app home>/provenance.key`, created once, mode 0600). `check()` says:

  run       the record verifies and the result bytes are the ones the job wrote: eligible to be the current verdict
  altered   a record exists but does not verify, or the result changed after the run
  imported  no record: written elsewhere (another machine, the CLI, a shipped example, a copy)

Only `run` results are presented as a project's current verification; the others are shown, labelled, as recorded.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import hmac
import json
import os
import secrets
import uuid
from pathlib import Path
from typing import NamedTuple

from .custody import Snapshot, absolute

SCHEMA = "motioncheck.workbench-run/1"
SUFFIX = ".run.json"
_UMASK = os.umask(0o022)                   # (it can only be asked for by setting it: once, while this module is loaded)
os.umask(_UMASK)


def _home():
    return Path(os.environ.get("MOTIONCHECK_APP_HOME", Path.home() / ".motioncheck-app"))


def _key():
    p = _home() / "provenance.key"
    try:
        k = p.read_bytes()
        if len(k) >= 32:
            return k
    except OSError:
        pass
    p.parent.mkdir(parents=True, exist_ok=True)
    k = secrets.token_bytes(32)
    tmp = p.with_name(f".{p.name}.{secrets.token_hex(4)}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(k)
    try:
        os.link(tmp, p)                      # never replace a key another process created meanwhile
    except FileExistsError:
        pass
    finally:
        os.unlink(tmp)
    return p.read_bytes()


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _mac(body):
    msg = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(_key(), msg, hashlib.sha256).hexdigest()


def record_path(result_path):
    return Path(str(result_path) + SUFFIX)


def sign(result_path, *, job_id, argv, verdict, project=None, basis=None, python=None, result_sha256=None, held=None):
    """Write the run record of a result or comparison a Workbench job just produced. `basis` lists the results the
    output rests on (a run's baseline; a comparison's before and after) with their own provenance at submission
    (P13-E6): a comparison is only as current as the results it compares. `result_sha256`: the digest of the exact
    bytes the job classified (Phase 15, review rc1 W1); the record binds those bytes, not a later read of the path.
    `held` (Phase 17): {"unchanged": did every file of the run stay the same file with the same content while it ran
    (watch.py), "why": why that is not known, "unseen": what is in its STEP files and not in the result, or None, "rules":
    by which rules that was looked for (contents.RULES),
    "lock": {"file", "sha256"} of the project's lock file or None}."""
    body = {"schema": SCHEMA, "result": Path(result_path).name,
            "result_sha256": result_sha256 if result_sha256 else _sha(result_path),
            # Phase 14 (audit A02): the record names where the run wrote the result; a copy elsewhere is a copy
            "result_path": os.path.realpath(result_path),
            "job_id": job_id, "nonce": uuid.uuid4().hex, "verdict": verdict, "argv": list(argv),
            "project": project, "finished_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
            "python": python}
    # always present (P13-E7): a record without `basis` predates baseline tracking and is read fail-closed
    body["basis"] = [{"role": b["role"], "file": b["file"], "sha256": b["sha256"], "provenance": b["provenance"]}
                     for b in basis or ()]
    # always present, too (Phase 17): only a run that says so was watched
    body["held"] = {"unchanged": False, "why": "the run did not say", "lock": None, **(held or {})}
    rec = dict(body, hmac=_mac(body))
    rp = record_path(result_path)
    tmp = rp.with_name(f".{rp.name}.{secrets.token_hex(4)}.tmp")
    tmp.write_text(json.dumps(rec, indent=1), "utf-8")
    os.replace(tmp, rp)
    return str(rp)


def _embeds_comparison_bytes(data):
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False
    return isinstance(doc, dict) and doc.get("kind") == "motioncheck.project_result" and bool(doc.get("comparison"))


_REC_TYPES = {"schema": str, "result": str, "result_sha256": str, "job_id": str, "nonce": str, "argv": list,
              "finished_at": str, "hmac": str}


def _no_repeats(items):
    d = dict(items)
    if len(d) != len(items):
        raise ValueError("a repeated key")
    return d


def check_bytes(result_path, data, snapshot=None):
    """Provenance of exactly `data`, the bytes the caller read from `result_path` (Phase 14 P1, rc6 W1). The run record
    is read once (in the caller's custody.Snapshot when it has one, Phase 17) and validated strictly: any record that is
    not a well-typed object of this schema, does not verify, names another file or vouches for other bytes makes
    `data` altered. Never raises for file content. Returns {"status": run|altered|imported, "code", "why", "record"}."""
    snap = snapshot if snapshot is not None else Snapshot()
    name = os.path.basename(str(result_path))
    f = snap.file(absolute(record_path(result_path)), True)
    if f.state == "missing":
        return {"status": "imported", "code": "no_run_record", "record": None,
                "why": "not produced by a run of this Workbench (no run record): shown as recorded, never as the "
                       "project's current verification"}
    if f.state != "file":
        return {"status": "altered", "code": "run_record_unreadable", "record": None,
                "why": f"the run record of {name} cannot be read ({f.error}): not the project's current verification"}
    try:
        rec = json.loads(f.data.decode("utf-8"), object_pairs_hook=_no_repeats)
    except (UnicodeDecodeError, ValueError, RecursionError):
        rec = None
    if not isinstance(rec, dict):
        return {"status": "altered", "code": "run_record_malformed", "record": None,
                "why": f"the run record of {name} is not a record (malformed or replaced): not the project's current "
                       "verification"}
    bad = [k for k, t in _REC_TYPES.items() if not isinstance(rec.get(k), t)]
    if "basis" in rec and not (isinstance(rec["basis"], list) and all(isinstance(b, dict) for b in rec["basis"])):
        bad.append("basis")
    if "held" in rec and not isinstance(rec["held"], dict):
        bad.append("held")
    if bad or rec.get("schema") != SCHEMA:
        return {"status": "altered", "code": "run_record_malformed", "record": None,
                "why": f"the run record of {name} is malformed (" + ", ".join(bad or ["schema"]) + "): not the "
                       "project's current verification"}
    try:
        body = {k: v for k, v in rec.items() if k != "hmac"}
        ok = hmac.compare_digest(rec["hmac"], _mac(body))
    except (TypeError, ValueError):
        ok = False
    if not ok:
        return {"status": "altered", "code": "run_record_invalid", "record": None,
                "why": f"the run record of {name} does not verify (edited, or written by another installation): not "
                       "the project's current verification"}
    if rec["result"] != Path(result_path).name:
        return {"status": "altered", "code": "run_record_other_file", "record": None,
                "why": f"the run record of {name} belongs to another result file"}
    if rec["result_sha256"] != hashlib.sha256(data).hexdigest():
        return {"status": "altered", "code": "result_changed", "record": None,
                "why": f"{name} was changed after the run that wrote it"}
    if not isinstance(rec.get("result_path"), str):
        return {"status": "imported", "code": "record_without_path", "record": None,
                "why": "the run record predates path binding: shown as recorded; re-run for a current result"}
    if rec["result_path"] != snap.resolve(absolute(result_path)):
        return {"status": "imported", "code": "copied_run", "record": None,
                "why": "an authentic run result, copied from where its run wrote it "
                       f"({os.path.basename(os.path.dirname(rec['result_path']))}/): shown as recorded"}
    return {"status": "run", "code": None, "why": None, "record": rec}


def check(result_path, snapshot=None):
    """Compatibility wrapper (phase 13 callers): reads the result once and judges exactly those bytes."""
    snap = snapshot if snapshot is not None else Snapshot()
    f = snap.file(absolute(result_path), True, limit=1 << 40)
    data = f.data
    if data is None:
        return {"status": "altered", "why": f"the result cannot be read ({f.error})"}
    pv = check_bytes(result_path, data, snap)
    if pv["status"] != "run":
        return {"status": pv["status"], "why": pv["why"], "code": pv.get("code")}
    rec = pv["record"]
    out = {"status": "run", "why": None, "job_id": rec.get("job_id"), "finished_at": rec.get("finished_at")}
    if "basis" not in rec and _embeds_comparison_bytes(data):
        # P13-E7 (lane Q observation): a record from before baseline tracking cannot vouch for the baseline of the
        # comparison inside its result: the run's own verdict stays current, the comparison is shown as recorded
        out["baseline"] = {"status": "imported",
                           "why": "the run record predates baseline tracking: the baseline of the revision comparison "
                                  "inside this result is unknown, and the comparison is shown as recorded; run the "
                                  "revision again for one whose baseline is known"}
        return out
    weak = [b for b in rec.get("basis") or [] if isinstance(b, dict) and b.get("provenance") != "run"]
    if weak:
        names = ", ".join(f"{os.path.basename(str(b.get('file')))} ({b.get('provenance')})" for b in weak)
        if any(b.get("role") in ("before", "after") for b in weak):
            # P13-E6: a comparison of a result this Workbench did not run is itself not current evidence
            return {"status": "imported", "basis": weak,
                    "why": f"compares a result this Workbench did not run ({names}): it is shown as recorded, "
                           "and says nothing about the current design"}
        out["baseline"] = {"status": weak[0].get("provenance"),
                           "why": f"the baseline {names} was not a run of this Workbench: the revision comparison "
                                  "inside this result is shown as recorded"}
    return out


FILE_SUFFIX = ".claim.json"


def sign_file(path, *, schema, extra=None):
    """Signed record for a file the Workbench wrote (Phase 14): binds the bytes read from `path` NOW. Phase 16: not used
    for reports any more (a later read can see another writer's bytes: review rc3 W1); reports use sign_bytes()."""
    body = {"schema": schema, "file": Path(path).name, "sha256": _sha(path), "nonce": uuid.uuid4().hex,
            "written_at": _dt.datetime.now(_dt.timezone.utc).isoformat(), "extra": extra or {}}
    rec = dict(body, hmac=_mac(body))
    rp = Path(str(path) + FILE_SUFFIX)
    tmp = rp.with_name(f".{rp.name}.{secrets.token_hex(4)}.tmp")
    tmp.write_text(json.dumps(rec, indent=1), "utf-8")
    os.replace(tmp, rp)
    return str(rp)


def sign_bytes(path, data, *, schema, extra=None, dir_fd=None):
    """Phase 16 (review rc3 W1): the signed record of a file the Workbench just wrote, bound to `data` — the exact byte
    string the writer produced — never to a later read of `path`. The record is created exclusively: an existing record
    (another writer's, or one planted at this name) is never replaced (FileExistsError). Returns (record path, record
    bytes) so that the caller can confirm, later, that the record on disk is still the one it wrote.
    `dir_fd` (Phase 17): the open folder the file was written into; the record then lands in that folder, whatever its
    path has been made to lead to since."""
    body = {"schema": schema, "file": Path(path).name, "sha256": hashlib.sha256(data).hexdigest(),
            "nonce": uuid.uuid4().hex, "written_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
            "extra": extra or {}}
    rec = json.dumps(dict(body, hmac=_mac(body)), indent=1).encode("utf-8")
    rp = str(path) + FILE_SUFFIX
    d = open_folder(os.path.dirname(absolute(path))) if dir_fd is None else dir_fd
    try:
        fd = create_file(os.path.basename(rp), d)
        try:
            write_all(fd, rec)
        except BaseException:
            remove_file(os.path.basename(rp), d, os.fstat(fd))          # half a record is no record
            raise
        finally:
            os.close(fd)
        _fsync(d)
    finally:
        if dir_fd is None:
            os.close(d)
    return rp, rec


# ---- writing into one folder, held open: names are created and removed there, not where a path leads by now
def open_folder(path):
    return os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0))


def create_file(name, dir_fd):
    """Descriptor of a new file `name` in the folder; FileExistsError for any existing name, a link too. Nobody else can open it
    before it is complete and has its date (write_all; open_up). A page that could was changed and put back between its last byte
    and the look at its date, on a busy machine (Phase 17, lane QA)."""
    return os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) |
                   getattr(os, "O_CLOEXEC", 0), 0, dir_fd=dir_fd)


def open_up(fd):
    """The ordinary permissions for a file of create_file. (A volume without any, like exFAT, had it open all the time: there the
    instant between the last byte and the look at the date is left.)"""
    try:
        os.fchmod(fd, 0o644 & ~_UMASK)
    except OSError:
        pass


class Written(NamedTuple):
    st_dev: int
    st_ino: int
    st_mtime_ns: int                       # the date of this write, taken before the file goes to the disk (that takes a while):
                                           # when it has a later one, somebody else has written to it


def write_all(fd, data):
    """Write `data` and return which file that is (Written): on exFAT and FAT an empty file has no number of its own yet."""
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]
    date = os.fstat(fd).st_mtime_ns
    open_up(fd)
    os.fsync(fd)
    st = os.fstat(fd)
    return Written(st.st_dev, st.st_ino, date)


def remove_file(name, dir_fd, mine):
    """Remove `name` from the folder if it is still the file `mine` (a stat), never another writer's."""
    try:
        now = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        if (now.st_dev, now.st_ino) == (mine.st_dev, mine.st_ino):
            os.unlink(name, dir_fd=dir_fd)
    except OSError:
        pass


def _fsync(fd):
    try:
        os.fsync(fd)
    except OSError:
        pass


def check_file(path, data, *, schema):
    """True when the signed record next to `path` vouches for exactly `data` under `schema`. Never raises."""
    try:
        rec = json.loads(Path(str(path) + FILE_SUFFIX).read_text("utf-8"))
        if not isinstance(rec, dict) or rec.get("schema") != schema or not isinstance(rec.get("hmac"), str):
            return False
        body = {k: v for k, v in rec.items() if k != "hmac"}
        return (hmac.compare_digest(rec["hmac"], _mac(body)) and rec.get("file") == Path(path).name
                and rec.get("sha256") == hashlib.sha256(data).hexdigest())
    except (OSError, ValueError, TypeError):
        return False
