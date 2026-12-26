"""Project files (TOML). Every length is in millimetres; every requirement, tolerance and assumption is declared here and
copied into the result with its basis. Unknown keys are setup errors, never ignored. See docs/PROJECT_FORMAT.md."""
from __future__ import annotations

import difflib
import math
import os
import tomllib
from dataclasses import dataclass, field

from .errors import SetupError

# Every key that a project file can hold, table by table: "*" stands for a name that the user gives, a list of tables has the name of the list. tests/test_keys.py reads the readers and holds
# them against this list, both ways: a key that nothing reads would be ignored, and one that is missing here could not be used. docs/PROJECT_FORMAT.md lists the same ("All keys").
_PLACED = "translate rotate_deg order matrix kicad_frame"
KEYS = {table: frozenset(keys.split()) for table, keys in {
    "": "project inputs board registration roles states components tolerances checks connector mate adjust",
    "project": "name design_revision",
    "inputs": "board enclosure paths",
    "board": "thickness_mm seat courtyard_height_mm hole_kinds",
    "registration": "method tolerance_mm mount_side holes normal board_solid pairs transform expect choose",
    "registration.pairs": "board assembly",
    "registration.transform": _PLACED,
    "registration.expect": _PLACED,
    "roles": "board board_parts modules fasteners ignore enclosure",
    "states.*": "absent",
    "components.*": "model placement step envelope no_body height_mm exclude_models",
    "components.*.placement": "translate rotate_deg",
    "components.*.envelope": "kind min max base axis diameter height",
    "tolerances": "board_position_mm enclosure_profile_mm component_profile_mm board_outline_mm board_thickness_mm hole_position_mm hole_diameter_mm mount_position_mm",
    "checks": "band_mm board_interference perimeter components lid underside available_height mounting support screw_access install keepouts mcad_board revision",
    "checks.board_interference": "state",
    "checks.perimeter": "min_mm search_mm state",
    "checks.components": "min_mm state parts allow_contact",
    "checks.lid": "min_mm state parts",
    "checks.underside": "min_mm state parts tht_protrusion_mm",
    "checks.available_height": "refs max_mm state",
    "checks.mounting": "screw_diameter_mm min_radial_mm seat_tolerance_mm search_radius_mm axis_angle_tol_deg head_diameter_mm holes required require_seat state",
    "checks.support": "min_supports seat_tolerance_mm connectors extra_supports",
    "checks.screw_access": "head_diameter_mm head_height_mm tool_diameter_mm tool_length_mm min_mm entry holes state states",
    "checks.install": "board_direction direction travel_mm seat_free_mm min_mm state modules_ride ignore time_budget_s",
    "checks.keepouts": "regions",
    "checks.keepouts.regions": "polygon circle side max_height_mm allow",
    "checks.keepouts.regions.circle": "x y radius_mm around",
    "checks.mcad_board": "position_tolerance_mm",
    "checks.revision": "",
    "connector": "ref module module_body axis profile face_mm section_depth_mm min_mm reach_mm inset_mm wall_probe_mm expect_wall state plug require_plug plug_min_mm time_budget_s",
    "connector.profile": "kind width_mm height_mm diameter_mm center_mm center_height_mm lateral_mm",
    "connector.plug": "preset kind width_mm height_mm diameter_mm length_mm step select frame translate rotate_deg seat_gap_mm travel_mm min_mm",
    "mate": "board module axis engagement_mm lateral_tolerance_mm board_ref module_ref unverified_datums",
    "mate.board_ref": "face lateral axis_offset_mm lateral_offset_mm height_mm",
    "mate.module_ref": "axis_offset_mm lateral_offset_mm height_mm",
    "adjust": "parts translate",
}.items()}
# Notes for people: allowed in every table, and no result rests on them. (`kind` of a [[connector]] says what it is.)
INFORMATIVE = frozenset("basis description name title note notes source provenance".split())
NOTES = {"connector": INFORMATIVE | {"kind"}}
LISTS_OF_TABLES = {"connector", "mate", "adjust", "registration.pairs", "components.*.envelope", "checks.keepouts.regions"}
# Words that stand for a choice: another one would be taken for the default, without a word.
CHOICES = {
    ("board", "seat"): ("physical", "kicad_export"),
    ("registration", "method"): ("auto", "board_solid", "holes", "points", "explicit"),
    ("registration", "mount_side"): ("bottom", "top"),
    ("components.*.envelope", "kind"): ("box", "cylinder"),
    ("checks.screw_access", "entry"): ("top", "bottom"),
    ("checks.keepouts.regions", "side"): ("top", "bottom"),
    ("connector.profile", "kind"): ("rect", "circle"),
    ("connector.plug", "kind"): ("rect", "circle"),
    ("connector.plug", "frame"): ("assembly",),
    ("mate.board_ref", "face"): ("model", "pads"),
    ("mate.board_ref", "lateral"): ("anchor", "pads"),
}


