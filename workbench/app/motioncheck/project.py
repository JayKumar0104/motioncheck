"""Phase-3 projects: requirements defined once, run on every revision (phase3/SPEC.md).

  motioncheck project check PROJECT.toml [--input ROLE=FILE ...] [--out RESULT.json] [--brief]
                                         [--baseline BEFORE.json] [--no-tolerance]
  motioncheck project pin   PROJECT.toml [--input ROLE=FILE ...]   record part identities (lock file)
  motioncheck project parts PROJECT.toml [--input ROLE=FILE ...]   how each part alias resolves now

A project names its inputs by role, its parts by alias, and states each requirement with explicit
units (`_mm`, `_deg`). Every input is loaded once; each requirement runs on the existing engines
(general and USB motion checks, PCB mounting), unchanged; a static clearance check is added here.
Then each requirement gets items with margins (SPEC 3.5), a tolerance analysis (SPEC 4, in
tolerance.py) and, with --baseline, a comparison with an earlier result (SPEC 5, in compare.py).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
import tomllib

from . import __version__
from .errors import EvaluationError, SetupError
from .project_types import (AliasMatch, HolesContext, MotionContext, PartDef, ResolvedTolerance, StaticPair,
                            ToleranceBudget, ToleranceDef, hole_key, pair_key, solid_key, worst)

SCHEMA = 1
EXIT = {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 3}
NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
KINDS = ("clearance", "insertion", "usb_mating", "pcb_mounting")
COMMON = {"id", "kind", "basis", "band_mm"}
REQ_KEYS = {
    "clearance": COMMON | {"parts", "against", "min_clearance_mm"},
    "insertion": COMMON | {"moving", "direction", "start_mm", "travel_mm", "min_clearance_mm", "obstacles",
                           "exclude", "stop"},
    "usb_mating": COMMON | {"plug", "receptacle", "direction", "start_mm", "seated_at_mm", "travel_mm",
                            "min_clearance_mm", "obstacles", "exclude"},
    "pcb_mounting": COMMON | {"board", "mounts", "hole_diameter_range_mm", "expected_holes", "screw_diameter_mm",
                              "min_radial_clearance_mm", "max_offset_mm", "max_angle_deg", "max_seating_gap_mm",
                              "angle_band_deg", "search_radius_mm", "search_depth_mm", "pair_angle_deg",
                              "seat_annulus_mm", "side"},
}
TOL_COMMON = {"id", "kind", "basis", "applies_to"}
TOL_KEYS = {
    "placement": TOL_COMMON | {"parts", "x_mm", "y_mm", "z_mm"},
    "profile": TOL_COMMON | {"parts", "plus_minus_mm"},
    "position": TOL_COMMON | {"of", "zone_diameter_mm"},
    "diameter": TOL_COMMON | {"of", "plus_minus_mm", "range_mm"},
    "rotation": TOL_COMMON | {"parts", "datum_point_mm", "datum_axis", "range_deg"},   # phase4/SPEC.md 2
}
# aliases a requirement uses, and whether each must name exactly one node
ALIAS_KEYS = {
    "clearance": {"parts": False, "against": False},
    "insertion": {"moving": True, "obstacles": False, "exclude": False, "stop": True},
    "usb_mating": {"plug": True, "receptacle": True, "obstacles": False, "exclude": False},
    "pcb_mounting": {"board": False, "mounts": False},
    "lift_off": {"moving": True, "base": True, "obstacles": False, "exclude": False},     # phase 6 (operations only)
    "slide": {"moving": True, "base": True, "obstacles": False, "exclude": False},        # phase 9 (operations only)
    "swing": {"moving": True, "base": True, "obstacles": False, "exclude": False},        # phase 10 (operations only)
}


# =============================================================================================
# loading and validating the project file
# =============================================================================================

class Project:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class ReqDef:
    """A requirement as evaluated. `context` (phase5/SPEC.md) is None for a [[requirement]]; for a procedure
    operation compiled into a requirement it is a dict set by procedure.py:
      {"operation": OperationDef, "procedure": id, "state": <state record, SPEC 2.4>,
       "datums": [<resolved datum records, SPEC 2.2>], "envelopes": [<built envelope records, SPEC 2.3>],
       "semantic": <extra canonical definition for semantic_sha256: operation, state, datum and envelope defs>,
       "binding": <extra binding data for binding_sha256: measured datum values, state membership>}"""
    def __init__(self, id, kind, raw, values, aliases, context=None):
        self.id, self.kind, self.raw, self.values, self.aliases = id, kind, raw, values, aliases
        self.context = context


def load_project(path, input_overrides=None) -> Project:
    """Parse and validate. Every problem raises SetupError before any geometry is touched."""
    try:
        with open(path, "rb") as fh:
            blob = fh.read()
    except OSError as e:
        raise SetupError(f"cannot read project file {path!r}: {e.strerror}", code="setup_error",
                         next_step="check the path; run `motioncheck project check PROJECT.toml` from any folder")
    try:
        d = tomllib.loads(blob.decode())
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise SetupError(f"{path}: not valid TOML: {e}")
    where = os.path.basename(path)
    base = os.path.dirname(os.path.abspath(path))

    def err(msg, code="setup_error", next_step=None):
        return SetupError(f"{where}: {msg}", code=code, next_step=next_step)

    known = {"project", "inputs", "parts", "requirement", "tolerance", "compare",
             "datums", "envelopes", "state", "procedure",           # phase5/SPEC.md 2
             "seats"}                                               # phase6/SPEC.md 2.2
    if "groups" in d:                                               # phase8/SPEC.md 2.1 (only when declared)
        known = known | {"groups"}
    if "guides" in d:                                               # phase9/SPEC.md 1.1 (only when declared)
        known = known | {"guides"}
    if "hinges" in d:                                               # phase10/SPEC.md 1.1 (only when declared)
        known = known | {"hinges"}
    for sec in d:
        if sec not in known:
            raise err(f"unknown section [{sec}] (known: {sorted(known)})", "unknown_key")
    pj = d.get("project")
    if not isinstance(pj, dict):
        raise err("missing [project] section (name and units = \"mm\")")
    extra = set(pj) - {"name", "units", "description", "design_revision"}
    if extra:
        raise err(f"unknown key(s) {sorted(extra)} in [project]", "unknown_key")
    if pj.get("units") != "mm":
        raise err(f"[project] units must be \"mm\" (got {pj.get('units')!r}); every length in the project is in "
                  "millimetres and keys say so (_mm)", "units_not_mm",
                  next_step='add units = "mm" to [project]; export STEP files in millimetres too')
    name = pj.get("name") or os.path.splitext(where)[0]
    design_revision = pj.get("design_revision")          # phase5/SPEC.md 4.4
    if design_revision is not None and (not isinstance(design_revision, str) or not design_revision.strip()):
        raise err("[project] design_revision must be a non-empty text")

    # inputs
    ins = d.get("inputs")
    if not isinstance(ins, dict) or not ins:
        raise err("[inputs] must name at least one STEP file by role, e.g. enclosure = \"enclosure.step\"")
    overrides = dict(input_overrides or {})
    for role in overrides:
        if role not in ins:
            raise err(f"--input {role}=... names no input role (roles: {', '.join(ins)})", "input_missing")
    inputs = []
    for role, p in ins.items():
        if not NAME_RE.match(role):
            raise err(f"input role {role!r} must be lower case letters, digits and _ (starting with a letter)")
        if not isinstance(p, str) or not p:
            raise err(f"[inputs] {role} must be a STEP file path")
        if role in overrides:
            q = os.path.abspath(os.path.expanduser(overrides[role]))
        else:
            q = os.path.expanduser(p)
            q = q if os.path.isabs(q) else os.path.normpath(os.path.join(base, q))
        if not os.path.isfile(q):
            raise err(f"input {role}: file not found: {q}", "input_missing",
                      next_step="fix the path in [inputs] (relative to the project file) or pass --input ROLE=FILE")
        inputs.append((role, q))
    roles = [r for r, _ in inputs]

    # parts
    parts = {}
    for alias, pd in (d.get("parts") or {}).items():
        if not NAME_RE.match(alias):
            raise err(f"part alias {alias!r} must be lower case letters, digits and _")
        if not isinstance(pd, dict):
            raise err(f"[parts] {alias} must be a table: {{ input = \"ROLE\", select = \"SELECTOR\" }}")
        extra = set(pd) - {"input", "select", "many", "note"}
        if extra:
            raise err(f"unknown key(s) {sorted(extra)} in [parts] {alias}", "unknown_key")
        if pd.get("input") not in roles:
            raise err(f"[parts] {alias}: input {pd.get('input')!r} is not a role in [inputs] ({', '.join(roles)})")
        sel = pd.get("select")
        sel = [sel] if isinstance(sel, str) else sel
        if not isinstance(sel, list) or not sel or not all(isinstance(x, str) and x for x in sel):
            raise err(f"[parts] {alias}: select must be a selector or a list of selectors "
                      "(copy them from `motioncheck parts FILE.step`)")
        many = pd.get("many", False)
        if not isinstance(many, bool):
            raise err(f"[parts] {alias}: many must be true or false")
        parts[alias] = PartDef(alias=alias, input=pd["input"], select=list(sel), many=many)

    # phase8/SPEC.md 2.1: [groups.NAME] (rigid groups of part aliases); {} when none is declared
    groups = {}
    if "groups" in d:
        from .groups import parse_groups
        env_raw = d.get("envelopes")
        groups = parse_groups(d, parts, err=err, envelope_names=set(env_raw) if isinstance(env_raw, dict) else ())

    def num(v, what, lo=None, lo_incl=True, integer=False):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise err(f"{what} must be a number, got {v!r}", "bad_range")
        if integer and not isinstance(v, int):
            raise err(f"{what} must be a whole number, got {v!r}", "bad_range")
        if not math.isfinite(v):
            raise err(f"{what} must be finite, got {v!r}", "bad_range")
        if lo is not None and (v < lo or (v == lo and not lo_incl)):
            raise err(f"{what} must be {'>=' if lo_incl else '>'} {lo}, got {v!r}", "bad_range")
        return int(v) if integer else float(v)

    env_names = set((d.get("envelopes") or {}) if isinstance(d.get("envelopes"), dict) else {})
    op_keys = set()                                       # PROC/OP, valid in a tolerance's applies_to (SPEC 2.5)
    for pr in d.get("procedure") or []:
        if isinstance(pr, dict) and isinstance(pr.get("id"), str):
            for op in pr.get("operation") or []:
                if isinstance(op, dict) and isinstance(op.get("id"), str):
                    op_keys.add(f"{pr['id']}/{op['id']}")

    def alias_list(v, what, allow_star=False, envelopes=False, groups_ok=False):
        if allow_star and v == "*":
            return "*"
        lst = [v] if isinstance(v, str) else v
        if not isinstance(lst, list) or not lst or not all(isinstance(x, str) for x in lst):
            raise err(f"{what} must name part aliases from [parts]" + (' (or "*")' if allow_star else ""))
        for a in lst:
            if a == "*" and allow_star and len(lst) == 1:
                return "*"
            if a in groups:                     # phase8/SPEC.md 2.1: accepted only where the caller says so
                if not groups_ok:
                    from .groups import unsupported
                    e = unsupported(what, a)
                    raise err(e.message, "group_unsupported", next_step=e.next_step)
                continue
            if a not in parts and not (envelopes and a in env_names):
                raise err(f"{what}: {a!r} is not a part alias in [parts] (aliases: {', '.join(parts) or 'none'})",
                          "unknown_part")
        return list(lst)

    def vec3(v, what):
        if not isinstance(v, list) or len(v) != 3:
            raise err(f"{what} must be three numbers, e.g. [0, 1, 0]")
        u = [num(x, f"{what} component") for x in v]
        n = math.sqrt(sum(x * x for x in u))
        if n == 0:
            raise err(f"{what} must not be [0, 0, 0]")
        return [x / n for x in u]

    # requirements
    reqs, ids = [], set()
    for r in d.get("requirement") or []:
        if not isinstance(r, dict):
            raise err("each [[requirement]] must be a table")
        rid, kind = r.get("id"), r.get("kind")
        if not isinstance(rid, str) or not NAME_RE.match(rid):
            raise err(f"[[requirement]] id {rid!r} must be lower case letters, digits and _")
        if rid in ids:
            raise err(f"duplicate id {rid!r}", "duplicate_id")
        ids.add(rid)
        if kind not in KINDS:
            raise err(f"requirement {rid}: kind must be one of {', '.join(KINDS)} (got {kind!r})")
        extra = set(r) - REQ_KEYS[kind]
        if extra:
            raise err(f"requirement {rid}: unknown key(s) {sorted(extra)} for kind {kind} "
                      f"(known: {sorted(REQ_KEYS[kind])})", "unknown_key")
        w = f"requirement {rid}"
        v = {"band_mm": num(r.get("band_mm", 0.005), f"{w}: band_mm", lo=0.0, lo_incl=False)}
        if r.get("basis") is not None and (not isinstance(r["basis"], str) or not r["basis"].strip()):
            raise err(f"{w}: basis must be a short text")
        v["basis"] = r.get("basis")
        aliases = {}

        def need(k):
            if k not in r:
                raise err(f"{w}: missing {k}")
            return r[k]
        if kind == "clearance":
            aliases["parts"] = alias_list(need("parts"), f"{w}: parts")
            aliases["against"] = alias_list(need("against"), f"{w}: against", allow_star=True)
            v["min_clearance_mm"] = num(need("min_clearance_mm"), f"{w}: min_clearance_mm", lo=0.0)
        elif kind in ("insertion", "usb_mating"):
            mover = "moving" if kind == "insertion" else "plug"
            aliases[mover] = alias_list(need(mover), f"{w}: {mover}")
            if len(aliases[mover]) != 1:
                raise err(f"{w}: {mover} must be one alias")
            aliases["obstacles"] = alias_list(r.get("obstacles", "*"), f"{w}: obstacles", allow_star=True)
            if "exclude" in r:
                aliases["exclude"] = alias_list(r["exclude"], f"{w}: exclude")
            v["direction"] = vec3(need("direction"), f"{w}: direction")
            v["min_clearance_mm"] = num(need("min_clearance_mm"), f"{w}: min_clearance_mm", lo=0.0)
            v["start_mm"] = num(r.get("start_mm", 0.0), f"{w}: start_mm")
            if kind == "insertion":
                v["travel_mm"] = num(need("travel_mm"), f"{w}: travel_mm", lo=0.0, lo_incl=False)
                if "stop" in r:
                    aliases["stop"] = alias_list(r["stop"], f"{w}: stop")
            else:
                aliases["receptacle"] = alias_list(need("receptacle"), f"{w}: receptacle")
                if len(aliases["receptacle"]) != 1:
                    raise err(f"{w}: receptacle must be one alias")
                if "start_mm" not in r:
                    raise err(f"{w}: USB mating needs start_mm, the STEP-frame offset where the plug starts fully "
                              "outside", "usb_start_missing")
                v["seated_at_mm"] = num(need("seated_at_mm"), f"{w}: seated_at_mm")
                travel = v["seated_at_mm"] - v["start_mm"]
                if "travel_mm" in r and abs(num(r["travel_mm"], f"{w}: travel_mm") - travel) > 1e-6:
                    raise err(f"{w}: travel_mm must equal seated_at_mm - start_mm = {travel:g}", "usb_seat_mismatch_rule")
                if travel <= 0:
                    raise err(f"{w}: seated_at_mm must be beyond start_mm along the direction (travel {travel:g})",
                              "usb_seat_mismatch_rule")
                v["travel_mm"] = travel
            if v["min_clearance_mm"] + v["band_mm"] <= 1e-4:
                raise err(f"{w}: min_clearance_mm + band_mm must exceed the contact tolerance 1e-4 mm")
        else:   # pcb_mounting
            aliases["board"] = alias_list(need("board"), f"{w}: board")
            aliases["mounts"] = alias_list(need("mounts"), f"{w}: mounts")
            rng = need("hole_diameter_range_mm")
            if (not isinstance(rng, list) or len(rng) != 2
                    or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in rng)
                    or not 0 < rng[0] <= rng[1]):
                raise err(f"{w}: hole_diameter_range_mm must be [min, max] with 0 < min <= max", "bad_range")
            v["hole_diameter_range_mm"] = [float(rng[0]), float(rng[1])]
            if "expected_holes" in r:
                v["expected_holes"] = num(r["expected_holes"], f"{w}: expected_holes", lo=0, integer=True)
            else:
                v["expected_holes"] = None
            v["screw_diameter_mm"] = num(need("screw_diameter_mm"), f"{w}: screw_diameter_mm", lo=0.0, lo_incl=False)
            v["min_radial_clearance_mm"] = num(need("min_radial_clearance_mm"), f"{w}: min_radial_clearance_mm")
            v["max_offset_mm"] = num(need("max_offset_mm"), f"{w}: max_offset_mm", lo=0.0)
            v["max_angle_deg"] = num(need("max_angle_deg"), f"{w}: max_angle_deg", lo=0.0)
            v["max_seating_gap_mm"] = num(need("max_seating_gap_mm"), f"{w}: max_seating_gap_mm", lo=0.0)
            for k, dflt, pos in (("angle_band_deg", 0.01, False), ("search_radius_mm", 1.5, True),
                                 ("search_depth_mm", 10.0, True), ("pair_angle_deg", 10.0, True),
                                 ("seat_annulus_mm", 1.0, True)):
                v[k] = num(r.get(k, dflt), f"{w}: {k}", lo=0.0, lo_incl=not pos)
            v["side"] = vec3(r["side"], f"{w}: side") if "side" in r else None
        reqs.append(ReqDef(rid, kind, r, v, aliases))
    if not reqs and not d.get("procedure"):
        raise err("the project states no [[requirement]] and no [[procedure]]")

    # tolerances
    tols, tids = [], set()
    has_pcb = {q.id for q in reqs if q.kind == "pcb_mounting"}
    for t in d.get("tolerance") or []:
        if not isinstance(t, dict):
            raise err("each [[tolerance]] must be a table")
        tid, kind = t.get("id"), t.get("kind")
        if not isinstance(tid, str) or not NAME_RE.match(tid):
            raise err(f"[[tolerance]] id {tid!r} must be lower case letters, digits and _")
        if tid in tids or tid in ids:
            raise err(f"duplicate id {tid!r}", "duplicate_id")
        tids.add(tid)
        if kind not in TOL_KEYS:
            raise err(f"tolerance {tid}: kind must be one of {', '.join(TOL_KEYS)} (got {kind!r})")
        extra = set(t) - TOL_KEYS[kind]
        if extra:
            raise err(f"tolerance {tid}: unknown key(s) {sorted(extra)} for kind {kind} "
                      f"(known: {sorted(TOL_KEYS[kind])})", "unknown_key")
        w = f"tolerance {tid}"
        applies = t.get("applies_to")
        if applies is not None:
            applies = [applies] if isinstance(applies, str) else applies
            if not isinstance(applies, list) or not applies or any(a not in ids and a not in op_keys for a in applies):
                raise err(f"{w}: applies_to must list requirement ids or PROCEDURE/OPERATION keys "
                          f"({', '.join(sorted(ids | op_keys))})", "unknown_key")
        td = ToleranceDef(id=tid, kind=kind, basis=t.get("basis"), applies_to=applies, raw=dict(t))
        if kind in ("placement", "profile", "rotation"):
            td.parts = alias_list(t.get("parts", []), f"{w}: parts", envelopes=True) if t.get("parts") else []
            if not td.parts:
                raise err(f"{w}: parts must name at least one part alias", "tolerance_kind_mismatch")
        if kind == "placement":
            box = []
            for ax in ("x_mm", "y_mm", "z_mm"):
                val = t.get(ax, 0.0)
                if isinstance(val, list):
                    if len(val) != 2:
                        raise err(f"{w}: {ax} must be a number (+/-) or [lo, hi]", "bad_range")
                    lo, hi = num(val[0], f"{w}: {ax}[0]"), num(val[1], f"{w}: {ax}[1]")
                    if lo > hi:
                        raise err(f"{w}: {ax} = [{lo:g}, {hi:g}] has lo > hi", "bad_range")
                else:
                    a = num(val, f"{w}: {ax}", lo=0.0)
                    lo, hi = -a, a
                box.append((lo, hi))
            if all(lo == 0 and hi == 0 for lo, hi in box):
                raise err(f"{w}: every axis range is zero; give x_mm, y_mm or z_mm", "bad_range")
            td.box = tuple(box)
        elif kind == "rotation":
            if "datum_point_mm" not in t or "datum_axis" not in t:
                raise err(f"{w}: a rotation needs datum_point_mm (a point on the axis) and datum_axis (its "
                          "direction)", "tolerance_kind_mismatch")
            dp = t["datum_point_mm"]
            if not isinstance(dp, list) or len(dp) != 3:
                raise err(f"{w}: datum_point_mm must be three numbers", "tolerance_kind_mismatch")
            td.datum_point = tuple(num(x, f"{w}: datum_point_mm component") for x in dp)
            ax = t["datum_axis"]
            if not isinstance(ax, list) or len(ax) != 3:
                raise err(f"{w}: datum_axis must be three numbers", "tolerance_kind_mismatch")
            ax = [num(x, f"{w}: datum_axis component") for x in ax]
            n = math.sqrt(sum(x * x for x in ax))
            if n == 0:
                raise err(f"{w}: datum_axis must not be [0, 0, 0]", "tolerance_kind_mismatch")
            td.datum_axis = tuple(x / n for x in ax)
            rg = t.get("range_deg")
            if rg is None:
                raise err(f"{w}: a rotation needs range_deg (+/- degrees, or [lo, hi])", "bad_range")
            if isinstance(rg, list):
                if len(rg) != 2:
                    raise err(f"{w}: range_deg must be a number (+/-) or [lo, hi]", "bad_range")
                lo, hi = num(rg[0], f"{w}: range_deg[0]"), num(rg[1], f"{w}: range_deg[1]")
                if lo > hi:
                    raise err(f"{w}: range_deg = [{lo:g}, {hi:g}] has lo > hi", "bad_range")
            else:
                a = num(rg, f"{w}: range_deg", lo=0.0, lo_incl=False)
                lo, hi = -a, a
            if max(abs(lo), abs(hi)) > 10.0:
                raise err(f"{w}: range_deg reaches {max(abs(lo), abs(hi)):g} degrees; a rotation tolerance is "
                          "limited to +/-10 degrees", "bad_range")
            td.angle_deg = (lo, hi)
        elif kind == "profile":
            td.t = num(t.get("plus_minus_mm"), f"{w}: plus_minus_mm", lo=0.0, lo_incl=False) \
                if "plus_minus_mm" in t else None
            if td.t is None:
                raise err(f"{w}: profile needs plus_minus_mm", "bad_range")
        elif kind == "position":
            if t.get("of") not in ("board_holes", "mounts"):
                raise err(f"{w}: of must be \"board_holes\" or \"mounts\"", "tolerance_kind_mismatch")
            td.of = t["of"]
            td.zone_d = num(t.get("zone_diameter_mm"), f"{w}: zone_diameter_mm", lo=0.0, lo_incl=False) \
                if "zone_diameter_mm" in t else None
            if td.zone_d is None:
                raise err(f"{w}: position needs zone_diameter_mm", "bad_range")
        else:   # diameter
            if t.get("of") not in ("board_holes", "screw"):
                raise err(f"{w}: of must be \"board_holes\" or \"screw\"", "tolerance_kind_mismatch")
            td.of = t["of"]
            if ("plus_minus_mm" in t) == ("range_mm" in t):
                raise err(f"{w}: give either plus_minus_mm or range_mm = [lo, hi]", "bad_range")
            if "plus_minus_mm" in t:
                a = num(t["plus_minus_mm"], f"{w}: plus_minus_mm", lo=0.0, lo_incl=False)
                td.diameter = (-a, a)
            else:
                rg = t["range_mm"]
                if not isinstance(rg, list) or len(rg) != 2:
                    raise err(f"{w}: range_mm must be [lo, hi]", "bad_range")
                lo, hi = num(rg[0], f"{w}: range_mm[0]"), num(rg[1], f"{w}: range_mm[1]")
                if lo > hi:
                    raise err(f"{w}: range_mm has lo > hi", "bad_range")
                td.diameter = (lo, hi)
        if kind in ("position", "diameter"):
            targets = applies if applies is not None else sorted(has_pcb)
            if not targets or any(a not in has_pcb for a in targets):
                raise err(f"{w}: a {kind} tolerance applies only to pcb_mounting requirements "
                          f"({', '.join(sorted(has_pcb)) or 'none in this project'})", "tolerance_kind_mismatch")
        tols.append(td)

    cmp = d.get("compare") or {}
    extra = set(cmp) - {"reduced_margin_mm"}
    if extra:
        raise err(f"unknown key(s) {sorted(extra)} in [compare]", "unknown_key")
    compare = {"reduced_margin_mm": num(cmp.get("reduced_margin_mm", 0.01), "[compare] reduced_margin_mm", lo=0.0)}
    stem = os.path.splitext(os.path.abspath(path))[0]
    prj = Project(path=os.path.abspath(path), sha256=hashlib.sha256(blob).hexdigest(), name=name, units="mm",
                  inputs=inputs, parts=parts, requirements=reqs, tolerances=tols, compare=compare,
                  lock_path=stem + ".lock.json", raw=d, design_revision=design_revision,
                  datums={}, envelopes={}, states={}, procedures=[], groups=groups)
    # phase5/SPEC.md 2: [datums], [envelopes], [[state]], [[procedure]] (procedure lane). Raises SetupError.
    if any(k in d for k in ("datums", "envelopes", "state", "procedure", "seats")) or "guides" in d or "hinges" in d:
        from .procedure import parse_procedures
        parse_procedures(d, prj, err=err, num=num, vec3=vec3, alias_list=alias_list)
    return prj


# =============================================================================================
# running
# =============================================================================================

def _tool():
    import OCP
    return {"name": "motioncheck", "version": __version__,
            "kernel": f"OCP {OCP.__version__}" if hasattr(OCP, "__version__") else "OCP"}


def _sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


_SI = re.compile(rb"SI_UNIT\s*\(\s*(?:\.(\w+)\.|\$)\s*,\s*\.METRE\.\s*\)")
_CONV = re.compile(rb"CONVERSION_BASED_UNIT\s*\(\s*'([^']*)'")


def _units_in_file(path):
    """Length units the STEP file declares (the importer converts them to mm)."""
    with open(path, "rb") as fh:
        raw = fh.read()
    out = []
    for m in _SI.finditer(raw):
        pre = (m.group(1) or b"").decode()
        out.append({"unit": (pre.lower() + "metre") if pre else "metre",
                    "mm_per_unit": {"MILLI": 1.0, "CENTI": 10.0, "": 1000.0, "MICRO": 1e-3}.get(pre)})
    for m in _CONV.finditer(raw):
        name = m.group(1).decode(errors="replace")
        out.append({"unit": name.lower(), "mm_per_unit": {"INCH": 25.4, "FOOT": 304.8}.get(name.upper())})
    seen, uniq = set(), []
    for u in out:
        if u["unit"] not in seen:
            seen.add(u["unit"])
            uniq.append(u)
    return uniq


def _definition(prj, req, tols):
    """Canonical requirement definition: its keys plus the tolerances that apply (SPEC 5). An alias that is
    not a [parts] alias (a modeled envelope of a procedure operation, phase5/SPEC.md 2.3) is recorded by name."""
    parts = getattr(prj, "parts", {}) or {}

    def sel(a):
        p = parts.get(a)
        if p is None:
            if a in (getattr(prj, "groups", None) or {}):        # phase8/SPEC.md P8-E1 item 6
                from .groups import selector
                return selector(prj, a)
            return {"envelope": a}
        return {"input": p.input, "select": p.select, "many": p.many}
    raw = req.raw if isinstance(req.raw, dict) else {}
    d = {"requirement": {k: raw[k] for k in sorted(raw)},
         "parts": {a: sel(a) for a in sorted({x for v in req.aliases.values() if v != "*" for x in v})},
         "tolerances": [{k: t.defn.raw[k] for k in sorted(t.defn.raw)} for t in sorted(tols, key=lambda t: t.id)]}
    blob = json.dumps(d, sort_keys=True, separators=(",", ":"), default=str)
    return d, hashlib.sha256(blob.encode()).hexdigest()


def _resolve_parts(asm, prj, slot_of, lock):
    from .identity import resolve_parts
    return resolve_parts(asm, prj.parts, slot_of, lock, project=prj.path)


def _read_lock(path):
    from .identity import read_lock
    return read_lock(path)


def project_setup_result(path, err, prj=None, seconds=0.0):
    reason = err.as_reason()
    reason["status"] = "INCONCLUSIVE"
    reason.setdefault("next_step", "edit the project file and fix the value named above (phase3/SPEC.md section 1)")
    return {"kind": "motioncheck.project_result", "schema": SCHEMA, "tool": _tool(),
            "project": {"file": os.path.abspath(path), "sha256": getattr(prj, "sha256", None),
                        "name": getattr(prj, "name", None), "units": "mm",
                        "compare": getattr(prj, "compare", None)},
            "inputs": [], "lock": None, "parts": [], "requirements": [],
            "reasons": [reason],
            "verdict": {"nominal": "INCONCLUSIVE", "tolerance": None, "overall": "INCONCLUSIVE"},
            "summary": {"headline": f"INCONCLUSIVE: {reason['message']}", "lines": [f"INCONCLUSIVE: {reason['message']}"],
                        "next_steps": [reason["next_step"]]},
            "comparison": None, "seconds": round(seconds, 2)}


def run_project(prj, *, progress=print, baseline=None, no_tolerance=False, budget=None, baseline_file=None):
    t0 = time.time()
    try:
        return _run_project(prj, progress, baseline, no_tolerance, budget or ToleranceBudget(), t0, baseline_file)
    except SetupError as e:
        return project_setup_result(prj.path, e, prj, time.time() - t0)


def _run_project(prj, progress, baseline, no_tolerance, budget, t0, baseline_file=None):
    from .step_loader import load_steps
    paths = [p for _, p in prj.inputs]
    progress(f"loading {len(paths)} input(s): " + ", ".join(f"{r} = {os.path.basename(p)}" for r, p in prj.inputs))
    asm = load_steps(paths if len(paths) > 1 else paths[0])
    slot_of = {role: i for i, (role, _) in enumerate(prj.inputs, 1)}
    checks = asm.load_check.get("files") or [{"file": asm.source, **asm.load_check}]
    inputs = []
    for (role, p), chk in zip(prj.inputs, checks):
        inputs.append({"role": role, "slot": slot_of[role], "file": p, "sha256": _sha(p),
                       "solids": sum(1 for lf in asm.leaves if lf.slot == slot_of[role]),
                       "placement_check_ok": bool(chk.get("ok")), "units_in_file": _units_in_file(p)})
    if not asm.load_check.get("ok"):
        raise SetupError(f"STEP placement cross-check failed: {checks}", code="evaluation_failure",
                         next_step="re-export the assembly; the importer's placements disagree with OCCT's")
    lock = _read_lock(prj.lock_path)
    prj._lock = lock                                        # pinned bindings, rebinds (phase5/SPEC.md 1.4, 1.5)
    prj._input_sha = {p: i["sha256"] for (_, p), i in zip(prj.inputs, inputs)}
    matches = _resolve_parts(asm, prj, slot_of, lock)
    res_tols = _resolve_tolerances(prj, matches)
    _check_plug_tolerances(prj, matches, res_tols)

    out = {"kind": "motioncheck.project_result", "schema": SCHEMA, "tool": _tool(),
           "project": {"file": prj.path, "sha256": prj.sha256, "name": prj.name, "units": "mm",
                       "compare": prj.compare},
           "inputs": inputs, "lock": _lock_json(prj.lock_path, lock),
           "parts": [_part_json(matches[a]) for a in prj.parts],
           "requirements": [], "reasons": [], "comparison": None,
           "options": {"tolerance": not no_tolerance},
           "design_revision": getattr(prj, "design_revision", None)}           # phase5/SPEC.md 4.4
    if getattr(prj, "groups", None):                        # phase8/SPEC.md 2.2: only when groups are declared
        from .groups import group_records
        out["groups"] = group_records(prj, matches)
    for req in prj.requirements:
        progress(f"[{req.id}] {req.kind}")
        r = _run_requirement(prj, req, asm, matches, res_tols, progress, no_tolerance, budget)
        out["requirements"].append(r)
    procs = None
    if getattr(prj, "procedures", None):                    # phase5/SPEC.md 2.5 (procedure lane)
        from .procedure import run_procedures
        out["procedures"] = run_procedures(prj, asm, matches, res_tols, progress=progress,
                                           no_tolerance=no_tolerance, budget=budget)
        procs = worst(*[pr["verdict"] for pr in out["procedures"]]) or "INCONCLUSIVE"
    nominal = worst(*[r["verdict"] for r in out["requirements"]])
    if nominal is None and procs is None:
        nominal = "INCONCLUSIVE"
    tol = worst(*[(r["tolerance"] or {}).get("verdict") for r in out["requirements"]])
    out["verdict"] = {"nominal": nominal, "tolerance": tol, "overall": worst(nominal, tol, procs)}
    if procs is not None:
        out["verdict"]["procedures"] = procs
    out["summary"] = _project_summary(out)
    out["seconds"] = round(time.time() - t0, 2)
    if baseline is not None:
        try:
            from .compare import compare
            out["comparison"] = compare(baseline, out, before_file=baseline_file)
        except Exception as e:  # noqa: BLE001 - a comparison problem never changes the verdicts
            out["comparison"] = {"error": f"{type(e).__name__}: {e}"}
    return out


def _lock_json(path, lock):
    out = {"file": path, "present": lock is not None}
    if lock is not None:
        out["schema"] = lock.get("schema")
        out["bindings_pinned"] = lock.get("schema") == 2
        out["rebinds"] = [{k: e.get(k) for k in ("id", "alias", "accept_binding", "reason", "confirmed_utc")
                           if e.get(k) is not None} for e in lock.get("rebinds") or [] if isinstance(e, dict)]
    return out


def _part_json(m):
    out = m.to_json()
    out["binding_source"] = getattr(m, "binding_source", "selector")      # phase5/SPEC.md 1.5
    if getattr(m, "rebind", None):
        out["rebind"] = m.rebind
    return out


def _resolve_tolerances(prj, matches):
    """Every tolerance bound to the usable solids of its aliases on this revision. Which tolerances a
    requirement depends on, and whether an unresolved alias blocks it, is decided per requirement before any
    geometry is filtered (_account, phase5/SPEC.md 1.2); `unresolved` lists the aliases with no usable solids."""
    out = []
    for td in prj.tolerances:
        rt = ResolvedTolerance(defn=td)
        rt.unresolved = []
        for a in td.parts:
            m = matches.get(a)
            if m is None:           # an envelope (phase5/SPEC.md 2.3): bound per operation by procedure.py
                continue
            if not _solids_usable(m):
                rt.unresolved.append(a)
                continue
            for lf in m.leaves:
                if id(lf) not in rt.leaf_ids:
                    rt.leaf_ids.add(id(lf))
                    rt.paths.append(solid_key(lf))
        out.append(rt)
    return out


def _check_plug_tolerances(prj, matches, tols):
    """SPEC 4.3, before any geometry: a placement that moves a USB plug without its receptacle is a
    setup error (the plug is guided by the receptacle and follows it)."""
    for req in prj.requirements:
        if req.kind != "usb_mating":
            continue
        plug = {id(lf) for lf in _leaves(matches, req.aliases["plug"])}
        rec = {id(lf) for lf in _leaves(matches, req.aliases["receptacle"])}
        for t in tols:
            if t.kind != "placement" or (t.defn.applies_to is not None and req.id not in t.defn.applies_to):
                continue
            if t.leaf_ids & plug and not t.leaf_ids & rec:
                raise SetupError(f"tolerance {t.id} moves the plug of requirement {req.id} but not its receptacle: a "
                                 "USB plug is guided by its receptacle and follows it",
                                 code="tolerance_plug_without_receptacle",
                                 next_step=f"add the receptacle to tolerance {t.id}'s parts (the plug then follows it), "
                                           "or remove the plug from it")


def _aliases_of(req):
    return sorted({a for v in req.aliases.values() if v != "*" for a in v})


def _leaves(matches, aliases):
    """Solids of the usable aliases among `aliases` (an alias with no usable solids contributes none)."""
    out, seen = [], set()
    for a in aliases:
        m = matches.get(a)
        if not _solids_usable(m):
            continue
        for lf in m.leaves:
            if id(lf) not in seen:
                seen.add(id(lf))
                out.append(lf)
    return out


def _selectors(matches, aliases):
    """Exact, unambiguous engine selectors for the nodes a usable alias matched: @slot:node_path."""
    sel = []
    for a in aliases:
        m = matches.get(a)
        if not _solids_usable(m):
            continue
        for n in m.nodes:
            s = f"@{n['slot']}:{n['node_path']}"
            if s not in sel:
                sel.append(s)
    return sel


def _legacy_reason(matches, a):
    """The phase-3 reason (part_missing / part_ambiguous / part_match_changed) for an alias with no usable
    solids: requirements that cannot be evaluated without it say so with this code first."""
    m = matches.get(a)
    if m is None:
        return {"code": "part_missing", "status": "INCONCLUSIVE", "part": a,
                "message": f"part {a} is not resolved in this scene", "next_step": None, "candidates": []}
    code = ("part_missing" if m.status == "missing" else "part_ambiguous" if m.status == "ambiguous"
            else "part_match_changed")
    return {"code": code, "status": "INCONCLUSIVE", "part": a,
            "message": m.message or f"part {a}: {m.status} ({m.identity})",
            "next_step": m.next_step, "candidates": m.candidates}


def _blocked_reason(req, matches):
    """part_missing / part_ambiguous / part_match_changed for the first alias the requirement names in a role
    that has no usable solids (phase 3); None when every named alias has usable solids."""
    for a in _aliases_of(req):
        if _dep_status(matches.get(a)) in ABSENT:
            return _legacy_reason(matches, a)
    return None


def _req_skeleton(prj, req, tols):
    definition, dsha = _definition(prj, req, tols)
    return {"id": req.id, "kind": req.kind, "definition": definition, "definition_sha256": dsha,
            "basis": req.values.get("basis"), "parts": {k: v for k, v in req.aliases.items()},
            "verdict": "INCONCLUSIVE", "evaluated": False, "reasons": [], "margin": None, "items": [],
            "summary": None, "tolerance": None, "result": None, "sections": [], "seconds": 0.0}


def _applicable(req, tols, relevant_ids):
    """Of the tolerances the dependency accounting bound for this requirement (`tols`, already in scope and
    with every required target resolved, _account), those that move at least one solid the engine checks."""
    out = []
    for t in tols:
        if t.kind in ("position", "diameter"):
            if req.kind == "pcb_mounting":
                out.append(t)
        elif t.leaf_ids & relevant_ids:
            out.append(t)
    return out


def evaluate_requirement(prj, req, scene, matches, all_tols, progress, no_tolerance, budget):
    """Public interface (phase5/SPEC.md 2.5): evaluate one requirement, or a procedure operation compiled into
    one (req.context set), on `scene` (the full Assembly, or a state view with the same select/resolve/leaves
    interface plus envelope leaves). `matches` maps every alias the requirement names, envelopes included, to
    an AliasMatch. Returns the per-requirement output (verdict, tolerance, overall, items, record, sections,
    witnesses, ...). The signature is owned by the lead; the body belongs to the verdict lane."""
    return _run_requirement(prj, req, scene, matches, all_tols, progress, no_tolerance, budget)


def _run_requirement(prj, req, asm, matches, all_tols, progress, no_tolerance, budget):
    """One requirement (or compiled procedure operation) with the phase-5 verdict layer (phase5/SPEC.md 1):
    dependency accounting before any geometry is filtered, evaluation on the usable part, gating (PASS only
    with every required dependency resolved, every applicable tolerance applied, the binding confirmed and
    the required proof; a verified failure still FAILs), and the record."""
    t0 = time.time()
    rk = _rule_key(req)
    pinned = _pinned_binding(_lock_of(prj), rk)
    acct = _account(prj, req, asm, matches, all_tols, pinned)
    sem, sem_sha, sem_ids = _semantic(prj, req, acct)
    cur = _binding_from(req, asm, matches, acct)
    bsha = _binding_sha(cur)
    changes = _diff_bindings(pinned, cur, _confirmed_remaps(acct, matches)) if pinned is not None else []
    blocking = (_dependency_reasons(req, acct, matches) + _datum_reasons(req, rk)
                + _narrowed_reasons(prj, rk, changes) + _seat_moved_reasons(prj, rk, changes)
                + _guide_moved_reasons(prj, rk, changes) + _hinge_moved_reasons(prj, rk, changes))
    out = _req_skeleton(prj, req, [])
    stop = _not_evaluable(req, matches, acct)
    partial_eval = False            # evaluated without an alias it names (missing / ambiguous / re-matched)
    ctx, result, items = None, None, []
    engine_reason = None
    if stop is None:
        partial_eval = any(_dep_status(matches.get(a)) in ABSENT for a in _aliases_of(req))
        for key, single in ALIAS_KEYS.get(req.kind, {}).items():
            if single and key in req.aliases and req.aliases[key] != "*":
                m = matches[req.aliases[key][0]]
                if getattr(m, "group", False):          # phase8/SPEC.md 2: a group moves (or bears) as one body
                    continue
                if _solids_usable(m) and (m.many or len(m.nodes) != 1):
                    raise SetupError(f"requirement {req.id}: {key} must name exactly one part (alias "
                                     f"{m.alias} matches {len(m.nodes)} nodes)",
                                     next_step=f"point {key} at an alias with many = false")
        apply_tols = [e["rt"] for e in acct["tplan"] if e["rt"] is not None]
        try:
            if req.kind == "pcb_mounting":
                result, items, ctx = _run_holes(prj, req, asm, matches, apply_tols, progress)
            elif req.kind == "lift_off":            # phase6/SPEC.md 2 (seat.py); no tolerance analysis in phase 6
                from .seat import run_lift_off
                result, items, ctx = run_lift_off(prj, req, asm, matches, progress, budget)
            elif req.kind == "slide":               # phase9/SPEC.md 3 (slide.py); tolerances: tolerance_unsupported
                from .slide import run_slide
                result, items, ctx = run_slide(prj, req, asm, matches, progress, budget)
            elif req.kind == "swing":               # phase10/SPEC.md 3 (swing.py); tolerances: tolerance_unsupported
                from .swing import run_swing
                result, items, ctx = run_swing(prj, req, asm, matches, progress, budget)
            elif req.kind == "clearance":
                result, items, ctx = _run_static(prj, req, asm, matches, apply_tols, progress, budget)
            else:
                result, items, ctx = _run_motion(prj, req, asm, matches, apply_tols, progress, budget)
        except SetupError as e:
            engine_reason = {**e.as_reason(), "status": "INCONCLUSIVE"}
    tols = ctx.tolerances if ctx is not None else []
    if stop is not None:
        out["reasons"] = ([stop] if stop.get("code") else [])
    elif engine_reason is not None:
        out["reasons"] = [engine_reason]
    else:
        out.update(_req_skeleton(prj, req, tols))
        out["result"] = result
        out["verdict"] = result["verdict"]
        out["evaluated"] = ctx is not None          # False: the engine stopped on a setup error
        if req.kind == "pcb_mounting":          # the holes engine lists reason codes as text ("H3:offset_violation")
            out["reasons"] = [{"code": c, "status": result["verdict"]} for c in result.get("reasons", [])]
        else:
            out["reasons"] = [r for r in result.get("reasons", []) if isinstance(r, dict)]
        out["items"] = items
        out["margin"] = _req_margin(items, result, req)
        for a in _aliases_of(req):      # phase 3: count_changed parts are evaluated, never better than INCONCLUSIVE
            if matches[a].identity == "count_changed":
                out["reasons"].append({"code": "part_count_changed", "status": "INCONCLUSIVE", "part": a,
                                       "message": matches[a].message})
    evaluated = bool(out["evaluated"])
    applicable = [e for e in acct["tplan"] if e["applicable"]]
    out["tolerance_skipped"] = bool(ctx is not None and tols and no_tolerance)   # --no-tolerance
    if ctx is not None and tols and not no_tolerance:
        progress(f"[{rk}] tolerance analysis: {', '.join(t.id for t in tols)}")
        try:
            from .tolerance import analyze
            out["tolerance"] = analyze(ctx)
        except ImportError:
            out["tolerance"] = {"verdict": "INCONCLUSIVE", "applied": [], "reasons": [{
                "code": "tolerance_unproven", "status": "INCONCLUSIVE",
                "message": "tolerance analysis is not available in this build"}]}
    if req.kind == "lift_off" and evaluated and [e for e in acct["tplan"] if e["applicable"]] and not no_tolerance:
        # SPEC6 2.1: tolerances on a lift-off are out of scope; they never pass silently
        ids = [e["id"] for e in acct["tplan"] if e["applicable"]]
        out["tolerance"] = {"verdict": "INCONCLUSIVE", "applied": [], "items": [], "reasons": [{
            "code": "tolerance_unsupported", "status": "INCONCLUSIVE", "tolerances": ids,
            "message": f"tolerance(s) {', '.join(ids)} apply to this lift-off; phase 6 certifies the nominal lift-off "
                       "only (phase6/SPEC.md 2.1)",
            "next_step": "remove the tolerance from this operation with applies_to, or treat the result as nominal"}]}
    if req.kind == "slide" and evaluated and [e for e in acct["tplan"] if e["applicable"]] and not no_tolerance:
        # phase9/SPEC.md 2: tolerances on a slide are out of scope; they never pass silently
        ids = [e["id"] for e in acct["tplan"] if e["applicable"]]
        out["tolerance"] = {"verdict": "INCONCLUSIVE", "applied": [], "items": [], "reasons": [{
            "code": "tolerance_unsupported", "status": "INCONCLUSIVE", "tolerances": ids,
            "message": f"tolerance(s) {', '.join(ids)} apply to this slide; phase 9 certifies the nominal slide only "
                       "(phase9/SPEC.md 2)",
            "next_step": "remove the tolerance from this operation with applies_to, or treat the result as nominal"}]}
    if req.kind == "swing" and evaluated and [e for e in acct["tplan"] if e["applicable"]] and not no_tolerance:
        # phase10/SPEC.md 2: tolerances on a swing are out of scope; they never pass silently
        ids = [e["id"] for e in acct["tplan"] if e["applicable"]]
        out["tolerance"] = {"verdict": "INCONCLUSIVE", "applied": [], "items": [], "reasons": [{
            "code": "tolerance_unsupported", "status": "INCONCLUSIVE", "tolerances": ids,
            "message": f"tolerance(s) {', '.join(ids)} apply to this swing; phase 10 certifies the nominal swing only "
                       "(phase10/SPEC.md 2)",
            "next_step": "remove the tolerance from this operation with applies_to, or treat the result as nominal"}]}
    applied_ids = [t.id for t in tols]
    if evaluated:
        blocking += _unbound_reasons(rk, acct, applied_ids)
    raw = {"nominal": out["verdict"], "tolerance": (out["tolerance"] or {}).get("verdict")}
    gate = _gate(out, acct, blocking, applicable, evaluated, no_tolerance)
    proof = _proof(out, applicable)
    if not proof["complete"] and not out.get("tolerance_skipped") and not blocking \
            and worst(out["verdict"], (out["tolerance"] or {}).get("verdict")) == "PASS":
        r = _reason("proof_incomplete", rk, message=(
            f"{rk}: the required proof ({proof['required']}) was not obtained (obtained: {proof['obtained']})"),
            next_step="rerun without --no-tolerance, or with a larger budget", tolerance_only=proof["required"] == "tolerance")
        gate["blocking"].append(r)
        blocking.append(r)
        _apply_block(out, r)
        proof = _proof(out, applicable)
    gate["pass_allowed"] = not gate["blocking"]
    if gate["blocking"]:
        out["reasons"] = out["reasons"] + [r for r in gate["blocking"] if r not in out["reasons"]]
    if evaluated:
        # the frame (input roles and hashes, datums, envelopes, state) is known before sections and witnesses
        # are drawn; the full record replaces this below
        rc = req.context or {}
        out["record"] = {"schema": 1, "rule": rk, "partial": True,
                         "frame": {"units": "mm", "inputs": _frame_inputs(prj, asm),
                                   "datums": list(rc.get("datums") or []), "envelopes": list(rc.get("envelopes") or []),
                                   "state": rc.get("state")}}
        out["sections"] = _sections(out, ctx)
        out["witnesses"] = _witnesses(out, ctx)
    # evaluated without an alias it names, and no failure that stands: report it as not evaluated (phase 3),
    # with what the usable part showed kept as evidence in the record
    if evaluated and partial_eval and not gate["verified_failure"]:
        gate["usable_part"] = {"verdict": raw["nominal"], "tolerance": raw["tolerance"], "margin": out["margin"],
                               "items": len(out["items"]),
                               "note": "evaluated on the usable part only; not a result for the requirement"}
        first = next(a for a in _aliases_of(req) if _dep_status(matches.get(a)) in ABSENT)
        legacy = _legacy_reason(matches, first)
        out.update(result=None, items=[], margin=None, tolerance=None, verdict="INCONCLUSIVE", evaluated=False,
                   sections=[], witnesses=[], tolerance_skipped=False)
        out["reasons"] = [legacy] + [r for r in gate["blocking"]]
        d, dsha = _definition(prj, req, [])
        out["definition"], out["definition_sha256"] = d, dsha
        tols = []
        applied_ids = []
        proof = _proof(out, applicable)
    out.setdefault("witnesses", [])
    out["overall"] = worst(out["verdict"], (out["tolerance"] or {}).get("verdict")) or "INCONCLUSIVE"
    out["semantic_sha256"], out["binding_sha256"] = sem_sha, bsha
    out["semantic"] = {"definition": sem, "tolerance_ids": sem_ids}
    out["record"] = _record(prj, req, asm, matches, acct, rk, cur, bsha, pinned, changes, gate, proof,
                            applied_ids if not out.get("tolerance_skipped") else [], out, sem_sha, no_tolerance)
    out["summary"] = _req_summary(out)
    out["seconds"] = round(time.time() - t0, 2)
    return out


# =============================================================================================
# phase 5 (phase5/SPEC.md 1): dependency accounting, gating, bindings, the record
# =============================================================================================

JUDGING_ROLES = ("moving", "plug", "receptacle", "stop", "tool", "board", "mounts", "base")   # SPEC 1.3 (a); base: SPEC6 2.3
ABSENT = ("missing", "ambiguous", "match_changed")      # unresolved, and no usable solids at all
VALUE_KEYS = ("direction", "start_mm", "travel_mm", "min_clearance_mm", "band_mm", "seated_at_mm",
              "hole_diameter_range_mm", "expected_holes", "screw_diameter_mm", "min_radial_clearance_mm",
              "max_offset_mm", "max_angle_deg", "max_seating_gap_mm", "angle_band_deg", "search_radius_mm",
              "search_depth_mm", "pair_angle_deg", "seat_annulus_mm", "side",
              "to_mm", "near_seat_mm", "near_seat_floor_mm", "requested_direction")      # last four: lift_off (phase 6)
DEP_KEYS = ("alias", "roles", "via", "required", "status", "identity", "state", "usable", "irrelevant_because",
            "candidate_rebind")
_UNRESOLVED_TEXT = {"missing": "matches nothing", "ambiguous": "matches several occurrences",
                    "match_changed": "now names a different occurrence than the pinned one",
                    "count_changed": "selects a different number of nodes than when pinned",
                    "partial": "has a selector in its list that matched nothing"}
_NO_LOCK = object()


def _canon(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), default=str)


def _sha_text(s):
    return hashlib.sha256(s.encode()).hexdigest()


def _canon_num(x):
    """Numbers as floats (1 and 1.0 are the same definition), recursively."""
    if isinstance(x, bool) or x is None or isinstance(x, str):
        return x
    if isinstance(x, (int, float)):
        return float(x)
    if isinstance(x, (list, tuple)):
        return [_canon_num(v) for v in x]
    if isinstance(x, dict):
        return {str(k): _canon_num(v) for k, v in x.items()}
    return str(x)


def _rule_key(req):
    """The requirement id, or PROC/OP for a compiled procedure operation (SPEC 1.3)."""
    ctx = req.context or {}
    op = ctx.get("operation")
    if op is not None:
        key = getattr(op, "key", None)
        if isinstance(key, str) and key:
            return key
        return f"{ctx.get('procedure') or getattr(op, 'procedure', '')}/{getattr(op, 'id', req.id)}"
    return req.id


def _role_label(req, role):
    op = (req.context or {}).get("operation")
    if role == "moving" and op is not None and getattr(op, "kind", None) == "tool_approach":
        return "tool"
    return role


def _dep_status(m):
    """SPEC 1.1: "resolved", or the unresolved state of an alias (missing, ambiguous, match_changed,
    count_changed, partial)."""
    if m is None:
        return "missing"
    if m.status in ("missing", "ambiguous"):
        return m.status
    if m.identity in ("match_changed", "count_changed", "partial"):
        return m.identity
    if getattr(m, "group", False) and m.status != "matched":        # phase8/SPEC.md 2.2: an unusable group
        return m.status
    return "resolved"


def _dep_status_of(status, identity):
    if status in ("missing", "ambiguous"):
        return status
    if identity in ("match_changed", "count_changed", "partial"):
        return identity
    return "resolved" if status == "matched" else "missing"


def _solids_usable(m):
    """The alias's matched solids may be evaluated: matched and not re-matched to another occurrence.
    count_changed and partial aliases are unresolved (they block PASS) but what they matched is real geometry
    and is evaluated (phase-3 behaviour for count_changed); their unconfirmed members are failure candidates."""
    return m is not None and m.status == "matched" and m.identity != "match_changed"


def _candidate_keys(m):
    """Solid keys an unresolved alias might stand for (SPEC 1.2, 1.3 (b)): its identity candidates; for a
    re-matched alias its current (wrong) match; for count_changed / partial its members not paired with a pin."""
    keys = set()
    if m is None:
        return keys
    for c in m.candidates or []:
        if isinstance(c, dict):
            keys.update(c.get("solid_keys") or [])
    st = _dep_status(m)
    if st == "match_changed":
        keys.update(solid_key(lf) for lf in m.leaves)
    if st in ("count_changed", "partial"):
        added = list((m.changes or {}).get("added") or []) if isinstance(m.changes, dict) else []
        for lf in m.leaves:
            if any(lf.node_path == a or lf.node_path.startswith(a + "/") for a in added):
                keys.add(solid_key(lf))
    return keys


def _declared_input(prj, role):
    raw = ((getattr(prj, "raw", None) or {}).get("inputs") or {}).get(role)
    if not isinstance(raw, str):
        return None
    q = os.path.expanduser(raw)
    return q if os.path.isabs(q) else os.path.normpath(os.path.join(os.path.dirname(prj.path), q))


def _rebind_cmd(prj, alias, input_role, selector):
    import shlex
    path = getattr(prj, "path", None) or "PROJECT.toml"
    bits = ["motioncheck", "project", "rebind", shlex.quote(path), alias, "--to", shlex.quote(selector)]
    now = dict(getattr(prj, "inputs", []) or []).get(input_role)
    declared = _declared_input(prj, input_role) if prj is not None else None
    if now and declared and os.path.abspath(now) != os.path.abspath(declared):
        bits += ["--input", shlex.quote(f"{input_role}={now}")]
    return " ".join(bits + ["--reason", '"TEXT"', "--confirm"])


def _accept_cmd(prj, rk):
    import shlex
    path = getattr(prj, "path", None) or "PROJECT.toml"
    return (f"motioncheck project rebind {shlex.quote(path)} --accept-binding {shlex.quote(rk)} "
            '--reason "TEXT" --confirm')


def _candidate_rebind(prj, m):
    """SPEC 1.5: the best identity candidate of an unresolved alias, as a confirmable rebind (or None)."""
    if m is None or _dep_status(m) not in ABSENT:
        return None
    cands = [c for c in m.candidates or [] if isinstance(c, dict) and c.get("selector")]
    pick = next((c for c in cands if c.get("pinned_match")), None)
    if pick is None:
        pick = next((c for c in cands if str(c.get("reason", "")).startswith("same shape")), None)
    if pick is None and m.status == "missing" and cands:
        pick = cands[0]                     # a similar name: offered, never assumed
    if pick is None:
        return None
    slot = pick.get("slot")
    return {"alias": m.alias, "selector": pick["selector"],
            "solid": f"@{slot}:{pick['path']}" if slot is not None else pick.get("path"),
            "solids": list(pick.get("solid_keys") or []), "reason": pick.get("reason"),
            "fingerprint_match": bool(pick.get("pinned_match")),
            "command": _rebind_cmd(prj, m.alias, m.input, pick["selector"])}


def _account(prj, req, scene, matches, all_tols, pinned=None):
    """SPEC 1.1-1.2, before any geometry is filtered: each role's membership (usable solids, after exclude;
    "*" = every solid of the scene not in another role), every dependency (role aliases, and the aliases of
    every tolerance in scope) marked required or irrelevant, and for every tolerance in scope whether it
    applies and, if it can be applied, its solids (ResolvedTolerance)."""
    rk = _rule_key(req)
    roles = list(req.aliases.items())
    named = {a for _, v in roles if v != "*" for a in v}
    role_leaves = {}
    for role, v in roles:
        if v == "*":
            continue
        lst, seen = [], set()
        for a in v:
            m = matches.get(a)
            if _solids_usable(m):
                for lf in m.leaves:
                    if id(lf) not in seen:
                        seen.add(id(lf))
                        lst.append(lf)
        role_leaves[role] = lst
    excl = {id(lf) for lf in role_leaves.get("exclude", [])}
    for role in list(role_leaves):
        if role not in ("exclude", "moving", "plug"):
            role_leaves[role] = [lf for lf in role_leaves[role] if id(lf) not in excl]
    taken = {id(lf) for lst in role_leaves.values() for lf in lst}
    for role, v in roles:
        if v == "*":
            role_leaves[role] = [lf for lf in scene.leaves if id(lf) not in taken]
    role_leaves = {role: role_leaves.get(role, []) for role, _ in roles}
    checked = {}
    for role, lst in role_leaves.items():
        if role != "exclude":
            for lf in lst:
                checked.setdefault(id(lf), lf)
    checked_keys = {solid_key(lf) for lf in checked.values()}
    wildcard = any(v == "*" for _, v in roles)

    deps = {}

    def dep(a):
        d = deps.get(a)
        if d is None:
            m = matches.get(a)
            st = _dep_status(m)
            d = deps[a] = {"alias": a, "roles": [], "via": [], "required": False,
                           "status": m.status if m is not None else "missing",
                           "identity": m.identity if m is not None else "unresolved", "state": st,
                           "usable": st == "resolved", "irrelevant_because": None, "candidate_rebind": None,
                           "_why": [], "_role": False, "_tols": []}
        return d
    for role, v in roles:
        if v == "*":
            continue
        for a in v:
            d = dep(a)
            lab = _role_label(req, role)
            if lab not in d["roles"]:
                d["roles"].append(lab)
                d["via"].append(f"role {lab}")
            d["required"] = d["_role"] = True

    # an operation's roles include its state's present set (SPEC 1.1): an alias of the state chain that is not
    # usable on this revision (procedure.py lists them) is a required dependency
    st_ctx = (req.context or {}).get("state")
    for u in (st_ctx.get("unresolved") or [] if isinstance(st_ctx, dict) else []):
        if not isinstance(u, dict) or not u.get("alias"):
            continue
        d = dep(u["alias"])
        if matches.get(u["alias"]) is None:
            d["status"], d["identity"] = u.get("status") or "missing", u.get("identity") or "unresolved"
            d["state"] = _dep_status_of(d["status"], d["identity"])
            d["usable"] = d["state"] == "resolved"
        lab = f"state:{u.get('state')}"
        if lab not in d["roles"]:
            d["roles"].append(lab)
            d["via"].append(f"state {u.get('state')} (present set)")
        d["required"] = d["_role"] = True
        d["state_id"] = u.get("state")

    pinned_tols = {t.get("id"): t for t in (pinned or {}).get("tolerances") or [] if isinstance(t, dict)}
    tplan, out_of_scope = [], []
    for t in all_tols:
        td = t.defn
        explicit = td.applies_to is not None and rk in td.applies_to
        if td.applies_to is not None and not explicit:
            out_of_scope.append({"id": td.id, "reason": "applies_to names other requirements",
                                 "applies_to": list(td.applies_to)})
            continue
        e = {"t": t, "id": td.id, "kind": td.kind, "explicit": explicit, "applicable": False, "aliases": {},
             "unresolved": [], "rt": None, "reason": None, "why": []}
        tplan.append(e)
        if td.kind in ("position", "diameter"):
            e["applicable"] = req.kind == "pcb_mounting"
            if e["applicable"]:
                e["rt"] = t
            else:
                e["reason"] = "kind_not_applicable"
                e["why"].append(f"a {td.kind} tolerance applies to pcb_mounting requirements only")
            continue
        for a in td.parts:
            m = matches.get(a)
            if m is None:          # an envelope (or alias) this requirement's scene does not contain
                e["aliases"][a] = False
                e["why"].append(f"{a} is not part of this requirement")
                continue
            d = dep(a)
            d["roles"].append(f"tolerance:{td.id}")
            st = _dep_status(m)
            if explicit:
                d["via"].append(f"tolerance {td.id} (applies_to)")
                need, why = True, None
            else:
                d["via"].append(f"tolerance {td.id} (in scope: no applies_to)")
                if st == "resolved":
                    need = any(id(lf) in checked for lf in m.leaves)
                    why = f"tolerance {td.id} moves no solid of this requirement"
                else:
                    own = _solids_usable(m) and any(id(lf) in checked for lf in m.leaves)
                    cand = bool(_candidate_keys(m) & checked_keys)
                    rec = bool((pinned_tols.get(td.id) or {}).get("solids"))
                    need = wildcard or a in named or own or cand or rec
                    why = (f"tolerance {td.id}: {a} is {st}; checked: this requirement has no wildcard role, does not "
                           f"name {a}, none of {a}'s solids or identity candidates is in its membership, and "
                           + ("its pinned binding does not record the tolerance as applied" if pinned is not None
                              else "its binding is not pinned"))
            if need:
                d["required"] = True
                d["_tols"].append(td.id)
            else:
                d["_why"].append(why)
                e["why"].append(why)
            e["aliases"][a] = need
            if need and st in ABSENT:
                e["unresolved"].append(a)
        e["applicable"] = explicit or any(e["aliases"].values())
        if not e["applicable"]:
            e["reason"] = "moves_no_solid"
            continue
        if e["unresolved"]:
            e["reason"] = "target_unresolved"
            continue
        rt = ResolvedTolerance(defn=td)
        for a in td.parts:
            m = matches.get(a)
            if _solids_usable(m):
                for lf in m.leaves:
                    if id(lf) not in rt.leaf_ids:
                        rt.leaf_ids.add(id(lf))
                        rt.paths.append(solid_key(lf))
        e["rt"] = rt
    for d in deps.values():
        if not d["required"]:
            d["irrelevant_because"] = "; ".join(d["_why"]) or "not used by this requirement"
        elif d["state"] != "resolved":
            d["candidate_rebind"] = _candidate_rebind(prj, matches.get(d["alias"]))
    unresolved = [d for d in deps.values() if d["required"] and d["state"] != "resolved"]
    cand_keys = set()
    for d in unresolved:
        cand_keys |= _candidate_keys(matches.get(d["alias"]))
    # a solid that a resolved alias of this requirement names in one of its roles is confirmed as that part
    # (the mover of every pair, say): it is not a candidate for an unresolved alias (SPEC 1.3 (b))
    confirmed = {solid_key(lf) for a in named if _dep_status(matches.get(a)) == "resolved"
                 for lf in matches[a].leaves}
    cand_keys -= confirmed
    return {"rk": rk, "role_leaves": role_leaves, "checked": checked, "checked_keys": checked_keys,
            "wildcard": wildcard, "deps": deps, "tplan": tplan, "out_of_scope": out_of_scope,
            "unresolved": unresolved, "cand_keys": cand_keys, "declared": [t.id for t in all_tols]}


# ---- semantic definition (SPEC 1.7) -------------------------------------------------------------

def _alias_sel(prj, a):
    p = (getattr(prj, "parts", None) or {}).get(a)
    if p is not None:
        return {"input": p.input, "select": list(p.select), "many": bool(p.many)}
    if a in (getattr(prj, "envelopes", None) or {}):
        return {"envelope": a}
    if a in (getattr(prj, "groups", None) or {}):            # phase8/SPEC.md P8-E1 item 6
        from .groups import selector
        return selector(prj, a)
    return {"alias": a}


def _tol_semantic(prj, td):
    """A tolerance in scope as it bears on the requirement: kind, parts as selectors, ranges, datum, and
    whether it applies explicitly (applies_to names this requirement) or implicitly; never its id or basis."""
    out = {"kind": td.kind, "applies_to": "this requirement" if td.applies_to is not None else None}
    if td.kind in ("placement", "profile", "rotation"):
        out["parts"] = [_alias_sel(prj, a) for a in td.parts]
    if td.kind == "placement":
        out["box_mm"] = [list(b) for b in td.box] if td.box else None
    elif td.kind == "profile":
        out["plus_minus_mm"] = td.t
    elif td.kind == "rotation":
        out.update(datum_point_mm=list(td.datum_point or ()), datum_axis=list(td.datum_axis or ()),
                   range_deg=list(td.angle_deg or ()))
    elif td.kind == "position":
        out.update(of=td.of, zone_diameter_mm=td.zone_d)
    elif td.kind == "diameter":
        out.update(of=td.of, range_mm=list(td.diameter or ()))
    return _canon_num(out)


def _semantic(prj, req, acct):
    """(definition, semantic_sha256, tolerance ids in definition order): what the requirement asks, without
    its id, basis or other free text (SPEC 1.7)."""
    values = {k: req.values[k] for k in VALUE_KEYS if k in req.values}
    roles = {}
    for role, v in req.aliases.items():
        roles[_role_label(req, role)] = "*" if v == "*" else [_alias_sel(prj, a) for a in v]
    tl = sorted(((_tol_semantic(prj, e["t"].defn), e["id"]) for e in acct["tplan"]), key=lambda x: _canon(x[0]))
    sem = {"kind": req.kind, "values": _canon_num(values), "roles": roles, "tolerances": [t for t, _ in tl],
           "context": _canon_num((req.context or {}).get("semantic"))}
    return sem, _sha_text(_canon(sem)), [i for _, i in tl]


# ---- bindings (SPEC 1.4) ------------------------------------------------------------------------

def _binding_from(req, scene, matches, acct):
    from .identity import member_fingerprint
    ctx = req.context or {}
    roles = {}
    for role in req.aliases:
        roles[_role_label(req, role)] = [{"key": solid_key(lf), "fingerprint": member_fingerprint(lf, scene)}
                                         for lf in acct["role_leaves"].get(role, [])]
    tols = []
    for e in acct["tplan"]:
        if not e["applicable"]:
            continue
        if e["kind"] in ("position", "diameter"):
            tols.append({"id": e["id"], "solids": None})
            continue
        rt = e["rt"]
        tols.append({"id": e["id"], "solids": [k for k in (rt.paths if rt is not None else [])
                                               if k in acct["checked_keys"]]})
    datums = []
    for dm in ctx.get("datums") or []:
        if isinstance(dm, dict):
            datums.append({k: dm.get(k) for k in ("id", "kind", "source", "status", "point_mm", "direction", "normal")
                           if k in dm})
    rebinds = sorted({m.rebind["id"] for d in acct["deps"].values() if d["required"]
                      for m in [matches.get(d["alias"])] if m is not None and getattr(m, "rebind", None)})
    return {"rule": acct["rk"], "roles": roles, "tolerances": tols, "datums": datums,
            "context": ctx.get("binding"), "rebinds": rebinds}


def _binding_sha(b):
    return _sha_text(_canon({k: b.get(k) for k in ("roles", "tolerances", "datums", "context", "rebinds")}))


def binding_of(req, scene, matches, tols, *, prj=None) -> dict:
    """Public interface (phase5/PLAN.md): the SPEC 1.4 binding of a requirement or compiled operation on this
    scene: membership per role as {key, fingerprint}, each applicable tolerance with the solid keys it moves,
    measured datum values, req.context["binding"], applied rebinds, the semantic_sha256 and its own sha256."""
    acct = _account(prj, req, scene, matches, tols, None)
    b = _binding_from(req, scene, matches, acct)
    b["semantic_sha256"] = _semantic(prj, req, acct)[1]
    b["sha256"] = _binding_sha(b)
    return b


_FP_VOL_REL, _FP_VOL_ABS, _FP_EXT, _FP_CEN = 1e-3, 1e-3, 0.01, 0.01      # identity.py SPEC 2.2 limits


def _fp_same_shape(a, b):
    if not a or not b or a.get("solids") != b.get("solids"):
        return False
    if a.get("extents_mm") is None or b.get("extents_mm") is None:
        return a.get("extents_mm") is None and b.get("extents_mm") is None
    va, vb = float(a.get("volume_mm3") or 0.0), float(b.get("volume_mm3") or 0.0)
    if abs(va - vb) > _FP_VOL_REL * abs(va) + _FP_VOL_ABS:
        return False
    return all(abs(x - y) <= _FP_EXT for x, y in zip(a["extents_mm"], b["extents_mm"]))


def _fp_same_place(a, b):
    if not _fp_same_shape(a, b):
        return False
    ca, cb = a.get("centroid_mm"), b.get("centroid_mm")
    if ca is None or cb is None:
        return ca is None and cb is None
    return math.dist(ca, cb) <= _FP_CEN


def _key_parts(key):
    k = str(key or "")
    return (k.split(":", 1)[0], k.split(":", 1)[1]) if k.startswith("@") and ":" in k else ("", k)


def diff_bindings(pinned, current, confirmed=None):
    """SPEC 1.4: changes of `current` against `pinned` (two bindings). A pinned member matches a current one
    with the same key, or through a confirmed rebind (1.5: `confirmed` lists the applied rebinds as
    {"id", "from_nodes", "to_node"}), or failing that the same fingerprint (same shape and place). Kinds:
    narrowed (a pinned member with no match, or a tolerance that moves fewer solids), grown, rebound (matched by
    a confirmed rebind or by fingerprint under a new key), changed (same key, moved or reshaped), datum_moved.
    Pure JSON in, list out."""
    if not isinstance(pinned, dict) or not isinstance(current, dict):
        return []
    confirmed = [c for c in confirmed or [] if isinstance(c, dict) and c.get("to_node")]
    out, remap = [], {}
    proles, croles = pinned.get("roles") or {}, current.get("roles") or {}
    for role in list(proles) + [r for r in croles if r not in proles]:
        P = [x for x in proles.get(role) or [] if isinstance(x, dict)]
        C = [x for x in croles.get(role) or [] if isinstance(x, dict)]
        ckeys = {c.get("key"): c for c in C}
        used, left = set(), []
        for p in P:
            c = ckeys.get(p.get("key"))
            if c is not None and p.get("key") not in used:
                used.add(p.get("key"))
                remap[p.get("key")] = p.get("key")
                if not _fp_same_place(p.get("fingerprint"), c.get("fingerprint")):
                    ch = {"kind": "changed", "role": role, "key": p.get("key")}
                    pf, cf = p.get("fingerprint") or {}, c.get("fingerprint") or {}
                    if pf.get("centroid_mm") and cf.get("centroid_mm"):
                        ch["centroid_delta_mm"] = [round(b - a, 6) for a, b in zip(pf["centroid_mm"], cf["centroid_mm"])]
                    ch["same_shape"] = _fp_same_shape(pf, cf)
                    out.append(ch)
            else:
                left.append(p)
        rest = [c for c in C if c.get("key") not in used]
        for p in left:
            pslot, ppath = _key_parts(p.get("key"))
            rb = next((r for r in confirmed if ppath in (r.get("from_nodes") or [])), None)
            c = None
            if rb is not None:
                c = next((c for c in rest if _key_parts(c.get("key")) == (pslot, rb.get("to_node"))), None)
            if c is not None:
                rest.remove(c)
                remap[p.get("key")] = c.get("key")
                out.append({"kind": "rebound", "role": role, "from": p.get("key"), "to": c.get("key"),
                            "via": f"rebind {rb.get('id')}",
                            "fingerprint_match": bool(_fp_same_place(p.get("fingerprint"), c.get("fingerprint")))})
                continue
            c = next((c for c in rest if _fp_same_place(p.get("fingerprint"), c.get("fingerprint"))), None)
            if c is not None:
                rest.remove(c)
                remap[p.get("key")] = c.get("key")
                out.append({"kind": "rebound", "role": role, "from": p.get("key"), "to": c.get("key")})
            else:
                out.append({"kind": "narrowed", "role": role, "key": p.get("key")})
        for c in rest:
            out.append({"kind": "grown", "role": role, "key": c.get("key")})
    ptols = {t.get("id"): t for t in pinned.get("tolerances") or [] if isinstance(t, dict)}
    ctols = {t.get("id"): t for t in current.get("tolerances") or [] if isinstance(t, dict)}
    for tid, pt in ptols.items():
        if pt.get("solids") is None:
            continue
        ps = list(pt.get("solids") or [])
        cs = set((ctols.get(tid) or {}).get("solids") or [])
        lost = [k for k in ps if k not in cs and remap.get(k) not in cs]
        if lost or tid not in ctols:
            out.append({"kind": "narrowed", "tolerance": tid, "keys": lost or ps, "before": len(ps),
                        "after": len(cs)})
    for tid, ct in ctols.items():
        if tid not in ptols and ct.get("solids"):
            out.append({"kind": "grown", "tolerance": tid, "keys": list(ct.get("solids") or [])})
    pd = {d.get("id"): d for d in pinned.get("datums") or [] if isinstance(d, dict)}
    for d in current.get("datums") or []:
        if not isinstance(d, dict) or d.get("id") not in pd:
            continue
        p = pd[d.get("id")]
        a, b = p.get("point_mm"), d.get("point_mm")
        moved = None
        if isinstance(a, list) and isinstance(b, list) and len(a) == len(b) == 3:
            moved = math.dist(a, b)
        dirs = [(p.get(k), d.get(k)) for k in ("direction", "normal")]
        turned = any(isinstance(x, list) and isinstance(y, list) and len(x) == len(y) == 3
                     and max(abs(i - j) for i, j in zip(x, y)) > 1e-6 for x, y in dirs)
        if (moved is not None and moved > 1e-4) or turned:
            out.append({"kind": "datum_moved", "datum": d.get("id"),
                        "moved_mm": round(moved, 6) if moved is not None else None, "turned": turned})
    # phase6/SPEC.md 2.2 (seat lane): a measured seat face (context.seat, one entry per pair and side) that moved
    # more than 1e-4 mm along the normal, changed area by more than 1e-3 mm^2, changed solid or changed status
    pctx, cctx = pinned.get("context"), current.get("context")
    pseat = pctx.get("seat") if isinstance(pctx, dict) else None
    cseat = cctx.get("seat") if isinstance(cctx, dict) else None
    if isinstance(pseat, list) or isinstance(cseat, list):
        cur = {(e.get("pair"), e.get("side")): e for e in cseat or [] if isinstance(e, dict)}
        pin = {(e.get("pair"), e.get("side")): e for e in pseat or [] if isinstance(e, dict)}
        for key in list(pin) + [k for k in cur if k not in pin]:
            p, c = pin.get(key), cur.get(key)
            why, moved, darea = [], None, None
            if p is None or c is None:
                why.append("not in the pinned binding" if p is None else "not measured on this revision")
            else:
                if p.get("status") != c.get("status"):
                    why.append(f"status {p.get('status')} -> {c.get('status')}")
                if p.get("solid") != c.get("solid"):
                    why.append(f"solid {p.get('solid')} -> {c.get('solid')}")
                po, co = p.get("plane_offset_mm"), c.get("plane_offset_mm")
                if isinstance(po, (int, float)) and isinstance(co, (int, float)):
                    moved = co - po
                    if abs(moved) > 1e-4:
                        why.append(f"plane moved {moved:+.6f} mm along the normal")
                elif (po is None) != (co is None):
                    why.append("plane offset no longer measured" if co is None else "plane offset newly measured")
                pa, ca = p.get("area_mm2"), c.get("area_mm2")
                if isinstance(pa, (int, float)) and isinstance(ca, (int, float)):
                    darea = ca - pa
                    if abs(darea) > 1e-3:
                        why.append(f"area {pa:g} -> {ca:g} mm^2")
            if why:
                out.append({"kind": "seat_moved", "pair": key[0], "side": key[1], "changes": why,
                            "moved_mm": None if moved is None else round(moved, 6),
                            "area_delta_mm2": None if darea is None else round(darea, 4),
                            "before": p, "after": c})
    pguide = pctx.get("guide") if isinstance(pctx, dict) else None      # phase9/SPEC.md 1.2: guide faces
    cguide = cctx.get("guide") if isinstance(cctx, dict) else None
    if isinstance(pguide, list) or isinstance(cguide, list):
        out += _guide_changes(pguide, cguide)
    phinge = pctx.get("hinge") if isinstance(pctx, dict) else None      # phase10/SPEC.md 1.2: hinge faces
    chinge = cctx.get("hinge") if isinstance(cctx, dict) else None
    if isinstance(phinge, list) or isinstance(chinge, list):
        out += _hinge_changes(phinge, chinge)
    ppose = ((pctx.get("state") or {}).get("posed") if isinstance(pctx, dict) else None)   # P10-E1 10: pose axes
    cpose = ((cctx.get("state") or {}).get("posed") if isinstance(cctx, dict) else None)
    if isinstance(ppose, list) or isinstance(cpose, list):
        out += _pose_changes(ppose, cpose)
    return out


def _hinge_changes(phinge, chinge):
    """phase10/SPEC.md 1.2, P10-E1 10: a pinned interface face whose solid or status changed, whose radius or offset
    moved more than 1e-4 mm, whose axis line moved more than 1e-4 mm at either end of its z-extent, or whose area changed
    by more than 1e-3 mm^2 (hinge_moved)."""
    from .swing import axis_lines_differ
    out = []
    cur = {(e.get("interface"), e.get("side")): e for e in chinge or [] if isinstance(e, dict)}
    pin = {(e.get("interface"), e.get("side")): e for e in phinge or [] if isinstance(e, dict)}
    for key in list(pin) + [k for k in cur if k not in pin]:
        p, c = pin.get(key), cur.get(key)
        why, moved, darea = [], None, None
        if p is None or c is None:
            why.append("not in the pinned binding" if p is None else "not measured on this revision")
        else:
            for k in ("status", "solid"):
                if p.get(k) != c.get(k):
                    why.append(f"{k} {p.get(k)} -> {c.get(k)}")
            for k, what in (("radius_mm", "radius"), ("offset_mm", "offset")):
                po, co = p.get(k), c.get(k)
                if isinstance(po, (int, float)) and isinstance(co, (int, float)):
                    if abs(co - po) > 1e-4:
                        moved = co - po
                        why.append(f"{what} moved {co - po:+.6f} mm")
                elif (po is None) != (co is None):
                    why.append(f"{what} no longer measured" if co is None else f"{what} newly measured")
            if p.get("axis_point_mm") and c.get("axis_point_mm"):
                d = axis_lines_differ(p, c, p.get("z_extent_mm") or [0.0, 0.0])
                if d is not None and d > 1e-4:
                    moved = d if moved is None else moved
                    why.append(f"axis moved {d:.6f} mm at an end of the face's z-extent")
            pa, ca = p.get("area_mm2"), c.get("area_mm2")
            if isinstance(pa, (int, float)) and isinstance(ca, (int, float)):
                darea = ca - pa
                if abs(darea) > 1e-3:
                    why.append(f"area {pa:g} -> {ca:g} mm^2")
        if why:
            out.append({"kind": "hinge_moved", "interface": key[0], "side": key[1], "changes": why,
                        "moved_mm": None if moved is None else round(moved, 6),
                        "area_delta_mm2": None if darea is None else round(darea, 4), "before": p, "after": c})
    return out


def _pose_changes(ppose, cpose):
    """P10-E1 10: the axis a state pose turns about moved by more than 1e-4 mm at either end of the base face's z-extent,
    or the pose itself changed (hinge_moved on every operation of the posed state)."""
    from .swing import axis_lines_differ
    out = []
    cur = {(e.get("alias"), e.get("state")): e for e in cpose or [] if isinstance(e, dict)}
    pin = {(e.get("alias"), e.get("state")): e for e in ppose or [] if isinstance(e, dict)}
    for key in list(pin) + [k for k in cur if k not in pin]:
        p, c = pin.get(key), cur.get(key)
        why = []
        if p is None or c is None:
            why.append("not in the pinned binding" if p is None else "no longer posed")
        else:
            for k in ("hinge", "angle_deg"):
                if p.get(k) != c.get(k):
                    why.append(f"{k} {p.get(k)} -> {c.get(k)}")
            d = axis_lines_differ(p, c, p.get("z_extent_mm") or [0.0, 0.0])
            if d is None or d > 1e-4:
                why.append("pose axis not measured" if d is None else f"pose axis moved {d:.6f} mm")
        if why:
            out.append({"kind": "hinge_moved", "interface": f"pose of {key[0]}", "side": key[1], "changes": why,
                        "moved_mm": None, "area_delta_mm2": None, "before": p, "after": c})
    return out


def _hinge_moved_reasons(prj, rk, changes):
    """phase10/SPEC.md 1.2: a hinge face (or a pose axis) that changed since the binding was pinned blocks PASS
    (hinge_moved) until the binding is accepted (--accept-binding PROC/OP)."""
    out = []
    for c in changes:
        if c.get("kind") != "hinge_moved":
            continue
        msg = (f"hinge face {c.get('interface')}/{c.get('side')} of {rk} changed since its binding was pinned: "
               f"{'; '.join(c.get('changes') or [])}")
        nxt = (f"If the hinge was changed on purpose, accept the binding with `{_accept_cmd(prj, rk)}`; otherwise "
               "restore the hinge face in CAD or correct the near point.")
        r = _reason("hinge_moved", rk, alias=None, message=msg, next_step=nxt)
        r.update(interface=c.get("interface"), side=c.get("side"), moved_mm=c.get("moved_mm"),
                 area_delta_mm2=c.get("area_delta_mm2"))
        out.append(r)
    return out


def _guide_changes(pguide, cguide):
    """phase9/SPEC.md 1.2, P9-E1 12: a pinned guide face that moved more than 1e-4 mm along its normal, changed area by
    more than 1e-3 mm^2, or changed solid or status (guide_moved)."""
    out = []
    cur = {(e.get("pair"), e.get("side")): e for e in cguide or [] if isinstance(e, dict)}
    pin = {(e.get("pair"), e.get("side")): e for e in pguide or [] if isinstance(e, dict)}
    for key in list(pin) + [k for k in cur if k not in pin]:
        p, c = pin.get(key), cur.get(key)
        why, moved, darea = [], None, None
        if p is None or c is None:
            why.append("not in the pinned binding" if p is None else "not measured on this revision")
        else:
            if p.get("status") != c.get("status"):
                why.append(f"status {p.get('status')} -> {c.get('status')}")
            if p.get("solid") != c.get("solid"):
                why.append(f"solid {p.get('solid')} -> {c.get('solid')}")
            po, co = p.get("plane_offset_mm"), c.get("plane_offset_mm")
            if isinstance(po, (int, float)) and isinstance(co, (int, float)):
                moved = co - po
                if abs(moved) > 1e-4:
                    why.append(f"plane moved {moved:+.6f} mm along the normal")
            elif (po is None) != (co is None):
                why.append("plane offset no longer measured" if co is None else "plane offset newly measured")
            pa, ca = p.get("area_mm2"), c.get("area_mm2")
            if isinstance(pa, (int, float)) and isinstance(ca, (int, float)):
                darea = ca - pa
                if abs(darea) > 1e-3:
                    why.append(f"area {pa:g} -> {ca:g} mm^2")
        if why:
            out.append({"kind": "guide_moved", "pair": key[0], "side": key[1], "changes": why,
                        "moved_mm": None if moved is None else round(moved, 6),
                        "area_delta_mm2": None if darea is None else round(darea, 4), "before": p, "after": c})
    return out


def _seat_moved_reasons(prj, rk, changes):
    """phase6/SPEC.md 2.2: a seat face that changed since the binding was pinned blocks PASS (seat_moved) until the
    binding is accepted (phase-5 1.4/1.5 semantics)."""
    out = []
    for c in changes:
        if c.get("kind") != "seat_moved":
            continue
        msg = (f"seat face {c.get('pair')}/{c.get('side')} of {rk} changed since its binding was pinned: "
               f"{'; '.join(c.get('changes') or [])}")
        nxt = (f"If the seat was changed on purpose, accept the binding with `{_accept_cmd(prj, rk)}`; otherwise "
               "restore the seat face in CAD or correct the near point.")
        r = _reason("seat_moved", rk, alias=None, message=msg, next_step=nxt)
        r.update(pair=c.get("pair"), side=c.get("side"), moved_mm=c.get("moved_mm"),
                 area_delta_mm2=c.get("area_delta_mm2"))
        out.append(r)
    return out


def _guide_moved_reasons(prj, rk, changes):
    """phase9/SPEC.md 1.2: a guide face that changed since the binding was pinned blocks PASS (guide_moved) until the
    binding is accepted (--accept-binding PROC/OP)."""
    out = []
    for c in changes:
        if c.get("kind") != "guide_moved":
            continue
        msg = (f"guide face {c.get('pair')}/{c.get('side')} of {rk} changed since its binding was pinned: "
               f"{'; '.join(c.get('changes') or [])}")
        nxt = (f"If the guide was changed on purpose, accept the binding with `{_accept_cmd(prj, rk)}`; otherwise "
               "restore the guide face in CAD or correct the near point.")
        r = _reason("guide_moved", rk, alias=None, message=msg, next_step=nxt)
        r.update(pair=c.get("pair"), side=c.get("side"), moved_mm=c.get("moved_mm"),
                 area_delta_mm2=c.get("area_delta_mm2"))
        out.append(r)
    return out


_diff_bindings = diff_bindings


def _confirmed_remaps(acct, matches):
    """The confirmed rebinds (SPEC 1.5) behind this requirement's aliases, for diff_bindings."""
    out = []
    for d in acct["deps"].values():
        m = matches.get(d["alias"])
        rb = getattr(m, "rebind", None) if m is not None else None
        if rb and rb.get("to_node"):
            out.append({"id": rb.get("id"), "from_nodes": rb.get("from_nodes") or [], "to_node": rb["to_node"]})
    return out


