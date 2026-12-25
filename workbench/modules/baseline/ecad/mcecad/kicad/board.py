"""Read the mechanically relevant content of a KiCad ``.kicad_pcb`` (KiCad 6 to 10 s-expression boards).

Frames
------
* KiCad file frame: x right, y DOWN, millimetres, angles counter-clockwise as seen on screen.
* Board frame (used everywhere else): X = x, Y = -y, Z up from the bottom face of the board; the component (front, F.Cu)
  side faces +Z. This is the frame of KiCad's own STEP export without an origin option.

A footprint's items are stored in the footprint's local frame (already flipped for bottom-side footprints); a local point
(lx, ly) lands on the board at x + lx cos(r) + ly sin(r), y - lx sin(r) + ly cos(r) (file frame). Pad angles in the file
are absolute (they already include the footprint rotation).

Nothing here guesses silently: every interpretation choice is recorded as a note, every item that is not interpreted is
listed, and outline problems make the outline unusable instead of being repaired.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field

from .. import geom2d as g
from ..errors import InputError
from . import sexpr
from .sexpr import find, find1, is_quoted, uq

NUM = re.compile(r"[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][-+]?[0-9]+)?\Z")

# KiCad board file format dates (``(version N)``) and the KiCad release series that writes them.
VERSION_SERIES = [
    (20211014, "6"),     # 6.0 release format
    (20221018, "7"),     # 7.0
    (20240108, "8"),     # 8.0
    (20241229, "9"),     # 9.0
    (20250801, "10"),    # 10.0 development and release formats (10.0.8 writes 20260206)
]

GRAPHIC_KINDS = ("line", "arc", "circle", "rect", "poly", "curve")
OUTLINE_LAYER = "Edge.Cuts"


def num(tok, where: str) -> float:
    if not isinstance(tok, str):
        raise InputError(f"{where}: expected a number, found a list")
    t = uq(tok)
    if not NUM.match(t):
        raise InputError(f"{where}: {t!r} is not a number")
    v = float(t)
    if not math.isfinite(v) or abs(v) > 1e6:
        raise InputError(f"{where}: {t!r} is out of range")
    return v


def xy(node, head: str, where: str, required=True):
    n = find1(node, head)
    if n is None:
        if required:
            raise InputError(f"{where}: missing ({head} ...)")
        return None
    if len(n) < 3:
        raise InputError(f"{where}: malformed ({head} ...)")
    return num(n[1], where), num(n[2], where)


def layer_of(node):
    n = find1(node, "layer")
    if n is not None and len(n) > 1 and isinstance(n[1], str):
        return uq(n[1])
    return None


def flag(node, head):
    """KiCad 8+ ``(head yes)`` / KiCad 6-7 bare token ``head``."""
    n = find1(node, head)
    if n is not None:
        return len(n) < 2 or uq(n[1]) not in ("no", "false")
    return any(isinstance(t, str) and t == head for t in node[1:])


@dataclass
class Pad:
    number: str
    type: str                  # thru_hole | np_thru_hole | smd | connect
    shape: str
    x: float                   # board frame
    y: float
    angle: float               # absolute, degrees CCW (board frame)
    size: tuple
    drill: tuple | None        # (w, h) or None
    layers: tuple
    net: str | None

    def as_dict(self):
        return {"number": self.number, "type": self.type, "shape": self.shape, "xy": [round(self.x, 6), round(self.y, 6)],
                "angle_deg": round(self.angle, 6), "size": [round(v, 6) for v in self.size],
                "drill": None if self.drill is None else [round(v, 6) for v in self.drill], "net": self.net}


@dataclass
class Hole:
    ref: str
    pad: str
    x: float
    y: float
    diameter: float
    slot_length: float         # 0 for a round hole; else the overall length of the slot
    angle: float
    plated: bool
    kind: str                  # mounting | tooling | locating | component | via
    kind_basis: str
    pad_size: tuple = (0.0, 0.0)
    net: str | None = None
    footprint: str = ""

    @property
    def name(self):
        return f"{self.ref}.{self.pad}" if self.pad else self.ref

    def as_dict(self):
        return {"name": self.name, "ref": self.ref, "pad": self.pad, "xy": [round(self.x, 6), round(self.y, 6)],
                "diameter_mm": round(self.diameter, 6), "slot_length_mm": round(self.slot_length, 6),
                "angle_deg": round(self.angle, 6), "plated": self.plated, "kind": self.kind, "kind_basis": self.kind_basis,
                "pad_size_mm": [round(v, 6) for v in self.pad_size], "net": self.net, "footprint": self.footprint}


@dataclass
class ModelRef:
    path: str                  # as written in the board file
    offset: tuple = (0.0, 0.0, 0.0)     # mm
    scale: tuple = (1.0, 1.0, 1.0)
    rotate: tuple = (0.0, 0.0, 0.0)     # degrees
    hidden: bool = False
    opacity: float | None = None
    notes: list = field(default_factory=list)

    def as_dict(self):
        return {"path": self.path, "offset_mm": list(self.offset), "scale": list(self.scale), "rotate_deg": list(self.rotate),
                "hidden": self.hidden, "opacity": self.opacity, "notes": self.notes}


@dataclass
class Footprint:
    ref: str
    lib_id: str
    value: str
    x: float                   # board frame
    y: float
    rot: float                 # degrees CCW in the board frame (KiCad's footprint orientation)
    side: str                  # top | bottom
    kx: float = 0.0            # KiCad file coordinates of the anchor
    ky: float = 0.0
    attrs: frozenset = frozenset()
    properties: dict = field(default_factory=dict)
    pads: list = field(default_factory=list)
    courtyard: list = field(default_factory=list)       # Loops in the board frame
    courtyard_note: str = ""
    fab_bbox: tuple | None = None
    models: list = field(default_factory=list)
    locked: bool = False
    uuid: str = ""
    index: int = 0

    def local_to_board(self, lx: float, ly: float):
        """A point of the footprint's stored local frame (file convention, y down) in the board frame."""
        a = math.radians(self.rot)
        c, s = math.cos(a), math.sin(a)
        fx = self.kx + lx * c + ly * s
        fy = self.ky - lx * s + ly * c
        return fx, -fy

    @property
    def dnp(self):
        return "dnp" in self.attrs

    @property
    def board_only(self):
        return "board_only" in self.attrs

    @property
    def mounting_type(self):
        return "through_hole" if "through_hole" in self.attrs else "smd" if "smd" in self.attrs else "unspecified"

    def courtyard_polygon(self):
        if not self.courtyard:
            return None
        return max(self.courtyard, key=lambda lp: lp.area).points(0.01)

    def as_dict(self, full=True):
        d = {"ref": self.ref, "footprint": self.lib_id, "value": self.value,
             "position_mm": [round(self.x, 6), round(self.y, 6)], "kicad_at": [self.kx, self.ky, self.rot],
             "rotation_deg": self.rot, "side": self.side, "attributes": sorted(self.attrs), "dnp": self.dnp,
             "mounting_type": self.mounting_type, "models": [m.as_dict() for m in self.models],
             "courtyard_note": self.courtyard_note, "locked": self.locked}
        if full:
            d["courtyard"] = [lp.as_dict() for lp in self.courtyard]
            d["pads"] = [p.as_dict() for p in self.pads]
            d["properties"] = self.properties
            d["fab_bbox"] = None if self.fab_bbox is None else [round(v, 6) for v in self.fab_bbox]
        return d


