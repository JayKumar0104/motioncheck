"""Rule files (TOML). Example:

    [check]
    name = "dial-push"
    assembly = "../inputs/dial_assembly.step"          # relative to this file, ~ allowed;
                                                    # or a list of STEP files merged into one scene

    [motion]
    moving = ["knob"]            # labels, paths or globs; an assembly node moves all its solids
    direction = [0, 0, -1]       # normalised by the checker
    travel = 0.8                 # mm, from `start`
    start = 0.0                  # mm along `direction` from the pose drawn in the STEP

    [clearance]
    min = 0.25                   # mm, required between moving solids and every obstacle
    obstacles = ["lid", "M7"]    # or ["*"] for every other solid
    exclude = ["shaft"]          # never checked (e.g. parts that move with the moving part)
    band = 0.005                 # optional: |closest - min| <= band is INCONCLUSIVE

    [[clearance.override]]       # optional per-obstacle requirement
    parts = ["mode_key"]
    min = 0.05

    [[allowed_contact]]          # optional: touching this part is intended at the end stop
    parts = ["stop_block"]
    scope = "end_of_travel"

    [search]                     # optional; every value is validated (finite, in range)
    uniform_step = 1.0           # fixed-step sampling only, no refinement (for comparison)

    [report]                     # optional
    probe_travel = [0.0, 0.5]    # also report each pair's clearance at these travel values

USB mode (phase2/SPEC.md): a [usb] section makes the rule a plug-into-receptacle check. The
approach start and the seated pose are then required, the receptacle is the only declared
contact, and the plug's shell may enter the receptacle's cavity when the path is proven.

    [motion]
    start = -40.0                # required in USB mode
    travel = 40.0                # start + travel must equal seated_at

    [usb]
    receptacle = ["Micro-B"]     # one node; contact allowed, interference never
    seated_at = 0.0              # STEP-frame offset of the fully seated pose

    [clearance]
    basis = "demo threshold"     # optional: why min has its value; echoed in every result
"""
from __future__ import annotations

import hashlib
import math
import os
import tomllib
from dataclasses import dataclass, field

from .errors import SetupError


@dataclass
class Rule:
    path: str
    sha256: str
    name: str
    assembly: object            # path, or list of paths merged into one scene
    moving: list
    direction: tuple
    travel: float
    start: float
    min_clearance: float
    obstacles: list
    exclude: list
    band: float | None
    overrides: list = field(default_factory=list)     # [(patterns, min)]
    allowed_contact: list = field(default_factory=list)  # [(patterns, scope)]
    search: dict = field(default_factory=dict)
    probes: list = field(default_factory=list)  # extra travel values reported per pair
    raw: dict = field(default_factory=dict)
    mode: str = "general"       # "usb" when the rule has a [usb] section
    receptacle: list = field(default_factory=list)  # USB mode: the mating part's selectors
    seated_at: float | None = None                  # USB mode: STEP-frame offset of the seat
    basis: str | None = None    # [clearance] basis: why min has its value


ALLOWED_SCOPES = {"end_of_travel"}

# [search] keys: (type, lower bound, lower bound inclusive?)
SEARCH_KEYS = {
    "uniform_step": (float, 0.0, False),
    "accuracy": (float, 0.0, True),
    "contact_tol": (float, 0.0, True),
    "overlap_vol_tol": (float, 0.0, True),
    "s_resolution": (float, 0.0, False),
    "max_evals": (int, 2, True),
    "accuracy_budget": (int, 0, True),
    "boundary_res": (float, 0.0, False),
    "margin": (float, 0.0, True),
    "witness_budget": (int, 8, True),
}
KNOWN = {"check": {"name", "assembly", "description"},
         "motion": {"moving", "direction", "travel", "start"},
         "clearance": {"min", "obstacles", "exclude", "band", "override", "basis"},
         "search": set(SEARCH_KEYS), "report": {"probe_travel"}, "allowed_contact": set(),
         "usb": {"receptacle", "seated_at"}}