def _lock_of(prj):
    lock = getattr(prj, "_lock", _NO_LOCK)
    if lock is _NO_LOCK:
        try:
            lock = _read_lock(prj.lock_path) if getattr(prj, "lock_path", None) else None
        except SetupError:
            lock = None
        try:
            prj._lock = lock
        except AttributeError:
            pass
    return lock


def _pinned_binding(lock, rk):
    if not isinstance(lock, dict) or lock.get("schema") != 2:
        return None
    b = (lock.get("bindings") or {}).get(rk)
    return b if isinstance(b, dict) else None


# ---- gating (SPEC 1.3) --------------------------------------------------------------------------

def _reason(code, rk, *, alias=None, datum=None, tolerance=None, message, next_step=None, candidate_rebind=None,
            tolerance_only=False):
    r = {"code": code, "status": "INCONCLUSIVE"}
    if datum is not None:
        r["datum"] = datum
    else:
        r["alias"] = alias
    r.update({"rule": rk, "tolerance": tolerance, "message": message, "next_step": next_step,
              "candidate_rebind": candidate_rebind,
              "blocks": ["tolerance"] if tolerance_only else ["nominal", "tolerance"]})
    return r


def _dependency_reasons(req, acct, matches):
    rk = acct["rk"]
    out = []
    for d in acct["unresolved"]:
        a, st = d["alias"], d["state"]
        m = matches.get(a)
        if getattr(m, "group", False):         # an unmatched group is reported by its own code (procedure.py)
            continue
        code = f"dependency_{st}"
        cand = d["candidate_rebind"]
        role_roles = [r for r in d["roles"] if not r.startswith("tolerance:")]
        tids = list(dict.fromkeys(d["_tols"]))
        base = f"{rk} depends on part alias '{a}', which {_UNRESOLVED_TEXT.get(st, st)} on this revision"
        if cand:
            nxt = (f"If '{cand['selector']}' ({cand['reason']}) is the same part, confirm it with `{cand['command']}` "
                   f"(TEXT: why); or fix [parts] {a} or the name in CAD. Until then {rk} cannot PASS.")
            hint = f"; candidate: '{cand['selector']}' ({cand['reason']})"
        else:
            nxt = (m.next_step if m is not None and m.next_step else
                   f"fix [parts] {a} (`motioncheck project parts`) or the CAD export; until then {rk} cannot PASS")
            hint = ""
        if role_roles:
            msg = base + f" (role {', '.join(role_roles)}" + (f"; tolerance {', '.join(tids)}" if tids else "") + ")" + hint
            r = _reason(code, rk, alias=a, tolerance=(tids[0] if len(tids) == 1 else tids or None),
                        message=msg, next_step=nxt, candidate_rebind=cand)
            if d.get("state_id") is not None:
                r["state"] = d["state_id"]
            out.append(r)
        else:
            for tid in tids:
                e = next((x for x in acct["tplan"] if x["id"] == tid), None)
                how = "names this requirement in applies_to" if e and e["explicit"] else "has no applies_to"
                applied = (" and is not applied" if st in ABSENT else
                           " and is applied to what the alias matched, which is not confirmed")
                msg = (base + f": tolerance {tid} ({how}) moves it, so the tolerance is required{applied}" + hint)
                out.append(_reason(code, rk, alias=a, tolerance=tid, message=msg, next_step=nxt,
                                   candidate_rebind=cand, tolerance_only=True))
    return out