def nearest(word, words):
    """The known word that is meant, most likely, or None."""
    got = difflib.get_close_matches(str(word).lower().replace("-", "_"), sorted(words), 1, 0.6)
    return got[0] if got else None


def _known(o, table, where):
    """Refuses every key and table that no reader knows. `table`: its name in KEYS; `where`: what the user calls it."""
    if not isinstance(o, dict):
        raise SetupError(f"{where or 'project'} = {o!r}: has to be a table" + (f", with the keys {', '.join(sorted(KEYS[table]))}" if KEYS.get(table) else ""), "bad_project")
    if table in KEYS:
        for k in o:
            if k not in KEYS[table] and not (table and k in NOTES.get(table, INFORMATIVE)):
                mean = nearest(k, KEYS[table])
                what = "table" if isinstance(o[k], dict) or isinstance(o[k], list) and o[k] and isinstance(o[k][0], dict) else "key"
                raise SetupError(f"unknown {what} {k!r} " + (f"in {where}" if where else "at the top level of the project file")
                                 + (f": do you mean {mean!r}?" if mean else f"; known there: {', '.join(sorted(KEYS[table])) or 'no key'}"), "unknown_key")
            if (table, k) in CHOICES and o[k] not in CHOICES[table, k]:
                raise SetupError(f"{where} {k} = {o[k]!r}: takes " + " or ".join(map(repr, CHOICES[table, k])), "bad_choice")
    for k, v in o.items():
        sub = f"{table}.*" if f"{table}.*" in KEYS else f"{table}.{k}" if table else k            # (*: the keys here are names of the user's)
        if sub not in KEYS and f"{sub}.*" not in KEYS:
            continue
        here = f"[{k}]" if not table else f"[{table}.{k}]" if table in ("checks", "components", "states") else f"{where} {k}"
        if sub not in LISTS_OF_TABLES:
            _known(v, sub, here)
            continue
        if not isinstance(v, list):
            raise SetupError(f"{here}: has to be a list of tables" + ("" if table else f", [[{k}]]"), "bad_project")
        for i, x in enumerate(v, 1):
            _known(x, sub, (here if table else f"[[{k}]]") + f" {(isinstance(x, dict) and (x.get('ref') or x.get('name') or x.get('board'))) or i}")


def _states(data):
    """A check that names a state which is not declared cannot be done."""
    known = data.get("states", {})
    for where, t in [(f"[checks.{k}]", v) for k, v in data.get("checks", {}).items() if isinstance(v, dict)] + [(f"[[connector]] {c.get('ref') or c.get('name') or i}", c) for i, c in enumerate(data.get("connector", []), 1)]:
        for s in [*([t["state"]] if t.get("state") else []), *t.get("states", [])]:
            if s not in known:
                mean = nearest(s, known)
                raise SetupError(f"{where} state = {s!r}: no such [states] entry" + (f": do you mean {mean!r}?" if mean else ""), "unknown_state")


@dataclass
class Project:
    path: str
    name: str
    data: dict
    board_path: str
    enclosure_paths: list
    design_revision: str | None = None
    states: dict = field(default_factory=dict)
    lock_path: str | None = None

    @property
    def dir(self):
        return os.path.dirname(os.path.abspath(self.path))

    def checks(self):
        return self.data.get("checks", {})

    def tolerances(self):
        return dict(self.data.get("tolerances", {}))


def _abs(base, p):
    p = os.path.expanduser(str(p))
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(base, p))


