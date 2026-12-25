"""Graphical requirement authoring (phase12/SPEC.md 2, 3; invariants I4, I5, I6). Lead-owned.

The editor reads a MotionCheck project TOML, lists every check it holds, turns a form ("spec") into the exact TOML the
checker reads, and saves it. The checker stays the authority:

- **Validation** is the checker's own `load_project` on the candidate text (a SetupError is shown as written).
- **Identity**: picked solids become part aliases with the checker's selector for that occurrence; picked faces become
  near points computed inside the face, and the binding is re-resolved with the checker's own resolvers
  (`datums.resolve_datum`, `seat.resolve_seat`, `swing.resolve_hinge`, `slide.resolve_guide`, `identity.resolve_parts`)
  on the loaded model. A face the checker would not bind to the pick, uniquely, refuses the save (`binding_mismatch`).
- **Preservation**: every table, key and check the forms do not manage is carried over; `tomldoc.render` proves the
  written text re-parses to the intended document; the previous text goes to `history/`.
- **No weakening**: values are written as given. Missing engineering values are errors, not defaults; the only
  defaults are the checker's own (band 0.005 mm, obstacles "*"), and they are left unwritten so the checker applies
  them, and shown in the form.

Specs (JSON from the UI):
    {"form", "id", "basis", "band_mm", "procedure", "state", "required", "parts": {role: [PartRef] | "*"},
     "values": {...mm / deg...}, "faces": {...}, "support": {...table names...}}
    PartRef = {"alias"} | {"solid": key} | {"node": selector, "slot"} | {"group"}
    FaceRef = {"solid", "face_index"} (a new pick: a near point is computed) | {"point_mm": [x, y, z]} (kept as written)
"""
from __future__ import annotations

import copy
import datetime as _dt
import hashlib
import math
import os
import re
import secrets
import shutil
import tomllib
from pathlib import Path

from . import tomldoc
from .units import UnitError, convert

NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
APP_HOME = Path(os.environ.get("MOTIONCHECK_APP_HOME", Path.home() / ".motioncheck-app"))
DEFAULT_PROCEDURE = "checks"
DEFAULT_STATE = "assembled"

FORMS = ("clearance", "interference", "pcb_mounting", "move", "insertion_requirement", "swing", "tool_approach",
         "lift_off", "slide", "op_clearance")
FORM_TITLES = {"clearance": "Minimum clearance", "interference": "Static interference",
               "pcb_mounting": "PCB mounting-hole alignment", "move": "Straight insertion / removal",
               "insertion_requirement": "Straight insertion (requirement)", "swing": "Fixed-axis rotation",
               "tool_approach": "Screw / tool access", "lift_off": "Seated contact: lift-off",
               "slide": "Sliding contact", "op_clearance": "Clearance in a state"}

# keys each container entry may hold that a form carries over untouched (never edited, never dropped)
CARRY = {"note"}


class AuthoringError(ValueError):
    def __init__(self, message, code="authoring_error", field=None, detail=None):
        super().__init__(message)
        self.code, self.field, self.detail = code, field, detail

    def to_json(self):
        return {"code": self.code, "message": str(self), "field": self.field, "detail": self.detail}


# ================================================================================================ files

def _sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def _sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_text(path):
    with open(path, "rb") as fh:
        blob = fh.read()
    return blob.decode("utf-8"), _sha_bytes(blob)


def _now_stamp():
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _write_atomic(path, text):
    tmp = Path(path).with_name(f".{Path(path).name}.{secrets.token_hex(4)}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, path)


def save_history(path):
    """Copy the current file into <project dir>/history/<name>.<UTC stamp>.toml before it is replaced."""
    p = Path(path)
    if not p.exists():
        return None
    h = p.parent / "history"
    h.mkdir(exist_ok=True)
    dest = h / f"{p.stem}.{_now_stamp()}{p.suffix}"
    shutil.copy2(p, dest)
    return str(dest)


def slug(text, fallback="part"):
    s = re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")
    if not s or not s[0].isalpha():
        s = f"{fallback}_{s}" if s else fallback
    return s[:48]


def unique(base, taken):
    if base not in taken:
        return base
    i = 2
    while f"{base}_{i}" in taken:
        i += 1
    return f"{base}_{i}"


# ================================================================================================ new project bundle

NAME_BYTES, PATH_BYTES = 255, 1023         # what macOS allows for one name and for a whole path
ROOM_BYTES = 100                           # what the longest file of a project needs behind its folder: a result with its run record, a report


def _copy_name(src, sha=None):
    """The name of a STEP file's copy: its own, or with the start of its SHA-256 when another file has that name. Cut where it is too long."""
    tail = (f".{sha[:8]}" if sha else "") + src.suffix
    stem = src.stem.encode()[:NAME_BYTES - len(tail.encode())].decode("utf-8", "ignore")
    return stem + tail


def _copy_into(folder, src):
    """Where the copy of a STEP file goes in <folder>/inputs/. AuthoringError when no file can have such a long path."""
    d = Path(folder) / "inputs"
    longest = max(len(str(d / _copy_name(src, "0" * 8)).encode()), len(str(d / src.name).encode()), len(str(folder).encode()) + ROOM_BYTES)
    if longest > PATH_BYTES:
        raise AuthoringError(f"the path of the project folder is too long: its files would have paths of up to {longest} bytes, and macOS allows "
                             f"{PATH_BYTES}. Choose a folder with a shorter path, or give {src.name[:40]}{'...' if len(src.name) > 40 else ''} a shorter name",
                             "path_too_long", "folder")
    dest = d / src.name
    return d / _copy_name(src, _sha_file(src)) if dest.exists() and _sha_file(dest) != _sha_file(src) else dest


def new_project(folder, name, steps, *, copy_inputs=True):
    """Create a project bundle (SPEC 2): <folder>/<slug>.toml with [project] and [inputs] (one role per STEP file),
    the STEP files copied into <folder>/inputs/ (never modified), and results/ and history/ folders. A project with no
    check yet is a draft: the checker refuses to run it until a requirement or procedure exists."""
    if not isinstance(name, str) or not name.strip():
        raise AuthoringError("a project name is required", "bad_name", "name")
    if not steps:
        raise AuthoringError("at least one STEP file is required", "no_input", "steps")
    folder = Path(os.path.expanduser(folder)).resolve()
    stem = slug(name, "project")
    toml_path = folder / f"{stem}.toml"
    sources = [Path(os.path.expanduser(s)).resolve() for s in steps]
    for src in sources:                                             # everything is looked at before anything is made
        if not os.path.isfile(src) or src.suffix.lower() not in (".step", ".stp"):
            raise AuthoringError(f"not a STEP file: {src}", "bad_input", "steps")
        if copy_inputs:
            _copy_into(folder, src)
    if toml_path.exists():
        raise AuthoringError(f"{toml_path} exists already; open it instead, or choose another name", "exists", "name")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "results").mkdir(exist_ok=True)
    (folder / "history").mkdir(exist_ok=True)
    inputs = {}
    roles = []
    for src in sources:
        role = "a" if len(steps) == 1 else unique(slug(src.stem, "input"), set(roles))
        roles.append(role)
        if copy_inputs:
            dest = _copy_into(folder, src)
            dest.parent.mkdir(exist_ok=True)
            if not dest.exists():
                shutil.copy2(src, dest)
            inputs[role] = os.path.relpath(dest, folder)
        else:
            inputs[role] = str(src)
    doc = {"project": {"name": name.strip(), "units": "mm"}, "inputs": inputs, "parts": {}}
    text = ("# MotionCheck project created by the Workbench. Without it, this runs in the folder `app` of the Workbench (FOLDER: the folder of this file):\n"
            f'#   bin/motioncheck project check "$FOLDER/{toml_path.name}"\n'
            "# Every length is in mm. Requirements are added from the Workbench or by hand.\n") + tomldoc.dumps(doc)
    _write_atomic(toml_path, text)
    return str(toml_path)


# ================================================================================================ reading a project

def _resolve_input(base, p):
    q = os.path.expanduser(p)
    return q if os.path.isabs(q) else os.path.normpath(os.path.join(base, q))


def _alias_list(v):
    if v == "*" or v is None:
        return v
    return [v] if isinstance(v, str) else list(v)


def _ops(doc):
    for pi, pr in enumerate(doc.get("procedure") or []):
        if not isinstance(pr, dict):
            continue
        for oi, op in enumerate(pr.get("operation") or []):
            if isinstance(op, dict):
                yield pi, oi, pr, op


def uses_of(doc):
    """Which supporting tables each check references: {ref: {"hinge":..., "seat":..., ...}} and the reverse map."""
    users = {}
    for i, r in enumerate(doc.get("requirement") or []):
        if isinstance(r, dict):
            users[f"requirement:{r.get('id')}"] = {}
    for pi, oi, pr, op in _ops(doc):
        u = {}
        k = op.get("kind")
        if k == "swing":
            u["hinge"] = op.get("hinge")
        elif k == "lift_off":
            u["seat"] = op.get("seat")
        elif k == "slide":
            u["guide"] = op.get("guide")
        elif k == "tool_approach":
            u.update(tool=op.get("tool"), axis=op.get("axis"), target=op.get("target"))
        elif k == "move" and op.get("axis"):
            u["axis"] = op.get("axis")
        users[f"operation:{pr.get('id')}/{op.get('id')}"] = u
    reverse = {}
    for ref, u in users.items():
        for role, name in u.items():
            table = {"hinge": "hinges", "seat": "seats", "guide": "guides", "tool": "envelopes",
                     "axis": "datums", "target": "datums"}[role]
            reverse.setdefault((table, name), []).append(ref)
    return users, reverse


def _summary(kind, e, form):
    def al(v):
        v = _alias_list(v)
        return "all others" if v == "*" else ", ".join(v or [])
    try:
        if form in ("clearance", "interference", "op_clearance"):
            return f"{al(e.get('parts'))} vs {al(e.get('against', '*'))}, min {e.get('min_clearance_mm')} mm"
        if form == "pcb_mounting":
            return f"board {al(e.get('board'))} on {al(e.get('mounts'))}, screw {e.get('screw_diameter_mm')} mm"
        if form == "move":
            d = e.get("direction") or f"axis {e.get('axis')}"
            return f"{al(e.get('moving'))} along {d}, s {e.get('from_mm')}..{e.get('to_mm')} mm, " \
                   f"min {e.get('min_clearance_mm')} mm"
        if form == "insertion_requirement":
            return f"{al(e.get('moving'))} along {e.get('direction')}, {e.get('travel_mm')} mm from " \
                   f"{e.get('start_mm', 0)}, min {e.get('min_clearance_mm')} mm"
        if form == "swing":
            return f"hinge {e.get('hinge')}, {e.get('from_deg')}..{e.get('to_deg')} deg, min {e.get('min_clearance_mm')} mm"
        if form == "tool_approach":
            return f"tool {e.get('tool')} on {e.get('axis')} to {e.get('target')}, s {e.get('from_mm')}..{e.get('to_mm')} mm"
        if form == "lift_off":
            return f"seat {e.get('seat')}, lift {e.get('to_mm')} mm, min {e.get('min_clearance_mm')} mm"
        if form == "slide":
            return f"guide {e.get('guide')}, travel {e.get('to_mm')} mm, min {e.get('min_clearance_mm')} mm"
    except Exception:  # noqa: BLE001 - a summary is informational
        pass
    return kind or "?"