def load_rule(path: str) -> Rule:
    """Parse and validate a rule. Every problem raises SetupError (exit 3, JSON written by the
    CLI) before any geometry is touched."""
    try:
        with open(path, "rb") as fh:
            blob = fh.read()
    except OSError as e:
        raise SetupError(f"cannot read rule file {path!r}: {e.strerror}",
                         next_step="check the rule file path; run `motioncheck check RULE.toml` from any folder")
    try:
        d = tomllib.loads(blob.decode())
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise SetupError(f"{path}: not valid TOML: {e}")
    base = os.path.dirname(os.path.abspath(path))
    where = os.path.basename(path)

    for sec, val in d.items():
        if sec not in KNOWN:
            raise SetupError(f"{where}: unknown section [{sec}] (known: {sorted(KNOWN)})")
        if sec != "allowed_contact" and isinstance(val, dict):
            extra = set(val) - KNOWN[sec]
            if extra:
                raise SetupError(f"{where}: unknown key(s) {sorted(extra)} in [{sec}] (known: {sorted(KNOWN[sec])})")

    def need(sec, key):
        try:
            return d[sec][key]
        except (KeyError, TypeError):
            raise SetupError(f"{where}: missing [{sec}] {key}")

    def num(value, what, *, lo=None, lo_incl=True, integer=False):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise SetupError(f"{where}: {what} must be a number, got {value!r}")
        if integer and not isinstance(value, int):
            raise SetupError(f"{where}: {what} must be a whole number, got {value!r}")
        if not math.isfinite(value):
            raise SetupError(f"{where}: {what} must be finite, got {value!r}")
        if lo is not None and (value < lo or (value == lo and not lo_incl)):
            raise SetupError(f"{where}: {what} must be {'>=' if lo_incl else '>'} {lo}, got {value!r}")
        return int(value) if integer else float(value)

    def resolve(p):
        if not isinstance(p, str) or not p:
            raise SetupError(f"{where}: [check] assembly entries must be file paths")
        p = os.path.expanduser(p)
        return p if os.path.isabs(p) else os.path.normpath(os.path.join(base, p))

    asm_raw = need("check", "assembly")
    asm = resolve(asm_raw) if isinstance(asm_raw, str) else [resolve(p) for p in asm_raw]
    if isinstance(asm, list) and not asm:
        raise SetupError(f"{where}: [check] assembly lists no STEP file")
    u_raw = need("motion", "direction")
    if not isinstance(u_raw, list) or len(u_raw) != 3:
        raise SetupError(f"{where}: [motion] direction must be three numbers, e.g. [0, 1, 0]")
    u = [num(x, "[motion] direction component") for x in u_raw]
    n = math.sqrt(sum(x * x for x in u))
    if n == 0:
        raise SetupError(f"{where}: [motion] direction must not be [0, 0, 0]")
    travel = num(need("motion", "travel"), "[motion] travel", lo=0.0, lo_incl=False)
    start = num(d["motion"].get("start", 0.0), "[motion] start")
    cl = d.get("clearance", {})
    tmin = num(need("clearance", "min"), "[clearance] min", lo=0.0)
    band = cl.get("band")
    if band is not None:
        band = num(band, "[clearance] band", lo=0.0, lo_incl=False)
    search = {}
    for k, v in d.get("search", {}).items():
        typ, lo, incl = SEARCH_KEYS[k]
        search[k] = num(v, f"[search] {k}", lo=lo, lo_incl=incl, integer=typ is int)
    contact_tol = search.get("contact_tol", 1e-4)
    eff_band = band if band is not None else 0.005
    if tmin + eff_band <= contact_tol:
        raise SetupError(f"{where}: min + band ({tmin} + {eff_band}) must exceed contact_tol ({contact_tol}); "
                         "otherwise a zero distance (touching or overlapping) could be certified as clear")
    overrides = []
    for o in cl.get("override", []):
        if "parts" not in o or "min" not in o:
            raise SetupError(f"{where}: each [[clearance.override]] needs parts and min")
        overrides.append((_as_list(o["parts"]), num(o["min"], "[[clearance.override]] min", lo=0.0)))
    allowed = []
    for ac in d.get("allowed_contact", []):
        extra = set(ac) - {"parts", "scope", "note"}
        if extra:
            raise SetupError(f"{where}: unknown key(s) {sorted(extra)} in [[allowed_contact]]")
        if "parts" not in ac:
            raise SetupError(f"{where}: [[allowed_contact]] needs parts = [...]")
        scope = ac.get("scope", "end_of_travel")
        if scope not in ALLOWED_SCOPES:
            raise SetupError(f"{where}: allowed_contact scope {scope!r} not supported ({sorted(ALLOWED_SCOPES)})")
        allowed.append((_as_list(ac["parts"]), scope))
    probes = [num(x, "[report] probe_travel value") for x in d.get("report", {}).get("probe_travel", [])]
    basis = cl.get("basis")
    if basis is not None and (not isinstance(basis, str) or not basis.strip()):
        raise SetupError(f"{where}: [clearance] basis must be a short text, e.g. \"demo threshold\"")
    mode, receptacle, seated_at = "general", [], None
    if "usb" in d:
        mode = "usb"
        usb = d["usb"] if isinstance(d["usb"], dict) else {}
        if "start" not in d.get("motion", {}):
            raise SetupError(f"{where}: USB mode needs the approach start: add [motion] start (the STEP-frame "
                             "offset where the plug starts, fully outside the enclosure)", code="usb_start_missing",
                             next_step="for a plug drawn seated, start = -(approach length), e.g. start = -40.0 "
                                       "with travel = 40.0 and seated_at = 0.0")
        if "receptacle" not in usb or "seated_at" not in usb:
            missing = [k for k in ("receptacle", "seated_at") if k not in usb]
            raise SetupError(f"{where}: USB mode needs [usb] {' and '.join(missing)}", code="usb_seat_missing",
                             next_step="receptacle = the mating part's selector from `motioncheck parts`; "
                                       "seated_at = the STEP-frame offset of the fully seated pose (0.0 if the "
                                       "plug is drawn seated)")
        receptacle = _as_list(usb["receptacle"])
        if not receptacle or any(not isinstance(x, str) or not x for x in receptacle):
            raise SetupError(f"{where}: [usb] receptacle must name a part", code="usb_seat_missing")
        seated_at = num(usb["seated_at"], "[usb] seated_at")
        if abs(start + travel - seated_at) > 1e-6:
            raise SetupError(f"{where}: the stroke ends at {start + travel:g} but [usb] seated_at is {seated_at:g}; "
                             f"in USB mode the stroke must end at the seat", code="usb_seat_mismatch_rule",
                             next_step=f"keep start = {start:g} and set travel = {seated_at - start:g} "
                                       f"(travel = seated_at - start)")
        if d.get("allowed_contact"):
            raise SetupError(f"{where}: [[allowed_contact]] is not used in USB mode: the receptacle named in [usb] is "
                             "the only part the plug may touch", code="usb_allowed_contact",
                             next_step="delete the [[allowed_contact]] block, or remove [usb] for a general rule")
    moving = _as_list(need("motion", "moving"))
    obstacles = _as_list(cl.get("obstacles", ["*"]))
    exclude = _as_list(cl.get("exclude", []))
    for what, lst in (("[motion] moving", moving), ("[clearance] obstacles", obstacles),
                      ("[clearance] exclude", exclude)):
        if any(not isinstance(x, str) or not x for x in lst):
            raise SetupError(f"{where}: {what} entries must be non-empty part names or selectors")
    if not moving:
        raise SetupError(f"{where}: [motion] moving is empty")
    if not obstacles:
        raise SetupError(f"{where}: [clearance] obstacles is empty (use [\"*\"] for every other part)")
    return Rule(
        path=os.path.abspath(path), sha256=hashlib.sha256(blob).hexdigest(),
        name=d.get("check", {}).get("name", os.path.basename(path)),
        assembly=asm,
        moving=moving,
        direction=tuple(x / n for x in u),
        travel=travel,
        start=start,
        min_clearance=tmin,
        obstacles=obstacles,
        exclude=exclude,
        band=band,
        overrides=overrides,
        allowed_contact=allowed,
        search=search,
        probes=probes,
        raw=d,
        mode=mode,
        receptacle=receptacle,
        seated_at=seated_at,
        basis=basis.strip() if basis else None,
    )


def _as_list(v):
    return [v] if isinstance(v, str) else list(v)