def _datum_reasons(req, rk):
    out = []
    for dm in (req.context or {}).get("datums") or []:
        if isinstance(dm, dict) and dm.get("status", "resolved") != "resolved":
            out.append(_reason("datum_unresolved", rk, datum=dm.get("id"),
                               message=f"datum {dm.get('id')} is {dm.get('status')}"
                                       + (f": {dm['message']}" if dm.get("message") else "")
                                       + "; no pose can be built, the operation is not evaluated",
                               next_step="check the datum's part, feature and near_mm against `motioncheck project parts`"
                                         " and the CAD; a datum must resolve to exactly one feature"))
    return out


def _narrowed_reasons(prj, rk, changes):
    out = []
    for c in changes:
        if c.get("kind") != "narrowed":
            continue
        nxt = (f"If this is intended (the part was removed or replaced on purpose), accept the binding with "
               f"`{_accept_cmd(prj, rk)}`; otherwise restore the part in CAD or fix the selector.")
        if c.get("tolerance"):
            msg = (f"tolerance {c['tolerance']} moved {c.get('before')} solid(s) of {rk} when its binding was pinned and "
                   f"moves {c.get('after')} now (no longer moved: {', '.join(c.get('keys') or [])})")
            out.append(_reason("binding_narrowed", rk, alias=None, tolerance=c["tolerance"], message=msg,
                               next_step=nxt, tolerance_only=True))
        else:
            msg = (f"{c.get('role')} member {c.get('key')} of {rk}'s pinned binding has no match on this revision "
                   "(same key, or same shape and place): the requirement covers less than when it was pinned")
            out.append(_reason("binding_narrowed", rk, alias=None, message=msg, next_step=nxt))
    return out