def open_document(path):
    """Everything the editor shows for one project file (never raises for content problems: they are listed)."""
    path = os.path.abspath(os.path.expanduser(path))
    text, sha = read_text(path)
    out = {"path": path, "sha256": sha, "text": text, "name": None, "inputs": [], "parts": [], "groups": [],
           "states": [], "procedures": [], "checks": [], "preserved": [], "parse_error": None,
           "dfma": _dfma_sidecar(path)}
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        out["parse_error"] = f"not valid TOML: {e}"
        return out
    base = os.path.dirname(path)
    out["name"] = (doc.get("project") or {}).get("name") if isinstance(doc.get("project"), dict) else None
    for role, p in (doc.get("inputs") or {}).items():
        if isinstance(p, str):
            q = _resolve_input(base, p)
            out["inputs"].append({"role": role, "declared": p, "file": q, "exists": os.path.isfile(q)})
    for alias, pd in (doc.get("parts") or {}).items():
        if isinstance(pd, dict):
            out["parts"].append({"alias": alias, "input": pd.get("input"), "select": _alias_list(pd.get("select")),
                                 "many": bool(pd.get("many", False))})
    for g, gv in (doc.get("groups") or {}).items():
        if isinstance(gv, dict):
            out["groups"].append({"name": g, "members": list(gv.get("members") or []), "basis": gv.get("basis"),
                                  "used_by": group_users(doc, g)})
    for st in doc.get("state") or []:
        if isinstance(st, dict):
            out["states"].append({"id": st.get("id"), "from": st.get("from"), "present": st.get("present"),
                                  "remove": st.get("remove"), "pose": st.get("pose")})
    for pr in doc.get("procedure") or []:
        if isinstance(pr, dict):
            out["procedures"].append({"id": pr.get("id"), "basis": pr.get("basis"),
                                      "operations": [o.get("id") for o in pr.get("operation") or []
                                                     if isinstance(o, dict)]})
    users, reverse = uses_of(doc)
    for r in doc.get("requirement") or []:
        if not isinstance(r, dict):
            continue
        ref = f"requirement:{r.get('id')}"
        out["checks"].append(_check_view(doc, ref, "requirement", r, None, users, reverse))
    for pi, oi, pr, op in _ops(doc):
        ref = f"operation:{pr.get('id')}/{op.get('id')}"
        out["checks"].append(_check_view(doc, ref, "operation", op, pr.get("id"), users, reverse))
    for t in doc.get("tolerance") or []:
        if isinstance(t, dict):
            out["preserved"].append({"ref": f"tolerance:{t.get('id')}", "what": f"tolerance {t.get('id')} ({t.get('kind')})",
                                     "toml": tomldoc.dumps({"tolerance": [t]}).strip(),
                                     "why": "tolerances are kept exactly as written; edit them in the TOML"})
    try:
        out["validation"] = validate_text(path, text)[0]
    except Exception as e:  # noqa: BLE001 - reported, never a verdict
        out["validation"] = {"status": "setup_error", "message": f"validation failed: {e}", "code": None,
                             "next_step": None}
    for sec in doc:
        if sec not in {"project", "inputs", "parts", "groups", "datums", "envelopes", "hinges", "seats", "guides",
                       "requirement", "tolerance", "state", "procedure", "compare"}:
            out["preserved"].append({"ref": f"section:{sec}", "what": f"[{sec}]",
                                     "toml": tomldoc.dumps({sec: doc[sec]}).strip(),
                                     "why": "not a section the editor knows; written back unchanged"})
    return out


def _dfma_sidecar(path):
    p = Path(path)
    side = p.with_name(p.stem + ".dfma.toml")
    return str(side) if side.exists() else None


def _check_view(doc, ref, container, e, proc, users, reverse):
    kind = e.get("kind")
    form, why = decompile_form(doc, container, e)
    shared = []
    for role, name in (users.get(ref) or {}).items():
        table = {"hinge": "hinges", "seat": "seats", "guide": "guides", "tool": "envelopes", "axis": "datums",
                 "target": "datums"}[role]
        others = [x for x in reverse.get((table, name), []) if x != ref]
        if others:
            shared.append({"table": table, "name": name, "also_used_by": others})
    spec = None
    if form is not None:
        try:
            spec = decompile(doc, container, e, proc)
        except Exception as ex:  # noqa: BLE001 - shown as preserved instead
            form, why = None, f"cannot be shown in a form: {ex}"
    snippet = tomldoc.dumps({"requirement": [e]} if container == "requirement" else
                            {"procedure": [{"id": proc, "operation": [e]}]}).strip()
    return {"ref": ref, "container": container, "id": e.get("id"), "procedure": proc, "kind": kind, "form": form,
            "title": FORM_TITLES.get(form) or (kind or "?"), "editable": form is not None,
            "not_editable_because": why, "summary": _summary(kind, e, form), "spec": spec, "toml": snippet,
            "state": e.get("state"), "shared": shared, "uses": users.get(ref) or {}}


# ================================================================================================ form <-> entry

MANAGED = {
    ("requirement", "clearance"): {"id", "kind", "basis", "band_mm", "parts", "against", "min_clearance_mm"},
    ("requirement", "pcb_mounting"): {"id", "kind", "basis", "band_mm", "board", "mounts", "hole_diameter_range_mm",
                                      "expected_holes", "screw_diameter_mm", "min_radial_clearance_mm",
                                      "max_offset_mm", "max_angle_deg", "max_seating_gap_mm", "angle_band_deg",
                                      "search_radius_mm", "search_depth_mm", "pair_angle_deg", "seat_annulus_mm",
                                      "side"},
    ("requirement", "insertion"): {"id", "kind", "basis", "band_mm", "moving", "direction", "start_mm", "travel_mm",
                                   "min_clearance_mm", "obstacles", "exclude", "stop"},
    ("operation", "move"): {"id", "state", "kind", "required", "basis", "min_clearance_mm", "band_mm", "moving",
                            "direction", "axis", "from_mm", "to_mm", "obstacles", "exclude", "stop"},
    ("operation", "clearance"): {"id", "state", "kind", "required", "basis", "min_clearance_mm", "band_mm", "parts",
                                 "against"},
    ("operation", "swing"): {"id", "state", "kind", "required", "basis", "min_clearance_mm", "band_mm", "hinge",
                             "from_deg", "to_deg", "obstacles", "exclude"},
    ("operation", "tool_approach"): {"id", "state", "kind", "required", "basis", "min_clearance_mm", "band_mm", "tool",
                                     "axis", "target", "from_mm", "to_mm", "obstacles", "exclude", "stop"},
    ("operation", "lift_off"): {"id", "state", "kind", "required", "basis", "min_clearance_mm", "band_mm", "seat",
                                "to_mm", "near_seat_mm", "near_seat_floor_mm", "obstacles", "exclude"},
    ("operation", "slide"): {"id", "state", "kind", "required", "basis", "min_clearance_mm", "band_mm", "guide",
                             "direction", "to_mm", "obstacles", "exclude"},
}


def decompile_form(doc, container, e):
    """(form, None) when a form can edit this entry losslessly, else (None, the reason)."""
    kind = e.get("kind")
    managed = MANAGED.get((container, kind))
    if managed is None:
        return None, f"{container} kind {kind!r} has no form in the Workbench; it is kept exactly as written"
    extra = set(e) - managed - CARRY
    if extra:
        return None, f"keys {sorted(extra)} have no form field; the entry is kept exactly as written"
    if container == "requirement":
        if kind == "clearance":
            return ("interference" if e.get("min_clearance_mm") == 0 else "clearance"), None
        if kind == "insertion":
            return "insertion_requirement", None
        return kind, None
    if kind == "clearance":
        return "op_clearance", None
    if kind == "lift_off":
        sv = (doc.get("seats") or {}).get(e.get("seat"))
        if isinstance(sv, dict):
            extra = set(sv) - {"moving", "base", "normal", "basis", "note", "pair"}
            if extra:
                return None, f"seat {e.get('seat')} uses {sorted(extra)} (levels or variation): edit it in the TOML"
            if "direction" in e:
                return None, "a lift-off with an explicit direction is kept exactly as written"
    if kind == "swing":
        hv = (doc.get("hinges") or {}).get(e.get("hinge"))
        if isinstance(hv, dict) and set(hv) - {"moving", "base", "axis_direction", "axis_point_mm", "basis", "note",
                                               "interface"}:
            return None, "the hinge has keys the form does not edit"
    return kind, None


def _face_spec(pt):
    return {"point_mm": list(pt)} if pt is not None else None


def decompile(doc, container, e, proc):
    """An existing entry as a form spec (values as written; faces as their near points)."""
    form, _ = decompile_form(doc, container, e)
    k = e.get("kind")
    spec = {"form": form, "id": e.get("id"), "basis": e.get("basis"), "band_mm": e.get("band_mm"),
            "procedure": proc, "state": e.get("state"), "required": e.get("required", True),
            "parts": {}, "values": {}, "faces": {}, "support": {}, "container": container}
    P = spec["parts"]
    V = spec["values"]
    if form in ("clearance", "interference", "op_clearance"):
        P["parts"] = [{"alias": a} for a in _alias_list(e.get("parts")) or []]
        ag = _alias_list(e.get("against", "*"))
        P["against"] = "*" if ag == "*" else [{"alias": a} for a in ag]
        V["min_clearance_mm"] = e.get("min_clearance_mm")
    elif form == "pcb_mounting":
        P["board"] = [{"alias": a} for a in _alias_list(e.get("board"))]
        P["mounts"] = [{"alias": a} for a in _alias_list(e.get("mounts"))]
        for key in ("hole_diameter_range_mm", "expected_holes", "screw_diameter_mm", "min_radial_clearance_mm",
                    "max_offset_mm", "max_angle_deg", "max_seating_gap_mm", "angle_band_deg", "search_radius_mm",
                    "search_depth_mm", "pair_angle_deg", "seat_annulus_mm", "side"):
            if key in e:
                V[key] = e[key]
    elif form in ("move", "insertion_requirement", "tool_approach", "swing", "lift_off", "slide"):
        if form in ("move", "insertion_requirement"):
            P["moving"] = [{"alias": a} for a in _alias_list(e.get("moving"))]
            for key in ("direction", "axis", "from_mm", "to_mm", "start_mm", "travel_mm", "min_clearance_mm"):
                if key in e:
                    V[key] = e[key]
            if "stop" in e:
                P["stop"] = [{"alias": a} for a in _alias_list(e.get("stop"))]
        else:
            V["min_clearance_mm"] = e.get("min_clearance_mm")
        ob = _alias_list(e.get("obstacles", "*"))
        P["obstacles"] = "*" if ob == "*" else [{"alias": a} for a in ob]
        if "exclude" in e:
            P["exclude"] = [{"alias": a} for a in _alias_list(e.get("exclude")) or []]
        if form == "swing":
            h = (doc.get("hinges") or {}).get(e.get("hinge")) or {}
            spec["support"]["hinge"] = e.get("hinge")
            P["moving"] = [_ref_of(doc, h.get("moving"))]
            P["base"] = [_ref_of(doc, h.get("base"))]
            V.update(from_deg=e.get("from_deg"), to_deg=e.get("to_deg"))
            for key in ("axis_direction", "axis_point_mm"):
                if key in h:
                    V[key] = h[key]
            spec["faces"]["interfaces"] = [{"name": it.get("name"), "kind": it.get("kind"),
                                            "moving": _face_spec(it.get("moving_near_mm")),
                                            "base": _face_spec(it.get("base_near_mm")), "note": it.get("note")}
                                           for it in h.get("interface") or []]
            spec["support"]["hinge_basis"] = h.get("basis")
        elif form == "tool_approach":
            env = (doc.get("envelopes") or {}).get(e.get("tool")) or {}
            ax = (doc.get("datums") or {}).get(e.get("axis")) or {}
            tg = (doc.get("datums") or {}).get(e.get("target")) or {}
            spec["support"].update(tool=e.get("tool"), axis=e.get("axis"), target=e.get("target"))
            V.update(tool_diameter_mm=env.get("diameter_mm"), tool_length_mm=env.get("length_mm"),
                     from_mm=e.get("from_mm"), to_mm=e.get("to_mm"))
            P["screw"] = [{"alias": ax.get("part")}] if ax.get("part") else []
            spec["faces"]["axis"] = {"datum": dict(ax)}
            spec["faces"]["target"] = {"datum": dict(tg)}
            if "stop" in e:
                P["stop"] = [{"alias": a} for a in _alias_list(e.get("stop"))]
        elif form == "lift_off":
            sv = (doc.get("seats") or {}).get(e.get("seat")) or {}
            spec["support"]["seat"] = e.get("seat")
            P["moving"] = [_ref_of(doc, sv.get("moving"))]
            P["base"] = [_ref_of(doc, sv.get("base"))]
            V.update(normal=sv.get("normal"), to_mm=e.get("to_mm"), near_seat_mm=e.get("near_seat_mm"),
                     near_seat_floor_mm=e.get("near_seat_floor_mm"))
            spec["faces"]["pairs"] = [{"name": p.get("name"), "moving": _face_spec(p.get("moving_near_mm")),
                                       "base": _face_spec(p.get("base_near_mm")), "note": p.get("note")}
                                      for p in sv.get("pair") or []]
            spec["support"]["seat_basis"] = sv.get("basis")
        elif form == "slide":
            gv = (doc.get("guides") or {}).get(e.get("guide")) or {}
            spec["support"]["guide"] = e.get("guide")
            P["moving"] = [_ref_of(doc, gv.get("moving"))]
            P["base"] = [_ref_of(doc, gv.get("base"))]
            V.update(direction=e.get("direction"), to_mm=e.get("to_mm"))
            spec["faces"]["pairs"] = [{"name": p.get("name"), "normal": p.get("normal"),
                                       "moving": _face_spec(p.get("moving_near_mm")),
                                       "base": _face_spec(p.get("base_near_mm")), "note": p.get("note")}
                                      for p in gv.get("pair") or []]
            spec["support"]["guide_basis"] = gv.get("basis")
    return spec


