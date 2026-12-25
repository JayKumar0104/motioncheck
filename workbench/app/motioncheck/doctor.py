"""motioncheck export doctor: is this STEP export ready for a clearance check?

  bin/py lanes/export/doctor.py FILE.step [FILE2.step ...] [--json]
  (after integration: motioncheck doctor FILE.step [FILE2.step ...] [--json])

Give the files in the order you will list them in the rule: the enclosure first,
then the plug export(s). For each problem the doctor prints what it found and one
concrete next step in CAD.

Checks:
  * file: missing / zero bytes / not a STEP file / no solid at all;
  * header: STEP schema (AP203/AP214/AP242) and originating system (Fusion/Autodesk,
    Onshape, SolidWorks, FreeCAD, KiCad, OCCT/build123d, ...);
  * length unit, parsed from the file (SI_UNIT, CONVERSION_BASED_UNIT such as INCH),
    and whether the importer really converted it to mm;
  * bodies that are not closed solids (surface bodies, open shells, invalid or
    inside-out solids): they are invisible to, or unusable by, a clearance check;
  * default or empty names (Body1, Component1, Part 1, Part Studio 1, ...) and
    Fusion's version suffix (" v7") in a selector;
  * duplicate names, with the copyable selector for each solid;
  * selectors that do not round-trip (the printed selector does not select
    exactly that solid);
  * implausible model size (< 1 mm or > 2 m: a unit mistake);
  * two or more files: are they in one frame, or does a later file (the plug)
    look moved to the origin?

Exit codes: 0 ready to check (warnings may be printed), 3 at least one problem that
blocks a meaningful check, 2 usage error (no file given, file path does not exist).

Self-contained: stdlib + build123d/OCP + motioncheck.step_loader. Works as
lanes/export/doctor.py (workspace on sys.path, as bin/py sets it) and as
motioncheck/doctor.py after integration.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys

try:                                    # integrated: motioncheck/doctor.py
    from . import step_loader as sl     # type: ignore
except ImportError:                     # lane script: workspace root on sys.path
    try:
        from motioncheck import step_loader as sl
    except ImportError:
        sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
        from motioncheck import step_loader as sl

from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopExp import TopExp_Explorer

EXIT_READY, EXIT_USAGE, EXIT_BLOCKED = 0, 2, 3
MIN_MODEL_MM, MAX_MODEL_MM = 1.0, 2000.0
SYNTHETIC_MARK = "SYNTHETIC motioncheck fixture"

# ---------------------------------------------------------------- STEP text parsing
_STR = re.compile(r"('(?:[^']|'')*')")
_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_REF = re.compile(r"#(\d+)")
_TYPE = re.compile(r"([A-Z_][A-Z0-9_]*)\s*\(")
_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[Ee][-+]?\d+)?")

KEEP = {  # entity types whose bodies the doctor needs
    "PRODUCT", "PRODUCT_DEFINITION_FORMATION", "PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE",
    "PRODUCT_DEFINITION", "PRODUCT_DEFINITION_SHAPE", "SHAPE_DEFINITION_REPRESENTATION",
    "SHAPE_REPRESENTATION_RELATIONSHIP", "NEXT_ASSEMBLY_USAGE_OCCURRENCE",
    "MANIFOLD_SOLID_BREP", "BREP_WITH_VOIDS", "FACETED_BREP", "SHELL_BASED_SURFACE_MODEL",
    "FACE_BASED_SURFACE_MODEL", "GEOMETRIC_CURVE_SET", "LENGTH_MEASURE_WITH_UNIT",
    "VERTEX_POINT", "CARTESIAN_POINT", "GLOBAL_UNIT_ASSIGNED_CONTEXT", "LENGTH_UNIT",
}
SOLID_TYPES = ("MANIFOLD_SOLID_BREP", "BREP_WITH_VOIDS", "FACETED_BREP")
SURFACE_TYPES = ("SHELL_BASED_SURFACE_MODEL", "FACE_BASED_SURFACE_MODEL")
SI_PREFIX_MM = {"$": 1000.0, "MILLI": 1.0, "CENTI": 10.0, "DECI": 100.0, "MICRO": 1e-3,
                "NANO": 1e-6, "KILO": 1e6}
NAMED_UNIT_MM = {"INCH": 25.4, "FOOT": 304.8, "MIL": 0.0254, "THOU": 0.0254, "YARD": 914.4}


def _split_args(s):
    """Top-level comma split of an argument list (strings already intact)."""
    out, depth, cur, i = [], 0, [], 0
    for part in _STR.split(s):
        if part.startswith("'") and part.endswith("'") and len(part) >= 2:
            cur.append(part)
            continue
        for ch in part:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            if ch == "," and depth == 0:
                out.append("".join(cur).strip())
                cur = []
            else:
                cur.append(ch)
    out.append("".join(cur).strip())
    return out


def _unquote(s):
    s = (s or "").strip()
    if len(s) >= 2 and s[0] == "'" and s[-1] == "'":
        return _decode_step_string(s[1:-1].replace("''", "'"))
    return "" if s in ("$", "*") else s


def _decode_step_string(s):
    """ISO 10303-21 control directives: \\X2\\hhhh...\\X0\\ (UCS-2), \\X\\hh (latin-1), \\S\\c."""
    def x2(m):
        h = m.group(1)
        return "".join(chr(int(h[i:i + 4], 16)) for i in range(0, len(h), 4))
    s = re.sub(r"\\X2\\([0-9A-Fa-f]*)\\X0\\", x2, s)
    s = re.sub(r"\\X4\\([0-9A-Fa-f]*)\\X0\\",
               lambda m: "".join(chr(int(m.group(1)[i:i + 8], 16)) for i in range(0, len(m.group(1)), 8)), s)
    s = re.sub(r"\\X\\([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), s)
    s = re.sub(r"\\S\\(.)", lambda m: chr(ord(m.group(1)) + 128), s)
    return s


def _args_of(body, typ):
    """Argument string of TYPE(...) inside an entity body (simple or complex instance)."""
    flat = _STR.sub(lambda m: "'" + "x" * (len(m.group(0)) - 2) + "'", body)
    m = re.search(r"\b" + typ + r"\s*\(", flat)
    if not m:
        return None
    i, depth = m.end(), 1
    j = i
    while j < len(flat) and depth:
        if flat[j] == "(":
            depth += 1
        elif flat[j] == ")":
            depth -= 1
        j += 1
    return body[i:j - 1]


class StepText:
    """Header fields and the few DATA entities the doctor needs, from the raw text."""

    def __init__(self, path):
        self.path = path
        with open(path, "rb") as fh:
            raw = fh.read()
        self.size = len(raw)
        text = raw.decode("latin-1")
        self.is_step = text.lstrip().startswith("ISO-10303-21")
        hdr_m = re.search(r"HEADER;(.*?)ENDSEC;", text, re.S)
        hdr = _COMMENT.sub("", hdr_m.group(1)) if hdr_m else ""
        self.header = self._header(hdr)
        data_m = re.search(r"\bDATA\s*;(.*?)ENDSEC\s*;", text, re.S)
        self.ent = {}          # id -> (types tuple, body) for KEEP types
        self.points = {}       # CARTESIAN_POINT id -> (x, y, z)
        self.vertex_pts = []   # point ids referenced by VERTEX_POINT
        self.counts = {}
        if data_m:
            self._data(data_m.group(1))

    # ---- header
    @staticmethod
    def _header(h):
        def get(name):
            m = re.search(name + r"\s*\((.*?)\)\s*;", h, re.S)
            return _split_args(m.group(1)) if m else []
        fd, fn, fs = get("FILE_DESCRIPTION"), get("FILE_NAME"), get("FILE_SCHEMA")
        lst = lambda s: [_unquote(x) for x in _split_args(s.strip()[1:-1])] if s.strip().startswith("(") else [_unquote(s)]  # noqa: E731
        out = {"description": lst(fd[0]) if fd else [], "implementation_level": _unquote(fd[1]) if len(fd) > 1 else "",
               "name": _unquote(fn[0]) if fn else "", "time_stamp": _unquote(fn[1]) if len(fn) > 1 else "",
               "author": lst(fn[2]) if len(fn) > 2 else [], "organization": lst(fn[3]) if len(fn) > 3 else [],
               "preprocessor_version": _unquote(fn[4]) if len(fn) > 4 else "",
               "originating_system": _unquote(fn[5]) if len(fn) > 5 else "",
               "authorization": _unquote(fn[6]) if len(fn) > 6 else "",
               "schema": [x for x in lst(fs[0])] if fs else []}
        return out

    # ---- data
    def _data(self, data):
        stmts, buf = [], []
        for k, chunk in enumerate(_STR.split(data)):
            if k % 2:
                buf.append(chunk)
                continue
            parts = chunk.split(";")
            buf.append(parts[0])
            for p in parts[1:]:
                stmts.append("".join(buf))
                buf = [p]
        for st in stmts:
            m = re.match(r"\s*#(\d+)\s*=\s*(.*)", st, re.S)
            if not m:
                continue
            eid, body = int(m.group(1)), m.group(2).strip()
            if body.startswith("("):
                types = tuple(_TYPE.findall(_STR.sub("''", body)))
            else:
                t = re.match(r"([A-Z_][A-Z0-9_]*)", body)
                types = (t.group(1),) if t else ()
            for t in types:
                self.counts[t] = self.counts.get(t, 0) + 1
            if types == ("CARTESIAN_POINT",):
                a = _split_args(_args_of(body, "CARTESIAN_POINT") or "")
                if len(a) > 1:
                    nums = [float(x) for x in _NUM.findall(a[1])]
                    if len(nums) == 3:
                        self.points[eid] = tuple(nums)
                continue
            if types == ("VERTEX_POINT",):
                r = _REF.findall(body)
                if r:
                    self.vertex_pts.append(int(r[-1]))
                continue
            if any(t in KEEP or t.endswith("REPRESENTATION") for t in types):
                self.ent[eid] = (types, body)

    def args(self, eid, typ):
        e = self.ent.get(eid)
        if not e:
            return []
        a = _args_of(e[1], typ)
        return _split_args(a) if a is not None else []

    def of_type(self, typ):
        return [i for i, (ts, _) in self.ent.items() if typ in ts]

    # ---- units
    def length_units(self):
        """Every length unit named in a GLOBAL_UNIT_ASSIGNED_CONTEXT: [(label, mm_per_unit)]."""
        found = {}
        for cid in self.of_type("GLOBAL_UNIT_ASSIGNED_CONTEXT"):
            a = _args_of(self.ent[cid][1], "GLOBAL_UNIT_ASSIGNED_CONTEXT") or ""
            for r in _REF.findall(a):
                u = self.ent.get(int(r))
                if u and "LENGTH_UNIT" in u[0]:
                    lab, mm = self._unit_mm(int(r), 0)
                    found[(lab, mm)] = True
        return list(found)

    def _unit_mm(self, uid, depth):
        types, body = self.ent.get(uid, ((), ""))
        if "SI_UNIT" in types:
            a = _split_args(_args_of(body, "SI_UNIT") or "")
            pre = (a[0] if a else "$").strip(".") or "$"
            unit = (a[1] if len(a) > 1 else "").strip(".")
            if unit != "METRE":
                return (f"SI {unit}", None)
            return ("metre" if pre == "$" else f"{pre.lower()}metre", SI_PREFIX_MM.get(pre))
        if "CONVERSION_BASED_UNIT" in types and depth < 5:
            a = _split_args(_args_of(body, "CONVERSION_BASED_UNIT") or "")
            name = _unquote(a[0]) if a else "?"
            mref = _REF.findall(a[1]) if len(a) > 1 else []
            factor = None
            if mref:
                ma = self.args(int(mref[0]), "LENGTH_MEASURE_WITH_UNIT")
                if len(ma) > 1:
                    v = _NUM.findall(ma[0])
                    base = _REF.findall(ma[1])
                    if v and base:
                        _, base_mm = self._unit_mm(int(base[0]), depth + 1)
                        if base_mm is not None:
                            factor = float(v[-1]) * base_mm
            if factor is None:
                factor = NAMED_UNIT_MM.get(name.upper())
            return (name.lower(), factor)
        return ("unknown", None)

    def raw_extent(self):
        """Largest coordinate span of the B-rep vertices, in file units (0 if none)."""
        pts = [self.points[i] for i in self.vertex_pts if i in self.points] or list(self.points.values())
        if not pts:
            return 0.0
        return max(max(p[k] for p in pts) - min(p[k] for p in pts) for k in range(3))

    # ---- products and bodies
    def product_names(self):
        out = {}
        for pid in self.of_type("PRODUCT"):
            a = self.args(pid, "PRODUCT")
            out[pid] = (_unquote(a[1]) if len(a) > 1 else "") or (_unquote(a[0]) if a else "")
        return out

    def instance_names(self):
        return [_unquote(self.args(i, "NEXT_ASSEMBLY_USAGE_OCCURRENCE")[1])
                for i in self.of_type("NEXT_ASSEMBLY_USAGE_OCCURRENCE")
                if len(self.args(i, "NEXT_ASSEMBLY_USAGE_OCCURRENCE")) > 1]

    def bodies(self):
        """[(kind, body name, product name)] for every solid / surface body item."""
        reps = {i: e for i, e in self.ent.items() if any(t.endswith("REPRESENTATION") for t in e[0])
                and "SHAPE_REPRESENTATION_RELATIONSHIP" not in e[0]}
        item_rep = {}
        for rid, (_, body) in reps.items():
            for r in _REF.findall(body):
                item_rep.setdefault(int(r), []).append(rid)
        rep_pds = {}
        for sid in self.of_type("SHAPE_DEFINITION_REPRESENTATION"):
            r = [int(x) for x in _REF.findall(self.ent[sid][1])]
            if len(r) >= 2:
                rep_pds.setdefault(r[1], []).append(r[0])
        rep_link = {}
        for sid in self.of_type("SHAPE_REPRESENTATION_RELATIONSHIP"):
            e = self.ent[sid]
            if "REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION" in e[0]:
                continue   # assembly placement, not "same part, other representation"
            r = [int(x) for x in _REF.findall(_args_of(e[1], "SHAPE_REPRESENTATION_RELATIONSHIP") or e[1])]
            if len(r) >= 2:
                rep_link.setdefault(r[0], []).append(r[1])
                rep_link.setdefault(r[1], []).append(r[0])
        pnames = self.product_names()

        def product_of_rep(rid):
            seen, todo = set(), [rid]
            while todo:
                x = todo.pop()
                if x in seen:
                    continue
                seen.add(x)
                for pds in rep_pds.get(x, ()):
                    pd = _REF.findall(self.ent.get(pds, ((), ""))[1])
                    for pdid in pd:
                        name = self._product_of_pd(int(pdid), pnames)
                        if name is not None:
                            return name
                todo.extend(rep_link.get(x, ()))
            return None

        out = []
        for kind_types, kind in ((SOLID_TYPES, "solid"), (SURFACE_TYPES, "surface")):
            for t in kind_types:
                for bid in self.of_type(t):
                    a = self.args(bid, t)
                    bname = _unquote(a[0]) if a else ""
                    prod = None
                    for rid in item_rep.get(bid, ()):
                        prod = product_of_rep(rid)
                        if prod is not None:
                            break
                    out.append((kind, bname, prod))
        return out

    def _product_of_pd(self, pdid, pnames):
        e = self.ent.get(pdid)
        if not e or "PRODUCT_DEFINITION" not in e[0]:
            return None
        refs = _REF.findall(_args_of(e[1], "PRODUCT_DEFINITION") or "")
        for r in refs:
            f = self.ent.get(int(r))
            if f and any(t.startswith("PRODUCT_DEFINITION_FORMATION") for t in f[0]):
                for pr in _REF.findall(f[1]):
                    if int(pr) in pnames:
                        return pnames[int(pr)]
        return None


# ---------------------------------------------------------------- classification
VENDORS = [  # (substring in originating system / preprocessor / description, label)
    ("autodesk translation framework", "Autodesk (Fusion or Inventor, Autodesk Translation Framework)"),
    ("fusion", "Autodesk Fusion"),
    ("inventor", "Autodesk Inventor"),
    ("autodesk", "Autodesk"),
    ("onshape", "Onshape"),
    ("parasolid", "Parasolid-based CAD"),
    ("solidworks", "SolidWorks"), ("swstep", "SolidWorks"),
    ("freecad", "FreeCAD"),
    ("kicad", "KiCad"),
    ("build123d", "build123d (OCCT)"), ("cadquery", "CadQuery (OCCT)"),
    ("open cascade", "Open CASCADE (OCCT)"),
    ("creo", "PTC Creo"), ("pro/engineer", "PTC Creo"),
    ("catia", "CATIA"), ("solid edge", "Solid Edge"), ("rhino", "Rhino"),
    ("shapr3d", "Shapr3D"), ("plasticity", "Plasticity"), ("sketchup", "SketchUp"),
]
SCHEMAS = [("AP242", "AP242"), ("AUTOMOTIVE_DESIGN", "AP214"), ("CONFIG_CONTROL_DESIGN", "AP203"),
           ("AP203", "AP203"), ("AP214", "AP214")]


def classify(header):
    hay = " ".join([header.get("originating_system", ""), header.get("preprocessor_version", "")]
                   + header.get("description", [])).lower()
    vendor = next((lab for key, lab in VENDORS if key in hay), "unknown")
    sch = " ".join(header.get("schema", [])).upper()
    schema = next((lab for key, lab in SCHEMAS if key in sch), sch or "unknown")
    synthetic = any(SYNTHETIC_MARK in d for d in header.get("description", []))
    return vendor, schema, synthetic


DEFAULT_NAME_RULES = [  # (regex, CAD it comes from)
    (r"Component\d+(:\d+)?", "Fusion default component name"),
    (r"Body\d+", "Fusion/SolidWorks default body name"),
    (r"Part \d+( <\d+>)?", "Onshape default part name"),
    (r"Part Studio \d+", "Onshape default Part Studio name"),
    (r"Assembly \d+", "Onshape default assembly name"),
    (r"Surface \d+", "Onshape default surface name"),
    (r"(Part|Assem|Assembly)\d+(-\d+)?", "SolidWorks default name"),
    (r"(Body|Pad|Box|Cube|Cylinder|Fusion|Shape)\d*", "generic default name"),
    (r"Untitled( v\d+)?", "Fusion untitled design"),
    (r"Open CASCADE STEP translator.*", "OCCT placeholder name"),
    (r"(solid|SOLID|unnamed|Unnamed|NONE|none)\d*", "placeholder name"),
]
DEFAULT_RES = [(re.compile("^(?:" + rx + ")$"), why) for rx, why in DEFAULT_NAME_RULES]


def default_name_reason(name):
    """Why `name` (original or importer spelling) looks like a CAD default, or None."""
    if not name.strip() or name == "unnamed":
        return "empty name"
    cands = {name, name.replace("_", " ")}
    for rx, why in DEFAULT_RES:
        if any(rx.match(c) for c in cands):
            return why
    return None


VERSION_SUFFIX = re.compile(r"(?:^|[ _])v\d+$")


# ---------------------------------------------------------------- geometry checks
def _volume(shape):
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, p)
    return p.Mass()


def _free_edges(shape):
    fb = ShapeAnalysis_FreeBounds(shape, 1e-3, False, False)
    n = 0
    for comp in (fb.GetClosedWires(), fb.GetOpenWires()):
        e = TopExp_Explorer(comp, TopAbs_EDGE)
        while e.More():
            n += 1
            e.Next()
    return n


def _union_box(boxes):
    if not boxes:
        return None
    return tuple(min(b[k] for b in boxes) for k in range(3)) + tuple(max(b[k] for b in boxes) for k in range(3, 6))


def _box_gap(a, b):
    """Euclidean distance between two axis-aligned boxes (0 if they touch/overlap)."""
    d = [max(0.0, a[k] - b[k + 3], b[k] - a[k + 3]) for k in range(3)]
    return math.sqrt(sum(x * x for x in d))


def _diag(b):
    return math.sqrt(sum((b[k + 3] - b[k]) ** 2 for k in range(3)))


def _contains_origin(b, tol):
    return all(b[k] - tol <= 0.0 <= b[k + 3] + tol for k in range(3))


def _overlaps(movers, others, limit=200, min_mm3=1e-3):
    """Solid pairs (file N vs file 1) that interpenetrate in the drawn pose."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    out, n = [], 0
    for m in movers:
        mb = sl.bbox_tuple(m.shape)
        for o in others:
            ob = sl.bbox_tuple(o.shape)
            if _box_gap(mb, ob) > 0 or n >= limit:
                continue
            n += 1
            try:
                op = BRepAlgoAPI_Common(m.shape, o.shape)
                v = _volume(op.Shape()) if op.IsDone() else 0.0
            except Exception:  # noqa: BLE001 - an overlap probe that fails is just skipped
                continue
            if v > min_mm3:
                out.append({"part": m.path, "obstacle": o.path, "volume_mm3": round(v, 4)})
    return out


