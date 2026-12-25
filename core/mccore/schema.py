"""Closed, typed input grammar `motioncheck.core/1` (Release.md C3 and enforcement item 2).

Parse once into frozen dataclasses. Refuse, before any evaluation: unknown keys at any depth, a missing or other
schema (including a MotionCheck checker project, which is the old format), missing or empty values, wrong types,
booleans or non-finite numbers, units other than mm, duplicate ids or names, orphan or dangling references,
unsupported check kinds, a band under 0.005 mm, a non-unit direction, unordered stations, a moving member that is
also an obstacle, unconfirmed part identities and unhashed inputs. Every problem is reported at once with its path.
"""
from __future__ import annotations

import math
import os
from decimal import Decimal, localcontext
from fractions import Fraction
import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .errors import InputRefused

SCHEMA = "motioncheck.core/1"
MIN_BAND_MM = 0.005
NAME = re.compile(r"[a-z][a-z0-9_]{0,47}\Z")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
MAX_INPUT_BYTES = 1 << 20
# Phase 16 C1: one direction policy. The declared direction must have |d| within UNIT_TOL of 1 (computed exactly from
# the declared decimals); its unit vector d/|d| (UNIT_DIGITS significant digits, rounded once to binary) is THE
# direction used by validation, the domain bounds, the checker's project text, the core's probe and replay.
UNIT_TOL = Decimal("1e-9")
UNIT_DIGITS = 60


@dataclass(frozen=True)
class Input:
    role: str
    file: str            # absolute, resolved
    sha256: str


@dataclass(frozen=True)
class Part:
    alias: str
    input: str
    select: str
    confirmed_by: str


@dataclass(frozen=True)
class Group:
    name: str
    members: tuple
    confirmed_by: str


@dataclass(frozen=True)
class Clearance:
    id: str
    parts: tuple
    against: tuple
    min_clearance_mm: float
    band_mm: float
    basis: str
    route: str = "motion.clearance"


@dataclass(frozen=True)
class Move:
    id: str
    moving: str
    direction: tuple
    from_mm: float
    to_mm: float
    min_clearance_mm: float
    band_mm: float
    obstacles: tuple
    excluded: tuple      # ((alias, reason), ...)
    basis: str
    route: str = "motion.move"
    # Phase 16 C1: the exact declared values (Decimal), kept beside the binary ones: the stroke span and the domain
    # bounds are computed from these, never from a binary subtraction. `direction` above is the unit vector.
    from_dec: object = None
    to_dec: object = None
    direction_declared: tuple = ()


@dataclass(frozen=True)
class CoreInput:
    path: str
    sha256: str
    text: str
    name: str
    inputs: tuple
    parts: tuple
    groups: tuple
    ignore: tuple        # ((solid name, reason), ...) solids in the STEP deliberately not modelled as parts
    checks: tuple
    problems: tuple = field(default=())


class _P:
    def __init__(self):
        self.items = []

    def add(self, code, path, msg):
        self.items.append({"code": code, "path": path, "message": msg})


def _keys(tbl, allowed, required, path, P):
    if not isinstance(tbl, dict):
        P.add("wrong_type", path, f"{path or '(top)'}: a table is required")
        return False
    for k in tbl:
        if k not in allowed:
            P.add("unknown_key", f"{path}.{k}" if path else k,
                  f"{(path + '.') if path else ''}{k}: unknown key (allowed: {', '.join(sorted(allowed))})")
    for k in required:
        if k not in tbl:
            P.add("missing_key", f"{path}.{k}" if path else k, f"{(path + '.') if path else ''}{k}: required")
    return True


def _str(v, path, P, *, nonempty=True):
    if not isinstance(v, str):
        P.add("wrong_type", path, f"{path}: text is required")
        return None
    if nonempty and not v.strip():
        P.add("empty", path, f"{path}: must not be empty")
        return None
    return v


class _Unreadable(str):
    """Phase 16 rc2 (review rc1 C5): a TOML float literal the decimal module cannot hold (e.g. an exponent beyond its
    range). Kept as text so the field that carries it is refused with its path (exit 2), never a traceback."""


def _parse_float(text):
    try:
        return Decimal(text)
    except ArithmeticError:            # decimal.InvalidOperation and friends: refused per field by _num
        return _Unreadable(text)