def _ref_of(doc, name):
    if name in (doc.get("groups") or {}):
        return {"group": name}
    return {"alias": name}


# ================================================================================================ compile

class Ctx:
    """What compile needs from the outside: the project folder, its input roles, and (for picks) the loaded model."""

    def __init__(self, project_path, doc, model=None):
        self.project_path = project_path
        self.base = os.path.dirname(project_path)
        self.doc = doc
        self.model = model
        self.roles = list((doc.get("inputs") or {}).keys())
        self.slot_role = {i: r for i, r in enumerate(self.roles, 1)}
        self.notes = []
        self.anchors = []       # [{"where", "solid", "face_index", "point_mm", "clearance_to_edges_mm"}]

    def need_model(self, what):
        if self.model is None:
            raise AuthoringError(f"{what}: load the project's STEP inputs first (picks are bound to the loaded "
                                 "geometry)", "model_required")
        check_model_matches(self.project_path, self.doc, self.model)
        return self.model


def check_model_matches(project_path, doc, model):
    """The loaded model must be the project's inputs, in [inputs] order (slots are positions)."""
    base = os.path.dirname(project_path)
    files = [_resolve_input(base, p) for p in (doc.get("inputs") or {}).values()]
    mfiles = model.info["files"] if model.info else []
    if len(files) != len(mfiles):
        raise AuthoringError(f"the loaded model has {len(mfiles)} file(s); the project declares {len(files)} input(s)",
                             "model_mismatch")
    for f, mf in zip(files, mfiles):
        if not os.path.isfile(f):
            raise AuthoringError(f"input file not found: {f}", "input_missing")
        if _sha_file(f) != mf["sha256"]:
            raise AuthoringError(f"the loaded model is not the project's input {os.path.basename(f)} (SHA-256 "
                                 "differs); open the project's own STEP files to pick geometry", "model_mismatch")


def _num(v, what, *, lo=None, lo_incl=True, kind="length", required=True):
    if v is None or v == "":
        if required:
            raise AuthoringError(f"{what} is required", "missing_value", what)
        return None
    if isinstance(v, str):
        try:
            v, _ = convert(kind, v)
        except UnitError as e:
            raise AuthoringError(f"{what}: {e}", "bad_value", what)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise AuthoringError(f"{what} must be a number", "bad_value", what)
    if lo is not None and (v < lo or (v == lo and not lo_incl)):
        raise AuthoringError(f"{what} must be {'>=' if lo_incl else '>'} {lo}", "bad_value", what)
    if kind == "count":
        return int(v)
    return float(v)


def _vec(v, what):
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        raise AuthoringError(f"{what} must be three numbers", "bad_value", what)
    u = [float(_num(x, what, kind="number")) for x in v]
    n = math.sqrt(sum(x * x for x in u))
    if n < 1e-12:
        raise AuthoringError(f"{what} must not be zero", "bad_value", what)
    return [_clean(x / n) for x in u]


def _clean(x, k=12):
    """Round to 1e-12 and snap to exact 0 / +-1 inside 1e-12 (directions and normals)."""
    r = round(float(x), k) + 0.0
    for t in (0.0, 1.0, -1.0):
        if abs(r - t) <= 10 ** -k:
            return t
    return r


def _pt(v, k=6):
    return [round(float(x), k) + 0.0 for x in v]


def _alias_for(ctx, ref, role, *, groups_ok=False):
    """A PartRef -> an alias name in [parts] (created from the checker selector when the pick is new)."""
    doc = ctx.doc
    parts = doc.setdefault("parts", {})
    if not isinstance(ref, dict):
        raise AuthoringError(f"{role}: a part reference is required", "bad_part", role)
    if "group" in ref:
        g = ref["group"]
        if g not in (doc.get("groups") or {}):
            raise AuthoringError(f"{role}: no group {g!r}", "bad_part", role)
        if not groups_ok:
            raise AuthoringError(f"{role}: a rigid group is not accepted here (the checker's rule)", "group_unsupported",
                                 role)
        return g
    if "alias" in ref:
        a = ref["alias"]
        if a not in parts and a not in (doc.get("groups") or {}):
            raise AuthoringError(f"{role}: no part alias {a!r}", "bad_part", role)
        if a in (doc.get("groups") or {}) and not groups_ok:
            raise AuthoringError(f"{role}: a rigid group is not accepted here (the checker's rule)", "group_unsupported",
                                 role)
        return a
    if "solid" in ref or "node" in ref:
        model = ctx.need_model(role)
        if "solid" in ref:
            meta = next((s for s in model.info["solids"] if s["key"] == ref["solid"]), None)
            if meta is None:
                raise AuthoringError(f"{role}: unknown solid {ref['solid']}", "bad_part", role)
            slot, node_path, label = meta["slot"], meta["node_path"], meta["label"]
        else:
            slot, node_path = int(ref.get("slot") or 1), ref["node"]
            label = node_path.rsplit("/", 1)[-1]
        role_name = ctx.slot_role.get(slot)
        if role_name is None:
            raise AuthoringError(f"{role}: the pick is in file slot {slot}, which is not a project input",
                                 "bad_part", role)
        for a, pd in parts.items():
            if isinstance(pd, dict) and pd.get("input") == role_name and _alias_list(pd.get("select")) == [node_path]:
                return a
        # review12 D5: keep the occurrence index (cable_clip[2] -> cable_clip_2), so two occurrences of one part are
        # never shown as two identical names; a single unindexed occurrence keeps its plain name
        taken = set(parts) | set(doc.get("groups") or {})
        leaf = node_path.split("/")[-1] or label
        a = slug(re.sub(r"\[(\d+)\]", r"_\1", leaf) or "part")
        if a in taken:                                    # e.g. frame/bracket next to bracket: frame_bracket
            a = slug(re.sub(r"\[(\d+)\]", r"_\1", node_path.replace("/", "_")) or "part")
        a = unique(a, taken)
        parts[a] = {"input": role_name, "select": node_path}
        ctx.notes.append(f"new part alias {a!r} = {role_name}:{node_path!r}")
        return a
    raise AuthoringError(f"{role}: a part reference needs alias, group, solid or node", "bad_part", role)


def _aliases(ctx, refs, role, *, star=False, groups_ok=False, one=False, required=True):
    if refs == "*" or refs is None and star:
        if not star:
            raise AuthoringError(f"{role}: choose the parts", "bad_part", role)
        return "*"
    if not refs:
        if required:
            raise AuthoringError(f"{role}: pick at least one part", "missing_value", role)
        return []
    out = []
    for r in refs:
        a = _alias_for(ctx, r, role, groups_ok=groups_ok)
        if a not in out:
            out.append(a)
    if one and len(out) != 1:
        raise AuthoringError(f"{role}: exactly one part" + (" or group" if groups_ok else ""), "bad_part", role)
    return out


def _set(e, k, v):
    if v is None:
        e.pop(k, None)
    else:
        e[k] = v


def _common(spec, e, container):
    rid = spec.get("id")
    if not isinstance(rid, str) or not NAME_RE.match(rid):
        raise AuthoringError("id must be lower case letters, digits and _ (starting with a letter)", "bad_id", "id")
    e["id"] = rid
    basis = spec.get("basis")
    if basis is not None and (not isinstance(basis, str) or not basis.strip()):
        basis = None
    _set(e, "basis", basis.strip() if basis else None)
    band = spec.get("band_mm")
    _set(e, "band_mm", _num(band, "band_mm", lo=0.0, lo_incl=False) if band not in (None, "") else None)
    if container == "operation":
        req = spec.get("required", True)
        _set(e, "required", None if req is True else bool(req))