@dataclass
class Keepout:
    name: str
    owner: str                 # "board" or a footprint reference
    layers: tuple
    rules: dict                # tracks/vias/pads/copperpour/footprints -> allowed | not_allowed
    loops: list

    def as_dict(self):
        return {"name": self.name, "owner": self.owner, "layers": list(self.layers), "rules": self.rules,
                "polygons": [lp.as_dict() for lp in self.loops]}


@dataclass
class Outline:
    outer: g.Loop | None = None
    cutouts: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    pieces: int = 0

    @property
    def usable(self):
        return self.outer is not None and not self.problems

    def as_dict(self):
        return {"usable": self.usable, "problems": self.problems, "warnings": self.warnings, "pieces": self.pieces,
                "outer": None if self.outer is None else self.outer.as_dict(),
                "cutouts": [c.as_dict() for c in self.cutouts],
                "bbox": None if self.outer is None else [round(v, 6) for v in self.outer.bbox()],
                "area_mm2": None if self.outer is None else round(self.outer.area - sum(c.area for c in self.cutouts), 6)}


@dataclass
class Board:
    path: str
    sha256: str
    size: int
    version: int = 0
    generator: str = ""
    generator_version: str = ""
    series: str = ""
    title_block: dict = field(default_factory=dict)
    thickness_general: float | None = None
    stackup: list = field(default_factory=list)
    thickness_stackup: float | None = None
    copper_layers: list = field(default_factory=list)
    aux_origin: tuple | None = None
    grid_origin: tuple | None = None
    outline: Outline = field(default_factory=Outline)
    footprints: dict = field(default_factory=dict)
    holes: list = field(default_factory=list)
    keepouts: list = field(default_factory=list)
    via_count: int = 0
    via_min_drill: float | None = None
    notes: list = field(default_factory=list)
    uninterpreted: dict = field(default_factory=dict)      # record name -> count (records that carry no mechanical data)
    unsupported: list = field(default_factory=list)        # items that may carry mechanical data and were not read
    has_variants: bool = False
    embedded_files: list = field(default_factory=list)

    @property
    def thickness(self) -> float:
        """Nominal board thickness used for geometry: the general thickness, else the stackup sum, else 1.6 (noted)."""
        if self.thickness_general is not None:
            return self.thickness_general
        if self.thickness_stackup is not None:
            return self.thickness_stackup
        return 1.6

    @property
    def thickness_basis(self) -> str:
        if self.thickness_general is not None:
            return "declared: board file (general (thickness))"
        if self.thickness_stackup is not None:
            return "declared: sum of the board file's stackup layers"
        return "assumed: 1.6 mm, the board file states no thickness"

    def mounting_holes(self):
        return [h for h in self.holes if h.kind == "mounting"]

    def identity(self) -> dict:
        tb = self.title_block
        return {"file": self.path, "sha256": self.sha256, "bytes": self.size, "title": tb.get("title", ""),
                "revision": tb.get("rev", ""), "date": tb.get("date", ""), "company": tb.get("company", ""),
                "kicad_format_version": self.version, "generator": self.generator,
                "generator_version": self.generator_version, "kicad_series": self.series,
                "mechanical_fingerprint": self.fingerprint()["all"]}

    def fingerprint(self) -> dict:
        """SHA-256 fingerprints of the mechanically relevant content, by category, so that a revision change can be
        attributed (outline, holes, placements, models, keepouts, thickness). Routing, silkscreen and nets do not count."""
        def r(v):
            return round(v, 4)

        def loop_key(lp):
            return [[p.kind] + [[r(q[0]), r(q[1])] for q in p.pts] for p in lp.prims]
        cats = {
            "thickness": [self.thickness],
            "outline": {"outer": loop_key(self.outline.outer) if self.outline.outer else None,
                        "cutouts": sorted(json.dumps(loop_key(c)) for c in self.outline.cutouts),
                        "problems": self.outline.problems},
            "holes": sorted([h.ref, h.pad, r(h.x), r(h.y), r(h.diameter), r(h.slot_length), h.plated] for h in self.holes
                            if h.kind != "via"),
            "placements": sorted([f.ref, f.lib_id, f.side, r(f.x), r(f.y), r(f.rot % 360), sorted(f.attrs)]
                                 for f in self.footprints.values()),
            "models": sorted([f.ref, [[m.path, list(m.offset), list(m.scale), list(m.rotate), m.hidden] for m in f.models]]
                             for f in self.footprints.values()),
            "courtyards": sorted([f.ref, [loop_key(lp) for lp in f.courtyard]] for f in self.footprints.values()),
            "keepouts": sorted(json.dumps([k.owner, k.rules, [loop_key(lp) for lp in k.loops]]) for k in self.keepouts),
        }
        out = {k: hashlib.sha256(json.dumps(v, sort_keys=True).encode()).hexdigest() for k, v in cats.items()}
        out["all"] = hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest()
        return out

    def summary(self) -> dict:
        kinds = {}
        for h in self.holes:
            kinds[h.kind] = kinds.get(h.kind, 0) + 1
        return {"identity": self.identity(), "thickness_mm": self.thickness, "thickness_basis": self.thickness_basis,
                "thickness_general_mm": self.thickness_general, "thickness_stackup_mm": self.thickness_stackup,
                "copper_layers": self.copper_layers, "outline": self.outline.as_dict(), "footprints": len(self.footprints),
                "holes_by_kind": kinds, "vias": self.via_count, "keepouts": len(self.keepouts),
                "aux_origin_board_frame": self.aux_origin, "grid_origin_board_frame": self.grid_origin,
                "notes": self.notes, "uninterpreted_records": self.uninterpreted, "unsupported": self.unsupported,
                "variants_present": self.has_variants, "embedded_files": self.embedded_files}