# ---------------------------------------------------------------- the doctor
class Report:
    def __init__(self):
        self.files, self.problems, self.solids = [], [], []

    def add(self, severity, code, file, message, next_step, **extra):
        self.problems.append({"severity": severity, "code": code, "file": file,
                              "message": message, "next_step": next_step, **extra})

    @property
    def blocked(self):
        return any(p["severity"] == "blocker" for p in self.problems)


NEXT = {
    "fusion": {
        "surface": "In Fusion, turn the surface body into a solid (Surface > Stitch with 'Tolerance' until it "
                   "becomes a solid, or Modify > Thicken), confirm it is listed under Bodies as a solid, and re-export.",
        "rename": "In the Fusion Browser, double-click the component (or body) and type a meaningful name, e.g. "
                  "usb_plug, usb_receptacle; then File > Export again.",
        "units": "In Fusion, Browser > Document Settings > Units: set mm, then File > Export again.",
        "frame": "Export the plug from the SAME Fusion design (File > Export with only the plug component visible, "
                 "or the whole design and pick the plug by name) instead of saving it as its own design at the origin.",
    },
    "onshape": {
        "surface": "In Onshape, make the surface a solid (Enclose, or Thicken), check it appears under Parts "
                   "(not Surfaces), and re-export.",
        "rename": "In Onshape, right-click the part in the Parts list > Properties (or rename the instance in the "
                  "assembly list) and give it a meaningful name; then Export again.",
        "units": "In Onshape's Export dialog tick 'Use custom units for export' and choose Millimeter "
                 "(unticked, STEP defaults to metres).",
        "frame": "Export the plug from the SAME Onshape Part Studio or Assembly in which it sits in front of the "
                 "port (right-click the part > Export), not from a separate Part Studio at the origin.",
    },
    "any": {
        "surface": "In CAD, make the body a closed solid (stitch/knit the surfaces, or thicken) and re-export it as a solid.",
        "rename": "In CAD, rename the part/component to a meaningful, unique name and re-export.",
        "units": "Set the document or export units to millimetres and re-export.",
        "frame": "Re-export the plug from the same CAD document as the enclosure without moving it to the origin.",
    },
}