def _num(v, path, P):
    if isinstance(v, _Unreadable):
        P.add("number_out_of_range", path, f"{path}: {str(v)[:40]} cannot be read as a number (out of range)")
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float, Decimal)):
        P.add("wrong_type", path, f"{path}: a number is required (booleans and text are refused)")
        return None
    if isinstance(v, Decimal) and not v.is_finite():
        P.add("non_finite", path, f"{path}: must be finite")
        return None
    try:
        f = float(v)
    except OverflowError:                                    # audit A13: a 400-digit integer
        P.add("number_too_large", path, f"{path}: the number is too large")
        return None
    if not math.isfinite(f):
        P.add("non_finite", path, f"{path}: must be finite")
        return None
    if isinstance(v, Decimal) and Decimal(repr(f)) != v:
        # review rc2 C-B: every comparison uses exactly the number written. A decimal that a binary double cannot hold
        # (it would silently become another number) is refused before anything is evaluated.
        P.add("precision", path, f"{path}: {v} cannot be used exactly (it would be read as {repr(f)}); write the value "
                                 "with at most 15 significant digits")
        return None
    if abs(f) > 1e6:
        P.add("out_of_range", path, f"{path}: |value| must be at most 1e6 mm")
        return None
    return f


def _exact(v):
    """Phase 16 C1: the exact declared value. TOML floats are parsed as Decimal (the decimal as written, scientific
    notation included); integers are exact; nothing here passes through a binary double."""
    if isinstance(v, Decimal):
        return v
    if isinstance(v, int) and not isinstance(v, bool):
        return Decimal(v)
    return Decimal(repr(float(v)))


def unit_direction(declared):
    """Phase 16 C1: (unit vector as floats, |d| as Decimal) for a declared direction (exact decimals), or (None, |d|)
    when |d| is not within UNIT_TOL of 1. Phase 16 rc2 (review rc1 C2): the tolerance test is exact rational arithmetic
    on the declared values, (1 - tol)^2 <= |d|^2 <= (1 + tol)^2, so no accepted exponent (1e-40, 1e-90, ...) is lost
    to a working precision. Each component of d/|d| (UNIT_DIGITS digits) is then rounded to binary exactly once;
    -0.0 becomes 0.0."""
    n2 = sum((Fraction(x) * Fraction(x) for x in declared), Fraction(0))
    tol = Fraction(UNIT_TOL)
    with localcontext() as ctx:
        ctx.prec = UNIT_DIGITS
        shown = (Decimal(n2.numerator) / Decimal(n2.denominator)).sqrt() if n2 > 0 else Decimal(0)
        if n2 <= 0 or not ((1 - tol) ** 2 <= n2 <= (1 + tol) ** 2):
            return None, shown
        return tuple(float(x / shown) + 0.0 for x in declared), shown


def _names(v, path, P, *, min_len=1):
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        P.add("wrong_type", path, f"{path}: a list of part names is required")
        return ()
    if len(v) < min_len:
        P.add("empty", path, f"{path}: at least {min_len} name(s) required")
    if len(set(v)) != len(v):
        P.add("duplicate", path, f"{path}: a name is listed twice")
    return tuple(v)


def detect_format(doc):
    if "schema" not in doc:
        if any(k in doc for k in ("clearance", "move")) and not any(k in doc for k in ("requirement", "procedure")):
            return "core_without_schema"                 # QA F16: a core input that lost its schema line
        if "project" in doc and any(k in doc for k in ("requirement", "procedure", "parts", "inputs")):
            return "checker"
        return "unknown"
    return doc.get("schema")


def as_spelled(path):
    """An absolute path in the spelling of its folders. macOS opens a file under other names too (upper for lower case, an accent
    written as two characters); the result names the one it has, so that a record with another spelling differs from the
    re-run (Phase 18). A folder that cannot be listed leaves its name as it is."""
    out = Path(path.anchor)
    for name in path.parts[1:]:
        try:
            there = os.listdir(out)
        except OSError:
            there = [name]
        if name not in there:
            def fold(s):
                return unicodedata.normalize("NFD", unicodedata.normalize("NFD", s).casefold())
            same = [n for n in there if fold(n) == fold(name)]
            name = same[0] if len(same) == 1 else name
        out /= name
    return out