def compile_spec(doc, spec, ctx, *, replace=None):
    """Apply a form spec to `doc` (a deep copy is modified and returned). `replace` = the ref being edited."""
    doc = copy.deepcopy(doc)
    ctx.doc = doc
    form = spec.get("form")
    if form not in FORMS:
        raise AuthoringError(f"unknown form {form!r}", "bad_form", "form")
    container = "requirement" if form in ("clearance", "interference", "pcb_mounting",
                                          "insertion_requirement") else "operation"
    old = None
    if replace:
        old = _find(doc, replace)
        if old is None:
            raise AuthoringError(f"{replace} is not in the project any more (reload it)", "stale_ref")
    e = copy.deepcopy(old[0]) if old else {}
    orig_support = {t: copy.deepcopy(doc.get(t) or {}) for t in ("hinges", "seats", "guides", "envelopes", "datums")}
    _common(spec, e, container)
    P = spec.get("parts") or {}
    V = spec.get("values") or {}
    F = spec.get("faces") or {}
    S = spec.get("support") or {}

    if form in ("clearance", "interference", "op_clearance"):
        e["kind"] = "clearance"
        e["parts"] = _aliases(ctx, P.get("parts"), "parts")
        e["against"] = _aliases(ctx, P.get("against", "*"), "against", star=True)
        if e["against"] == "*" and container == "requirement":
            pass
        if form == "interference":
            e["min_clearance_mm"] = 0.0
        else:
            e["min_clearance_mm"] = _num(V.get("min_clearance_mm"), "min_clearance_mm", lo=0.0)
    elif form == "pcb_mounting":
        e["kind"] = "pcb_mounting"
        e["board"] = _aliases(ctx, P.get("board"), "board")
        e["mounts"] = _aliases(ctx, P.get("mounts"), "mounts")
        rng = V.get("hole_diameter_range_mm")
        if not isinstance(rng, (list, tuple)) or len(rng) != 2:
            raise AuthoringError("hole_diameter_range_mm: give [min, max]", "missing_value", "hole_diameter_range_mm")
        lo, hi = _num(rng[0], "hole diameter min", lo=0.0, lo_incl=False), _num(rng[1], "hole diameter max")
        if hi < lo:
            raise AuthoringError("hole diameter max is below min", "bad_value", "hole_diameter_range_mm")
        e["hole_diameter_range_mm"] = [lo, hi]
        e["screw_diameter_mm"] = _num(V.get("screw_diameter_mm"), "screw_diameter_mm", lo=0.0, lo_incl=False)
        e["min_radial_clearance_mm"] = _num(V.get("min_radial_clearance_mm"), "min_radial_clearance_mm")
        e["max_offset_mm"] = _num(V.get("max_offset_mm"), "max_offset_mm", lo=0.0)
        e["max_angle_deg"] = _num(V.get("max_angle_deg"), "max_angle_deg", lo=0.0, kind="angle")
        e["max_seating_gap_mm"] = _num(V.get("max_seating_gap_mm"), "max_seating_gap_mm", lo=0.0)
        eh = V.get("expected_holes")
        _set(e, "expected_holes", _num(eh, "expected_holes", lo=0, kind="count") if eh not in (None, "") else None)
        if V.get("side") not in (None, ""):
            e["side"] = _vec(V["side"], "side")
    elif form == "insertion_requirement":
        e["kind"] = "insertion"
        e["moving"] = _aliases(ctx, P.get("moving"), "moving", one=True)
        e["direction"] = _vec(V.get("direction"), "direction")
        e["start_mm"] = _num(V.get("start_mm", 0.0), "start_mm")
        e["travel_mm"] = _num(V.get("travel_mm"), "travel_mm", lo=0.0, lo_incl=False)
        e["min_clearance_mm"] = _num(V.get("min_clearance_mm"), "min_clearance_mm", lo=0.0)
        _obstacles(ctx, e, P, groups_ok=False)
        if P.get("stop"):
            e["stop"] = _aliases(ctx, P.get("stop"), "stop", one=True)
        else:
            e.pop("stop", None)
    elif form == "move":
        e["kind"] = "move"
        _state(ctx, e, spec)
        e["moving"] = _aliases(ctx, P.get("moving"), "moving", one=True, groups_ok=True)[0]
        if V.get("direction") not in (None, ""):
            e["direction"] = _vec(V["direction"], "direction")
            e.pop("axis", None)
        elif V.get("axis"):
            if V["axis"] not in (doc.get("datums") or {}):
                raise AuthoringError(f"axis datum {V['axis']!r} is not declared", "bad_value", "axis")
            e["axis"] = V["axis"]
            e.pop("direction", None)
        else:
            raise AuthoringError("direction is required (pick a face, an axis, or enter it)", "missing_value",
                                 "direction")
        e["from_mm"] = _num(V.get("from_mm"), "from_mm")
        e["to_mm"] = _num(V.get("to_mm"), "to_mm")
        if e["to_mm"] <= e["from_mm"]:
            raise AuthoringError("to_mm must be greater than from_mm (positions along the direction)", "bad_value",
                                 "to_mm")
        e["min_clearance_mm"] = _num(V.get("min_clearance_mm"), "min_clearance_mm", lo=0.0)
        _obstacles(ctx, e, P, groups_ok=True)
        if P.get("stop"):
            e["stop"] = _aliases(ctx, P.get("stop"), "stop", one=True)[0]
        else:
            e.pop("stop", None)
    elif form == "swing":
        e["kind"] = "swing"
        _state(ctx, e, spec)
        hname = _support_name(doc, "hinges", S.get("hinge"), e["id"] + "_hinge", old, "hinge")
        e["hinge"] = hname
        h = copy.deepcopy((doc.get("hinges") or {}).get(hname) or {})
        h["moving"] = _aliases(ctx, P.get("moving"), "moving", one=True, groups_ok=True)[0]
        h["base"] = _aliases(ctx, P.get("base"), "base", one=True, groups_ok=True)[0]
        for key in ("axis_direction", "axis_point_mm"):
            if V.get(key) not in (None, ""):
                h[key] = _vec(V[key], key) if key == "axis_direction" else _pt([_num(x, key) for x in V[key]])
            else:
                h.pop(key, None)
        if S.get("hinge_basis"):
            h["basis"] = S["hinge_basis"]
        ifs = F.get("interfaces") or []
        if not ifs:
            raise AuthoringError("pick at least one hinge interface (the bore and the pin it turns on), or declare "
                                 "the axis and confirm there is no bearing contact", "missing_value", "interfaces")
        rows = []
        names = set()
        for i, it in enumerate(ifs):
            nm = it.get("name") or f"interface_{i + 1}"
            if not NAME_RE.match(nm) or nm in names:
                raise AuthoringError(f"interface name {nm!r} must be unique, lower case letters, digits and _",
                                     "bad_value", "interfaces")
            names.add(nm)
            kind = it.get("kind")
            if kind not in ("cylinder", "plane"):
                raise AuthoringError(f"interface {nm}: kind must be cylinder or plane", "bad_value", "interfaces")
            mp, bp = _pair_points(ctx, it.get("moving"), it.get("base"), f"interface {nm}")
            row = {"name": nm, "kind": kind, "moving_near_mm": mp, "base_near_mm": bp}
            if it.get("note"):
                row["note"] = it["note"]
            rows.append(row)
        h["interface"] = rows
        if "axis_direction" not in h or "axis_point_mm" not in h:
            ax = _axis_from_interfaces(ctx, ifs, V.get("axis_flip"))
            if ax is None:
                raise AuthoringError("the hinge axis is needed: pick a cylinder interface (its axis is measured) or "
                                     "enter axis_direction and axis_point_mm", "missing_value", "axis_direction")
            h["axis_direction"], h["axis_point_mm"] = ax
            ctx.notes.append(f"hinge axis from the picked cylinder: direction {ax[0]}, point {ax[1]} (positive angles "
                             "turn by the right-hand rule about this direction)")
        doc.setdefault("hinges", {})[hname] = h
        e["from_deg"] = _num(V.get("from_deg"), "from_deg", kind="angle")
        e["to_deg"] = _num(V.get("to_deg"), "to_deg", kind="angle")
        if e["to_deg"] == e["from_deg"]:
            raise AuthoringError("to_deg must differ from from_deg", "bad_value", "to_deg")
        e["min_clearance_mm"] = _num(V.get("min_clearance_mm"), "min_clearance_mm", lo=0.0)
        _obstacles(ctx, e, P, groups_ok=True)
    elif form == "tool_approach":
        e["kind"] = "tool_approach"
        _state(ctx, e, spec)
        screw = _aliases(ctx, P.get("screw"), "screw", one=True)[0]
        tname = _support_name(doc, "envelopes", S.get("tool"), e["id"] + "_tool", old, "tool")
        aname = _support_name(doc, "datums", S.get("axis"), e["id"] + "_axis", old, "axis")
        gname = _support_name(doc, "datums", S.get("target"), e["id"] + "_target", old, "target")
        env = copy.deepcopy((doc.get("envelopes") or {}).get(tname) or {})
        env["kind"] = "cylinder"
        env["diameter_mm"] = _num(V.get("tool_diameter_mm"), "tool_diameter_mm", lo=0.0, lo_incl=False)
        env["length_mm"] = _num(V.get("tool_length_mm"), "tool_length_mm", lo=0.0, lo_incl=False)
        if S.get("tool_basis"):
            env["basis"] = S["tool_basis"]
        doc.setdefault("envelopes", {})[tname] = env
        ax_d, tg_d = _tool_datums(ctx, screw, F, (doc.get("datums") or {}).get(aname),
                                  (doc.get("datums") or {}).get(gname))
        doc.setdefault("datums", {})[aname] = ax_d
        doc["datums"][gname] = tg_d
        e.update(tool=tname, axis=aname, target=gname)
        e["from_mm"] = _num(V.get("from_mm"), "from_mm")
        e["to_mm"] = _num(V.get("to_mm"), "to_mm")
        if e["to_mm"] <= e["from_mm"]:
            raise AuthoringError("to_mm must be greater than from_mm (tool tip positions along the axis; 0 is the "
                                 "target face)", "bad_value", "to_mm")
        e["min_clearance_mm"] = _num(V.get("min_clearance_mm"), "min_clearance_mm", lo=0.0)
        _obstacles(ctx, e, P, groups_ok=True)
        if P.get("stop"):
            e["stop"] = _aliases(ctx, P.get("stop"), "stop", one=True)[0]
        else:
            e.pop("stop", None)
    elif form == "lift_off":
        e["kind"] = "lift_off"
        _state(ctx, e, spec)
        sname = _support_name(doc, "seats", S.get("seat"), e["id"] + "_seat", old, "seat")
        e["seat"] = sname
        sv = copy.deepcopy((doc.get("seats") or {}).get(sname) or {})
        sv["moving"] = _aliases(ctx, P.get("moving"), "moving", one=True, groups_ok=True)[0]
        sv["base"] = _aliases(ctx, P.get("base"), "base", one=True, groups_ok=True)[0]
        sv["normal"] = _vec(V.get("normal"), "normal")
        if S.get("seat_basis"):
            sv["basis"] = S["seat_basis"]
        pairs = F.get("pairs") or []
        if not pairs:
            raise AuthoringError("pick at least one seat pair (a moving face resting on a base face)",
                                 "missing_value", "pairs")
        rows, names = [], set()
        for i, p in enumerate(pairs):
            nm = p.get("name") or f"pair_{i + 1}"
            if not NAME_RE.match(nm) or nm in names:
                raise AuthoringError(f"pair name {nm!r} must be unique, lower case letters, digits and _",
                                     "bad_value", "pairs")
            names.add(nm)
            mp, bp = _pair_points(ctx, p.get("moving"), p.get("base"), f"seat pair {nm}", same_point=True)
            row = {"name": nm, "moving_near_mm": mp, "base_near_mm": bp}
            if p.get("note"):
                row["note"] = p["note"]
            rows.append(row)
        sv["pair"] = rows
        doc.setdefault("seats", {})[sname] = sv
        e["to_mm"] = _num(V.get("to_mm"), "to_mm", lo=0.0, lo_incl=False)
        e["near_seat_mm"] = _num(V.get("near_seat_mm"), "near_seat_mm", lo=0.0, lo_incl=False)
        e["near_seat_floor_mm"] = _num(V.get("near_seat_floor_mm"), "near_seat_floor_mm", lo=0.0, lo_incl=False)
        e["min_clearance_mm"] = _num(V.get("min_clearance_mm"), "min_clearance_mm", lo=0.0)
        _obstacles(ctx, e, P, groups_ok=True)
    elif form == "slide":
        e["kind"] = "slide"
        _state(ctx, e, spec)
        gname = _support_name(doc, "guides", S.get("guide"), e["id"] + "_guide", old, "guide")
        e["guide"] = gname
        gv = copy.deepcopy((doc.get("guides") or {}).get(gname) or {})
        gv["moving"] = _aliases(ctx, P.get("moving"), "moving", one=True, groups_ok=True)[0]
        gv["base"] = _aliases(ctx, P.get("base"), "base", one=True, groups_ok=True)[0]
        if S.get("guide_basis"):
            gv["basis"] = S["guide_basis"]
        pairs = F.get("pairs") or []
        if not pairs:
            raise AuthoringError("pick at least one guide pair (a moving face sliding on a base face)",
                                 "missing_value", "pairs")
        rows, names = [], set()
        for i, p in enumerate(pairs):
            nm = p.get("name") or f"guide_{i + 1}"
            if not NAME_RE.match(nm) or nm in names:
                raise AuthoringError(f"pair name {nm!r} must be unique, lower case letters, digits and _",
                                     "bad_value", "pairs")
            names.add(nm)
            mp, bp = _pair_points(ctx, p.get("moving"), p.get("base"), f"guide pair {nm}", same_point=True)
            row = {"name": nm, "moving_near_mm": mp, "base_near_mm": bp}
            if p.get("normal") is not None:
                row["normal"] = _vec(p["normal"], f"guide pair {nm} normal")
            elif isinstance(p.get("base"), dict) and "face_index" in p["base"]:
                row["normal"] = _face_normal(ctx, p["base"])
            if p.get("note"):
                row["note"] = p["note"]
            rows.append(row)
        gv["pair"] = rows
        doc.setdefault("guides", {})[gname] = gv
        e["direction"] = _vec(V.get("direction"), "direction")
        e["to_mm"] = _num(V.get("to_mm"), "to_mm", lo=0.0, lo_incl=False)
        e["min_clearance_mm"] = _num(V.get("min_clearance_mm"), "min_clearance_mm", lo=0.0)
        _obstacles(ctx, e, P, groups_ok=True)

    # the clearance + band rule the checker states (min + band must exceed 1e-4)
    if (e.get("min_clearance_mm") or 0.0) + (e.get("band_mm") or 0.005) <= 1e-4:
        raise AuthoringError("min_clearance_mm + band_mm must exceed the contact tolerance 1e-4 mm", "bad_value",
                             "band_mm")
    if old is not None:
        _keep_equal(e, old[0])
    _place(doc, container, e, spec, old)
    for table, before in (orig_support or {}).items():
        for name, tv in before.items():
            cur = (doc.get(table) or {}).get(name)
            if isinstance(cur, dict):
                _keep_equal(cur, tv)
    return doc