# ----------------------------------------------------------------------------------------------------------------------
def series_of(version: int, generator_version: str) -> str:
    if generator_version:
        m = re.match(r"(\d+)", generator_version)
        if m:
            return m.group(1)
    s = ""
    for v, name in VERSION_SERIES:
        if version >= v:
            s = name
    return s or ("5 or earlier" if version else "")


def _graphic_prims(node, to_board, where: str):
    """Primitives (board frame) of one graphic record (gr_* or fp_*), or (None, reason)."""
    head = node[0]
    kind = head.split("_", 1)[-1]
    if kind not in GRAPHIC_KINDS:
        return None, f"{where}: {head} is not a shape"
    if kind == "line":
        a, b = xy(node, "start", where), xy(node, "end", where)
        return [g.Prim("seg", (to_board(*a), to_board(*b)), where)], None
    if kind == "arc":
        if find1(node, "mid") is None:
            return None, f"{where}: {head} without (mid ...) (KiCad 5 arc form) is not supported"
        a, m, b = xy(node, "start", where), xy(node, "mid", where), xy(node, "end", where)
        return [g.Prim("arc", (to_board(*a), to_board(*m), to_board(*b)), where)], None
    if kind == "circle":
        c, e = xy(node, "center", where), xy(node, "end", where)
        r = math.hypot(e[0] - c[0], e[1] - c[1])
        cb = to_board(*c)
        return [g.Prim("circle", (cb, (r, 0.0)), where)], None
    if kind == "rect":
        a, b = xy(node, "start", where), xy(node, "end", where)
        x1, x2 = sorted((a[0], b[0]))
        y1, y2 = sorted((a[1], b[1]))
        rad_n = find1(node, "radius")
        rad = num(rad_n[1], where) if rad_n is not None and len(rad_n) > 1 else 0.0
        rad = min(rad, (x2 - x1) / 2, (y2 - y1) / 2)
        if rad <= 1e-9:
            corners = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
            return [g.Prim("seg", (to_board(*corners[i]), to_board(*corners[(i + 1) % 4])), where) for i in range(4)], None
        k = rad * (1 - math.sqrt(0.5))
        pr = []
        pts = [((x1 + rad, y1), (x2 - rad, y1)), ((x2, y1 + rad), (x2, y2 - rad)), ((x2 - rad, y2), (x1 + rad, y2)),
               ((x1, y2 - rad), (x1, y1 + rad))]
        mids = [(x2 - k, y1 + k), (x2 - k, y2 - k), (x1 + k, y2 - k), (x1 + k, y1 + k)]
        for i, (s, e) in enumerate(pts):
            pr.append(g.Prim("seg", (to_board(*s), to_board(*e)), where))
            nxt = pts[(i + 1) % 4][0]
            pr.append(g.Prim("arc", (to_board(*e), to_board(*mids[i]), to_board(*nxt)), where))
        return pr, None
    if kind == "poly":
        pts = find1(node, "pts")
        if pts is None:
            return None, f"{where}: {head} without (pts ...)"
        out, prev, first = [], None, None
        verts = []
        for q in pts[1:]:
            if isinstance(q, list) and q and q[0] == "xy":
                verts.append(("xy", (num(q[1], where), num(q[2], where))))
            elif isinstance(q, list) and q and q[0] == "arc":
                verts.append(("arc", (xy(q, "start", where), xy(q, "mid", where), xy(q, "end", where))))
            else:
                return None, f"{where}: {head} has an unsupported point record"
        for kind_v, v in verts:
            if kind_v == "xy":
                if prev is not None:
                    out.append(g.Prim("seg", (to_board(*prev), to_board(*v)), where))
                first = first or v
                prev = v
            else:
                s, m, e = v
                if prev is not None and g.dist(prev, s) > 1e-9:
                    out.append(g.Prim("seg", (to_board(*prev), to_board(*s)), where))
                first = first or s
                out.append(g.Prim("arc", (to_board(*s), to_board(*m), to_board(*e)), where))
                prev = e
        if prev is not None and first is not None and g.dist(prev, first) > 1e-9:
            out.append(g.Prim("seg", (to_board(*prev), to_board(*first)), where))
        return out, None
    if kind == "curve":
        pts = find1(node, "pts")
        ctl = [(num(q[1], where), num(q[2], where)) for q in pts[1:] if isinstance(q, list) and q and q[0] == "xy"]
        if len(ctl) != 4:
            return None, f"{where}: {head} must have four control points"
        return [g.Prim("bezier", tuple(to_board(*c) for c in ctl), where)], None
    return None, f"{where}: {head} not interpreted"


