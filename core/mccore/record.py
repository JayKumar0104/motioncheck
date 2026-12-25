"""Two records of one problem, compared as a whole (Phase 18): the result that is replayed, and the one of the re-run.

Both have to have the same fields, of the same kinds, with the same values, everywhere. What every run has of its own (a time,
the temporary folder its inputs were copied to) is excepted by the table EXCEPTED alone: an exact place, and a rule that says
which form the value has to have there and why it may differ. No text is searched for something that looks like a path: the
folder of a record is known (`run_folder`), a rule takes exactly this folder out of exactly the place where it was written, and
what remains is compared. A text that a user wrote is never touched, whatever it looks like (D23, Core P2)."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import os
import re
import shlex
from dataclasses import dataclass, field

from . import engine


class Gone:
    """Stands for a value that one of two records does not have. No text can: a record may hold any text (review rc3, C1)."""


NAME = object()                                             # any name, in a path of EXCEPTED (an int stands for any index)
#: the checker's commands that name the project file, up to its name: identity._pin_cmd, project._rebind_cmd (quoted for a shell)
#: a hint sets each between ` `, or is the command itself. A text that only holds the same words somewhere has no command: it is
#: compared as it stands
COMMAND = re.compile(r"(?:^|(?<=`))motioncheck project (?:pin|rebind) (?='?/)")
#: the same words wherever they stand: a hint that has a command may have no other one that names another folder, not even run on to the first
ANYWHERE = re.compile(r"motioncheck project (?:pin|rebind) (?='?/)")
#: the one line of a summary that is a command (project._req_summary). All others can hold words of the user, the name of the project too
COMMAND_LINE = re.compile(r"\s*candidate rebind: (motioncheck project rebind '?/.* --reason \"TEXT\" --confirm)", re.S)
PROJECT_FILE, LOCK_FILE = "project.toml", "project.lock.json"
_NONCE, _HEX64 = re.compile(r"[0-9a-f]{32}"), re.compile(r"[0-9a-f]{64}")
_LIBRARY = re.compile(r"[^/\\\x00-\x1f]+\.(?:so|dylib)")


def canon(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=True)


def printable(text):
    """A text of a record for a line of the report: a half character (JSON can hold one) is written as its code."""
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


def is_number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def text_digest(text):
    return hashlib.sha256(str(text).encode("utf-8", "surrogatepass")).hexdigest()


def run_folder(rec):
    """The temporary folder of the run that wrote a record, or None: the folder of the checker's project file. It counts only
    as a whole path as `check` makes one (absolute, normalised, named mccore-...)."""
    try:
        at = rec["checker"]["result"]["project"]["file"]
        folder, name = os.path.split(at)
        ok = name == PROJECT_FILE and os.path.isabs(at) and os.path.normpath(at) == at and \
            re.fullmatch(r"mccore-.+", os.path.basename(folder), re.S)
    except (KeyError, TypeError, IndexError):
        return None
    return folder if ok else None


@dataclass
class Run:
    """One record, and what its values of its own have to be. `names`: the file names of its STEP copies, slot by slot; `roles`:
    the roles of these inputs."""
    rec: dict
    roles: list
    names: list
    folder: str | None = None

    def __post_init__(self):
        chk = self.rec.get("checker") if isinstance(self.rec.get("checker"), dict) else {}
        self.folder = run_folder(self.rec)
        self.project_digest = text_digest(chk.get("project_text"))
        try:
            self.witness_digest = engine.witness_digest(chk["result"])
        except Exception:  # noqa: BLE001 - a record that is none has no such digest
            self.witness_digest = None

    def files(self):
        return {r: f"{self.folder}/{n}" for r, n in zip(self.roles, self.names)}


# Each rule gives what is left of a value when that which the run has of its own is taken out of it, or None if the value has
# not the form that belongs to its place. Two values may differ when both have the form and the same is left of them.

def _time(run, x):
    # (-0.0 counts: it is what a clock that was set back by less than the last decimal gives, rounded)
    return "time" if is_number(x) and 0 <= x < math.inf else None


def _date(run, x):
    try:
        t = _dt.datetime.fromisoformat(x)
        return "date" if t.isoformat() == x and t.utcoffset() == _dt.timedelta(0) else None
    except (TypeError, ValueError):
        return None


def _nonce(run, x):
    return "nonce" if isinstance(x, str) and _NONCE.fullmatch(x) else None


def _file(name=None):
    """A file of the run: its folder and the name of the project file, the lock file or a STEP copy."""
    def rest(run, x):
        if run.folder is None or not isinstance(x, str):
            return None
        return next((n for n in ([name] if name else run.names) if x == f"{run.folder}/{n}"), None)
    return rest


def _scene(run, x):
    """All STEP copies of the run, as the checker's loader names a scene of several files."""
    return "scene" if run.folder is not None and x == " + ".join(run.files().values()) else None