DIRECTION_KEYS = {"direction", "normal", "axis_direction", "side"}


def _num_equal(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return float(a) == float(b)
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return all(_num_equal(x, y) for x, y in zip(a, b))
    return a == b


def _unit(v):
    n = math.sqrt(sum(float(x) * float(x) for x in v))
    return [float(x) / n for x in v] if n else None


def _keep_equal(new, old):
    """Where the edit leaves a value numerically unchanged, keep the text as the user wrote it (0 vs 0.0, an
    unnormalized direction the checker normalizes itself)."""
    for k, v in list(new.items()):
        if k not in old:
            continue
        ov = old[k]
        if _num_equal(v, ov):
            new[k] = ov
        elif k in DIRECTION_KEYS and isinstance(v, list) and isinstance(ov, list) and len(v) == len(ov) == 3 and \
                all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v + ov):
            uv, uo = _unit(v), _unit(ov)
            if uv and uo and max(abs(uv[i] - uo[i]) for i in range(3)) <= 1e-12:
                new[k] = ov
        elif isinstance(v, list) and isinstance(ov, list) and len(v) == len(ov):
            for i, (a, b) in enumerate(zip(v, ov)):
                if isinstance(a, dict) and isinstance(b, dict):
                    _keep_equal(a, b)
        elif isinstance(v, dict) and isinstance(ov, dict):
            _keep_equal(v, ov)


def _obstacles(ctx, e, P, *, groups_ok):
    ob = P.get("obstacles", "*")
    if ob in (None, "*") or ob == ["*"]:
        if e.get("obstacles") != "*":   # the checker's default, "*": every other present solid (kept if written)
            e.pop("obstacles", None)
    else:
        e["obstacles"] = _aliases(ctx, ob, "obstacles", groups_ok=groups_ok)
    ex = P.get("exclude")
    if ex:
        e["exclude"] = _aliases(ctx, ex, "exclude", groups_ok=groups_ok)
    else:
        e.pop("exclude", None)


def _state(ctx, e, spec):
    doc = ctx.doc
    sid = spec.get("state") or DEFAULT_STATE
    states = doc.setdefault("state", [])
    if not any(isinstance(s, dict) and s.get("id") == sid for s in states):
        if sid != DEFAULT_STATE:
            raise AuthoringError(f"state {sid!r} is not declared", "bad_value", "state")
        states.insert(0, {"id": DEFAULT_STATE, "present": "*",
                          "basis": "every part at its CAD pose (created by the Workbench)"})
        ctx.notes.append("new state 'assembled': every part present at its CAD pose")
    e["state"] = sid


def _support_name(doc, table, given, default, old, role):
    """The supporting table's name: the one given, the one the edited entry used, or a new unique one."""
    taken = set(doc.get(table) or {})
    if given:
        if not NAME_RE.match(given):
            raise AuthoringError(f"{role} name {given!r} must be lower case letters, digits and _", "bad_value", role)
        return given
    if old is not None:
        prev = old[0].get({"hinges": "hinge", "seats": "seat", "guides": "guide", "envelopes": "tool"}.get(table, role))
        if prev:
            return prev
    return unique(default, taken)


def _find(doc, ref):
    """ref -> (entry, container list, index, procedure dict|None)."""
    if not isinstance(ref, str) or ":" not in ref:
        return None
    typ, rest = ref.split(":", 1)
    if typ == "requirement":
        for i, r in enumerate(doc.get("requirement") or []):
            if isinstance(r, dict) and r.get("id") == rest:
                return r, doc["requirement"], i, None
    elif typ == "operation":
        pid, _, oid = rest.partition("/")
        for pr in doc.get("procedure") or []:
            if isinstance(pr, dict) and pr.get("id") == pid:
                for i, op in enumerate(pr.get("operation") or []):
                    if isinstance(op, dict) and op.get("id") == oid:
                        return op, pr["operation"], i, pr
    return None


def _place(doc, container, e, spec, old):
    if container == "requirement":
        reqs = doc.setdefault("requirement", [])
        taken = {r.get("id") for r in reqs if isinstance(r, dict)} | {t.get("id") for t in doc.get("tolerance") or []}
        if old is not None:
            taken.discard(old[0].get("id"))
            if e["id"] in taken:
                raise AuthoringError(f"id {e['id']!r} is used already", "duplicate_id", "id")
            old[1][old[2]] = _ordered(e, old[0])
        else:
            if e["id"] in taken:
                raise AuthoringError(f"id {e['id']!r} is used already", "duplicate_id", "id")
            reqs.append(_ordered(e, None))
        return
    pid = spec.get("procedure") or (old[3].get("id") if old else DEFAULT_PROCEDURE)
    if not NAME_RE.match(pid):
        raise AuthoringError("procedure id must be lower case letters, digits and _", "bad_id", "procedure")
    procs = doc.setdefault("procedure", [])
    target = next((p for p in procs if isinstance(p, dict) and p.get("id") == pid), None)
    if old is not None and old[3].get("id") != pid:
        del old[1][old[2]]          # moved to another procedure
        old = None
    if target is None:
        target = {"id": pid, "basis": "checks authored in the Workbench", "operation": []}
        procs.append(target)
    ops = target.setdefault("operation", [])
    taken = {o.get("id") for o in ops if isinstance(o, dict)}
    if old is not None:
        taken.discard(old[0].get("id"))
        if e["id"] in taken:
            raise AuthoringError(f"operation id {e['id']!r} is used already in procedure {pid}", "duplicate_id", "id")
        old[1][old[2]] = _ordered(e, old[0])
    else:
        if e["id"] in taken:
            raise AuthoringError(f"operation id {e['id']!r} is used already in procedure {pid}", "duplicate_id", "id")
        ops.append(_ordered(e, None))


KEY_ORDER = ("id", "state", "kind", "required", "parts", "against", "moving", "plug", "receptacle", "board", "mounts",
             "tool", "axis", "target", "hinge", "seat", "guide", "direction", "from_mm", "to_mm", "from_deg", "to_deg",
             "start_mm", "travel_mm", "near_seat_mm", "near_seat_floor_mm", "hole_diameter_range_mm", "expected_holes",
             "screw_diameter_mm", "min_radial_clearance_mm", "max_offset_mm", "max_angle_deg", "max_seating_gap_mm",
             "min_clearance_mm", "band_mm", "obstacles", "exclude", "stop", "basis", "note")


def _ordered(e, old):
    """Keep the edited entry's original key order; new keys follow in a readable order."""
    out = {}
    if old is not None:
        for k in old:
            if k in e:
                out[k] = e[k]
    for k in KEY_ORDER:
        if k in e and k not in out:
            out[k] = e[k]
    for k in e:
        if k not in out:
            out[k] = e[k]
    return out


# ================================================================================================ delete, duplicate

def set_input(project_path, doc, role, src, *, commit=False):
    """Adopt a STEP revision as the project's input `role`: the file is copied into <project>/inputs/ (never
    modified) and [inputs] points at the copy. This changes the inputs, not any requirement: comparisons against the
    earlier results keep their meaning. The DFMA sidecar's [cad] inputs that named the old file follow (with commit)."""
    doc = copy.deepcopy(doc)
    ins = doc.get("inputs") or {}
    if role not in ins:
        raise AuthoringError(f"no input role {role!r}", "bad_value", "role")
    src_p = Path(os.path.expanduser(str(src or ""))).resolve()
    if not src_p.is_file() or src_p.suffix.lower() not in (".step", ".stp"):
        raise AuthoringError(f"not a STEP file: {src_p}", "bad_input", "path")
    folder = Path(project_path).parent
    old_abs = _resolve_input(str(folder), ins[role])
    dest = _copy_into(folder, src_p)
    if commit:
        dest.parent.mkdir(exist_ok=True)
        if not dest.exists():
            shutil.copy2(src_p, dest)
    ins[role] = os.path.relpath(dest, folder)
    doc["inputs"] = ins
    if commit:
        side = Path(project_path).with_name(Path(project_path).stem + ".dfma.toml")
        if side.exists():
            sd = tomllib.loads(side.read_text())
            cad = sd.get("cad") or {}
            changed = False
            new_ins = []
            for p in cad.get("inputs") or []:
                q = _resolve_input(str(side.parent), p)
                if os.path.normpath(q) == os.path.normpath(old_abs):
                    new_ins.append(os.path.relpath(dest, side.parent))
                    changed = True
                else:
                    new_ins.append(p)
            if changed:
                sd["cad"]["inputs"] = new_ins
                text, _ = tomldoc.render(side.read_text(), sd)
                save_history(str(side))
                _write_atomic(str(side), text)
    return doc, (f"input {role} now {os.path.relpath(dest, folder)} (copied from {src_p}); requirements unchanged"
                 + ("; the DFMA file's [cad] inputs follow" if commit else ""))


def group_users(doc, name):
    """Every check or table that names `name` (a rigid group) anywhere in a part list (phase13/SPEC.md A1)."""
    hits = []

    def names(v):
        return [v] if isinstance(v, str) else (list(v) if isinstance(v, list) else [])

    keys = ("parts", "against", "moving", "obstacles", "exclude", "base", "stop", "mounts", "board", "plug",
            "receptacle", "remove", "add", "present")
    for r in doc.get("requirement") or []:
        if isinstance(r, dict) and any(name in names(r.get(k)) for k in keys):
            hits.append(f"requirement:{r.get('id')}")
    for _pi, _oi, pr, op in _ops(doc):
        if any(name in names(op.get(k)) for k in keys):
            hits.append(f"operation:{pr.get('id')}/{op.get('id')}")
    for st in doc.get("state") or []:
        if isinstance(st, dict) and any(name in names(st.get(k)) for k in keys):
            hits.append(f"state:{st.get('id')}")
    for t in ("hinges", "seats", "guides"):
        for tn, tv in (doc.get(t) or {}).items():
            if isinstance(tv, dict) and any(name in names(tv.get(k)) for k in ("moving", "base")):
                hits.append(f"{t}.{tn}")
    return hits