def _zone_loops(z, to_board, where):
    loops = []
    for poly in find(z, "polygon"):
        prims, why = _graphic_prims(["gr_poly"] + poly[1:], to_board, where)
        if prims is None:
            return None, why
        res = g.chain(prims)
        if res.problems:
            return None, f"{where}: keepout polygon is not closed"
        loops += res.loops
    return loops, None


def _keepout(z, to_board, owner, where):
    ko = find1(z, "keepout")
    if ko is None:
        return None, None
    rules = {}
    for r in ko[1:]:
        if isinstance(r, list) and len(r) > 1:
            rules[r[0]] = uq(r[1])
    layers = []
    for head in ("layer", "layers"):
        n = find1(z, head)
        if n is not None:
            layers += [uq(t) for t in n[1:] if isinstance(t, str)]
    name_n = find1(z, "name")
    name = uq(name_n[1]) if name_n is not None and len(name_n) > 1 else ""
    loops, why = _zone_loops(z, to_board, where)
    if loops is None:
        return None, why
    return Keepout(name, owner, tuple(layers), rules, loops), None


def _model(m, where, notes):
    ref = ModelRef(uq(m[1]) if len(m) > 1 and isinstance(m[1], str) else "")

    def xyz(head):
        n = find1(m, head)
        if n is None:
            return None
        v = find1(n, "xyz")
        if v is None or len(v) < 4:
            raise InputError(f"{where}: malformed ({head} (xyz ...)) in a model")
        return tuple(num(t, where) for t in v[1:4])
    off = xyz("offset")
    legacy = xyz("at")
    if off is not None:
        ref.offset = off
    elif legacy is not None:
        ref.offset = tuple(v * 25.4 for v in legacy)
        ref.notes.append("legacy (at (xyz ...)) offset in inches converted to mm (x25.4)")
    sc = xyz("scale")
    if sc is not None:
        ref.scale = sc
    rt = xyz("rotate")
    if rt is not None:
        ref.rotate = rt
    ref.hidden = flag(m, "hide")
    op = find1(m, "opacity")
    if op is not None and len(op) > 1:
        ref.opacity = num(op[1], where)
    if any(abs(s - 1.0) > 1e-9 for s in ref.scale):
        ref.notes.append(f"non-unity model scale {ref.scale}")
    return ref