def _unbound_reasons(rk, acct, applied_ids):
    out = []
    for e in acct["tplan"]:
        if e["applicable"] and e["rt"] is not None and e["kind"] not in ("position", "diameter") \
                and e["id"] not in applied_ids:
            moves = ", ".join(e["rt"].paths[:6]) or "nothing"
            out.append(_reason("tolerance_unbound", rk, tolerance=e["id"], tolerance_only=True,
                               message=(f"tolerance {e['id']} applies to {rk} ("
                                        + ("applies_to names it" if e["explicit"] else "no applies_to")
                                        + f") but moves none of the solids {rk} checks (it moves: {moves})"),
                               next_step=(f"check tolerance {e['id']}'s parts and applies_to against {rk}'s roles "
                                          "(`motioncheck project parts`)")))
    return out


def _not_evaluable(req, matches, acct):
    """A reason when the requirement cannot be evaluated at all: an unresolved datum (no pose); a role that
    decides how pairs are judged (mover, plug, receptacle, stop, tool, board, mounts) names an alias with no
    usable solids; or a named role is left without any usable solid. None: evaluate on the usable part."""
    for dm in (req.context or {}).get("datums") or []:
        if isinstance(dm, dict) and dm.get("status", "resolved") != "resolved":
            return {"code": None}
    for role, v in req.aliases.items():
        if v == "*":
            continue
        absent = [a for a in v if _dep_status(matches.get(a)) in ABSENT]
        if absent and (role in JUDGING_ROLES or _role_label(req, role) in JUDGING_ROLES):
            return _legacy_reason(matches, absent[0])
    for role, v in req.aliases.items():
        if v == "*" or role == "exclude":
            continue
        absent = [a for a in v if _dep_status(matches.get(a)) in ABSENT]
        if absent and not acct["role_leaves"].get(role):
            return _legacy_reason(matches, absent[0])
    return None