def _cad(vendor):
    v = vendor.lower()
    return "fusion" if ("autodesk" in v or "fusion" in v) else "onshape" if "onshape" in v else "any"


def diagnose(paths):
    rep = Report()
    loaded = []     # (slot, path, StepText, vendor)
    for slot, path in enumerate(paths, 1):
        info = {"slot": slot, "file": path}
        rep.files.append(info)
        try:
            st = StepText(path)
        except OSError as e:
            rep.add("blocker", "unreadable", path, f"cannot read the file: {e.strerror}",
                    "check the path and permissions")
            continue
        info["bytes"] = st.size
        if st.size == 0:
            rep.add("blocker", "empty_file", path, "the file is empty (0 bytes): the export or download did not finish",
                    "export the STEP again and wait for the download to complete before using it")
            continue
        if not st.is_step:
            rep.add("blocker", "not_step", path, "this is not a STEP (ISO 10303-21) text file",
                    "export as STEP (.step/.stp), not as the native CAD format, STL, or a zipped archive")
            continue
        vendor, schema, synthetic = classify(st.header)
        cad = _cad(vendor)
        units = st.length_units()
        info.update({"schema": schema, "schema_raw": st.header["schema"], "originating_system": vendor,
                     "header": {k: st.header[k] for k in ("name", "time_stamp", "preprocessor_version",
                                                         "originating_system", "description")},
                     "synthetic_fixture": synthetic,
                     "length_units": [{"unit": u, "mm_per_unit": f} for u, f in units],
                     "instance_names": st.instance_names()[:50]})
        if schema not in ("AP203", "AP214", "AP242"):
            rep.add("warning", "schema_unknown", path, f"unrecognised STEP schema {st.header['schema']}",
                    "export as STEP AP214 or AP242")

        bodies = st.bodies()
        surf = [b for b in bodies if b[0] == "surface"]
        info["bodies_in_text"] = {"solid": sum(1 for b in bodies if b[0] == "solid"), "surface": len(surf)}
        for _, bname, prod in surf:
            who = " / ".join(x for x in (prod, bname) if x) or "an unnamed body"
            rep.add("blocker", "surface_body", path,
                    f"'{who}' is a surface body (open shell, no volume): motioncheck ignores it, so it is "
                    "neither checked as an obstacle nor usable as the moving part",
                    NEXT[cad]["surface"], product=prod, body=bname)
        if st.counts.get("GEOMETRIC_CURVE_SET"):
            rep.add("warning", "wireframe", path, f"{st.counts['GEOMETRIC_CURVE_SET']} wireframe/sketch item(s) "
                    "are in the file; they are ignored", "hide sketches before exporting (optional)")

        # length unit
        bad_units = [(u, f) for u, f in units if f is None]
        if bad_units:
            rep.add("blocker", "unknown_units", path, f"length unit not understood: {bad_units}",
                    NEXT[cad]["units"])
        if len({f for _, f in units}) > 1:
            rep.add("warning", "mixed_units", path, f"the file uses several length units: {units}",
                    NEXT[cad]["units"])

        if not bodies and not st.counts.get("PRODUCT"):
            rep.add("blocker", "no_solids", path, "the file holds no product and no body at all (an empty export)",
                    "select the bodies/components to export (or export the whole design) and export again")
            continue

        # load through the real loader
        try:
            asm = sl.load_step(path, slot=slot)
        except SystemExit as e:   # SetupError
            rep.add("blocker", "import_failed", path, getattr(e, "message", str(e)),
                    "re-export as STEP AP214 or AP242 with solid bodies")
            continue
        except Exception as e:  # noqa: BLE001 - the loader can fail outside SetupError (see proposed/)
            rep.add("blocker", "import_failed", path, f"the STEP loader failed: {type(e).__name__}: {e}",
                    "re-export as STEP AP214 or AP242 with solid bodies; if the file has bodies, report it")
            continue
        loaded.append((slot, path, st, vendor, asm, units, cad))
        info["solids"] = len(asm.leaves)
        info["placement_check"] = asm.load_check
        if not asm.leaves:
            rep.add("blocker", "no_solids", path, "the file holds no solid body, so there is nothing to check"
                    + (" (it holds only surface bodies)" if surf else ""),
                    NEXT[cad]["surface"] if surf else "export the bodies themselves (not sketches, drawings or an "
                    "empty selection) as STEP")
            continue
        if not asm.load_check.get("ok", False):
            rep.add("blocker", "placement_mismatch", path, f"the loader's placement cross-check failed: {asm.load_check}",
                    "re-export the assembly; if it persists, send the file to the motioncheck maintainers")
        box = _union_box([sl.bbox_tuple(lf.shape) for lf in asm.leaves])
        info["bbox_mm"] = [round(v, 3) for v in box]
        size = max(box[3] - box[0], box[4] - box[1], box[5] - box[2])
        info["largest_dimension_mm"] = round(size, 4)

        # was the unit converted to mm? compare loaded size with raw coordinates x factor
        raw = st.raw_extent()
        factors = [f for _, f in units if f]
        if factors and raw > 0:
            f = factors[0]
            ratio = size / raw
            converted = abs(math.log(max(ratio, 1e-12) / f)) < abs(math.log(max(ratio, 1e-12)))
            info["unit_conversion"] = {"file_unit": units[0][0], "mm_per_unit": f,
                                       "loaded_mm_over_raw": round(ratio, 4),
                                       "converted": bool(converted) if f != 1.0 else None}
            if f != 1.0:
                if converted:
                    rep.add("warning", "non_mm_units", path,
                            f"length unit is {units[0][0]} ({f:g} mm); the importer converted it to mm "
                            f"(loaded size / raw size = {ratio:.4g})",
                            "nothing to do for the check; to avoid confusion when measuring, export in mm: "
                            + NEXT[cad]["units"])
                else:
                    rep.add("blocker", "non_mm_units", path,
                            f"length unit is {units[0][0]} ({f:g} mm) but the loaded model was NOT scaled "
                            f"(loaded size / raw size = {ratio:.4g})", NEXT[cad]["units"])

        if size < MIN_MODEL_MM or size > MAX_MODEL_MM:
            rep.add("blocker", "implausible_size", path,
                    f"the whole model is {size:.4g} mm across (expected 1 mm to 2 m): almost certainly a unit "
                    "mistake (modelled in metres or inches in a mm document, or the wrong export unit)",
                    "measure one known dimension in CAD and compare; fix the document units or the model scale, "
                    "then re-export in mm")

        for lf in asm.leaves:
            vol, ok, free = _volume(lf.shape), BRepCheck_Analyzer(lf.shape, True).IsValid(), _free_edges(lf.shape)
            if vol <= 0 or free or not ok:
                why = ", ".join(x for x in (f"volume {vol:.4g} mm^3" if vol <= 0 else "",
                                            f"{free} free (unshared) edge(s)" if free else "",
                                            "fails the OCCT validity check" if not ok else "") if x)
                rep.add("blocker", "bad_solid", path, f"solid '{lf.path}' is not a closed valid solid: {why}",
                        NEXT[cad]["surface"], selector=asm.selector_for(lf.slot, lf.node_path))

        # multi-body occurrences: body names are not selectable
        per_node = {}
        for lf in asm.leaves:
            if "#" not in lf.label:      # '#' in a name is reported as a selector problem below
                per_node.setdefault(lf.node_path, []).append(lf)
        body_names = {}
        for kind, bname, prod in bodies:
            if kind == "solid":
                body_names.setdefault(prod, []).append(bname)
        for node, lfs in per_node.items():
            if len(lfs) > 1:
                prod = lfs[0].label
                names = body_names.get(prod) or body_names.get(prod.replace("_", " ")) or []
                rep.add("warning", "multi_body_occurrence", path,
                        f"'{node}' holds {len(lfs)} solids" + (f" (bodies {', '.join(n or '(unnamed)' for n in names)})"
                                                                 if names else "")
                        + "; they can only be selected together, body names are not selectors",
                        NEXT[cad]["rename"].replace("rename", "split").split(";")[0]
                        + "; put each body you need to move or name into its own component/part",
                        selector=asm.selector_for(slot, node))

        # Fusion version suffix in a selector of a single-part file
        if len(asm.leaves) and not any("/" in lf.node_path for lf in asm.leaves):
            for node in per_node:
                if VERSION_SUFFIX.search(node):
                    rep.add("warning", "version_suffix_name", path,
                            f"the selector '{node}' ends with a Fusion version suffix; it changes on every save "
                            "(v2 -> v3) and the rule would stop matching",
                            f"use '@{slot}:*' for a file that holds just this one part, or export it as a named "
                            "component inside the enclosure design", selector=node)

    if not loaded:
        return rep

    # --- names across all files (one scene, like the rule sees it)
    scene = sl.Assembly(source=" + ".join(p for _, p, *_ in loaded), sha256="", root_label="",
                        files=[(s, p, "") for s, p, *_ in loaded])
    for _, _, _, _, asm, *_ in loaded:
        scene.leaves.extend(asm.leaves)
    cad_of = {s: cad for s, _, _, _, _, _, cad in loaded}
    file_of = {s: p for s, p, *_ in loaded}   # (Leaf.file is not used: older loaders stored the solid path there)
    label_count, label_sel = {}, {}
    nodes = {}
    for lf in scene.leaves:
        nodes.setdefault((lf.slot, lf.node_path), []).append(lf)
    for lf in scene.leaves:
        sel = scene.selector_for(lf.slot, lf.node_path)
        if sel not in label_sel.setdefault(lf.label, []):   # one entry per occurrence, not per body
            label_sel[lf.label].append(sel)
            label_count[lf.label] = label_count.get(lf.label, 0) + 1
        row = {"selector": sel, "slot": lf.slot, "path": lf.path, "label": lf.label,
               "bbox_mm": list(sl.bbox_tuple(lf.shape)), "round_trip": "ok"}
        try:
            got = scene.select(sel, single=True)
            if [id(g) for g in got] != [id(lf)]:
                row["round_trip"] = f"selects {len(got)} solids"
        except SystemExit as e:
            row["round_trip"] = "error: " + getattr(e, "message", str(e))
        rep.solids.append(row)
        multi_body = "#" not in lf.label and len(nodes.get((lf.slot, lf.node_path), ())) > 1
        if "#" in lf.label:
            twins = [o for o in scene.leaves if o is not lf and o.slot == lf.slot and o.node_path == lf.node_path]
            if twins:
                rep.add("blocker", "selector_collision", file_of[lf.slot], f"the name '{lf.label}' contains '#', which "
                        f"the loader treats as a body index: its selector '{sel}' also selects "
                        f"{', '.join(repr(t.label) for t in twins)}, so a rule naming it would silently move or "
                        "stop on several parts", NEXT[cad_of[lf.slot]]["rename"] + " Do not use '#' in names.",
                        selector=sel)
                continue
        if row["round_trip"] != "ok" and not multi_body:  # multi-body is reported per file above
            rep.add("warning", "selector_round_trip", file_of[lf.slot], f"the printed selector '{sel}' for solid "
                    f"'{lf.path}' does not select exactly that solid ({row['round_trip']})",
                    NEXT[cad_of[lf.slot]]["rename"] + " Avoid '#', '[', ']', '/', '*', '?' in names.",
                    selector=sel)
    seen_default = set()
    for lf in scene.leaves:
        for seg in lf.node_path.split("/"):
            name = sl._strip_index(seg) if "[" in seg and seg.endswith("]") else seg
            why = default_name_reason(name)
            key = (lf.slot, name)
            if why and key not in seen_default:
                seen_default.add(key)
                code = "unnamed" if why == "empty name" else "default_name"
                rep.add("warning", code, file_of[lf.slot], f"'{name}' is a {why}: you will not recognise it in "
                        "`motioncheck parts` or the report", NEXT[cad_of[lf.slot]]["rename"],
                        selector=scene.selector_for(lf.slot, lf.node_path))
    for lab, n in label_count.items():
        if n > 1:
            sels = label_sel[lab]
            rep.add("warning", "duplicate_name", "", f"name '{lab}' is shared by {n} parts; use the exact "
                    f"selectors: {', '.join(sels[:6])}{f' ... ({len(sels) - 6} more)' if len(sels) > 6 else ''} "
                    "(indices follow export order and can change on re-export)",
                    "give each a unique name in CAD if you need to pick one of them (mover, stop)",
                    selectors=sels)

    # --- frame sanity: file 1 = enclosure, later files = plugs
    if len(loaded) > 1:
        slot1 = loaded[0]
        if slot1[4].leaves:
            enc = _union_box([sl.bbox_tuple(lf.shape) for lf in slot1[4].leaves])
            ediag = _diag(enc)
            for s, p, _, _, asm, _, cad in loaded[1:]:
                if not asm.leaves:
                    continue
                pb = _union_box([sl.bbox_tuple(lf.shape) for lf in asm.leaves])
                gap = _box_gap(enc, pb)
                near_limit = max(50.0, ediag)
                pdiag = _diag(pb)
                at_origin = _contains_origin(pb, 0.01 * pdiag + 0.01)
                overlaps = _overlaps(asm.leaves, slot1[4].leaves)
                rep.files[s - 1]["frame"] = {"gap_to_file1_mm": round(gap, 3), "limit_mm": round(near_limit, 3),
                                             "box_contains_origin": at_origin,
                                             "overlaps_in_drawn_pose": overlaps}
                where = (f"file {s}'s box [{' '.join(f'{v:.1f}' for v in pb)}] vs file 1's box "
                         f"[{' '.join(f'{v:.1f}' for v in enc)}]")
                ov = "; ".join(f"{o['part']} overlaps {o['obstacle']} by {o['volume_mm3']:.3g} mm^3" for o in overlaps[:3])
                if gap > near_limit:
                    msg = (f"file {s}'s parts are {gap:.1f} mm from file 1's box (limit {near_limit:.0f} mm): "
                           f"the two exports do not share one frame ({where})")
                    if at_origin:
                        msg += f"; file {s} sits on the origin, as if it was exported at its own origin"
                    rep.add("blocker", "frame_mismatch", p, msg, NEXT[cad]["frame"], gap_mm=round(gap, 3))
                elif at_origin and overlaps:
                    rep.add("blocker", "frame_mismatch", p,
                            f"file {s} sits on the origin and cuts into file 1's parts in the drawn pose ({ov}): "
                            f"it looks moved to the origin, not exported in the enclosure's frame ({where})",
                            NEXT[cad]["frame"])
                elif at_origin:
                    rep.add("warning", "frame_suspect", p, f"file {s}'s box contains the origin ({where}); if the "
                            "plug was exported at its own origin the check is meaningless. Confirm that the plug "
                            "really sits there in the enclosure design", NEXT[cad]["frame"])
                elif overlaps:
                    rep.add("warning", "plug_overlaps", p, f"in the drawn pose {ov}. A seated plug should only "
                            "touch its receptacle; a parked plug should touch nothing. Check the export frame and "
                            "the pose", NEXT[cad]["frame"])
    return rep