MOUNT_LIB = re.compile(r"mountinghole|mounting_hole|mount_hole|standoff", re.I)
MOUNT_REF = re.compile(r"^(H|MH|MTG|HOLE|MOUNT)\d+$", re.I)


def _classify_hole(fp: Footprint, pad: Pad, npads_with_drill: int) -> tuple:
    d = min(pad.drill)
    if MOUNT_LIB.search(fp.lib_id) and d >= 1.0:
        return "mounting", "inferred: footprint library name"
    if MOUNT_REF.match(fp.ref) and d >= 1.5 and npads_with_drill <= 9:
        return "mounting", "inferred: reference prefix and hole size"
    if pad.type == "np_thru_hole":
        if fp.board_only or ("exclude_from_bom" in fp.attrs and len(fp.pads) == 1):
            return "tooling", "inferred: non-plated hole of a board-only footprint"
        return "locating", "inferred: non-plated hole of a component footprint (locating peg or boss)"
    return "component", "inferred: plated hole of a component footprint"


ROOT_KNOWN_NONMECH = {"version", "generator", "generator_version", "general", "paper", "title_block", "layers", "setup",
                      "property", "net", "segment", "arc", "via", "zone", "group", "generated", "gr_text", "gr_text_box",
                      "dimension", "image", "target", "table", "barcode", "point", "embedded_fonts", "embedded_files",
                      "variants", "footprint", "gr_line", "gr_rect", "gr_circle", "gr_arc", "gr_poly", "gr_curve", "gr_bbox"}


def load_board(path: str) -> Board:
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as e:
        raise InputError(f"cannot read board {path}: {e.strerror or e}") from e
    return parse_board(data, path)