def _range_has_zero(td):
    if td.kind == "placement":
        return all(lo <= 0.0 <= hi for lo, hi in (td.box or ()))
    if td.kind == "rotation":
        lo, hi = td.angle_deg or (0.0, 0.0)
        return lo <= 0.0 <= hi
    if td.kind == "diameter":
        lo, hi = td.diameter or (0.0, 0.0)
        return lo <= 0.0 <= hi
    return True                         # profile (a uniform offset range always contains 0), position


def _item_parts(it, nominal):
    key = it.get("key")
    parts = it.get("parts") or (nominal.get(key) or {}).get("parts")
    if not parts and isinstance(key, str):
        parts = [k.strip() for k in key.split(" | ")]
    return set(parts or [])


def _verify_failure(fails, acct, out):
    """SPEC 1.3 (a)-(c): a failure found on the usable part is verified when it stays realizable whatever the
    unresolved dependencies turn out to be. Returns (verified, why not)."""
    unresolved = acct["unresolved"]
    if not unresolved:
        return True, None
    for d in unresolved:
        bad = [r for r in d["roles"] if r in JUDGING_ROLES]
        if bad:
            return False, (f"(a) unresolved alias '{d['alias']}' has role {bad[0]}, which changes how pairs are "
                           "judged")
    excl = [e["id"] for e in acct["tplan"] if e["reason"] == "target_unresolved" and not _range_has_zero(e["t"].defn)]
    if excl:
        return False, (f"(c) tolerance {', '.join(excl)}, not applied because of an unresolved alias, has a range "
                       "that excludes zero, so the nominal pose may not be realizable")
    if not fails:
        return False, "no failing pair is listed for this failure"
    nominal = {it.get("key"): it for it in out.get("items") or [] if isinstance(it, dict)}
    for it in fails:
        if not (_item_parts(it, nominal) & acct["cand_keys"]):
            return True, None
    names = ", ".join(sorted({d["alias"] for d in unresolved}))
    return False, (f"(b) every failing pair involves a solid that is an identity candidate of an unresolved alias "
                   f"({names})")