def put_group(doc, ctx, action):
    """Create or edit [groups.NAME] (phase13/SPEC.md A1). Members are part aliases with the checker's selectors (I5);
    the checker's own load_project decides whether the group is acceptable (>= 2 distinct, one input role)."""
    doc = copy.deepcopy(doc)
    ctx.doc = doc
    name = action.get("name")
    replace = action.get("replace")
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise AuthoringError("a group name is lower-case letters, digits and _ (starting with a letter)", "bad_name",
                             "name")
    groups = doc.setdefault("groups", {})
    if replace and replace != name:
        raise AuthoringError("a group is not renamed (its users name it); create a new group instead",
                             "rename_refused", "name")
    if name in (doc.get("parts") or {}):
        raise AuthoringError(f"{name!r} is already a part alias; a group needs its own name", "duplicate_id", "name")
    if name in groups and not replace:
        raise AuthoringError(f"a group {name!r} already exists", "duplicate_id", "name")
    refs = action.get("members") or []
    if not isinstance(refs, list):
        raise AuthoringError("members: a list of parts", "bad_part", "members")
    members = []
    for r in refs:
        a = _alias_for(ctx, r, "members", groups_ok=False)
        if a not in members:
            members.append(a)
    if len(members) < 2:
        raise AuthoringError("a rigid group needs at least two distinct parts", "too_few_members", "members")
    g = copy.deepcopy(groups.get(name) or {})
    g["members"] = members
    basis = action.get("basis")
    if isinstance(basis, str) and basis.strip():
        g["basis"] = basis.strip()
    elif "basis" in g and basis is not None:
        g.pop("basis")
    groups[name] = {k: g[k] for k in ("members", "basis", "note") if k in g}
    return doc


def delete_group(doc, name):
    if name not in (doc.get("groups") or {}):
        raise AuthoringError(f"no group {name!r}", "stale_ref", "name")
    users = group_users(doc, name)
    if users:
        raise AuthoringError(f"the group {name!r} is used by {', '.join(users)}; edit or delete those first",
                             "group_in_use", "name", detail=users)
    doc = copy.deepcopy(doc)
    del doc["groups"][name]
    if not doc["groups"]:
        del doc["groups"]
    return doc


def delete_check(doc, ref):
    """Remove a check. Supporting tables (hinge, seat, guide, tool envelope, datums) that no other check uses go with
    it; each removal is listed. Part aliases and states stay."""
    doc = copy.deepcopy(doc)
    hit = _find(doc, ref)
    if hit is None:
        raise AuthoringError(f"{ref} is not in the project", "stale_ref")
    users, reverse = uses_of(doc)
    removed = []
    e, lst, i, pr = hit
    del lst[i]
    for role, name in (users.get(ref) or {}).items():
        table = {"hinge": "hinges", "seat": "seats", "guide": "guides", "tool": "envelopes", "axis": "datums",
                 "target": "datums"}[role]
        others = [x for x in reverse.get((table, name), []) if x != ref]
        if not others and name in (doc.get(table) or {}):
            del doc[table][name]
            removed.append(f"[{table}.{name}] (no other check uses it)")
            if not doc[table]:
                del doc[table]
    if pr is not None and not pr.get("operation"):
        doc["procedure"] = [p for p in doc["procedure"] if p is not pr]
        removed.append(f"procedure {pr.get('id')} (it has no operation left)")
        if not doc["procedure"]:
            del doc["procedure"]
    if "requirement" in doc and not doc["requirement"]:
        del doc["requirement"]
    return doc, removed


def duplicate_check(doc, ref, new_id=None):
    """Copy a check under a new id. Supporting tables are copied too, so the copy can be edited independently."""
    doc = copy.deepcopy(doc)
    hit = _find(doc, ref)
    if hit is None:
        raise AuthoringError(f"{ref} is not in the project", "stale_ref")
    e, lst, i, pr = hit
    taken = {x.get("id") for x in lst if isinstance(x, dict)}
    nid = new_id or unique(f"{e.get('id')}_copy", taken)
    if not NAME_RE.match(nid) or nid in taken:
        raise AuthoringError(f"id {nid!r} is not available", "duplicate_id", "id")
    c = copy.deepcopy(e)
    c["id"] = nid
    for key, table in (("hinge", "hinges"), ("seat", "seats"), ("guide", "guides"), ("tool", "envelopes"),
                       ("axis", "datums"), ("target", "datums")):
        name = c.get(key)
        if isinstance(name, str) and name in (doc.get(table) or {}) and not (key == "axis" and c.get("kind") == "move"):
            nn = unique(f"{name}_{nid}", set(doc[table]))
            doc[table][nn] = copy.deepcopy(doc[table][name])
            c[key] = nn
    lst.insert(i + 1, c)
    return doc, nid


# ================================================================================================ face anchors

def _occ():
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_IN, TopAbs_ON, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS_Compound
    from OCP.BRep import BRep_Builder
    from OCP.gp import gp_Pnt, gp_Pnt2d
    return locals()


def _edges_compound(face, O):
    comp = O["TopoDS_Compound"]()
    b = O["BRep_Builder"]()
    b.MakeCompound(comp)
    ex = O["TopExp_Explorer"](face, O["TopAbs_EDGE"])
    n = 0
    while ex.More():
        b.Add(comp, ex.Current())
        n += 1
        ex.Next()
    return comp if n else None


def _dist_pt_shape(p, shape, O):
    v = O["BRepBuilderAPI_MakeVertex"](O["gp_Pnt"](*p)).Vertex()
    d = O["BRepExtrema_DistShapeShape"](v, shape)
    if not d.IsDone() or d.NbSolution() == 0:
        return None
    return d.Value()


def _inside(face, u, v, O, tol=1e-7):
    c = O["BRepClass_FaceClassifier"](face, O["gp_Pnt2d"](u, v), tol)
    return c.State() == O["TopAbs_IN"]


def _uv_on(face, p, O):
    surf = O["BRep_Tool"].Surface_s(face)
    proj = O["GeomAPI_ProjectPointOnSurf"](O["gp_Pnt"](*p), surf)
    if proj.NbPoints() == 0:
        return None
    u, v = proj.LowerDistanceParameters()
    return u, v, proj.LowerDistance()


def face_anchor(face, partner=None, *, grid=11):
    """A point well inside `face` (exact surface point; maximal distance to the face's edges on a UV grid with one
    refinement). With `partner`, the point must also project inside the partner face, and the score is the smaller of
    the two edge distances. Returns (point, partner_point or None, score_mm). Raises AuthoringError when no interior
    point exists (e.g. the faces do not overlap)."""
    O = _occ()
    ad = O["BRepAdaptor_Surface"](face)
    umin, umax, vmin, vmax = O["BRepTools"].UVBounds_s(face)
    ea = _edges_compound(face, O)
    eb = _edges_compound(partner, O) if partner is not None else None
    best = None

    def score(u, v):
        if not _inside(face, u, v, O):
            return None
        p = ad.Value(u, v)
        pt = (p.X(), p.Y(), p.Z())
        da = _dist_pt_shape(pt, ea, O) if ea is not None else 1e9
        if da is None:
            return None
        q = None
        if partner is not None:
            uvd = _uv_on(partner, pt, O)
            if uvd is None:
                return None
            pu, pv, gap = uvd
            if not _inside(partner, pu, pv, O):
                return None
            pq = O["BRepAdaptor_Surface"](partner).Value(pu, pv)
            q = (pq.X(), pq.Y(), pq.Z())
            db = _dist_pt_shape(q, eb, O) if eb is not None else 1e9
            if db is None:
                return None
            da = min(da, db)
        return da, pt, q

    def scan(u0, u1, v0, v1, n):
        nonlocal best
        for i in range(n):
            for j in range(n):
                u = u0 + (u1 - u0) * (i + 0.5) / n
                v = v0 + (v1 - v0) * (j + 0.5) / n
                s = score(u, v)
                if s is not None and (best is None or s[0] > best[0][0] + 1e-12):
                    best = (s, u, v)

    scan(umin, umax, vmin, vmax, grid)
    if best is None:
        scan(umin, umax, vmin, vmax, grid * 3)
    if best is None:
        raise AuthoringError("no point lies inside " + ("both picked faces (do they overlap in contact?)"
                                                        if partner is not None else "the picked face"),
                             "no_interior_point")
    (_, _, _), u, v = best
    du, dv = (umax - umin) / grid, (vmax - vmin) / grid
    scan(u - du, u + du, v - dv, v + dv, 7)
    s, _, _ = best
    return s[1], s[2], s[0]


def _face_of(ctx, fr, role):
    model = ctx.need_model(role)
    from . import geometry
    try:
        with geometry.LOCK:
            return model.face(fr["solid"], int(fr["face_index"]))
    except (LookupError, ValueError) as e:
        raise AuthoringError(f"{role}: {e}", "bad_face", role)


def _pair_points(ctx, mref, bref, where, same_point=False):
    """Near points for a (moving face, base face) pair. Existing points are kept as written; new picks get anchors
    inside both faces (the same point when the faces are coplanar in contact)."""
    mnew = isinstance(mref, dict) and "face_index" in mref
    bnew = isinstance(bref, dict) and "face_index" in bref
    if not mnew and not bnew:
        if not (isinstance(mref, dict) and "point_mm" in mref and isinstance(bref, dict) and "point_mm" in bref):
            raise AuthoringError(f"{where}: pick the moving face and the base face", "missing_value", where)
        return _pt(mref["point_mm"]), _pt(bref["point_mm"])
    if mnew != bnew:
        raise AuthoringError(f"{where}: pick both faces again (one side is a new pick, the other an old point)",
                             "missing_value", where)
    from . import geometry
    fm = _face_of(ctx, mref, where)
    fb = _face_of(ctx, bref, where)
    with geometry.LOCK:
        p, q, sc = face_anchor(fm, fb)
    mp = _pt(p)
    bp = mp if same_point else _pt(q)
    ctx.anchors.append({"where": where, "moving": {"solid": mref["solid"], "face_index": int(mref["face_index"])},
                        "base": {"solid": bref["solid"], "face_index": int(bref["face_index"])},
                        "moving_near_mm": mp, "base_near_mm": bp, "clearance_to_edges_mm": round(sc, 6)})
    return mp, bp


def _plane_info(face):
    O = _occ()
    ad = O["BRepAdaptor_Surface"](face)
    if ad.GetType() != O["GeomAbs_Plane"]:
        return None
    pl = ad.Plane()
    n = pl.Axis().Direction()
    nv = [n.X(), n.Y(), n.Z()]
    if face.Orientation() == O["TopAbs_REVERSED"]:
        nv = [-x for x in nv]
    return nv


def _cyl_info(face):
    O = _occ()
    ad = O["BRepAdaptor_Surface"](face)
    if ad.GetType() != O["GeomAbs_Cylinder"]:
        return None
    c = ad.Cylinder()
    ax = c.Axis()
    p, d = ax.Location(), ax.Direction()
    return {"radius": c.Radius(), "point": [p.X(), p.Y(), p.Z()], "direction": [d.X(), d.Y(), d.Z()]}


def _axis_from_interfaces(ctx, ifs, flip=False):
    """axis_direction and a point on it from the first newly picked cylinder interface (the moving side's face)."""
    from . import geometry
    for it in ifs:
        if it.get("kind") != "cylinder":
            continue
        for side in ("moving", "base"):
            fr = it.get(side)
            if isinstance(fr, dict) and "face_index" in fr:
                f = _face_of(ctx, fr, "interface")
                with geometry.LOCK:
                    cyl = _cyl_info(f)
                    if cyl is None:
                        raise AuthoringError("a cylinder interface needs cylindrical faces", "bad_face", "interfaces")
                    anchor, _, _ = face_anchor(f)
                d = [_clean(x) for x in cyl["direction"]]
                if flip:
                    d = [_clean(-x) for x in d]
                p = _project_on_axis(anchor, cyl)
                return d, _pt(p)
    return None