def parse(path):
    """Parse and validate. Returns CoreInput or raises InputRefused listing every problem."""
    p = Path(path).expanduser().resolve()
    try:
        raw = p.read_bytes()
    except OSError as e:
        raise InputRefused(f"cannot read the input file: {e}", code="unreadable_input")
    p = as_spelled(p)
    if len(raw) > MAX_INPUT_BYTES:
        raise InputRefused("the input file is larger than 1 MB", code="too_large")
    import hashlib
    sha = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode("utf-8")
        doc = tomllib.loads(text, parse_float=_parse_float)   # review rc2 C-B: the declared decimal, exactly
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, RecursionError, ArithmeticError, ValueError) as e:
        # recheck N06: deep nesting; Phase 16 rc2: any other unreadable literal is a refusal, never a traceback
        raise InputRefused(f"not a valid TOML document: {type(e).__name__ if isinstance(e, RecursionError) else e}",
                           code="bad_toml")
    fmt = detect_format(doc)
    if fmt == "checker":
        raise InputRefused("this is a MotionCheck checker project (the older, broader format), not a "
                           f"{SCHEMA} input. The experimental core accepts only its own closed schema; draft one with "
                           "`mccore convert` and confirm every identity by hand", code="old_schema")
    if fmt == "core_without_schema":
        raise InputRefused(f"the first line must be schema = \"{SCHEMA}\" (this input has [[clearance]] or [[move]] "
                           "checks but no schema line)", code="missing_schema")
    if fmt != SCHEMA:
        raise InputRefused(f"schema {fmt!r} is not supported by this build (it reads exactly {SCHEMA!r})",
                           code="unsupported_schema")
    P = _P()
    _keys(doc, {"schema", "project", "inputs", "parts", "groups", "ignore", "clearance", "move"},
          {"schema", "project", "inputs", "parts"}, "", P)
    proj = doc.get("project")
    name = None
    if _keys(proj, {"name", "units"}, {"name", "units"}, "project", P):
        name = _str(proj.get("name"), "project.name", P)
        if proj.get("units") != "mm":
            P.add("bad_unit", "project.units", "project.units: only \"mm\" is supported")
    inputs = []
    ins = doc.get("inputs")
    if not isinstance(ins, dict) or not ins:
        P.add("missing_inputs", "inputs", "inputs: at least one [inputs.<role>] table is required")
        ins = {}
    for role, t in ins.items():
        ip = f"inputs.{role}"
        if not NAME.match(role):
            P.add("bad_name", ip, f"{ip}: names are lowercase letters, digits and _")
        if not _keys(t, {"file", "sha256"}, {"file", "sha256"}, ip, P):
            continue
        f = _str(t.get("file"), f"{ip}.file", P)
        h = _str(t.get("sha256"), f"{ip}.sha256", P)
        if h is not None and not HEX64.match(h):
            P.add("bad_hash", f"{ip}.sha256", f"{ip}.sha256: 64 lowercase hex digits are required")
        if f is not None:
            fp = (p.parent / f).resolve() if not Path(f).is_absolute() else Path(f).resolve()
            if fp.suffix.lower() not in (".step", ".stp"):
                P.add("bad_kind", f"{ip}.file", f"{ip}.file: a .step or .stp file is required")
            inputs.append(Input(role, str(fp), h or ""))
    roles = {i.role for i in inputs}
    parts = []
    pts = doc.get("parts")
    if not isinstance(pts, dict) or not pts:
        P.add("missing_parts", "parts", "parts: at least one [parts.<alias>] table is required")
        pts = {}
    for alias, t in pts.items():
        pp = f"parts.{alias}"
        if not NAME.match(alias):
            P.add("bad_name", pp, f"{pp}: names are lowercase letters, digits and _")
        if not _keys(t, {"input", "select", "confirmed_by"}, {"input", "select", "confirmed_by"}, pp, P):
            continue
        r = _str(t.get("input"), f"{pp}.input", P)
        sel = _str(t.get("select"), f"{pp}.select", P)
        cb = _str(t.get("confirmed_by"), f"{pp}.confirmed_by", P)
        if r is not None and r not in roles:
            P.add("dangling", f"{pp}.input", f"{pp}.input: no input {r!r}")
        if cb is not None and cb.strip().lower() in ("todo", "tbd", "unconfirmed", "inferred", "auto"):
            P.add("unconfirmed", f"{pp}.confirmed_by",
                  f"{pp}.confirmed_by: identity must be confirmed by a person with the drawing")
        parts.append(Part(alias, r or "", sel or "", cb or ""))
    aliases = {x.alias for x in parts}
    groups = []
    grp = doc.get("groups", {})
    if not isinstance(grp, dict):
        P.add("wrong_type", "groups", "groups: a table of [groups.<name>] is required")
        grp = {}
    seen_member = {}
    for gname, t in grp.items():
        gp = f"groups.{gname}"
        if not NAME.match(gname):
            P.add("bad_name", gp, f"{gp}: names are lowercase letters, digits and _")
        if gname in aliases:
            P.add("name_collision", gp, f"{gp}: a part has the same name")
        if not _keys(t, {"members", "confirmed_by"}, {"members", "confirmed_by"}, gp, P):
            continue
        mem = _names(t.get("members"), f"{gp}.members", P, min_len=2)
        cb = _str(t.get("confirmed_by"), f"{gp}.confirmed_by", P)
        if cb is not None and cb.strip().lower() in ("todo", "tbd", "unconfirmed", "inferred", "auto", ""):
            P.add("unconfirmed", f"{gp}.confirmed_by",              # Phase 15 (QA F2): as for parts
                  f"{gp}.confirmed_by: the rigid group must be confirmed by a person with the drawing")
        for m in mem:
            if m not in aliases:
                P.add("dangling", f"{gp}.members", f"{gp}.members: no part {m!r}")
            if m in seen_member:
                P.add("overlap", f"{gp}.members", f"{gp}.members: {m!r} is already in group {seen_member[m]!r}")
            seen_member[m] = gname
        groups.append(Group(gname, mem, cb or ""))
    gnames = {g.name for g in groups}
    ignore = []
    ig = doc.get("ignore", {})
    if not isinstance(ig, dict):
        P.add("wrong_type", "ignore", "ignore: a table of solid name = \"reason\" is required")
        ig = {}
    for k, v in ig.items():
        if _str(v, f"ignore.{k}", P) is not None:
            ignore.append((k, v))
    checks = []
    ids = set()

    def cid(t, cp):
        i = _str(t.get("id"), f"{cp}.id", P)
        if i is not None:
            if not NAME.match(i):
                P.add("bad_name", f"{cp}.id", f"{cp}.id: lowercase letters, digits and _")
            if i in ids:
                P.add("duplicate", f"{cp}.id", f"{cp}.id: {i!r} is used twice")
            ids.add(i)
        return i or ""

    def floor_band(t, cp):
        fl = _num(t.get("min_clearance_mm"), f"{cp}.min_clearance_mm", P)
        bd = _num(t.get("band_mm"), f"{cp}.band_mm", P)
        if fl is not None and fl <= 0:
            P.add("non_positive_floor", f"{cp}.min_clearance_mm", f"{cp}.min_clearance_mm: a positive floor is "
                                                                  "required (touching is not a first-cut claim)")
        if bd is not None and bd < MIN_BAND_MM:
            P.add("band_too_small", f"{cp}.band_mm", f"{cp}.band_mm: at least {MIN_BAND_MM} mm is required")
        return fl or 0.0, bd or 0.0

    cl = doc.get("clearance", [])
    if not isinstance(cl, list):
        P.add("wrong_type", "clearance", "clearance: use [[clearance]] tables")
        cl = []
    for k, t in enumerate(cl):
        cp = f"clearance[{k}]"
        if not _keys(t, {"id", "parts", "against", "min_clearance_mm", "band_mm", "basis"},
                     {"id", "parts", "against", "min_clearance_mm", "band_mm", "basis"}, cp, P):
            continue
        i = cid(t, cp)
        a = _names(t.get("parts"), f"{cp}.parts", P)
        b = _names(t.get("against"), f"{cp}.against", P)
        for n in a + b:
            if n not in aliases:
                P.add("dangling", cp, f"{cp}: no part {n!r} (groups are not clearance members)")
        if set(a) & set(b):
            P.add("overlap", cp, f"{cp}: a part is on both sides")
        fl, bd = floor_band(t, cp)
        basis = _str(t.get("basis"), f"{cp}.basis", P)
        checks.append(Clearance(i, a, b, fl, bd, basis or ""))
    mv = doc.get("move", [])
    if not isinstance(mv, list):
        P.add("wrong_type", "move", "move: use [[move]] tables")
        mv = []
    for k, t in enumerate(mv):
        cp = f"move[{k}]"
        if not _keys(t, {"id", "moving", "direction", "from_mm", "to_mm", "min_clearance_mm", "band_mm",
                         "obstacles", "excluded", "basis"},
                     {"id", "moving", "direction", "from_mm", "to_mm", "min_clearance_mm", "band_mm", "obstacles",
                      "basis"}, cp, P):
            continue
        i = cid(t, cp)
        m = _str(t.get("moving"), f"{cp}.moving", P)
        movers = ()
        if m is not None:
            if m in gnames:
                movers = next(g.members for g in groups if g.name == m)
            elif m in aliases:
                movers = (m,)
            else:
                P.add("dangling", f"{cp}.moving", f"{cp}.moving: no part or group {m!r}")
        d = t.get("direction")
        u, ddec = None, ()
        if not (isinstance(d, list) and len(d) == 3):
            P.add("wrong_type", f"{cp}.direction", f"{cp}.direction: three numbers are required")
        else:
            comps = [_num(x, f"{cp}.direction[{j}]", P) for j, x in enumerate(d)]
            if all(c is not None for c in comps):
                ddec = tuple(_exact(x) for x in d)
                u, n = unit_direction(ddec)
                if u is None:
                    shown = f"{float(n):.12g}"
                    hidden = abs(Decimal(shown) - 1) <= UNIT_TOL     # the excess is below the displayed digits
                    P.add("not_unit", f"{cp}.direction", f"{cp}.direction: a unit vector is required (|u| = "
                                                         f"{shown}, allowed 1 +/- {UNIT_TOL}" +
                          ("; tested exactly on the declared values: outside by less than the digits shown" if hidden
                           else "") + ")")
        f0 = _num(t.get("from_mm"), f"{cp}.from_mm", P)
        f1 = _num(t.get("to_mm"), f"{cp}.to_mm", P)
        e0 = _exact(t.get("from_mm")) if f0 is not None else None
        e1 = _exact(t.get("to_mm")) if f1 is not None else None
        if e0 is not None and e1 is not None and not e1 > e0:
            P.add("unordered", f"{cp}.to_mm", f"{cp}: stations must be ordered, from_mm < to_mm (reverse the "
                                              "direction instead)")
        obs = _names(t.get("obstacles"), f"{cp}.obstacles", P)
        for n in obs:
            if n not in aliases:
                P.add("dangling", f"{cp}.obstacles", f"{cp}.obstacles: no part {n!r}")
            if n in movers:
                P.add("overlap", f"{cp}.obstacles", f"{cp}.obstacles: {n!r} moves with the mover")
        ex = t.get("excluded", {})
        excl = []
        if not isinstance(ex, dict):
            P.add("wrong_type", f"{cp}.excluded", f"{cp}.excluded: a table part = \"reason\" is required")
            ex = {}
        for n, why in ex.items():
            if n not in aliases:
                P.add("dangling", f"{cp}.excluded", f"{cp}.excluded: no part {n!r}")
            if _str(why, f"{cp}.excluded.{n}", P) is not None:
                if why.strip().lower().startswith(("todo", "tbd")):
                    P.add("unconfirmed", f"{cp}.excluded.{n}",          # review rc2 C-E: a convert draft stays blocked
                          f"{cp}.excluded.{n}: give the reason this part is not an obstacle (a TODO is refused)")
                excl.append((n, why))
            if n in obs or n in movers:
                P.add("overlap", f"{cp}.excluded", f"{cp}.excluded: {n!r} is also a mover or an obstacle")
        # complete obstacle coverage: every declared part is a mover, an obstacle, or excluded with a reason
        accounted = set(movers) | set(obs) | {n for n, _ in excl}
        missing = sorted(aliases - accounted)
        if movers and missing:
            P.add("omitted_obstacle", f"{cp}.obstacles",
                  f"{cp}: parts neither moving, obstacles nor excluded with a reason: {', '.join(missing)}")
        fl, bd = floor_band(t, cp)
        basis = _str(t.get("basis"), f"{cp}.basis", P)
        checks.append(Move(i, m or "", u or (0.0, 0.0, 0.0), f0 or 0.0, f1 or 0.0, fl, bd, obs, tuple(excl),
                           basis or "", from_dec=e0, to_dec=e1,
                           direction_declared=ddec if u is not None else ()))
    if not checks:
        P.add("no_checks", "", "no [[clearance]] or [[move]] check: nothing to evaluate")
    used = {n for c in checks for n in (getattr(c, "parts", ()) + getattr(c, "against", ()) +
                                         getattr(c, "obstacles", ()))}
    used |= {c.moving for c in checks if isinstance(c, Move)}
    for g in groups:
        if g.name in used:
            used |= set(g.members)
    for alias in sorted(aliases - used - {n for c in checks if isinstance(c, Move) for n, _ in c.excluded}):
        P.add("orphan", f"parts.{alias}", f"parts.{alias}: declared but used by no check (remove it or use it)")
    if P.items:
        raise InputRefused(f"{len(P.items)} problem(s) in {p.name}; nothing was evaluated",
                           reasons=P.items, code="schema")
    return CoreInput(str(p), sha, text, name or "", tuple(inputs), tuple(parts), tuple(groups), tuple(ignore),
                     tuple(checks))