def _finite(v, where):
    if isinstance(v, bool):
        return                      # booleans are valid values (no_body, exclude_models, require_seat, ...)
    if isinstance(v, (int, float)):
        if not math.isfinite(float(v)):
            raise SetupError(f"{where}: not a finite number")
        return
    if isinstance(v, list):
        for i, x in enumerate(v):
            if isinstance(x, (int, float, list, dict)):
                _finite(x, f"{where}[{i}]")
    if isinstance(v, dict):
        for k, x in v.items():
            if isinstance(x, (int, float, list, dict)):
                _finite(x, f"{where}.{k}")


# What may be below zero is a coordinate or an offset with a direction. Everything else with a unit is a size: a requirement, a tolerance, a band, a length. A negative one could turn a violation into a PASS.
SIGNED = {"face_mm", "lateral_mm", "center_mm", "center_height_mm", "axis_offset_mm", "lateral_offset_mm", "seat_gap_mm", "engagement_mm", "rotate_deg"}
MORE_THAN_ZERO = {"thickness_mm", "courtyard_height_mm", "head_diameter_mm", "head_height_mm", "tool_diameter_mm", "tool_length_mm", "screw_diameter_mm", "diameter_mm", "width_mm", "length_mm", "radius_mm",
                  "reach_mm", "travel_mm", "tht_protrusion_mm", "max_mm", "search_mm", "search_radius_mm", "axis_angle_tol_deg", "section_depth_mm", "time_budget_s"}
LISTS = {"center_mm": 3, "board_position_mm": 3, "engagement_mm": 2, "rotate_deg": 3}


NAMED = {("states",), ("components",), ("inputs", "paths")}          # tables whose keys are names of the user's


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _sizes(o, where, inside=()):
    """Every value whose key names a unit, wherever it stands: a number (or as many as belong there), and not below zero unless it is a coordinate."""
    if isinstance(o, list):
        for i, x in enumerate(o):
            _sizes(x, f"{where}[{i}]", inside)
    if not isinstance(o, dict):
        return
    for k, v in o.items():
        at = f"{where}.{k}" if where else k
        if inside in NAMED or not k.endswith(("_mm", "_deg", "_s")):                       # (a name that the user gives says nothing of a unit: a state cover_90_deg)
            _sizes(v, at, (*inside, k))
            continue
        n = LISTS.get(k)
        if n and not (isinstance(v, list) and len(v) == n and all(_number(x) for x in v)):
            raise SetupError(f"{at} = {v}: takes {n} numbers", "bad_number")
        if not n and not _number(v):
            raise SetupError(f"{at} = {v!r}: takes a number", "bad_number")
        for x in v if n else [v]:
            if k == "height_mm" and {"board_ref", "module_ref"} & set(inside):              # (where a datum is, seen from the board)
                continue
            if k not in SIGNED and x < 0:
                raise SetupError(f"{at} = {v}: a negative size could certify interference", "bad_requirement")
            if (k in MORE_THAN_ZERO or k == "height_mm") and x <= 0:
                raise SetupError(f"{at} = {v}: has to be more than zero", "bad_requirement")
        if k == "engagement_mm" and v[0] > v[1]:
            raise SetupError(f"{at} = {v}: the lower limit is above the upper one", "bad_requirement")


def _vector(v, where, zero=False):
    if not (isinstance(v, list) and len(v) == 3 and all(_number(x) for x in v) and (zero or any(v))):
        raise SetupError(f"{where} = {v}: takes three numbers [x, y, z]" + ("" if zero else ", not all zero"), "bad_number")