def _project_on_axis(q, cyl):
    a, p = cyl["direction"], cyl["point"]
    t = sum((q[i] - p[i]) * a[i] for i in range(3))
    return [p[i] + t * a[i] for i in range(3)]


def _face_normal(ctx, fr):
    from . import geometry
    f = _face_of(ctx, fr, "face")
    with geometry.LOCK:
        n = _plane_info(f)
    if n is None:
        raise AuthoringError("the picked face is not planar", "bad_face")
    return [_clean(x) for x in n]


def _tool_datums(ctx, screw_alias, F, old_axis, old_target):
    """Axis datum from the picked cylinder (radius exact, direction into the screw = -target normal), target datum from
    the picked head face. Existing datums are kept as written when nothing was re-picked."""
    ax = F.get("axis") or {}
    tg = F.get("target") or {}
    from . import geometry
    if "face_index" not in ax and "face_index" not in tg:
        if not (old_axis and old_target):
            raise AuthoringError("pick the screw's cylindrical face (axis) and its head face (target)",
                                 "missing_value", "faces")
        a, t = copy.deepcopy(old_axis), copy.deepcopy(old_target)
        a["part"] = screw_alias if a.get("part") else a.get("part")
        t["part"] = screw_alias if t.get("part") else t.get("part")
        return a, t
    if "face_index" not in ax or "face_index" not in tg:
        raise AuthoringError("pick both the cylindrical face (axis) and the head face (target)", "missing_value",
                             "faces")
    fa = _face_of(ctx, ax, "axis face")
    ft = _face_of(ctx, tg, "target face")
    with geometry.LOCK:
        cyl = _cyl_info(fa)
        n = _plane_info(ft)
        if cyl is None:
            raise AuthoringError("the axis face must be cylindrical (the screw's shank or head side)", "bad_face", "axis")
        if n is None:
            raise AuthoringError("the target face must be planar (the screw head's top face)", "bad_face", "target")
        pa, _, sa = face_anchor(fa)
        pt, _, st = face_anchor(ft)
    d = cyl["direction"]
    dot = sum(d[i] * n[i] for i in range(3))
    if abs(abs(dot) - 1.0) > 1e-6:
        raise AuthoringError("the head face is not perpendicular to the picked cylinder's axis", "bad_face", "target")
    direction = [_clean(-x) for x in n]          # the tool travels against the head face's outward normal
    axis = {"kind": "axis", "part": screw_alias, "feature": "cylinder", "radius_mm": round(cyl["radius"], 6),
            "near_mm": _pt(_project_on_axis(pa, cyl)), "direction": direction}
    target = {"kind": "plane", "part": screw_alias, "feature": "plane", "normal": [_clean(x) for x in n],
              "near_mm": _pt(pt)}
    for old, new in ((old_axis, axis), (old_target, target)):
        if old and old.get("basis"):
            new["basis"] = old["basis"]
    ctx.anchors.append({"where": "tool axis", "solid": ax["solid"], "face_index": int(ax["face_index"]),
                        "near_mm": axis["near_mm"], "clearance_to_edges_mm": round(sa, 6)})
    ctx.anchors.append({"where": "tool target", "solid": tg["solid"], "face_index": int(tg["face_index"]),
                        "near_mm": target["near_mm"], "clearance_to_edges_mm": round(st, 6)})
    return axis, target


# ================================================================================================ validation + binding

def validate_text(project_path, text):
    """The checker's own load_project on `text`, with every input passed as an override (so the candidate can live
    in a temporary file). Returns {"status": "ok"|"empty"|"setup_error"|"parse_error", "message", "code", "next_step"}."""
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        return {"status": "parse_error", "message": f"not valid TOML: {e}", "code": "toml", "next_step": None}, None
    base = os.path.dirname(project_path)
    overrides = {}
    for role, p in (doc.get("inputs") or {}).items():
        if isinstance(p, str):
            overrides[role] = _resolve_input(base, p)
    tmpdir = APP_HOME / "tmp"
    tmpdir.mkdir(parents=True, exist_ok=True)
    tmp = tmpdir / f"validate-{secrets.token_hex(6)}-{os.path.basename(project_path)}"
    tmp.write_text(text, encoding="utf-8")
    try:
        from motioncheck.errors import SetupError
        from motioncheck.project import load_project
        try:
            prj = load_project(str(tmp), input_overrides=overrides)
        except SetupError as e:
            msg = str(e).replace(tmp.name, os.path.basename(project_path))
            if "states no [[requirement]] and no [[procedure]]" in msg:
                return {"status": "empty", "message": "no check yet: add a requirement to make the project runnable",
                        "code": getattr(e, "code", None), "next_step": None}, None
            return {"status": "setup_error", "message": msg, "code": getattr(e, "code", None),
                    "next_step": getattr(e, "next_step", None)}, None
        return {"status": "ok", "message": "the checker accepts this project (setup validation)", "code": None,
                "next_step": None}, prj
    finally:
        tmp.unlink(missing_ok=True)


def resolve_bindings(prj, model):
    """Every alias, datum, seat, hinge and guide of a validated project, resolved by the checker on the loaded model."""
    from motioncheck import datums as _datums
    from motioncheck import groups as _groups
    from motioncheck.identity import resolve_parts
    from . import geometry
    slot_of = {role: i for i, (role, _) in enumerate(prj.inputs, 1)}
    out = {"parts": {}, "datums": {}, "seats": {}, "hinges": {}, "guides": {}}
    with geometry.LOCK:
        matches = resolve_parts(model.asm, prj.parts, slot_of, None, project=prj.path)
        matches = _groups.with_groups(prj, matches)
        for a, m in matches.items():
            if a in prj.parts:
                out["parts"][a] = {"status": m.status, "identity": m.identity,
                                   "solids": [f"@{lf.slot}:{lf.path}" for lf in m.leaves], "message": m.message}
        for name, dd in (prj.datums or {}).items():
            out["datums"][name] = _datums.resolve_datum(dd, model.asm, matches)
        if getattr(prj, "seats", None):
            from motioncheck import seat as _seat
            for name, sd in prj.seats.items():
                out["seats"][name] = _seat.resolve_seat(sd, model.asm, matches)
        if getattr(prj, "hinges", None):
            from motioncheck import swing as _swing
            for name, hd in prj.hinges.items():
                out["hinges"][name] = _swing.resolve_hinge(hd, model.asm, matches)
        if getattr(prj, "guides", None):
            from motioncheck import slide as _slide
            for name, gd in prj.guides.items():
                out["guides"][name] = _slide.resolve_guide(gd, model.asm, matches)
    return _jsonable(out)


def _jsonable(x):
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in x.items() if not str(k).startswith("_")}
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    if isinstance(x, (str, int, float, bool)) or x is None:
        return x
    return str(x)


def check_picks(spec, doc, bindings, model):
    """Compare every new face pick of `spec` with the face the checker binds (I5). Returns a list of problems."""
    probs = []
    F = spec.get("faces") or {}
    form = spec.get("form")
    def same(rec, pick, side, where):
        if not isinstance(pick, dict) or "face_index" not in pick:
            return
        fr = (rec or {}).get(f"{side}_face") or {}
        if fr.get("status") != "resolved":
            probs.append({"where": where, "side": side, "code": "binding_unresolved",
                          "message": f"{where}: the checker does not bind the {side} face ({fr.get('status')}): "
                                     f"{fr.get('message')}"})
        elif fr.get("solid") != pick["solid"] or int(fr.get("face_index", -1)) != int(pick["face_index"]):
            probs.append({"where": where, "side": side, "code": "binding_mismatch",
                          "message": f"{where}: the checker binds {fr.get('solid')} face {fr.get('face_index')}, not "
                                     f"the picked {pick['solid']} face {pick['face_index']}"})

    if form == "lift_off":
        name = (spec.get("_compiled") or {}).get("seat")
        rec = bindings["seats"].get(name) or {}
        rows = {r.get("name"): r for r in rec.get("pairs") or []}
        for i, p in enumerate(F.get("pairs") or []):
            nm = p.get("name") or f"pair_{i + 1}"
            same(rows.get(nm), p.get("moving"), "moving", f"seat pair {nm}")
            same(rows.get(nm), p.get("base"), "base", f"seat pair {nm}")
    elif form == "slide":
        name = (spec.get("_compiled") or {}).get("guide")
        rec = bindings["guides"].get(name) or {}
        rows = {r.get("name"): r for r in rec.get("pairs") or []}
        for i, p in enumerate(F.get("pairs") or []):
            nm = p.get("name") or f"guide_{i + 1}"
            same(rows.get(nm), p.get("moving"), "moving", f"guide pair {nm}")
            same(rows.get(nm), p.get("base"), "base", f"guide pair {nm}")
    elif form == "swing":
        name = (spec.get("_compiled") or {}).get("hinge")
        rec = bindings["hinges"].get(name) or {}
        rows = {r.get("name"): r for r in rec.get("interfaces") or []}
        for i, it in enumerate(F.get("interfaces") or []):
            nm = it.get("name") or f"interface_{i + 1}"
            same(rows.get(nm), it.get("moving"), "moving", f"interface {nm}")
            same(rows.get(nm), it.get("base"), "base", f"interface {nm}")
    elif form == "tool_approach":
        comp = spec.get("_compiled") or {}
        for key, dname in (("axis", comp.get("axis")), ("target", comp.get("target"))):
            pick = F.get(key) or {}
            if "face_index" not in pick:
                continue
            rec = bindings["datums"].get(dname) or {}
            mo = rec.get("measured_on") or {}
            if rec.get("status") != "resolved":
                probs.append({"where": f"tool {key}", "code": "binding_unresolved",
                              "message": f"tool {key}: the checker does not resolve datum {dname} "
                                         f"({rec.get('status')}): {rec.get('message')}"})
            elif mo.get("solid") != pick["solid"] or int(mo.get("face_index", -2)) + 1 != int(pick["face_index"]):
                # (datum faces are numbered from 0 in the checker's JSON, every other face from 1: erratum P11-E1)
                # a split bore resolves to one of its halves: accept only the same axis / plane, exactly
                ok = False
                from . import geometry
                try:
                    with geometry.LOCK:
                        fa = model.face(pick["solid"], int(pick["face_index"]))
                        fb = model.face(mo.get("solid"), int(mo.get("face_index")) + 1)
                        if key == "axis":
                            ca, cb = _cyl_info(fa), _cyl_info(fb)
                            ok = (ca and cb and abs(ca["radius"] - cb["radius"]) < 1e-6 and
                                  _same_line(ca, cb))
                        else:
                            na, nb = _plane_info(fa), _plane_info(fb)
                            ok = bool(na and nb and max(abs(na[i] - nb[i]) for i in range(3)) < 1e-9)
                except Exception:  # noqa: BLE001
                    ok = False
                if not ok:
                    probs.append({"where": f"tool {key}", "code": "binding_mismatch",
                                  "message": f"tool {key}: the checker measures datum {dname} on {mo.get('solid')} "
                                             f"face {int(mo.get('face_index', -2)) + 1}, not the picked face "
                                             f"{pick['face_index']}"})
    return probs


def _same_line(a, b):
    da, db = a["direction"], b["direction"]
    cr = [da[1] * db[2] - da[2] * db[1], da[2] * db[0] - da[0] * db[2], da[0] * db[1] - da[1] * db[0]]
    if math.sqrt(sum(x * x for x in cr)) > 1e-9:
        return False
    w = [b["point"][i] - a["point"][i] for i in range(3)]
    t = sum(w[i] * da[i] for i in range(3))
    off = [w[i] - t * da[i] for i in range(3)]
    return math.sqrt(sum(x * x for x in off)) < 1e-6