# ---------------------------------------------------------------- output
def render(rep):
    out = []
    for f in rep.files:
        out.append(f"[{f['slot']}] {f['file']}")
        if "schema" in f:
            h = f["header"]
            out.append(f"    STEP {f['schema']}; from {f['originating_system']} "
                       f"(originating_system '{h['originating_system']}', preprocessor '{h['preprocessor_version']}')"
                       + ("  [SYNTHETIC FIXTURE, not a vendor export]" if f.get("synthetic_fixture") else ""))
            u = ", ".join(f"{x['unit']} ({x['mm_per_unit']} mm)" for x in f["length_units"]) or "none declared"
            conv = f.get("unit_conversion", {})
            cv = "" if conv.get("converted") is None else ("; converted to mm on import" if conv["converted"]
                                                         else "; NOT converted on import")
            out.append(f"    length unit: {u}{cv}")
        if "solids" in f:
            b = f.get("bbox_mm")
            out.append(f"    {f['solids']} solid(s)" + (f", {f['bodies_in_text']['surface']} surface body(ies)"
                                                       if f.get('bodies_in_text', {}).get('surface') else "")
                       + (f"; model box [{' '.join(f'{v:.2f}' for v in b)}] mm, largest dimension "
                          f"{f['largest_dimension_mm']:.4g} mm" if b else ""))
    blockers = [p for p in rep.problems if p["severity"] == "blocker"]
    warns = [p for p in rep.problems if p["severity"] != "blocker"]
    # say so explicitly when the frame check passed (silence read as "not checked")
    for i, f in enumerate(rep.files[1:], start=2):
        fr = f.get("frame")
        if fr and not any(p["code"].startswith("frame") and p.get("file") == f.get("file") for p in rep.problems):
            out.append(f"  frame: file {i} ({os.path.basename(f['file'])}) shares file 1's frame: its box is "
                       f"{fr['gap_to_file1_mm']:.3f} mm from the enclosure's box (limit {fr['limit_mm']:.3f} mm)")
    for title, group in (("BLOCKING", blockers), ("WARNING", warns)):
        for p in group:
            where = f" ({os.path.basename(p['file'])})" if p.get("file") else ""
            out.append(f"\n{title} {p['code']}{where}: {p['message']}")
            out.append(f"  next step in CAD: {p['next_step']}")
    if rep.solids:
        rows = rep.solids if len(rep.solids) <= 30 else [r for r in rep.solids if r["round_trip"] != "ok"]
        out.append("\nselectors (copy exactly; round trip = the selector picks exactly that solid)"
                   + ("" if rows is rep.solids else f": {len(rep.solids)} solids, showing only the "
                      f"{len(rows)} that do not round-trip; `motioncheck parts` lists all") + ":")
        for r in rows:
            tag = "" if r["round_trip"] == "ok" else f"   <- {r['round_trip']}"
            out.append(f"  {r['selector']}  ({r['slot']}){tag}")
    if rep.blocked:
        out.append(f"\nNOT READY: {len(blockers)} blocking problem(s), {len(warns)} warning(s). Fix the blocking "
                   "ones in CAD and export again.")
    else:
        out.append(f"\nREADY to check ({len(warns)} warning(s)). Next: motioncheck parts "
                   + " ".join(os.path.basename(f['file']) for f in rep.files))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="motioncheck doctor", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", nargs="+", help="STEP files: the enclosure first, then the plug export(s)")
    ap.add_argument("--json", action="store_true", help="machine-readable report")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return EXIT_USAGE if e.code else 0
    missing = [p for p in a.step if not os.path.exists(p)]
    if missing:
        print(f"error: no such file: {', '.join(missing)}", file=sys.stderr)
        return EXIT_USAGE
    rep = diagnose([os.path.expanduser(p) for p in a.step])
    code = EXIT_BLOCKED if rep.blocked else EXIT_READY
    if a.json:
        print(json.dumps({"ready": not rep.blocked, "exit_code": code, "files": rep.files,
                          "problems": rep.problems, "solids": rep.solids}, indent=1, ensure_ascii=False))
    else:
        print(render(rep))
    return code


if __name__ == "__main__":
    sys.exit(main())