def parse_board(data: bytes, path: str = "<memory>") -> Board:
    b = Board(path=path, sha256=hashlib.sha256(data).hexdigest(), size=len(data))
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise InputError(f"board {path}: not UTF-8 text ({e})") from e
    if text.lstrip().startswith("PCBNEW-BOARD"):
        raise InputError(f"board {path}: legacy KiCad 4 board format; open and save it in KiCad 6 or later")
    try:
        root = sexpr.parse(text)
    except sexpr.ParseError as e:
        raise InputError(f"board {path}: {e}") from e
    if not root or root[0] != "kicad_pcb":
        raise InputError(f"board {path}: top-level form is not (kicad_pcb ...)")
    if find(root, "module"):
        raise InputError(f"board {path}: KiCad 5 (module ...) footprints; open and save the board in KiCad 6 or later")
    v = find1(root, "version")
    if v is not None and len(v) > 1 and isinstance(v[1], str) and uq(v[1]).isdigit():
        b.version = int(uq(v[1]))
    gn = find1(root, "generator")
    b.generator = uq(gn[1]) if gn is not None and len(gn) > 1 else ""
    gv = find1(root, "generator_version")
    b.generator_version = uq(gv[1]) if gv is not None and len(gv) > 1 else ""
    b.series = series_of(b.version, b.generator_version)
    if b.version and b.version < 20211014:
        raise InputError(f"board {path}: format version {b.version} predates KiCad 6 (20211014); not supported")
    tb = find1(root, "title_block")
    if tb is not None:
        for it in tb[1:]:
            if isinstance(it, list) and len(it) > 1:
                key = it[0] if it[0] != "comment" else f"comment{uq(it[1])}"
                b.title_block[key] = uq(it[-1])
    gen = find1(root, "general")
    if gen is not None and find1(gen, "thickness") is not None:
        b.thickness_general = num(find1(gen, "thickness")[1], "general thickness")
    setup = find1(root, "setup")
    if setup is not None:
        st = find1(setup, "stackup")
        if st is not None:
            total = 0.0
            have = False
            for ly in find(st, "layer"):
                nm = uq(ly[1]) if len(ly) > 1 and isinstance(ly[1], str) else "?"
                typ_n = find1(ly, "type")
                th_n = find1(ly, "thickness")
                mat_n = find1(ly, "material")
                th = num(th_n[1], f"stackup {nm}") if th_n is not None and len(th_n) > 1 else None
                b.stackup.append({"name": nm, "type": uq(typ_n[1]) if typ_n is not None else "",
                                  "thickness_mm": th, "material": uq(mat_n[1]) if mat_n is not None else ""})
                if th is not None:
                    total += th
                    have = True
            if have:
                b.thickness_stackup = round(total, 6)
        ax = xy(setup, "aux_axis_origin", "setup", required=False)
        if ax is not None:
            b.aux_origin = (ax[0], -ax[1])
        gr = xy(setup, "grid_origin", "setup", required=False)
        if gr is not None:
            b.grid_origin = (gr[0], -gr[1])
    if b.thickness_general is not None and b.thickness_stackup is not None and \
            abs(b.thickness_general - b.thickness_stackup) > 0.005:
        b.notes.append(f"general thickness {b.thickness_general} mm differs from the stackup sum {b.thickness_stackup} mm; "
                       f"the general thickness is used")
    if b.thickness_general is None and b.thickness_stackup is None:
        b.notes.append("the board file states no thickness; 1.6 mm assumed")
    lay = find1(root, "layers")
    if lay is not None:
        b.copper_layers = [uq(x[1]) for x in lay[1:] if isinstance(x, list) and len(x) > 1 and uq(x[1]).endswith(".Cu")]
    b.has_variants = bool(find(root, "variants"))
    emb = find1(root, "embedded_files")
    if emb is not None:
        for f in find(emb, "file"):
            nm, ty = find1(f, "name"), find1(f, "type")
            b.embedded_files.append({"name": uq(nm[1]) if nm is not None else "?", "type": uq(ty[1]) if ty is not None else "?"})

    def ident(x, y):
        return (x, -y)

    pieces = []
    for idx, item in enumerate(root[1:], 1):
        if not isinstance(item, list) or not item:
            continue
        head = item[0]
        if head not in ROOT_KNOWN_NONMECH:
            b.uninterpreted[head] = b.uninterpreted.get(head, 0) + 1
            if layer_of(item) == OUTLINE_LAYER:
                b.unsupported.append(f"root record ({head} ...) on Edge.Cuts is not interpreted")
            continue
        if head.startswith("gr_") and layer_of(item) == OUTLINE_LAYER:
            where = f"board {head} #{idx}"
            prims, why = _graphic_prims(item, ident, where)
            if prims is None:
                if head not in ("gr_text", "gr_text_box", "gr_bbox"):
                    b.outline.problems.append(why)
            else:
                pieces += prims
        elif head == "zone":
            k, why = _keepout(item, ident, "board", f"board zone #{idx}")
            if why:
                b.unsupported.append(why)
            elif k is not None:
                b.keepouts.append(k)
        elif head == "via":
            b.via_count += 1
            d = find1(item, "drill")
            if d is not None and len(d) > 1:
                dv = num(d[1], "via drill")
                b.via_min_drill = dv if b.via_min_drill is None else min(b.via_min_drill, dv)

    refs_seen = {}
    for n, node in enumerate(find(root, "footprint"), 1):
        fp, fp_pieces = _footprint(node, n, b)
        if fp.ref in refs_seen:
            b.notes.append(f"duplicate reference {fp.ref}: footprints #{refs_seen[fp.ref]} and #{n}; the second is "
                           f"kept as {fp.ref}#{n}")
            fp.ref = f"{fp.ref}#{n}"
        refs_seen[fp.ref] = n
        b.footprints[fp.ref] = fp
        pieces += fp_pieces
        drilled = [p for p in fp.pads if p.drill is not None]
        for p in drilled:
            d, D = min(p.drill), max(p.drill)
            kind, basis = _classify_hole(fp, p, len(drilled))
            b.holes.append(Hole(fp.ref, p.number, p.x, p.y, d, D if D - d > 1e-9 else 0.0,
                                p.angle + (90.0 if p.drill[1] > p.drill[0] else 0.0), p.type == "thru_hole", kind, basis,
                                p.size, p.net, fp.lib_id))
    b.outline = _build_outline(pieces, b.outline.problems)
    return b