def _apply_block(out, r):
    if "nominal" in r["blocks"] and out["verdict"] == "PASS":
        out["verdict"] = "INCONCLUSIVE"
    tol = out.get("tolerance")
    if tol is not None:
        if tol.get("verdict") == "PASS":
            tol["verdict"] = "INCONCLUSIVE"
        rs = tol.setdefault("reasons", [])
        if r not in rs:
            rs.append(r)


def _gate(out, acct, blocking, applicable, evaluated, no_tolerance):
    gate = {"pass_allowed": not blocking, "blocking": list(blocking), "verified_failure": None,
            "unverified_failure": None}
    verdicts, unv = [], {}
    nominal_block = [r for r in blocking if "nominal" in r["blocks"]]
    if out["verdict"] == "PASS" and nominal_block:
        out["verdict"] = "INCONCLUSIVE"
    elif out["verdict"] == "FAIL":
        fails = [it for it in out.get("items") or [] if isinstance(it, dict) and it.get("status") == "FAIL"]
        ok, why = _verify_failure(fails, acct, out)
        verdicts.append(ok)
        if not ok:
            out["verdict"] = "INCONCLUSIVE"
            unv["nominal"] = {"items": [it.get("key") for it in fails],
                              "margin_mm": (out.get("margin") or {}).get("margin_mm"), "why": why}
    tol = out.get("tolerance")
    if tol is None and evaluated and applicable and not no_tolerance and blocking:
        tol = out["tolerance"] = {"verdict": "INCONCLUSIVE", "applied": [], "reasons": [],
                                  "note": "no applicable tolerance could be applied on this revision"}
    if tol is not None:
        tv = tol.get("verdict")
        if tv == "FAIL":
            fails = [it for it in tol.get("items") or [] if isinstance(it, dict) and it.get("status") == "FAIL"]
            ok, why = _verify_failure(fails, acct, out)
            verdicts.append(ok)
            if not ok:
                tol["verdict"] = "INCONCLUSIVE"
                we = tol.get("worst_evaluated") or {}
                unv["tolerance"] = {"items": [it.get("key") for it in fails], "margin_mm": we.get("margin_mm"),
                                    "scenario": we.get("scenario"), "why": why}
        elif tv == "PASS" and blocking:
            tol["verdict"] = "INCONCLUSIVE"
        rs = tol.setdefault("reasons", [])
        for r in blocking:
            if r not in rs:
                rs.append(r)
    gate["verified_failure"] = None if not verdicts else any(verdicts)
    if unv:
        gate["unverified_failure"] = {"aspects": list(unv), **unv, "why": next(iter(unv.values()))["why"]}
    return gate


def _proof(out, applicable):
    """SPEC 1.6."""
    required = "tolerance" if applicable else "nominal"
    nominal_pass = out["verdict"] == "PASS" and bool(out.get("evaluated"))
    tol = out.get("tolerance") or {}
    pr = tol.get("proved") or {}
    tol_proved = tol.get("verdict") == "PASS" and pr.get("complete") is True \
        and pr.get("margin_lower_bound_mm") is not None
    if nominal_pass and tol_proved:
        obtained = "tolerance_proved"
    elif nominal_pass and required == "tolerance" and out.get("tolerance_skipped"):
        obtained = "nominal_only"
    elif nominal_pass:
        obtained = "nominal_proved"
    else:
        obtained = "none"
    complete = obtained == "tolerance_proved" if required == "tolerance" else \
        obtained in ("nominal_proved", "tolerance_proved")
    return {"required": required, "obtained": obtained, "complete": complete}


# ---- the record (SPEC 1.8) ----------------------------------------------------------------------

def _frame_inputs(prj, scene):
    shas = getattr(prj, "_input_sha", None)
    if shas is None:
        shas = {}
        try:
            prj._input_sha = shas
        except AttributeError:
            pass
    files = {sl: sha for sl, _, sha in (getattr(scene, "files", None) or [])}
    out = []
    for i, (role, p) in enumerate(getattr(prj, "inputs", None) or [], 1):
        sha = shas.get(p) or files.get(i)
        if sha is None and os.path.isfile(p):
            sha = shas[p] = _sha(p)
        out.append({"role": role, "slot": i, "file": p, "sha256": sha})
    return out


def _record(prj, req, scene, matches, acct, rk, cur, bsha, pinned, changes, gate, proof, applied_ids, out,
            sem_sha, no_tolerance):
    ctx = req.context or {}
    occ = []
    for role, v in req.aliases.items():
        keys = [solid_key(lf) for lf in acct["role_leaves"].get(role, [])]
        occ.append({"role": _role_label(req, role), "selection": "*" if v == "*" else "alias",
                    "aliases": [] if v == "*" else list(v), "solids": keys, "count": len(keys),
                    "membership_sha256": _sha_text(_canon(keys))})
    deps = [{k: d[k] for k in DEP_KEYS} for d in acct["deps"].values()]
    not_applied = []
    for e in acct["tplan"]:
        if e["id"] in applied_ids:
            continue
        if not e["applicable"]:
            not_applied.append({"id": e["id"], "reason": e["reason"] or "moves_no_solid",
                                "because": "; ".join(e["why"]) or None})
        elif e["reason"] == "target_unresolved":
            not_applied.append({"id": e["id"], "reason": "target_unresolved", "alias": e["unresolved"][0],
                                "aliases": list(e["unresolved"])})
        elif not out.get("evaluated"):
            not_applied.append({"id": e["id"], "reason": "not_evaluated"})
        elif no_tolerance:
            not_applied.append({"id": e["id"], "reason": "skipped", "because": "--no-tolerance"})
        else:
            not_applied.append({"id": e["id"], "reason": "unbound",
                                "because": "moves none of the solids this requirement checks"})
    lock = _lock_of(prj) or {}
    accepted = [e.get("id") for e in lock.get("rebinds") or [] if isinstance(e, dict)
                and e.get("accept_binding") == rk]
    rebinds = []
    for d in acct["deps"].values():
        m = matches.get(d["alias"])
        if d["required"] and m is not None and getattr(m, "rebind", None):
            rebinds.append({"alias": d["alias"], **m.rebind})
    return {
        "schema": 1, "rule": rk,
        "frame": {"units": "mm", "inputs": _frame_inputs(prj, scene), "datums": list(ctx.get("datums") or []),
                  "envelopes": list(ctx.get("envelopes") or []), "state": ctx.get("state")},
        "occurrences": occ,
        "dependencies": deps,
        "tolerances": {"declared": list(acct["declared"]),
                       "applicable": [e["id"] for e in acct["tplan"] if e["applicable"]],
                       "applied": list(applied_ids), "not_applied": not_applied,
                       "out_of_scope": list(acct["out_of_scope"])},
        "binding": {"pinned": pinned is not None, "sha256": bsha,
                    "pinned_sha256": (pinned or {}).get("sha256"), "changes": changes, "rebinds": rebinds,
                    "accepted": accepted, "current": cur},
        "proof": proof,
        "gate": gate,
        "semantic_sha256": sem_sha, "binding_sha256": bsha, "definition_sha256": out.get("definition_sha256"),
    }


GATES_UNRESOLVED_DATUMS = True      # evaluate_requirement stops an operation whose datum is unresolved (SPEC 2.2)


def unevaluated_requirement(prj, req, scene, matches, all_tols, reasons):
    """Hook for procedure.py: the per-requirement output, with its full record, of a requirement or compiled
    operation that cannot be evaluated for a reason found before any geometry (`reasons`, e.g. a named part not
    present in the operation's state). The reasons block PASS; dependency, datum and binding reasons are added."""
    rk = _rule_key(req)
    pinned = _pinned_binding(_lock_of(prj), rk)
    acct = _account(prj, req, scene, matches, all_tols, pinned)
    sem, sem_sha, sem_ids = _semantic(prj, req, acct)
    cur = _binding_from(req, scene, matches, acct)
    bsha = _binding_sha(cur)
    changes = diff_bindings(pinned, cur, _confirmed_remaps(acct, matches)) if pinned is not None else []
    given = []
    for r in reasons or []:
        r = dict(r)
        r.setdefault("status", "INCONCLUSIVE")
        r.setdefault("rule", rk)
        r.setdefault("blocks", ["nominal", "tolerance"])
        given.append(r)
    blocking = given + _dependency_reasons(req, acct, matches) + _datum_reasons(req, rk) \
        + _narrowed_reasons(prj, rk, changes)
    seen, uniq = set(), []
    for r in blocking:
        k = (r.get("code"), r.get("alias") or r.get("part") or r.get("datum"), r.get("tolerance") if
             isinstance(r.get("tolerance"), str) else None)
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    out = _req_skeleton(prj, req, [])
    out["reasons"] = uniq
    out["tolerance_skipped"] = False
    out["witnesses"] = []
    gate = {"pass_allowed": False, "blocking": uniq, "verified_failure": None, "unverified_failure": None}
    applicable = [e for e in acct["tplan"] if e["applicable"]]
    proof = _proof(out, applicable)
    out["overall"] = "INCONCLUSIVE"
    out["semantic_sha256"], out["binding_sha256"] = sem_sha, bsha
    out["semantic"] = {"definition": sem, "tolerance_ids": sem_ids}
    out["record"] = _record(prj, req, scene, matches, acct, rk, cur, bsha, pinned, changes, gate, proof, [], out,
                            sem_sha, False)
    out["summary"] = _req_summary(out)
    return out


