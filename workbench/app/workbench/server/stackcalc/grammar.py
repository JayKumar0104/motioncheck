"""Strict reader for tolerance-stack files, schema motioncheck.stack/1 (phase13/SPEC.md S1). Lead-owned.

Grammar (every length is a TOML *string* with an explicit unit; no binary floating point anywhere):

    schema = "motioncheck.stack/1"
    [stack]        id, title, band, variables = "independent", note?
    [requirement]  kind = "min" | "max", limit, source
    [dimensions.NAME]  title, nominal, lower, upper, (source | source_lower + source_upper), note?
    [[term]]       dimension + coefficient (+ note?)   |   constant + source (+ note?)
    source = {kind, ref, revision, uncertainty?}

`read(text, stem=None)` returns (StackInput | None, problems). A StackInput exists only when there is no problem: an
invalid file is never evaluated. Every problem is {code, path, message}; paths are TOML paths such as
`dimensions.head.upper` or `term[2].coefficient` (terms counted from 1).
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from fractions import Fraction

SCHEMA = "motioncheck.stack/1"
MAX_BYTES = 256 * 1024
MAX_DIMENSIONS = 64
MAX_TERMS = 128
MIN_BAND_MM = Fraction(1, 200)          # 0.005 mm: RELEASE.md G1, fit and geometric use
NAME_RE = re.compile(r"[a-z][a-z0-9_]{0,47}\Z")          # used with .match: \Z refuses a trailing newline
# ASCII digits only (phase13/ERRATA.md P13-E3): Python's \d would also accept other scripts' digits
LENGTH_RE = re.compile(r"[ \t]*([+-]?[0-9]+(?:\.[0-9]+)?)[ \t]*(mm|um|\u00b5m|\u03bcm|in|thou|mil)[ \t]*\Z")
# lane Q D9: S1's coefficient grammar has no internal whitespace (only lengths were relaxed by P13-E3)
COEFF_RE = re.compile(r"[ \t]*([+-]?[0-9]+(?:\.[0-9]+)?)(?:/([1-9][0-9]*))?[ \t]*\Z")
# Phase 14 (rc6 K1): a numeral longer than this many digits is refused with a typed problem before any exact
# conversion (CPython refuses int conversions over 4300 digits with a ValueError; no length needs 30 digits).
MAX_DIGITS = 30


def _too_long(numeral, path, P):
    n = sum(ch.isdigit() for ch in numeral)
    if n > MAX_DIGITS:
        P.add("number_too_long", path, f"{path}: a number with {n} digits; at most {MAX_DIGITS} digits are accepted")
        return True
    return False


UNIT_MM = {"mm": Fraction(1), "um": Fraction(1, 1000), "\u00b5m": Fraction(1, 1000), "\u03bcm": Fraction(1, 1000),
           "in": Fraction(127, 5), "thou": Fraction(127, 5000), "mil": Fraction(127, 5000)}
SOURCE_KINDS = ("drawing", "datasheet", "requirement", "process_allowance", "measurement", "assumption")
SOURCE_KIND_TITLES = {"drawing": "Drawing / CAD", "datasheet": "Datasheet / catalogue",
                      "requirement": "Requirement / specification", "process_allowance": "Process allowance",
                      "measurement": "Measurement", "assumption": "Assumption (unverified)"}

TOP_KEYS = {"schema", "stack", "requirement", "dimensions", "term"}
STACK_KEYS = {"id", "title", "band", "variables", "note"}
REQ_KEYS = {"kind", "limit", "source"}
DIM_KEYS = {"title", "nominal", "lower", "upper", "source", "source_lower", "source_upper", "note"}
TERM_KEYS = {"dimension", "coefficient", "constant", "source", "note"}
SOURCE_KEYS = {"kind", "ref", "revision", "uncertainty"}


@dataclass(frozen=True)
class Source:
    kind: str
    ref: str
    revision: str | None
    uncertainty_mm: Fraction          # 0 unless kind == "measurement"
    uncertainty_text: str | None

    def to_json(self):
        return {"kind": self.kind, "ref": self.ref, "revision": self.revision,
                "uncertainty": self.uncertainty_text}


@dataclass(frozen=True)
class Dimension:
    name: str
    title: str
    nominal_mm: Fraction
    lower_mm: Fraction
    upper_mm: Fraction
    source_lower: Source
    source_upper: Source
    shared_source: bool
    text: dict                         # the entered strings (nominal, lower, upper), shown as written
    note: str | None = None

    @property
    def eff_lower_mm(self):
        return self.lower_mm - self.source_lower.uncertainty_mm

    @property
    def eff_upper_mm(self):
        return self.upper_mm + self.source_upper.uncertainty_mm


@dataclass(frozen=True)
class Term:
    index: int                         # 1-based, as written
    dimension: str | None
    coefficient: Fraction | None
    coefficient_text: str | None
    constant_mm: Fraction | None
    constant_text: str | None
    source: Source | None
    note: str | None = None


@dataclass
class StackInput:
    id: str
    title: str
    band_mm: Fraction
    band_text: str
    kind: str                          # "min" | "max"
    limit_mm: Fraction
    limit_text: str
    requirement_source: Source
    dimensions: list                   # [Dimension], declared order
    terms: list                        # [Term], written order
    note: str | None = None
    extra: dict = field(default_factory=dict)

    def dimension(self, name):
        for d in self.dimensions:
            if d.name == name:
                return d
        raise KeyError(name)


class _Problems:
    def __init__(self):
        self.items = []

    def add(self, code, path, message):
        self.items.append({"code": code, "path": path, "message": message})

    def __bool__(self):
        return bool(self.items)


# ------------------------------------------------------------------------------------------------ scalar readers

def parse_length(value, path, P):
    """A length string -> (Fraction mm, the text) or (None, None) with a problem."""
    if isinstance(value, bool):
        P.add("wrong_type", path, f"{path}: a boolean is not a length; write it as text with a unit, e.g. \"1.5 mm\"")
        return None, None
    if isinstance(value, (int, float)):
        P.add("wrong_type", path, f"{path}: write lengths as quoted text with a unit, e.g. \"{value} mm\" "
                                  "(a bare TOML number has no unit and would pass through binary floating point)")
        return None, None
    if not isinstance(value, str):
        P.add("wrong_type", path, f"{path}: expected a length such as \"1.5 mm\"")
        return None, None
    if not value.strip():
        P.add("empty_string", path, f"{path}: empty; a length such as \"1.5 mm\" is required")
        return None, None
    m = LENGTH_RE.match(value)
    if not m:
        bare = re.match(r"[ \t]*[+-]?[0-9]+(?:\.[0-9]+)?[ \t]*\Z", value)
        if bare:
            P.add("bare_number", path, f"{path}: {value!r} has no unit; write e.g. \"{value.strip()} mm\"")
        else:
            u = re.match(r"[ \t]*[+-]?[0-9]+(?:\.[0-9]+)?[ \t]*([A-Za-z\u00b5\u03bc\"']+)[ \t]*\Z", value)
            if u:
                P.add("bad_unit", path, f"{path}: unknown unit {u.group(1)!r}; use mm, um, in, thou or mil")
            else:
                P.add("bad_length", path, f"{path}: {value!r} is not a decimal length with a unit (digits with an "
                                          "optional decimal point and digits, no exponent, then a unit)")
        return None, None
    if _too_long(m.group(1), path, P):
        return None, None
    return Fraction(m.group(1)) * UNIT_MM[m.group(2)], value


def parse_coefficient(value, path, P):
    if isinstance(value, bool) or isinstance(value, (int, float)):
        P.add("wrong_type", path, f"{path}: write the coefficient as quoted text, e.g. \"+1\", \"-1\" or \"1/2\"")
        return None, None
    if not isinstance(value, str) or not value.strip():
        P.add("bad_coefficient", path, f"{path}: a coefficient such as \"+1\", \"-1\" or \"1/2\" is required")
        return None, None
    m = COEFF_RE.match(value)
    if not m:
        P.add("bad_coefficient", path, f"{path}: {value!r} is not a dimensionless rational (e.g. \"-1\", \"0.5\", "
                                       "\"1/3\"); a coefficient has no unit")
        return None, None
    if _too_long(m.group(1) + (m.group(2) or ""), path, P):
        return None, None
    c = Fraction(m.group(1)) / (Fraction(int(m.group(2))) if m.group(2) else 1)
    if c == 0:
        P.add("zero_coefficient", path, f"{path}: a zero coefficient; remove the term instead")
        return None, None
    return c, value


def _text(v, path, P, *, required=True, what="text"):
    if v is None:
        if required:
            P.add("missing_key", path, f"{path}: required")
        return None
    if not isinstance(v, str):
        P.add("wrong_type", path, f"{path}: expected {what}")
        return None
    if not v.strip():
        if required:
            P.add("empty_string", path, f"{path}: empty")
        return None
    return v


def _unknown(table, allowed, path, P):
    for k in table:
        if k not in allowed:
            P.add("unknown_key", f"{path}.{k}" if path else k,
                  f"{(path + '.') if path else ''}{k}: unknown key (allowed: {', '.join(sorted(allowed))})")


def parse_source(v, path, P):
    if v is None:
        P.add("missing_key", path, f"{path}: a source is required (kind, ref, revision)")
        return None
    if not isinstance(v, dict):
        P.add("wrong_type", path, f"{path}: expected a table {{kind, ref, revision}}")
        return None
    n = len(P.items)
    _unknown(v, SOURCE_KEYS, path, P)
    kind = v.get("kind")
    if kind is None:
        P.add("missing_key", f"{path}.kind", f"{path}.kind: required ({', '.join(SOURCE_KINDS)})")
    elif kind not in SOURCE_KINDS:
        P.add("bad_source_kind", f"{path}.kind", f"{path}.kind: {kind!r} is not one of {', '.join(SOURCE_KINDS)}")
        kind = None
    ref = _text(v.get("ref"), f"{path}.ref", P)
    rev = v.get("revision")
    if kind != "assumption":
        rev = _text(rev, f"{path}.revision", P)
    elif rev is not None:
        rev = _text(rev, f"{path}.revision", P, required=False)
    u_mm, u_text = Fraction(0), None
    if "uncertainty" in v:
        if kind == "measurement":
            u_mm, u_text = parse_length(v["uncertainty"], f"{path}.uncertainty", P)
            if u_mm is not None and u_mm < 0:
                P.add("negative_uncertainty", f"{path}.uncertainty", f"{path}.uncertainty: must be >= 0")
        elif kind is not None:
            P.add("uncertainty_forbidden", f"{path}.uncertainty",
                  f"{path}.uncertainty: only a measurement carries an uncertainty")
    elif kind == "measurement":
        P.add("uncertainty_required", f"{path}.uncertainty",
              f"{path}.uncertainty: a measurement needs its uncertainty (it widens the interval)")
    if len(P.items) > n:
        return None
    return Source(kind, ref, rev, u_mm if u_mm is not None else Fraction(0), u_text)


# ------------------------------------------------------------------------------------------------ the reader

def read(text, stem=None):
    """Strictly read a stack file. Returns (StackInput | None, problems)."""
    P = _Problems()
    if not isinstance(text, str):
        P.add("wrong_type", "", "the stack text must be a string")
        return None, P.items
    if len(text.encode("utf-8")) > MAX_BYTES:
        P.add("too_large", "", f"the file is larger than {MAX_BYTES // 1024} KiB")
        return None, P.items
    try:
        d = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        P.add("toml_syntax", "", f"not valid TOML: {e}")
        return None, P.items
    _unknown(d, TOP_KEYS, "", P)

    schema = d.get("schema")
    if schema is None:
        P.add("missing_key", "schema", f"schema: required (\"{SCHEMA}\")")
    elif schema != SCHEMA:
        P.add("schema_mismatch", "schema", f"schema: {schema!r} is not \"{SCHEMA}\"")

    # [stack]
    st = d.get("stack")
    sid = title = band = band_text = note = None
    if not isinstance(st, dict):
        P.add("missing_key" if st is None else "wrong_type", "stack", "stack: a [stack] table is required")
    else:
        _unknown(st, STACK_KEYS, "stack", P)
        sid = _text(st.get("id"), "stack.id", P)
        if sid is not None and not NAME_RE.match(sid):
            P.add("bad_name", "stack.id", f"stack.id: {sid!r} must be lower-case letters, digits and _ "
                                          "(starting with a letter, at most 48 characters)")
        if sid is not None and stem is not None and sid != stem:
            P.add("id_mismatch", "stack.id", f"stack.id: {sid!r} differs from the file name {stem!r}.stack.toml")
        title = _text(st.get("title"), "stack.title", P)
        if "band" not in st:
            P.add("missing_key", "stack.band", "stack.band: required (the explicit decision band delta, "
                                               ">= 0.005 mm)")
        else:
            band, band_text = parse_length(st["band"], "stack.band", P)
            if band is not None and band < MIN_BAND_MM:
                P.add("band_too_small", "stack.band", f"stack.band: {band_text!r} is below 0.005 mm, the minimum "
                                                      "band for fit and geometric use")
        var = st.get("variables")
        if var is None:
            P.add("missing_key", "stack.variables", "stack.variables: required (\"independent\")")
        elif var != "independent":
            P.add("bad_variables", "stack.variables", "stack.variables: only \"independent\" (a closed box of "
                                                      "independently varying dimensions) is supported")
        note = _text(st.get("note"), "stack.note", P, required=False)

    # [requirement]
    rq = d.get("requirement")
    kind = limit = limit_text = rsrc = None
    if not isinstance(rq, dict):
        P.add("missing_key" if rq is None else "wrong_type", "requirement", "requirement: a [requirement] table "
                                                                            "is required")
    else:
        _unknown(rq, REQ_KEYS, "requirement", P)
        kind = rq.get("kind")
        if kind is None:
            P.add("missing_key", "requirement.kind", "requirement.kind: required (\"min\" or \"max\")")
        elif kind not in ("min", "max"):
            P.add("bad_kind", "requirement.kind", f"requirement.kind: {kind!r} is not \"min\" or \"max\"")
            kind = None
        if "limit" not in rq:
            P.add("missing_key", "requirement.limit", "requirement.limit: required")
        else:
            limit, limit_text = parse_length(rq["limit"], "requirement.limit", P)
        rsrc = parse_source(rq.get("source"), "requirement.source", P)
        if rsrc is not None and rsrc.kind == "measurement":
            # phase13/ERRATA.md P13-E2: a limit is specified, not measured; a measured quantity is a dimension
            P.add("measured_limit", "requirement.source", "requirement.source: a requirement limit is a specified "
                                                          "value; declare a measured quantity as a dimension (its "
                                                          "uncertainty widens its interval)")
            rsrc = None

    # [dimensions.NAME]
    dims = []
    dd = d.get("dimensions")
    if dd is None:
        P.add("missing_key", "dimensions", "dimensions: at least one [dimensions.NAME] table is required")
        dd = {}
    elif not isinstance(dd, dict):
        P.add("wrong_type", "dimensions", "dimensions: expected tables [dimensions.NAME]")
        dd = {}
    elif not dd:
        P.add("missing_key", "dimensions", "dimensions: at least one dimension is required")
    if len(dd) > MAX_DIMENSIONS:
        P.add("too_many_dimensions", "dimensions", f"dimensions: more than {MAX_DIMENSIONS}")
    for name, dv in dd.items():
        path = f"dimensions.{name}"
        if not NAME_RE.match(name):
            P.add("bad_name", path, f"{path}: the name must be lower-case letters, digits and _ (starting with a "
                                    "letter, at most 48 characters)")
        if not isinstance(dv, dict):
            P.add("wrong_type", path, f"{path}: expected a table")
            continue
        n0 = len(P.items)
        _unknown(dv, DIM_KEYS, path, P)
        dtitle = _text(dv.get("title"), f"{path}.title", P)
        vals = {}
        for k in ("nominal", "lower", "upper"):
            if k not in dv:
                P.add("missing_key", f"{path}.{k}", f"{path}.{k}: required")
                vals[k] = (None, None)
            else:
                vals[k] = parse_length(dv[k], f"{path}.{k}", P)
        has_shared = "source" in dv
        has_lo, has_hi = "source_lower" in dv, "source_upper" in dv
        slo = shi = None
        shared = False
        if has_shared and (has_lo or has_hi):
            P.add("source_conflict", path, f"{path}: give either source or source_lower and source_upper, not both")
        elif has_shared:
            slo = shi = parse_source(dv["source"], f"{path}.source", P)
            shared = True
        elif has_lo and has_hi:
            slo = parse_source(dv["source_lower"], f"{path}.source_lower", P)
            shi = parse_source(dv["source_upper"], f"{path}.source_upper", P)
        elif has_lo or has_hi:
            P.add("source_incomplete", path, f"{path}: source_lower and source_upper go together "
                                             "(or give one shared source)")
        else:
            P.add("missing_key", f"{path}.source", f"{path}.source: required (where the range comes from)")
        lo, hi, nom = vals["lower"][0], vals["upper"][0], vals["nominal"][0]
        if lo is not None and hi is not None:
            if lo > hi:
                P.add("empty_range", path, f"{path}: lower {vals['lower'][1]!r} is above upper {vals['upper'][1]!r}")
            elif nom is not None and not (lo <= nom <= hi):
                P.add("nominal_outside", f"{path}.nominal", f"{path}.nominal: {vals['nominal'][1]!r} is outside "
                                                            f"[{vals['lower'][1]}, {vals['upper'][1]}]")
        dnote = _text(dv.get("note"), f"{path}.note", P, required=False)
        if len(P.items) == n0:
            dims.append(Dimension(name, dtitle, nom, lo, hi, slo, shi, shared,
                                  {"nominal": vals["nominal"][1], "lower": vals["lower"][1],
                                   "upper": vals["upper"][1]}, dnote))

    # [[term]]
    terms = []
    tt = d.get("term")
    if tt is None:
        P.add("missing_key", "term", "term: at least one [[term]] is required")
        tt = []
    elif not isinstance(tt, list) or not all(isinstance(t, dict) for t in tt):
        P.add("wrong_type", "term", "term: expected [[term]] tables")
        tt = []
    elif not tt:
        P.add("missing_key", "term", "term: at least one [[term]] is required")
    if len(tt) > MAX_TERMS:
        P.add("too_many_terms", "term", f"term: more than {MAX_TERMS}")
    used = set()
    for i, tv in enumerate(tt, 1):
        path = f"term[{i}]"
        n0 = len(P.items)
        _unknown(tv, TERM_KEYS, path, P)
        has_dim, has_const = "dimension" in tv, "constant" in tv
        tnote = _text(tv.get("note"), f"{path}.note", P, required=False)
        if has_dim and has_const:
            P.add("term_shape", path, f"{path}: a term has either a dimension (with a coefficient) or a constant, "
                                      "not both")
            if isinstance(tv.get("dimension"), str):
                used.add(tv["dimension"])           # lane Q D10: named, so not "unused"
            continue
        if not has_dim and not has_const:
            P.add("term_shape", path, f"{path}: a term needs a dimension (with a coefficient) or a constant")
            continue
        if has_dim:
            name = tv["dimension"]
            if not isinstance(name, str):
                P.add("wrong_type", f"{path}.dimension", f"{path}.dimension: expected a dimension name")
                continue
            if name not in dd:
                P.add("undeclared_dimension", f"{path}.dimension", f"{path}.dimension: {name!r} is not declared "
                                                                   "in [dimensions]")
            used.add(name)
            if "source" in tv:
                P.add("source_on_dimension_term", f"{path}.source", f"{path}.source: a dimension term takes its "
                                                                    "source from the dimension")
            if "coefficient" not in tv:
                P.add("missing_key", f"{path}.coefficient", f"{path}.coefficient: required (\"+1\" or \"-1\" for a "
                                                            "plain sum)")
                continue
            c, ctext = parse_coefficient(tv["coefficient"], f"{path}.coefficient", P)
            if len(P.items) == n0:
                terms.append(Term(i, name, c, ctext, None, None, None, tnote))
        else:
            if "coefficient" in tv:
                P.add("coefficient_on_constant", f"{path}.coefficient", f"{path}.coefficient: a constant carries "
                                                                        "its sign in its value")
            k, ktext = parse_length(tv["constant"], f"{path}.constant", P)
            src = parse_source(tv.get("source"), f"{path}.source", P)
            if src is not None and src.kind == "measurement":
                # phase13 erratum P13-E1: a measured quantity is a dimension (its uncertainty widens its interval)
                P.add("measured_constant", f"{path}.source", f"{path}.source: a measured quantity has an interval; "
                                                             "declare it as a dimension (its uncertainty widens "
                                                             "the interval)")
            if len(P.items) == n0:
                terms.append(Term(i, None, None, None, k, ktext, src, tnote))
    for name in dd:
        if name not in used:
            P.add("unused_dimension", f"dimensions.{name}", f"dimensions.{name}: declared but used by no term")

    if P:
        return None, P.items
    return StackInput(sid, title, band, band_text, kind, limit, limit_text, rsrc, dims, terms, note), []