def _build_outline(pieces, problems) -> Outline:
    out = Outline(problems=list(problems), pieces=len(pieces))
    if not pieces:
        out.problems.append("the board has no outline on Edge.Cuts")
        return out
    res = g.chain(pieces)
    out.warnings += res.warnings
    if res.problems:
        out.problems += res.problems
        return out
    loops = [lp.ccw() for lp in res.loops]
    if any(lp.area < 1e-6 for lp in loops):
        out.problems.append("the outline contains a loop without area")
        return out
    if g.loops_cross(loops):
        out.problems.append("the outline crosses itself")
        return out
    loops.sort(key=lambda lp: lp.area, reverse=True)
    outer = loops[0]
    outer_poly = outer.points(0.005)
    cut = []
    for lp in loops[1:]:
        p0 = lp.points(0.01)[0]
        if not g.point_in_polygon(p0, outer_poly):
            out.problems.append("more than one outer contour (several boards or a panel): select one board")
            return out
        cut.append(lp)
    for i, a in enumerate(cut):
        pa = a.points(0.01)[0]
        for j, c in enumerate(cut):
            if i != j and g.point_in_polygon(pa, c.points(0.01)):
                out.problems.append("a cutout lies inside another cutout (an island): not supported")
                return out
    out.outer = outer
    out.cutouts = [Loop_cw(c) for c in cut]
    return out


def Loop_cw(lp: g.Loop) -> g.Loop:  # noqa: N802 - cutouts are stored clockwise (holes)
    if lp.signed_area() <= 0:
        return lp
    return g.Loop([p.reversed() for p in reversed(lp.prims)], lp.max_gap)