def _witnesses(req_out, ctx):
    """Self-contained replayable witnesses (phase5/SPEC.md 4.2; witnesses.py, reporting lane). Like sections,
    a witness problem never changes a verdict."""
    if ctx is None:
        return []
    if getattr(ctx, "kind", None) in ("lift_off", "slide", "swing"):  # phase 6 / 9 / 10: own witnesses
        return list(getattr(ctx, "witnesses", None) or [])
    try:
        from .witnesses import compute
    except ImportError:
        return []
    try:
        return compute(req_out, ctx)
    except Exception as e:  # noqa: BLE001
        return [{"id": f"{req_out['id']}/error", "error": f"{type(e).__name__}: {e}"}]


def _sections(req_out, ctx):
    """Cross-sections at the limiting, worst-scenario and failing poses (phase4/SPEC.md 3.1). A section
    problem never changes a verdict: it is reported inside the section, or as an error entry."""
    if ctx is None or getattr(ctx, "kind", None) in ("lift_off", "slide", "swing"):   # no sections for these
        return []
    try:
        from .sections import compute
    except ImportError:
        return []
    try:
        return compute(req_out, ctx)
    except Exception as e:  # noqa: BLE001
        return [{"id": f"{req_out['id']}/error", "error": f"{type(e).__name__}: {e}"}]


# ---- motion requirements: insertion and usb_mating (existing engines) -------------------------

def _run_motion(prj, req, asm, matches, all_tols, progress, budget=None):
    from .check import run_rule
    from .rules import Rule
    v = req.values
    mover_key = "moving" if req.kind == "insertion" else "plug"
    obstacles = ["*"] if req.aliases["obstacles"] == "*" else _selectors(matches, req.aliases["obstacles"])
    rule = Rule(path=prj.path, sha256=prj.sha256, name=f"{prj.name}: {req.id}",
                assembly=[p for _, p in prj.inputs],
                moving=_selectors(matches, req.aliases[mover_key]), direction=tuple(v["direction"]),
                travel=v["travel_mm"], start=v["start_mm"], min_clearance=v["min_clearance_mm"],
                obstacles=obstacles, exclude=_selectors(matches, req.aliases.get("exclude", [])),
                band=v["band_mm"], overrides=[], probes=[], raw=req.raw, basis=v.get("basis"))
    if req.kind == "insertion" and "stop" in req.aliases:
        rule.allowed_contact = [(_selectors(matches, req.aliases["stop"]), "end_of_travel")]
    if req.kind == "usb_mating":
        rule.mode = "usb"
        rule.receptacle = _selectors(matches, req.aliases["receptacle"])
        rule.seated_at = v["seated_at_mm"]
    keep = {}
    log = lambda m: progress("    " + m.strip())   # noqa: E731
    result = run_rule(rule, asm=asm, keep=keep, progress=log)
    if "stroke" not in result:
        return result, [], None      # the engine stopped on a setup error (its reasons say which)
    items = _motion_items(result, keep, rule)
    relevant = {id(lf) for k in ("moving", "obstacles", "receptacle", "stops") for lf in keep.get(k, [])}
    tols = _applicable(req, all_tols, relevant)
    if req.kind == "usb_mating":
        tols = _plug_follows_receptacle(req, tols, keep)
    ctx = MotionContext(requirement_id=req.id, kind=req.kind, asm=asm, band=v["band_mm"], tolerances=tols,
                        budget=budget or ToleranceBudget(), nominal_items=items, rule=rule, settings=keep.get("settings"),
                        movers=keep.get("moving", []), obstacles=keep.get("obstacles", []),
                        receptacle=keep.get("receptacle", []), stops=keep.get("stops", []),
                        requirement_for=keep.get("req_for", {}), nominal_pairs=keep.get("pairs", []),
                        nominal_result=result, min_clearance=v["min_clearance_mm"])
    return result, items, ctx


def _plug_follows_receptacle(req, tols, keep):
    """SPEC 4.3: a placement that moves the receptacle moves the plug too; one that moves the plug
    without its receptacle is a setup error."""
    plug = {id(lf) for lf in keep.get("moving", [])}
    rec = {id(lf) for lf in keep.get("receptacle", [])}
    out = []
    for t in tols:
        if t.kind != "placement":
            out.append(t)
            continue
        moves_plug, moves_rec = bool(t.leaf_ids & plug), bool(t.leaf_ids & rec)
        if moves_plug and not moves_rec:
            raise SetupError(f"tolerance {t.id} moves the plug but not its receptacle: a USB plug is guided by its "
                             "receptacle and follows it", code="tolerance_plug_without_receptacle",
                             next_step=f"add the receptacle alias to tolerance {t.id}'s parts, or remove the plug "
                                       "from it (placement of the receptacle already carries the plug)")
        if moves_rec and not (plug <= t.leaf_ids):
            t2 = ResolvedTolerance(defn=t.defn, leaf_ids=set(t.leaf_ids) | plug,
                                   paths=list(t.paths) + [solid_key(lf) for lf in keep["moving"]
                                                         if solid_key(lf) not in t.paths])
            t2.plug_follows = True
            out.append(t2)
        else:
            out.append(t)
    return out


def _axis_index(u):
    i = max(range(3), key=lambda k: abs(u[k]))
    return i if abs(u[i]) > 0.999999 else None


def _plane(u, xyz):
    i = _axis_index(u)
    if i is None or xyz is None:
        return None
    return f"{'XYZ'[i]} = {xyz[i]:.2f}"


def _r6(x):
    return None if x is None else round(float(x), 6)