def _hint(run, x):
    """A hint of the checker with its command for the project file: the folder where the command names it. Not every hint has a
    command: one without it names no folder, and is compared as it stands."""
    whole = x
    if run.folder is None or not _commands(x):
        return None
    path, n = f"{run.folder}/{PROJECT_FILE}", 0
    for command, at in (("motioncheck project pin ", f"{path}`"), ("motioncheck project rebind ", f"{shlex.quote(path)} ")):
        n += x.count(command + at)
        x = x.replace(command + at, command + "\0" + at[-1])
    return x if n == x.count("\0") == len(ANYWHERE.findall(whole)) else None


def _commands(x):
    """How many commands for the project file a hint has."""
    return len(COMMAND.findall(x)) if isinstance(x, str) else 0


def _line(run, x):
    """The same of a line of a summary: only the line that is made for a command has one."""
    m = COMMAND_LINE.fullmatch(x) if isinstance(x, str) else None
    rest = _hint(run, m[1]) if m else None
    return None if rest is None else x[:m.start(1)] + rest


def _names_a_folder(rule, x):
    """Has a value at a place of this rule to name the run's folder? A hint without a command names none."""
    return bool(_commands(x)) if rule == "hint" else bool(isinstance(x, str) and COMMAND_LINE.fullmatch(x)) if rule == "hint line" else True


def _project_text(run, x):
    """The project text the checker was given, without its table of input files, which has to name exactly the run's copies."""
    if run.folder is None or not isinstance(x, str):
        return None
    head, table, rest = x.partition("\n[inputs]\n")             # no text of a user holds a line of its own: they are quoted
    lines = "".join(line + "\n" for line in engine.input_lines(run.files(), run.roles))
    return (head, rest[len(lines):]) if table and rest.startswith(lines) else None


def _project_digest(run, x):
    return "digest" if x == run.project_digest else None


def _witness_digest(run, x):
    return "digest" if run.witness_digest is not None and x == run.witness_digest else None


def library(x):
    """A loaded library that only one of the two processes had (what else a process has loaded is not of the check): the name of a
    file, without a folder, and its SHA-256."""
    return "library" if isinstance(x, dict) and set(x) == {"file", "sha256"} and isinstance(x["file"], str) and \
        _LIBRARY.fullmatch(x["file"]) and isinstance(x["sha256"], str) and _HEX64.fullmatch(x["sha256"]) else None


_RAW = ("checker", "result")
_OP = (*_RAW, "procedures", int, "operations", int, "requirement")
_REQ = ((*_RAW, "requirements", int), _OP)
#: rule -> (what the value has to be, why it may differ, the places)
EXCEPTED = {
    "time": (_time, "how long it took; a number, not negative", (
        ("seconds",), (*_RAW, "seconds"), *((*r, "seconds") for r in _REQ), *((*r, "sections", int, "seconds") for r in _REQ),
        (*_OP, "result", "seconds"), (*_OP, "result", "pairs", int, "seconds"), ("checker", "exact", NAME, "probe_seconds"))),
    "date": (_date, "when the check ran; a date and time in UTC", (("created_at",),)),
    "nonce": (_nonce, "a random number for each run; 32 hex digits", (("nonce",),)),
    "project file": (_file(PROJECT_FILE), "the project text is written into the run's folder", (
        (*_RAW, "project", "file"), (*_OP, "result", "rule", "file"))),
    "lock file": (_file(LOCK_FILE), "the checker looks for a lock file beside the project file; there is none", (
        (*_RAW, "lock", "file"),)),
    "input copy": (_file(), "the inputs are copied to the run's folder; their SHA-256 stands beside and is compared", (
        (*_RAW, "inputs", int, "file"), *((*r, "record", "frame", "inputs", int, "file") for r in _REQ),
        *((*r, "witnesses", int, "inputs", int, "file") for r in _REQ),
        (*_OP, "result", "selection", "moving", int, "file"),
        (*_OP, "result", "assembly", "files", int, "file"),
        (*_OP, "result", "assembly", "placement_cross_check", "files", int, "file"))),
    "input copies": (_scene, "the checker names a scene by all its files; their SHA-256 stands beside and is compared", (
        (*_OP, "result", "assembly", "file"),)),
    "hint": (_hint, "a command that names the project file; the text before and after it is compared", (
        (*_RAW, "parts", int, "next_step"), *((*r, *at) for r in _REQ for at in (
            ("reasons", int, "next_step"), ("reasons", int, "candidate_rebind", "command"),
            ("record", "dependencies", int, "candidate_rebind", "command"), ("record", "gate", "blocking", int, "next_step"),
            ("record", "gate", "blocking", int, "candidate_rebind", "command"))))),
    "hint line": (_line, "the same command, as a line of a summary", (
        (*_RAW, "summary", "lines", int), *((*r, "summary", "lines", int) for r in _REQ))),
    "project text": (_project_text, "its table of inputs names the copies; all other lines are compared", (
        ("checker", "project_text"),)),
    "project digest": (_project_digest, "the SHA-256 of the record's own project text, which names the folder", (
        (*_RAW, "project", "sha256"), (*_OP, "result", "rule", "sha256"))),
    "witness digest": (_witness_digest, "the digest of the record's own witnesses, which name the copies; they are compared", (
        ("witnesses", "digest"),)),
    "library": (lambda run, x: library(x), "a library that only one of the two processes had loaded, not of the kernel or numpy", (
        ("runtime", "native_loaded", NAME),)),
}
_RULE_AT = {at: rule for rule, (_form, _why, places) in EXCEPTED.items() for at in places}
#: the rules whose values name the run's folder, or a digest of a text that does: held together in one record as well
OF_THE_FOLDER = ("project file", "lock file", "input copy", "input copies", "hint", "hint line", "project text", "project digest")