def check_picked_occurrences(spec, compiled, doc, bindings, model=None):
    """Lane H finding (phase12 review12 A4, D7): a selector can bind more solids than the one picked (a product
    literally named `bracket[2]` shares the second `bracket`'s occurrence path). Every alias made from a picked solid,
    or from a picked assembly node, must resolve to exactly what was picked (that solid; the solids under that node),
    else the binding is refused."""
    probs = []
    parts = doc.get("parts") or {}
    solids = (model.info.get("solids") if model is not None else None) or []
    for role, refs in (spec.get("parts") or {}).items():
        if refs == "*" or not isinstance(refs, list):
            continue
        for r in refs:
            if not isinstance(r, dict):
                continue
            if "solid" in r:
                picked, what = {r["solid"]}, r["solid"]
            elif "node" in r:
                node = r["node"]
                slot = int(r.get("slot") or 1)
                picked = {m["key"] for m in solids if m.get("slot", 1) == slot and
                          (m["node_path"] == node or m["node_path"].startswith(node + "/"))}
                what = f"node {node!r}"
                if model is not None and not picked:
                    probs.append({"where": f"{role}", "code": "part_unresolved",
                                  "message": f"{role}: the picked {what} has no solid on the loaded model"})
                    continue
            else:
                continue
            for a, pd in parts.items():
                if not isinstance(pd, dict):
                    continue
                rec = (bindings.get("parts") or {}).get(a)
                if not rec or not (picked & set(rec.get("solids", []))) or pd.get("many"):
                    continue
                extra = sorted(set(rec["solids"]) - picked)
                # duplicates count: two solids with one key (review12 D6) appear twice in rec["solids"]
                if extra or len(rec["solids"]) > len(picked) or ("solid" in r and len(rec["solids"]) != 1):
                    probs.append({"where": f"part {a}", "code": "part_selector_collision",
                                  "message": f"the selector of alias {a!r} ({pd.get('select')!r}) binds "
                                             f"{len(rec['solids'])} solids ({', '.join(rec['solids'])}), not only the "
                                             f"picked {what}: the occurrence cannot be named uniquely; rename "
                                             "the part in CAD and re-export"})
    return probs


def check_parts(spec_aliases, bindings):
    """Every alias the edit uses must resolve, uniquely, on the loaded model."""
    probs = []
    for a in spec_aliases:
        rec = bindings["parts"].get(a)
        if rec is None:
            continue
        if rec["status"] != "matched":
            probs.append({"where": f"part {a}", "code": f"part_{rec['status']}",
                          "message": f"part alias {a}: {rec['status']} on the loaded model: {rec.get('message')}"})
    return probs


# ================================================================================================ the edit transaction

def apply(path, action, *, base_sha256=None, model=None, commit=False):
    """Apply one editor action to the project at `path` and return the preview (and, with commit, save it).

    action: {"op": "put", "spec": {...}, "replace": ref|None} | {"op": "delete", "ref"} |
            {"op": "duplicate", "ref", "new_id"?}
    Returns {"text", "mode", "diff_summary", "validation", "bindings", "problems", "notes", "anchors", "removed",
             "saved": bool, "history": path|None, "sha256": new sha|None, "ref": the resulting ref|None, "document"}.
    """
    path = os.path.abspath(os.path.expanduser(path))
    text, sha = read_text(path)
    if base_sha256 and base_sha256 != sha:
        raise AuthoringError("the project file changed on disk since it was opened; reload it before editing",
                             "conflict")
    doc = tomllib.loads(text)
    ctx = Ctx(path, doc, model)
    op = (action or {}).get("op")
    removed, ref = [], None
    spec = None
    if op == "put":
        spec = dict(action.get("spec") or {})
        new = compile_spec(doc, spec, ctx, replace=action.get("replace"))
        container = "requirement" if spec.get("form") in ("clearance", "interference", "pcb_mounting",
                                                          "insertion_requirement") else "operation"
        ref = (f"requirement:{spec['id']}" if container == "requirement" else
               f"operation:{spec.get('procedure') or (action.get('replace') or '').split(':', 1)[-1].split('/')[0] or DEFAULT_PROCEDURE}/{spec['id']}")
        hit = _find(new, ref)
        spec["_compiled"] = dict(hit[0]) if hit else {}
    elif op == "delete":
        new, removed = delete_check(doc, action.get("ref"))
    elif op == "put_group":
        new = put_group(doc, ctx, action)
        ref = f"group:{action.get('name')}"
    elif op == "delete_group":
        new = delete_group(doc, action.get("name"))
    elif op == "set_input":
        new, note = set_input(path, doc, action.get("role"), action.get("path"), commit=commit)
        ctx.notes.append(note)
    elif op == "duplicate":
        new, nid = duplicate_check(doc, action.get("ref"), action.get("new_id"))
        r = action.get("ref") or ""
        ref = (f"requirement:{nid}" if r.startswith("requirement:") else
               f"operation:{r.split(':', 1)[1].split('/')[0]}/{nid}")
    else:
        raise AuthoringError(f"unknown action {op!r}", "bad_action")
    out_text, mode = tomldoc.render(text, new)
    validation, prj = validate_text(path, out_text)
    bindings, problems = None, []
    if prj is not None and model is not None:
        try:
            check_model_matches(path, new, model)
            bindings = resolve_bindings(prj, model)
            if spec is not None:
                problems += check_picks(spec, new, bindings, model)
                problems += check_parts(_spec_aliases(spec.get("_compiled") or {}, new), bindings)
                problems += check_picked_occurrences(spec, spec.get("_compiled") or {}, new, bindings, model)
        except AuthoringError as e:
            problems.append({"where": "model", "code": e.code, "message": str(e)})
    preview, roles = None, None
    if bindings is not None and ref:
        hit = _find(new, ref)
        if hit is not None:
            try:
                preview, roles = _preview(hit[0], new, bindings)
            except Exception as e:  # noqa: BLE001 - a preview is display only
                ctx.notes.append(f"no motion preview: {e}")
    result = {"text": out_text, "mode": mode, "validation": validation, "bindings": bindings, "problems": problems,
              "notes": ctx.notes, "anchors": ctx.anchors, "removed": removed, "saved": False, "history": None,
              "sha256": None, "ref": ref, "diff": _diff(text, out_text), "preview": preview, "roles": roles}
    if commit:
        if validation["status"] not in ("ok", "empty"):
            raise AuthoringError(f"not saved: the checker refuses the project: {validation['message']}",
                                 "setup_error", detail=validation)
        bad = [p for p in problems if p["code"] in ("binding_mismatch", "binding_unresolved") or
               p["code"].startswith("part_")]
        if bad:
            raise AuthoringError("not saved: " + "; ".join(p["message"] for p in bad), "binding_refused",
                                 detail=bad)
        result["history"] = save_history(path)
        _write_atomic(path, out_text)
        result["saved"] = True
        result["sha256"] = _sha_bytes(out_text.encode("utf-8"))
        result["document"] = open_document(path)
    return result


def _solids_of(names, doc, bindings):
    groups = doc.get("groups") or {}
    out = []
    for a in names:
        members = list((groups.get(a) or {}).get("members") or []) if a in groups else [a]
        for m in members:
            for k in ((bindings.get("parts") or {}).get(m) or {}).get("solids") or []:
                if k not in out:
                    out.append(k)
    return out


def _preview(e, doc, bindings):
    """Display-only motion preview of a compiled entry: the exact rigid motion the checker applies (translation
    s * unit(direction), or rotation about the declared hinge axis), and the solids of each role for highlighting."""
    def names(v):
        if v is None or v == "*":
            return []
        return [v] if isinstance(v, str) else list(v)

    kind = e.get("kind")
    roles = {}
    for k in ("parts", "against", "moving", "board", "mounts", "obstacles", "exclude", "stop"):
        if names(e.get(k)):
            roles[k] = _solids_of(names(e.get(k)), doc, bindings)
    pv = None

    def unit(v):
        n = math.sqrt(sum(float(x) ** 2 for x in v))
        return [float(x) / n for x in v]

    if kind == "move" and e.get("direction"):
        pv = {"kind": "translation", "moving": roles.get("moving", []),
              "translation": {"direction": unit(e["direction"]), "from_mm": e["from_mm"], "to_mm": e["to_mm"]}}
    elif kind == "insertion":
        st = float(e.get("start_mm", 0.0))
        pv = {"kind": "translation", "moving": roles.get("moving", []),
              "translation": {"direction": unit(e["direction"]), "from_mm": st, "to_mm": st + float(e["travel_mm"])}}
    elif kind == "swing":
        h = (doc.get("hinges") or {}).get(e.get("hinge")) or {}
        roles["moving"] = _solids_of(names(h.get("moving")), doc, bindings)
        roles["base"] = _solids_of(names(h.get("base")), doc, bindings)
        if h.get("axis_direction") and h.get("axis_point_mm"):
            pv = {"kind": "rotation", "moving": roles["moving"],
                  "rotation": {"axis_point_mm": [float(x) for x in h["axis_point_mm"]],
                               "axis_direction": unit(h["axis_direction"]),
                               "from_deg": float(e["from_deg"]), "to_deg": float(e["to_deg"])}}
    elif kind in ("lift_off", "slide"):
        t = (doc.get("seats" if kind == "lift_off" else "guides") or {}).get(e.get("seat" if kind == "lift_off" else "guide")) or {}
        roles["moving"] = _solids_of(names(t.get("moving")), doc, bindings)
        roles["base"] = _solids_of(names(t.get("base")), doc, bindings)
        d = e.get("direction") or (t.get("normal") if kind == "lift_off" else None)
        if d:
            pv = {"kind": "translation", "moving": roles["moving"],
                  "translation": {"direction": unit(d), "from_mm": 0.0, "to_mm": float(e["to_mm"])}}
    elif kind == "tool_approach":
        ax = (doc.get("datums") or {}).get(e.get("axis")) or {}
        if ax.get("part"):
            roles["screw"] = _solids_of([ax["part"]], doc, bindings)
        rec = (bindings.get("datums") or {}).get(e.get("axis")) or {}
        if rec.get("status") == "resolved":
            pv = {"kind": "translation", "moving": [], "note": "the tool is a declared envelope, not a STEP solid",
                  "translation": {"direction": rec.get("direction"), "from_mm": e["from_mm"], "to_mm": e["to_mm"]},
                  "axis_point_mm": rec.get("point_mm")}
    return pv, roles


def _spec_aliases(entry, doc):
    out = []
    for k in ("parts", "against", "moving", "board", "mounts", "obstacles", "exclude", "stop"):
        v = entry.get(k)
        if isinstance(v, str) and v != "*":
            out.append(v)
        elif isinstance(v, list):
            out += [x for x in v if isinstance(x, str)]
    for k, table in (("hinge", "hinges"), ("seat", "seats"), ("guide", "guides")):
        t = (doc.get(table) or {}).get(entry.get(k)) or {}
        for r in ("moving", "base"):
            if isinstance(t.get(r), str):
                out.append(t[r])
    for k in ("axis", "target"):
        dd = (doc.get("datums") or {}).get(entry.get(k)) or {}
        if isinstance(dd.get("part"), str):
            out.append(dd["part"])
    groups = doc.get("groups") or {}
    flat = []
    for a in out:
        flat += list((groups.get(a) or {}).get("members") or []) if a in groups else [a]
    return sorted(set(flat))


def _diff(a, b):
    import difflib
    lines = list(difflib.unified_diff(a.splitlines(), b.splitlines(), "before", "after", lineterm="", n=2))
    return "\n".join(lines[:400])