def _motion_items(result, keep, rule):
    pairs, moving, obstacles = keep.get("pairs", []), keep.get("moving", []), keep.get("obstacles", [])
    s_lo = rule.start
    u = rule.direction
    items = []
    n = len(obstacles)
    for i, p in enumerate(pairs):
        if p.pruned_bound is not None:
            continue
        m = moving[i // n] if n else None
        o = obstacles[i % n] if n else None
        if m is None or m.path != p.moving or o.path != p.obstacle:     # defensive: match by name
            m = next(lf for lf in moving if lf.path == p.moving)
            o = next(lf for lf in obstacles if lf.path == p.obstacle)
        dim = getattr(p, "dimension", None)
        it = {"key": pair_key(m, o), "kind": "pair", "label": f"{m.path.split('/')[-1]} / {o.path.split('/')[-1]}",
              "parts": [solid_key(m), solid_key(o)], "status": p.status, "value_mm": None,
              "requirement_mm": p.requirement, "margin_mm": None, "margin_proved_mm": None,
              "margin_kind": "evaluated", "where": None, "correction": dim.get("text") if dim else None}
        if p.allowed_contact == "usb_mating":
            mt = p.mating or {}
            it["kind"], it["requirement_mm"] = "mating_pair", 0.0
            it["certificate"] = mt.get("certificate")
            if p.status == "FAIL":
                it["margin_mm"] = -dim["overlap_mm"] if dim and dim.get("overlap_mm") is not None else None
            elif mt.get("certificate") == "separated":
                it["value_mm"] = it["margin_mm"] = _r6(mt.get("seat_distance_mm"))
            elif mt.get("certificate") == "sections":
                it["value_mm"] = it["margin_mm"] = _r6(mt.get("lateral_fit_mm"))
            if p.status == "PASS":
                it["margin_proved_mm"] = it["margin_mm"]
            if dim and dim.get("xyz_mm"):
                it["where"] = {"xyz_mm": dim["xyz_mm"], "mover_xyz_mm": None, "plane": _plane(u, dim["xyz_mm"]),
                               "at_stroke_mm": _r6(mt.get("first_interference_stroke_mm"))}
        elif p.allowed_contact == "end_of_travel":
            it["kind"], it["requirement_mm"] = "stop_pair", 0.0
        else:
            c = p.closest
            if c is not None:
                it["value_mm"] = _r6(c.d)
                it["where"] = {"xyz_mm": [round(x, 4) for x in c.p_obstacle] if c.p_obstacle else None,
                               "mover_xyz_mm": [round(x, 4) for x in c.p_moving] if c.p_moving else None,
                               "plane": _plane(u, c.p_obstacle), "at_stroke_mm": _r6(c.s - s_lo)}
            if p.status == "FAIL":
                if dim and dim.get("change_mm") is not None:
                    it["margin_mm"] = -round(dim["change_mm"], 6)
                    if dim.get("xyz_mm"):
                        it["where"] = {**(it["where"] or {}), "xyz_mm": dim["xyz_mm"],
                                       "plane": _plane(u, dim["xyz_mm"])}
                elif c is not None:
                    it["margin_mm"], it["margin_kind"] = round(c.d - p.requirement, 6), "at_most"
            elif c is not None:
                it["margin_mm"] = round(c.d - p.requirement, 6)
                if p.status == "PASS" and p.certified_lower_bound is not None:
                    it["margin_proved_mm"] = round(p.certified_lower_bound - p.requirement, 6)
        items.append(it)
    return items


def _req_margin(items, result, req):
    with_m = [it for it in items if it.get("margin_mm") is not None]
    lim = min(with_m, key=lambda it: it["margin_mm"]) if with_m else None
    proved = []
    complete = True
    for it in items:
        if it["kind"] == "stop_pair":
            continue
        if it.get("margin_proved_mm") is None:
            complete = False
        else:
            proved.append(it["margin_proved_mm"])
    pruned = []
    if result and req.kind in ("insertion", "usb_mating"):
        T = req.values["min_clearance_mm"]
        pruned = [p["pruned"]["bounding_box_lower_bound_mm"] - (p.get("requirement_mm") or T)
                  for p in result.get("pairs", []) if "pruned" in p]
    elif result and req.kind == "clearance":
        pruned = [p["pruned_bound_mm"] - p["requirement_mm"] for p in result.get("pairs", [])
                  if p.get("pruned_bound_mm") is not None]
    proved_m = round(min(proved + pruned), 6) if complete and (proved or pruned) else None
    if lim is None:
        if not items and pruned:
            # every pair was proven clear by its bounding box: the box gap is the (lower-bound) margin
            m = round(min(pruned), 6)
            return {"margin_mm": m, "margin_proved_mm": m, "margin_kind": "at_least", "item": None,
                    "label": "every pair, by bounding box", "requirement_mm": None, "value_mm": None}
        return {"margin_mm": None, "margin_proved_mm": None, "item": None, "requirement_mm": None}
    return {"margin_mm": lim["margin_mm"], "margin_proved_mm": proved_m, "item": lim["key"],
            "label": lim.get("label"), "requirement_mm": lim.get("requirement_mm"), "value_mm": lim.get("value_mm")}


# ---- static clearance (SPEC 3.1) --------------------------------------------------------------

def _run_static(prj, req, asm, matches, all_tols, progress, budget=None):
    from .engine import Settings
    v = req.values
    A = _leaves(matches, req.aliases["parts"])
    a_ids = {id(x) for x in A}
    if req.aliases["against"] == "*":
        B = [lf for lf in asm.leaves if id(lf) not in a_ids]
    else:
        B = [lf for lf in _leaves(matches, req.aliases["against"]) if id(lf) not in a_ids]
    if not A or not B:
        raise SetupError(f"requirement {req.id}: nothing to check (parts {len(A)} solid(s), against {len(B)})")
    T, band = v["min_clearance_mm"], v["band_mm"]
    st = Settings(min_clearance=T, band=band)
    pairs = [_static_pair(a, b, T, band, st) for a in A for b in B]
    result = _static_result(req, pairs, T, band)
    for p in pairs:
        if p.pruned_bound is None:
            progress(f"    {solid_key(p.a)} vs {solid_key(p.b)}: {p.status}, "
                     + (f"{p.distance:.4f} mm" if p.distance is not None else "no distance"))
    items = _static_items(pairs)
    tols = _applicable(req, all_tols, a_ids | {id(x) for x in B})
    ctx = MotionContext(requirement_id=req.id, kind="clearance", asm=asm, band=band, tolerances=tols,
                        budget=budget or ToleranceBudget(), nominal_items=items, settings=st, movers=A, obstacles=B,
                        nominal_pairs=pairs, nominal_result=None, min_clearance=T)
    return result, items, ctx


def _static_pair(a, b, T, band, st):
    from .engine import _a_vertex, _box_gap, _common_volume, _distance, _inside
    from .step_loader import bbox
    p = StaticPair(a=a, b=b, requirement=T, status="PASS", distance=None)
    gap = _box_gap(bbox(a.shape), bbox(b.shape))
    if gap > T + band + st.margin:
        p.pruned_bound = round(gap, 6)
        return p
    r = _distance(a.shape, b.shape)
    if r is None:
        p.status = "INCONCLUSIVE"
        p.reasons.append({"code": "evaluation_failure", "status": "INCONCLUSIVE",
                          "message": f"distance query failed for {a.path} / {b.path}"})
        return p
    d, pa, pb = r
    p.p_a, p.p_b = pa, pb
    if d <= st.contact_tol:
        d = 0.0
        p.overlap_mm3 = _common_volume(a.shape, b.shape)
    elif _inside(_a_vertex(a.shape), b.shape) or _inside(_a_vertex(b.shape), a.shape):
        d, p.contained = 0.0, True
    p.distance = d
    if p.contained or (p.overlap_mm3 is not None and p.overlap_mm3 > st.overlap_vol_tol):
        p.status = "FAIL"
        p.reasons.append({"code": "interference", "status": "FAIL",
                          "message": ("one solid lies inside the other" if p.contained else
                                      f"the solids overlap (common volume {p.overlap_mm3:.4f} mm^3)")})
    elif d == 0.0 and p.overlap_mm3 is None:
        p.status = "INCONCLUSIVE"
        p.reasons.append({"code": "overlap_unknown", "status": "INCONCLUSIVE",
                          "message": "contact found but the overlap Boolean failed"})
    elif d < T - band:
        p.status = "FAIL"
        p.reasons.append({"code": "below_minimum", "status": "FAIL",
                          "message": f"clearance {d:.4f} mm < {T} mm"})
    elif d < T + band:
        p.status = "INCONCLUSIVE"
        p.reasons.append({"code": "near_threshold", "status": "INCONCLUSIVE",
                          "message": f"clearance {d:.4f} mm is inside the +/-{band} mm band around {T} mm",
                          "next_step": "decide in CAD whether to open the gap; lowering the requirement only to "
                                       "obtain a PASS hides the question"})
    return p


def _dir_name(n):
    parts = []
    for i, c in enumerate(n):
        if abs(c) >= 0.3:
            parts.append(f"{'+' if c > 0 else '-'}{'XYZ'[i]}")
    return "".join(parts) or "(" + ", ".join(f"{c:.2f}" for c in n) + ")"


def _static_correction(p):
    if p.status != "FAIL" or p.p_a is None:
        return None
    T, d = p.requirement, p.distance or 0.0
    vec = [pb - pa for pa, pb in zip(p.p_a, p.p_b)]
    nrm = math.sqrt(sum(x * x for x in vec))
    nb, na = p.b.path.split("/")[-1], p.a.path.split("/")[-1]
    if p.distance and nrm > 1e-9:
        n = [x / nrm for x in vec]
        need = math.ceil((T - d) * 1000) / 1000
        return (f"move the {nb} surface near ({', '.join(f'{x:.2f}' for x in p.p_b)}) at least {need:.3f} mm "
                f"toward {_dir_name(n)} (away from {na}), or {na} the other way; clearance {d:.3f} mm < {T} mm")
    return (f"{na} and {nb} overlap: separate them by the overlap plus {T} mm; section near "
            f"({', '.join(f'{x:.2f}' for x in p.p_b)})")


def _static_items(pairs):
    items = []
    for p in pairs:
        if p.pruned_bound is not None:
            continue
        it = {"key": pair_key(p.a, p.b), "kind": "pair",
              "label": f"{p.a.path.split('/')[-1]} / {p.b.path.split('/')[-1]}",
              "parts": [solid_key(p.a), solid_key(p.b)], "status": p.status, "value_mm": _r6(p.distance),
              "requirement_mm": p.requirement, "margin_mm": None, "margin_proved_mm": None,
              "margin_kind": "evaluated", "correction": _static_correction(p),
              "where": {"xyz_mm": [round(x, 4) for x in p.p_b] if p.p_b else None,
                        "mover_xyz_mm": [round(x, 4) for x in p.p_a] if p.p_a else None,
                        "plane": None, "at_stroke_mm": None}}
        if p.distance is not None:
            it["margin_mm"] = round(p.distance - p.requirement, 6)
            if p.status == "FAIL" and (p.contained or (p.overlap_mm3 or 0) > 1e-3):
                it["margin_kind"] = "at_most"
            if p.status == "PASS":
                it["margin_proved_mm"] = it["margin_mm"]      # exact distance
        items.append(it)
    return items


def _static_result(req, pairs, T, band):
    order = {"PASS": 0, "INCONCLUSIVE": 1, "FAIL": 2}
    verdict = max((p.status for p in pairs), key=order.get, default="PASS")
    reasons = [{"a": solid_key(p.a), "b": solid_key(p.b), **r} for p in pairs for r in p.reasons]
    reasons.sort(key=lambda r: -order.get(r["status"], 0))
    ev = [p for p in pairs if p.distance is not None]
    closest = min(ev, key=lambda p: p.distance) if ev else None
    return {"kind": "static_clearance", "verdict": verdict,
            "requirement": {"min_clearance_mm": T, "band_mm": band, "basis": req.values.get("basis")},
            "reasons": reasons,
            "closest": None if closest is None else {
                "a": solid_key(closest.a), "b": solid_key(closest.b), "distance_mm": _r6(closest.distance),
                "point_a": [round(x, 4) for x in closest.p_a] if closest.p_a else None,
                "point_b": [round(x, 4) for x in closest.p_b] if closest.p_b else None},
            "pairs": [{"a": solid_key(p.a), "b": solid_key(p.b), "status": p.status,
                       "distance_mm": _r6(p.distance), "requirement_mm": p.requirement,
                       "point_a": [round(x, 4) for x in p.p_a] if p.p_a else None,
                       "point_b": [round(x, 4) for x in p.p_b] if p.p_b else None,
                       "overlap_mm3": _r6(p.overlap_mm3), "contained": p.contained,
                       "pruned_bound_mm": p.pruned_bound, "reasons": p.reasons} for p in pairs],
            "coverage": {"pairs": len(pairs), "evaluated": len(ev),
                         "pruned": sum(p.pruned_bound is not None for p in pairs),
                         "method": "exact B-rep distance per solid pair; common volume and containment at contact"}}


# ---- pcb_mounting (existing holes engine) ------------------------------------------------------

def _run_holes(prj, req, asm, matches, all_tols, progress):
    from .holes.check import run_rule
    from .holes.rules import Rule as HolesRule
    v = req.values
    rule = HolesRule(path=prj.path, sha256=prj.sha256, name=f"{prj.name}: {req.id}",
                     assembly=[p for _, p in prj.inputs], board=_selectors(matches, req.aliases["board"]),
                     hole_range=tuple(v["hole_diameter_range_mm"]), expected_holes=v["expected_holes"],
                     mating=_selectors(matches, req.aliases["mounts"]),
                     side=tuple(v["side"]) if v.get("side") else None,
                     search_radius=v["search_radius_mm"], search_depth=v["search_depth_mm"],
                     pair_angle_deg=v["pair_angle_deg"], screw_d=v["screw_diameter_mm"],
                     min_clearance=v["min_radial_clearance_mm"], max_offset=v["max_offset_mm"],
                     max_angle_deg=v["max_angle_deg"], max_gap=v["max_seating_gap_mm"], band=v["band_mm"],
                     angle_band_deg=v["angle_band_deg"], seat_annulus=v["seat_annulus_mm"], raw=req.raw)
    result = run_rule(rule, progress=lambda m: progress("    " + m), asm=asm)
    board, mounts = _leaves(matches, req.aliases["board"]), _leaves(matches, req.aliases["mounts"])
    items = _hole_items(result, rule, board)
    tols = _applicable(req, all_tols, {id(x) for x in board + mounts})
    ctx = HolesContext(requirement_id=req.id, asm=asm, rule=rule, board=board, mounts=mounts,
                       nominal_result=result, nominal_items=items, tolerances=tols, band=v["band_mm"])
    return result, items, ctx


def _hole_items(result, rule, board):
    slot_of_path = {lf.path: lf.slot for lf in board}
    items = []
    for h in result.get("holes", []):
        name = h.get("name") or h["id"]
        c, e = h.get("clearance_mm"), h.get("offset_mm")
        margin = None
        if c is not None and e is not None:
            margin = round(min(c - rule.min_clearance, rule.max_offset - e), 6)
        xyz = h.get("center_seat_xyz") or (h.get("opening_centers_xyz") or [None])[0]
        axis = (h.get("board_hole") or {}).get("axis") or [0, 0, 1]
        adv = h.get("advice") or {}
        partner = (h.get("partner") or {}).get("parts") or []
        bslot = slot_of_path.get(h.get("board_part"), 1)
        items.append({
            "key": hole_key(name), "kind": "hole", "label": name,
            "parts": [f"@{bslot}:{h.get('board_part')}"] + [f"@{bslot}:{p}" for p in partner],
            "status": h.get("status"), "value_mm": c, "requirement_mm": rule.min_clearance,
            "offset_mm": e, "max_offset_mm": rule.max_offset,
            "margin_mm": margin, "margin_proved_mm": margin if h.get("status") == "PASS" else None,
            "margin_kind": "evaluated",
            "where": {"xyz_mm": xyz, "mover_xyz_mm": None, "plane": _plane(axis, xyz), "at_stroke_mm": None,
                      "how": (adv.get("inspect") or {}).get("how")},
            "correction": adv.get("change") if h.get("status") == "FAIL" else None})
    return items


# =============================================================================================
# summaries
# =============================================================================================

def _fmt_scenario(sc):
    if not sc:
        return "nominal"
    out = []
    for tid, vals in sc.items():
        if isinstance(vals, dict):
            kv = ", ".join(f"{k.replace('_mm', '')} {v:+.3f}" if isinstance(v, (int, float)) else f"{k} {v}"
                           for k, v in vals.items() if v not in (0, 0.0, None))
            out.append(f"{tid} ({kv or 'nominal'})")
        else:
            out.append(f"{tid} {vals}")
    return "; ".join(out)


def _req_summary(r):
    lines = []
    tol = r.get("tolerance")
    head = f"{r['id']} ({r['kind']}): {r['verdict']}"
    if tol:
        head += f" nominal, {tol.get('verdict')} within tolerance"
    lines.append(head)
    for rs in r.get("reasons", [])[:1]:
        if r["verdict"] != "PASS" and rs.get("message") and (rs.get("code") or "").startswith("part_"):
            lines.append(f"{rs['code']}: {rs['message']}")
    gate = ((r.get("record") or {}).get("gate") or {})
    for rs in (gate.get("blocking") or [])[:3]:          # phase5/SPEC.md 1.3
        lines.append(f"cannot PASS: {rs.get('code')}: {rs.get('message')}")
        cr = rs.get("candidate_rebind")
        if cr and cr.get("command"):
            lines.append(f"  candidate rebind: {cr['command']}")
    if len(gate.get("blocking") or []) > 3:
        lines.append(f"cannot PASS: {len(gate['blocking']) - 3} more reason(s) in the record")
    uf = gate.get("unverified_failure")
    if uf:
        lines.append(f"failure not verified ({', '.join(uf.get('aspects') or [])}): {uf.get('why')}")
    m = r.get("margin") or {}
    if m.get("margin_mm") is not None:
        lines.append(f"limiting: {m.get('label') or m['item']}: margin {m['margin_mm']:+.4f} mm"
                     + (f" (value {m['value_mm']:.4f} mm, requirement {m['requirement_mm']:g} mm)"
                        if m.get("value_mm") is not None and m.get("requirement_mm") is not None else "")
                     + (f"; proven >= {m['margin_proved_mm']:+.4f} mm" if m.get("margin_proved_mm") is not None else ""))
    if r.get("basis"):
        lines.append(f"basis: {r['basis']}")
    if tol and tol.get("worst_evaluated"):
        w = tol["worst_evaluated"]
        pr = tol.get("proved") or {}
        lines.append(f"worst within tolerance: margin {w.get('margin_mm'):+.4f} mm at {_fmt_scenario(w.get('scenario'))}"
                     if w.get("margin_mm") is not None else "worst within tolerance: not evaluated")
        if pr.get("margin_lower_bound_mm") is not None:
            lines.append(f"proved over the whole range: margin >= {pr['margin_lower_bound_mm']:+.4f} mm"
                         + ("" if pr.get("complete") else " (incomplete: some sub-ranges unresolved)"))
    if tol:
        shown = {id(x) for x in gate.get("blocking") or []}
        for rs in [x for x in tol.get("reasons") or [] if id(x) not in shown][:2]:
            if rs.get("message"):
                lines.append(f"{rs.get('code')}: {rs['message']}")
    corr = None
    if tol and tol.get("verdict") == "FAIL":
        it = next((i for i in tol.get("items", []) if i.get("correction")), None)
        corr = it and it.get("correction")
    if r["verdict"] == "FAIL":
        it = next((i for i in r.get("items", []) if i.get("status") == "FAIL" and i.get("correction")), None)
        corr = (it and it.get("correction")) or corr
    if corr:
        lines.append(f"change: {corr}")
    return {"headline": lines[0], "lines": lines}


def _project_summary(out):
    v = out["verdict"]
    head = (f"{out['project']['name']}: {v['overall']} (nominal {v['nominal'] or 'n/a'}"
            + (f", within tolerance {v['tolerance']}" if v.get("tolerance") else "") + ")")
    lines = [head]
    for r in out["requirements"]:
        lines.extend(("  " if i else "") + ln for i, ln in enumerate((r.get("summary") or {}).get("lines", [])))
    flagged = [p for p in out["parts"] if p["status"] != "matched" or p["identity"] in
               ("match_changed", "count_changed", "partial", "moved", "changed")]
    for p in flagged:
        lines.append(f"part {p['alias']}: {p['status']}, {p['identity']}" + (f": {p['message']}" if p.get("message") else ""))
    for pr in out.get("procedures") or []:                  # phase5/SPEC.md 2.5
        if isinstance(pr, dict):
            lines.append(f"procedure {pr.get('id')}: {pr.get('verdict')}")
    if out.get("lock") and not out["lock"]["present"]:
        lines.append("part identities are not pinned: run `motioncheck project pin` once, so a re-export that "
                     "renames or reorders parts is flagged")
    return {"headline": head, "lines": lines}


def _text(res, brief=False):
    try:
        from .project_report import format_project_text
        return format_project_text(res, brief=brief)
    except ImportError:
        return "\n".join(res["summary"]["lines"])


# =============================================================================================
# CLI
# =============================================================================================

def _overrides(items):
    out = {}
    for it in items or []:
        if "=" not in it:
            raise SystemExit(f"--input expects ROLE=FILE, got {it!r}")
        k, v = it.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _write(path, res):
    if not path:
        return
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as fh:
        json.dump(res, fh, indent=1)


def cmd_check(a):
    t0 = time.time()
    try:
        prj = load_project(a.project, _overrides(a.input))
    except SetupError as e:
        res = project_setup_result(a.project, e, None, time.time() - t0)
        _write(a.out, res)
        print(_text(res, a.brief))
        return EXIT["INCONCLUSIVE"]
    baseline = None
    if a.baseline:
        with open(a.baseline) as fh:
            baseline = json.load(fh)
        if baseline.get("kind") != "motioncheck.project_result":
            print(f"error: {a.baseline} is not a project result", file=sys.stderr)
            return 2
    log = (lambda *_: None) if (a.quiet or a.brief) else (lambda m: print(m, file=sys.stderr))
    if getattr(a, "design_revision", None):                 # phase5/SPEC.md 4.4: the option wins
        prj.design_revision = a.design_revision
    res = run_project(prj, progress=log, baseline=baseline, no_tolerance=a.no_tolerance,
                      baseline_file=os.path.abspath(a.baseline) if a.baseline else None)
    _write(a.out, res)
    if getattr(a, "archive", None):                         # phase5/SPEC.md 4.3 (reporting lane)
        from .archive import write_archive
        print(f"archived: {write_archive(res, prj, a.archive)}", file=sys.stderr)
    print(_text(res, a.brief))
    if res.get("comparison") and "error" not in res["comparison"]:
        try:
            from .compare import format_comparison_text
            print()
            print(format_comparison_text(res["comparison"]))
        except ImportError:
            pass
    return EXIT[res["verdict"]["overall"]]


def _load_for_parts(a):
    from .step_loader import load_steps
    prj = load_project(a.project, _overrides(a.input))
    paths = [p for _, p in prj.inputs]
    asm = load_steps(paths if len(paths) > 1 else paths[0])
    slot_of = {role: i for i, (role, _) in enumerate(prj.inputs, 1)}
    return prj, asm, slot_of


def cmd_pin(a):
    """Pin every alias (identity, phase3/SPEC.md 2) and every requirement's and procedure operation's binding
    (lock schema 2, phase5/SPEC.md 1.4). Confirmed rebinds of an existing lock are kept and still apply."""
    from .identity import LOCK_SCHEMA, make_lock, write_lock
    try:
        prj, asm, slot_of = _load_for_parts(a)
    except SetupError as e:
        print(f"error: {e.message}", file=sys.stderr)
        return 3
    try:
        old = _read_lock(prj.lock_path)
    except SetupError as e:
        print(f"note: the existing lock is not usable and is replaced ({e.message})", file=sys.stderr)
        old = None
    rebinds = [e for e in (old or {}).get("rebinds") or [] if isinstance(e, dict)]
    view = {"schema": LOCK_SCHEMA, "inputs": {}, "parts": {}, "bindings": {}, "rebinds": rebinds} if rebinds else None
    matches = _resolve_parts(asm, prj, slot_of, view)
    bad = [m for m in matches.values() if m.status != "matched"]
    _print_parts(matches)
    if bad:
        print(f"\nnot pinned: {', '.join(m.alias for m in bad)} do not resolve to one part; fix the selectors first",
              file=sys.stderr)
        return 3
    lock = make_lock(asm, matches, [(r, p, _sha(p)) for r, p in prj.inputs])
    for alias, m in matches.items():
        if getattr(m, "rebind", None) and alias in lock["parts"]:
            lock["parts"][alias]["rebind"] = m.rebind.get("id")
    lock["schema"] = LOCK_SCHEMA
    lock["rebinds"] = rebinds
    lock["bindings"] = {}
    res_tols = _resolve_tolerances(prj, matches)
    for req in prj.requirements:
        lock["bindings"][req.id] = binding_of(req, asm, matches, res_tols, prj=prj)
    ops = _pin_operations(prj, asm, matches, res_tols, lock)
    write_lock(prj.lock_path, lock)
    print(f"\npinned {len(matches)} part(s) and {len(lock['bindings'])} binding(s) to {prj.lock_path}"
          + (f" ({ops})" if ops else ""))
    return 0


def _pin_operations(prj, asm, matches, res_tols, lock):
    """Bindings of the procedure operations (procedure.compiled_operations, procedure lane). Pinning works
    without it: the operations are then not pinned, and the note says so."""
    if not getattr(prj, "procedures", None):
        return None
    try:
        from .procedure import compiled_operations
    except (ImportError, AttributeError) as e:
        return f"procedure operations not pinned: {e}"
    try:
        n = 0
        for req, scene, m in compiled_operations(prj, asm, matches):
            lock["bindings"][_rule_key(req)] = binding_of(req, scene, m, res_tols, prj=prj)
            n += 1
        return f"{n} procedure operation(s)"
    except (ImportError, AttributeError) as e:
        return f"procedure operations not pinned: {type(e).__name__}: {e}"


def cmd_parts(a):
    try:
        prj, asm, slot_of = _load_for_parts(a)
    except SetupError as e:
        print(f"error: {e.message}", file=sys.stderr)
        return 3
    matches = _resolve_parts(asm, prj, slot_of, _read_lock(prj.lock_path))
    _print_parts(matches)
    return 0 if all(m.usable for m in matches.values()) else 3


def _print_parts(matches):
    for m in matches.values():
        nodes = ", ".join(n.get("selector") or n.get("node_path", "?") for n in m.nodes[:4])
        more = f" (+{len(m.nodes) - 4})" if len(m.nodes) > 4 else ""
        print(f"  {m.alias:14s} {m.status:9s} {m.identity:13s} {nodes}{more}")
        if m.message and (m.status != "matched" or m.identity not in ("unchanged", "not_pinned")):
            print(f"      {m.message}")
        for c in m.candidates[:3]:
            print(f"      candidate: {c.get('selector') or c.get('path')} ({c.get('reason', '')})")
        if m.next_step and m.status != "matched":
            print(f"      next: {m.next_step}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="motioncheck project", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "pin", "parts"):
        p = sub.add_parser(name)
        p.add_argument("project")
        p.add_argument("--input", action="append", metavar="ROLE=FILE",
                       help="use this STEP file for an input role in this run (a new revision)")
        if name == "check":
            p.add_argument("--out", help="write the project result JSON here")
            p.add_argument("--brief", action="store_true", help="per requirement: verdicts, margin, where, change")
            p.add_argument("--quiet", action="store_true")
            p.add_argument("--baseline", help="an earlier project result: report new and resolved failures and "
                                              "reduced margins")
            p.add_argument("--no-tolerance", action="store_true", help="nominal geometry only")
            p.add_argument("--archive", metavar="DIR", help="also archive this run (result, report, project, lock, "
                                                            "input hashes, tool version) under DIR/<run_id>/")
            p.add_argument("--design-revision", metavar="ID", help="shared design-revision identifier (overrides "
                                                                   "[project] design_revision)")
    p = sub.add_parser("rebind", help="confirm a rebinding of a part alias, or accept a requirement's binding")
    p.add_argument("project")
    p.add_argument("alias", nargs="?", help="the part alias to rebind")
    p.add_argument("--to", metavar="SELECTOR", help="selector of the node the alias should now name")
    p.add_argument("--accept-binding", metavar="RULE", help="re-pin this requirement's (or PROC/OP's) binding")
    p.add_argument("--input", action="append", metavar="ROLE=FILE")
    p.add_argument("--reason", help="why (recorded in the lock)")
    p.add_argument("--confirm", action="store_true", help="write the change; without it, only show it")
    a = ap.parse_args(argv)
    if a.cmd == "rebind":                                   # phase5/SPEC.md 1.5 (verdict lane)
        from .rebind import cmd_rebind
        return cmd_rebind(a)
    return {"check": cmd_check, "pin": cmd_pin, "parts": cmd_parts}[a.cmd](a)