def _footprint(node, n: int, b: Board):
    where = f"footprint #{n}"
    if len(node) < 2 or not isinstance(node[1], str):
        raise InputError(f"{where}: missing footprint name")
    lib_id = uq(node[1])
    props = {}
    for p in find(node, "property"):
        if len(p) >= 3 and isinstance(p[1], str) and isinstance(p[2], str):
            props[uq(p[1])] = uq(p[2])
    for t in find(node, "fp_text"):
        if len(t) >= 3 and isinstance(t[1], str) and isinstance(t[2], str):
            k = {"reference": "Reference", "value": "Value"}.get(uq(t[1]))
            if k:
                props.setdefault(k, uq(t[2]))
    ref = props.get("Reference", "")
    if not ref:
        ref = f"?{n}"
        b.notes.append(f"{where} ({lib_id}) has no reference; named {ref}")
    where = f"footprint {ref}"
    at = find1(node, "at")
    if at is None or len(at) < 3:
        raise InputError(f"{where}: missing (at ...)")
    kx, ky = num(at[1], where), num(at[2], where)
    rot = num(at[3], where) if len(at) > 3 and isinstance(at[3], str) else 0.0
    lay = layer_of(node)
    if lay not in ("F.Cu", "B.Cu"):
        raise InputError(f"{where}: footprint layer {lay!r} (expected F.Cu or B.Cu)")
    attr = find1(node, "attr")
    attrs = set(t for t in attr[1:] if isinstance(t, str)) if attr is not None else set()
    if flag(node, "dnp") or props.get("dnp", "").lower() in ("yes", "true", "1"):
        attrs.add("dnp")
    fp = Footprint(ref, lib_id, props.get("Value", ""), kx, -ky, rot, "top" if lay == "F.Cu" else "bottom", kx, ky,
                   frozenset(attrs), props, locked=flag(node, "locked"), index=n)
    u = find1(node, "uuid") or find1(node, "tstamp")
    fp.uuid = uq(u[1]) if u is not None and len(u) > 1 else ""
    to_board = fp.local_to_board
    for p in find(node, "pad"):
        if len(p) < 4:
            raise InputError(f"{where}: malformed pad")
        pnum = uq(p[1])
        pwhere = f"{where} pad {pnum}"
        pat = find1(p, "at")
        lx, ly = num(pat[1], pwhere), num(pat[2], pwhere)
        pang = num(pat[3], pwhere) if len(pat) > 3 and isinstance(pat[3], str) else 0.0
        sz = find1(p, "size")
        size = (num(sz[1], pwhere), num(sz[2], pwhere)) if sz is not None and len(sz) > 2 else (0.0, 0.0)
        drill = None
        d = find1(p, "drill")
        if d is not None:
            vals = [num(t, pwhere) for t in d[1:] if isinstance(t, str) and t != "oval"]
            if vals:
                drill = (vals[0], vals[1] if len(vals) > 1 else vals[0])
        lays = find1(p, "layers")
        net = find1(p, "net")
        X, Y = to_board(lx, ly)
        fp.pads.append(Pad(pnum, uq(p[2]), uq(p[3]), X, Y, pang, size, drill,
                           tuple(uq(t) for t in lays[1:]) if lays is not None else (),
                           uq(net[-1]) if net is not None and len(net) > 1 and isinstance(net[-1], str) else None))
    pieces = []
    crt_layer = "F.CrtYd" if fp.side == "top" else "B.CrtYd"
    fab_layer = "F.Fab" if fp.side == "top" else "B.Fab"
    crt, fab_pts = [], []
    for k, gnode in enumerate(node[2:], 1):
        if not isinstance(gnode, list) or not gnode:
            continue
        head = gnode[0]
        if head.startswith("fp_") and head[3:] in GRAPHIC_KINDS:
            gl = layer_of(gnode)
            if gl not in (OUTLINE_LAYER, crt_layer, fab_layer, "F.CrtYd", "B.CrtYd"):
                continue
            prims, why = _graphic_prims(gnode, to_board, f"{where} {head} #{k}")
            if prims is None:
                if gl == OUTLINE_LAYER:
                    b.outline.problems.append(why)
                elif gl == crt_layer:
                    fp.courtyard_note = f"courtyard item not interpreted ({why})"
                continue
            if gl == OUTLINE_LAYER:
                pieces += prims
            elif gl == crt_layer:
                crt += prims
            elif gl in ("F.CrtYd", "B.CrtYd"):
                fp.courtyard_note = (fp.courtyard_note + "; " if fp.courtyard_note else "") + \
                    f"courtyard drawn on {gl} while the footprint is on the {fp.side} side"
                crt += prims
            elif gl == fab_layer:
                for pr in prims:
                    fab_pts += pr.sample(0.05)
        elif head == "zone":
            # zones inside footprints are stored in board coordinates (verified with KiCad 10.0.8's pcbnew:
            # tests/test_kicad_parse.py), unlike the footprint's graphics and pads
            k_o, why = _keepout(gnode, lambda x, y: (x, -y), ref, f"{where} zone")
            if why:
                b.unsupported.append(why)
            elif k_o is not None:
                b.keepouts.append(k_o)
        elif head == "model":
            fp.models.append(_model(gnode, where, b.notes))
    if fab_pts:
        xs, ys = [p[0] for p in fab_pts], [p[1] for p in fab_pts]
        fp.fab_bbox = (min(xs), min(ys), max(xs), max(ys))
    if crt:
        res = g.chain(crt)
        if res.problems or not res.loops:
            hull = g.convex_hull([q for pr in crt for q in pr.sample(0.01)])
            if len(hull) >= 3:
                fp.courtyard = [g.Loop([g.Prim("seg", (hull[i], hull[(i + 1) % len(hull)]), f"{where} courtyard hull")
                                        for i in range(len(hull))])]
                fp.courtyard_note = "courtyard pieces do not form closed loops; their convex hull is used"
        else:
            fp.courtyard = [lp.ccw() for lp in res.loops]
    elif not fp.courtyard_note:
        fp.courtyard_note = "no courtyard"
    return fp, pieces