def rule_at(path):
    """The rule of EXCEPTED for this place of a record, or None."""
    key = tuple(int if isinstance(k, int) else k for k in path)
    if key not in _RULE_AT and len(key) > 2:
        key = (*key[:2], NAME, *key[3:])
    return _RULE_AT.get(key)


def place(path):
    out = ""
    for k in path:
        out += f"[{k}]" if isinstance(k, int) else f".{k}" if out else str(k)
    return printable(out)


def walk(x, path=()):
    """(path, value) of every value that holds no other: a text, a number, a flag, null, an empty list or table."""
    if isinstance(x, (dict, list)) and x:
        for k, v in x.items() if isinstance(x, dict) else enumerate(x):
            yield from walk(v, (*path, k))
    else:
        yield path, x


@dataclass
class Comparison:
    """What `compare` did: how many values it compared for identity and how many as numbers, how many of each differ, which were
    excepted by which rule, and what differs: (path, recorded, re-run)."""
    identity: int = 0
    numbers: int = 0
    excepted: list = field(default_factory=list)
    differ: list = field(default_factory=list)

    def value(self, path, a, b, same):
        number = is_number(b) or b is Gone and is_number(a)
        self.numbers += number
        self.identity += not number
        if not same:
            self.differ.append((path, a, b))

    def report(self, old, now):
        wrong = sum(is_number(b) or b is Gone and is_number(a) for _p, a, b in self.differ)
        used = {rule for _p, rule in self.excepted}
        return {
            "identity": {"compared": self.identity, "differ": len(self.differ) - wrong,
                         "what": "names, texts, files, hashes, flags, and which fields there are: the same characters, the same kind"},
            "numbers": {"compared": self.numbers, "differ": wrong, "what": "the same number of the same kind, to the last digit"},
            "excepted": {"count": len(self.excepted),
                         "what": "what each run has of its own; not compared, held to the rule of its place",
                         "rules": {rule: why for rule, (_form, why, _places) in EXCEPTED.items() if rule in used},
                         "places": [{"place": place(p), "rule": rule} for p, rule in self.excepted]},
            "run_folder": {"recorded": old.folder, "rerun": now.folder}}


def _fits(rule, old, now, path, a, b):
    """Is `a`, recorded, what the rule of its place asks for, beside `b` of the re-run? None when the rule has nothing to say
    here (the re-run has no such value itself): then the two are compared like all others."""
    form = EXCEPTED[rule][0]
    if rule == "library":                                       # both have it: compared. One has it: no part of what measures
        if a is not Gone and b is not Gone:
            return None
        return path[-1].split(".")[0] not in ("OCP", "numpy") and library(b if a is Gone else a) is not None
    left = form(now, b)
    return None if left is None else form(old, a) == left


def compare(old, now):
    """The Comparison of the records of two Runs, value by value."""
    out = Comparison()

    def at(a, b, path):
        if isinstance(a, dict) and isinstance(b, dict) and (a or b):
            for k in sorted({*a, *b}):
                at(a.get(k, Gone), b.get(k, Gone), (*path, k))
        elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and a:
            for i, (x, y) in enumerate(zip(a, b)):
                at(x, y, (*path, i))
        else:
            rule = rule_at(path)
            fits = _fits(rule, old, now, path, a, b) if rule else None
            if fits:
                out.excepted.append((path, rule))
            else:
                out.value(path, a, b, fits is None and type(a) is type(b) and canon(a) == canon(b))
    at(old.rec, now.rec, ())
    return out


def folder_problems(run):
    """(places that name the run's folder, or a digest of a text that does; the ones of them that do not name the one folder of
    this record). Within one record, without a second run."""
    held, wrong = 0, []
    for path, x in walk(run.rec):
        rule = rule_at(path)
        if rule in OF_THE_FOLDER and _names_a_folder(rule, x):
            held += 1
            if EXCEPTED[rule][0](run, x) is None:
                wrong.append(place(path))
    return held, wrong


def shown(a, b, width=80):
    """Two values that differ, short enough for a line; of two long texts the part where they part."""
    skip = 0
    if isinstance(a, str) and isinstance(b, str):
        same = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        skip = max(0, same - 20) if same > width // 2 else 0

    def short(x):
        t = "not there" if x is Gone else canon(x[skip:] if skip else x)
        t = "..." + t if skip else t
        return t if len(t) <= width else t[:width - 3] + "..."
    return short(a), short(b)
