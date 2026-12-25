"""Project files (TOML). Every length is in millimetres; every requirement, tolerance and assumption is declared here and
copied into the result with its basis. Unknown keys are setup errors, never ignored. See docs/PROJECT_FORMAT.md."""
from __future__ import annotations

import math
import os
import tomllib
from dataclasses import dataclass, field

from .errors import SetupError

TOP_KEYS = {"project", "inputs", "board", "registration", "roles", "states", "components", "tolerances", "checks",
            "connector", "mate", "adjust"}
CHECK_KEYS = {"band_mm", "board_interference", "perimeter", "components", "lid", "underside", "available_height",
              "mounting", "support", "screw_access", "install", "keepouts", "mcad_board", "revision", "time_budget_s"}
TOL_KEYS = {"board_position_mm", "enclosure_profile_mm", "component_profile_mm", "board_outline_mm", "board_thickness_mm",
            "hole_position_mm", "hole_diameter_mm", "mount_position_mm", "basis"}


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
            if isinstance(x, (int, float, list)):
                _finite(x, f"{where}[{i}]")
    if isinstance(v, dict):
        for k, x in v.items():
            if isinstance(x, (int, float, list, dict)):
                _finite(x, f"{where}.{k}")


def load_project(path, overrides: dict | None = None) -> Project:
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except OSError as e:
        raise SetupError(f"cannot read project {path}: {e.strerror or e}", "input_unreadable") from e
    except tomllib.TOMLDecodeError as e:
        raise SetupError(f"project {path}: {e}", "bad_project") from e
    unknown = set(data) - TOP_KEYS
    if unknown:
        raise SetupError(f"project {path}: unknown top-level keys {sorted(unknown)}", "bad_project")
    ck = set(data.get("checks", {})) - CHECK_KEYS
    if ck:
        raise SetupError(f"project {path}: unknown [checks] entries {sorted(ck)}", "bad_project")
    tk = set(data.get("tolerances", {})) - TOL_KEYS
    if tk:
        raise SetupError(f"project {path}: unknown [tolerances] keys {sorted(tk)}", "bad_project")
    _finite(data, "project")
    for k, v in data.get("checks", {}).items():
        if isinstance(v, dict):
            for kk, vv in v.items():
                if kk.endswith("_mm") and isinstance(vv, (int, float)) and vv < 0 and kk not in ("axis_offset_mm",):
                    raise SetupError(f"[checks.{k}] {kk} = {vv}: a negative requirement could certify interference",
                                     "bad_requirement")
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
        if not isinstance(st, dict) or set(st) - {"absent", "description"}:
            raise SetupError(f"[states.{nm}] takes 'absent' (selectors) and 'description'", "bad_project")
        p.states[nm] = {"absent": list(st.get("absent", [])), "description": st.get("description", "")}
    for kind in ("board", "registration"):
        sec = data.get(kind, {})
        if not isinstance(sec, dict):
            raise SetupError(f"[{kind}] must be a table", "bad_project")
    lock = os.path.splitext(p.path)[0] + ".lock.json"
    p.lock_path = lock
    for k in ("components",):
        comps = data.get(k, {})
        for ref, d in comps.items():
            bad = set(d) - {"model", "placement", "step", "envelope", "basis", "no_body", "height_mm", "exclude_models",
                            "tht_protrusion_mm"}
            if bad:
                raise SetupError(f"[components.{ref}] unknown keys {sorted(bad)}", "bad_project")
            if "model" in d:
                d["model"] = _abs(base, d["model"])
    for c in data.get("connector", []):
        if "ref" not in c and "module" not in c:
            raise SetupError("[[connector]] needs ref (a footprint) or module (assembly solids)", "bad_project")
        if isinstance(c.get("plug"), dict) and "step" in c["plug"]:
            c["plug"]["step"] = _abs(base, c["plug"]["step"])
    for a in data.get("adjust", []):
        if set(a) - {"parts", "translate", "basis"} or "parts" not in a or "translate" not in a:
            raise SetupError("[[adjust]] takes parts (selectors), translate = [x, y, z] (assembly frame) and basis",
                             "bad_project")
    return p


def component_declarations(p: Project) -> dict:
    return {ref: dict(d) for ref, d in p.data.get("components", {}).items()}