def _shapes_and_axes(data):
    from .checks.motion import AXES, mating_axis
    checks = data.get("checks", {})
    for i, c in enumerate(data.get("connector", [])):
        if "axis" in c:
            mating_axis(c["axis"], f"[[connector]] {c.get('ref') or c.get('name') or i + 1}: axis")
            if "module" in c and str(c["axis"]).startswith("fp:"):
                raise SetupError(f"[[connector]] {c.get('name') or i + 1}: axis = {c['axis']!r}: a module has no footprint; name an axis of the board (+x, -y, ...)", "bad_axis")
    for m in data.get("mate", []):
        if m.get("axis", "+z") not in AXES:
            raise SetupError(f"[[mate]] axis = {m['axis']!r}: takes one of {', '.join(AXES)}", "bad_axis")
    ins = checks.get("install", {})
    if "direction" in ins:
        _vector(ins["direction"], "[checks.install] direction")
    if ins.get("board_direction", "+z") not in AXES:
        raise SetupError(f"[checks.install] board_direction = {ins['board_direction']!r}: takes one of {', '.join(AXES)}", "bad_axis")
    for k, least in (("support", "min_supports"),):
        v = checks.get(k, {}).get(least, 0)
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            raise SetupError(f"[checks.{k}] {least} = {v!r}: takes a whole number, zero or more", "bad_number")
    sa = checks.get("screw_access", {})
    for a, b in (("head_diameter_mm", "head_height_mm"), ("tool_diameter_mm", "tool_length_mm")):
        if (a in sa) != (b in sa):
            raise SetupError(f"[checks.screw_access] {a} and {b} are declared together or not at all", "bad_project")
    for ref, d in data.get("components", {}).items():
        for e in d.get("envelope", []):
            if e.get("kind", "box") == "box":
                _vector(e.get("min"), f"[components.{ref}] envelope min", True)
                _vector(e.get("max"), f"[components.{ref}] envelope max", True)
                if not all(a < b for a, b in zip(e["min"], e["max"])):
                    raise SetupError(f"[components.{ref}] envelope: min {e['min']} has to be below max {e['max']}", "bad_requirement")
            elif e["kind"] == "cylinder":
                _vector(e.get("base"), f"[components.{ref}] envelope base", True)
                _vector(e.get("axis", [0, 0, 1]), f"[components.{ref}] envelope axis")
                if not all(_number(e.get(k)) and e[k] > 0 for k in ("diameter", "height")):
                    raise SetupError(f"[components.{ref}] envelope: diameter and height have to be more than zero", "bad_requirement")


def load_project(path, overrides: dict | None = None) -> Project:
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except OSError as e:
        raise SetupError(f"cannot read project {path}: {e.strerror or e}", "input_unreadable") from e
    except tomllib.TOMLDecodeError as e:
        raise SetupError(f"project {path}: {e}", "bad_project") from e
    _known(data, "", "")
    _states(data)
    _finite(data, "project")
    _sizes(data, "")
    _shapes_and_axes(data)
    base = os.path.dirname(os.path.abspath(path))
    inp = data.get("inputs", {})
    overrides = overrides or {}
    board = overrides.get("board") or inp.get("board")
    if not board:
        raise SetupError("project: [inputs] board is required", "bad_project")
    enc = overrides.get("enclosure") or inp.get("enclosure")
    if not enc:
        raise SetupError("project: [inputs] enclosure (one STEP file or a list) is required", "bad_project")
    if isinstance(enc, str):
        enc = [enc]
    p = Project(os.path.abspath(path), data.get("project", {}).get("name", os.path.splitext(os.path.basename(path))[0]),
                data, _abs(base if not overrides.get("board") else os.getcwd(), board),
                [_abs(base if not overrides.get("enclosure") else os.getcwd(), e) for e in enc],
                data.get("project", {}).get("design_revision"))
    for nm, st in data.get("states", {}).items():
        p.states[nm] = {"absent": list(st.get("absent", [])), "description": st.get("description", "")}
    lock = os.path.splitext(p.path)[0] + ".lock.json"
    p.lock_path = lock
    for k in ("components",):
        comps = data.get(k, {})
        for ref, d in comps.items():
            if "model" in d:
                d["model"] = _abs(base, d["model"])
    for c in data.get("connector", []):
        if "ref" not in c and "module" not in c:
            raise SetupError("[[connector]] needs ref (a footprint) or module (assembly solids)", "bad_project")
        if isinstance(c.get("plug"), dict) and "step" in c["plug"]:
            c["plug"]["step"] = _abs(base, c["plug"]["step"])
    for m in data.get("mate", []):
        if "board" not in m or "module" not in m:
            raise SetupError("[[mate]] needs board (a footprint) and module (assembly solids)", "bad_project")
    for a in data.get("adjust", []):
        if "parts" not in a or "translate" not in a:
            raise SetupError("[[adjust]] takes parts (selectors), translate = [x, y, z] (assembly frame) and basis",
                             "bad_project")
    return p


def component_declarations(p: Project) -> dict:
    return {ref: dict(d) for ref, d in p.data.get("components", {}).items()}
