"""3D geometry of the populated board in the board frame: the board solid and one geometry record per footprint.

Evidence classes (``EVIDENCE``) say what a component's geometry is worth:

* ``exact``        exact B-rep of a STEP/IGES model (KiCad library model, a declared model file, or a solid taken
                   from the enclosure assembly), placed by the footprint transform. It is the model's geometry: a
                   library model is a nominal representation of the part, which tolerances may widen.
* ``envelope``     a declared outer envelope (boxes/cylinders the designer states contain the part), or the
                   bounding box of an exact model. Conservative: clearance proved on it holds for the part, but an
                   overlap of an envelope is not a demonstrated collision.
* ``courtyard``    the footprint courtyard extruded to a stated height: an approximation (a courtyard is not
                   guaranteed to contain the body). It can neither prove clearance nor demonstrate a collision.
* ``none``         no body above the copper: board-only items, items excluded from both BOM and position files,
                   do-not-populate parts, or a declared ``no_body``. Always listed with its basis.
* ``missing``      the part has a body but no usable geometry. Never treated as empty space: every check that the
                   part could affect is INCONCLUSIVE for it, and the available space is reported instead.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from . import geom2d as g
from . import occ
from .kicad.board import Board, Footprint
from .kicad.models3d import Resolver

EVIDENCE = ("exact", "envelope", "courtyard", "none", "missing")
PROVES = {"exact": True, "envelope": True, "courtyard": False, "none": True, "missing": False}       # can support PASS
DEMONSTRATES = {"exact": True, "envelope": False, "courtyard": False, "none": False, "missing": False}  # can support FAIL


def model_matrix(fp: Footprint, m, board_t: float):
    """KiCad's model placement (3D viewer and STEP exporter) in the board frame:
    T(x, y, z_side) * Rz(rot) * [Rx(180) for bottom] * T(offset) * Rz(-rz) * Ry(-ry) * Rx(-rx) * S(scale);
    z_side is the top face for top-side parts and the bottom face (0) for bottom-side parts."""
    z = board_t if fp.side == "top" else 0.0
    M = occ.mat_translate((fp.x, fp.y, z)) @ occ.mat_rot_axis((0, 0, 1), fp.rot)
    if fp.side == "bottom":
        M = M @ occ.mat_rot_axis((1, 0, 0), 180.0)
    M = M @ occ.mat_translate(m.offset)
    M = M @ occ.mat_rot_axis((0, 0, 1), -m.rotate[2]) @ occ.mat_rot_axis((0, 1, 0), -m.rotate[1]) \
        @ occ.mat_rot_axis((1, 0, 0), -m.rotate[0])
    if any(abs(s - 1) > 1e-12 for s in m.scale):
        M = M @ occ.mat_scale(m.scale)
    return M


def footprint_matrix(fp: Footprint, board_t: float):
    """Footprint frame -> board frame: origin at the anchor on the mounting face, X/Y of the footprint as seen from the
    side it is mounted on (Y up), Z away from the board. Used for declared envelopes and models."""
    z = board_t if fp.side == "top" else 0.0
    M = occ.mat_translate((fp.x, fp.y, z)) @ occ.mat_rot_axis((0, 0, 1), fp.rot)
    if fp.side == "bottom":
        M = M @ occ.mat_rot_axis((1, 0, 0), 180.0)
    return M


@dataclass
class Body:
    """One piece of a component's geometry in the BOARD frame."""
    shape: object
    evidence: str
    source: str
    bbox: tuple = ()


@dataclass
class Component:
    ref: str
    side: str
    footprint: Footprint
    evidence: str                       # the weakest evidence among its bodies, or none / missing
    basis: str
    bodies: list = field(default_factory=list)
    models: list = field(default_factory=list)       # model resolution records
    height_mm: float | None = None      # top of the bodies above the mounting face (board frame)
    notes: list = field(default_factory=list)
    info_class: str = "measured"        # measured | declared | inferred | missing (where the geometry came from)

    @property
    def proves(self):
        return PROVES[self.evidence]

    @property
    def demonstrates(self):
        return DEMONSTRATES[self.evidence]

    def region_polygon(self):
        """XY region (board frame) the part occupies: its bodies' boxes, else its courtyard, else its pads' box."""
        if self.bodies:
            pts = []
            for b in self.bodies:
                bb = b.bbox
                pts += [(bb[0], bb[1]), (bb[3], bb[1]), (bb[3], bb[4]), (bb[0], bb[4])]
            return g.convex_hull(pts)
        poly = self.footprint.courtyard_polygon()
        if poly:
            return poly
        pts = []
        for p in self.footprint.pads:
            w, h = p.size
            r = max(w, h) / 2
            pts += [(p.x - r, p.y - r), (p.x + r, p.y + r), (p.x - r, p.y + r), (p.x + r, p.y - r)]
        if pts:
            return g.convex_hull(pts)
        return [(self.footprint.x - 0.5, self.footprint.y - 0.5), (self.footprint.x + 0.5, self.footprint.y - 0.5),
                (self.footprint.x + 0.5, self.footprint.y + 0.5), (self.footprint.x - 0.5, self.footprint.y + 0.5)]

    def as_dict(self):
        return {"ref": self.ref, "side": self.side, "evidence": self.evidence, "basis": self.basis,
                "information": self.info_class, "height_mm": None if self.height_mm is None else round(self.height_mm, 4),
                "bodies": [{"evidence": b.evidence, "source": b.source, "bbox_board_frame": [round(v, 4) for v in b.bbox]}
                           for b in self.bodies],
                "models": self.models, "notes": self.notes, "footprint": self.footprint.lib_id,
                "value": self.footprint.value, "attributes": sorted(self.footprint.attrs)}


def board_solid(board: Board, thickness: float | None = None, hole_kinds=("mounting", "tooling", "locating"),
                min_hole=0.0):
    """Exact board solid in the board frame: outline and cutouts extruded from z=0 to the thickness, with the holes of
    the given kinds. Component lead holes and vias are omitted by default: omitting a hole only adds material, so
    clearances measured to this solid are lower bounds of the true clearances."""
    if not board.outline.usable:
        raise occ.KernelError("the board outline is not usable: " + "; ".join(board.outline.problems))
    t = board.thickness if thickness is None else thickness
    outer = occ.wire_from_loop(board.outline.outer.ccw())
    inner = []
    for c in board.outline.cutouts:
        inner.append(occ.wire_from_loop(g.Loop([p.reversed() for p in reversed(c.ccw().prims)])))
    used = []
    for h in board.holes:
        if h.kind not in hole_kinds or h.diameter < min_hole:
            continue
        if any(c.contains((h.x, h.y)) for c in board.outline.cutouts) or not board.outline.outer.contains((h.x, h.y)):
            continue
        if h.slot_length > h.diameter + 1e-9:
            lp = occ.slot_loop(h.x, h.y, h.diameter, h.slot_length, h.angle)
            inner.append(occ.wire_from_loop(g.Loop([p.reversed() for p in reversed(lp.prims)])))
        else:
            w = occ.circle_wire(h.x, h.y, h.diameter / 2)
            inner.append(w.Reversed())
        used.append(h.name)
    face = occ.planar_face(outer, inner)
    solid = occ.prism(face, (0, 0, t))
    sols = occ.solids(solid)
    if len(sols) != 1 or not occ.valid(sols[0]):
        raise occ.KernelError("board solid construction produced an invalid solid")
    return sols[0], used


def _envelope_shapes(env: list, M):
    out = []
    for e in env:
        kind = e.get("kind", "box")
        if kind == "box":
            sh = occ.box(e["min"], e["max"])
        elif kind == "cylinder":
            sh = occ.cylinder(e["base"], e.get("axis", (0, 0, 1)), e["diameter"] / 2, e["height"])
        else:
            raise ValueError(f"unknown envelope kind {kind!r}")
        out.append(occ.moved(sh, M))
    return out


NO_BODY_LIBS = ("MountingHole", "TestPoint_Pad", "Fiducial", "NetTie", "Symbol:", "Logo", "kibuzzard")


def build_components(board: Board, resolver: Resolver, decl: dict | None = None, step_lookup=None,
                     courtyard_height: float | None = None, seat_top: float | None = None) -> dict:
    """Geometry record for every footprint. ``decl`` maps a reference to its declaration in the project file:
    ``model``/``placement``, ``envelope``, ``step`` (selector of a solid already in the assembly; resolved by
    ``step_lookup(selector)`` into board-frame shapes), ``no_body``, ``height_mm`` (courtyard extrusion height),
    ``exclude_models`` (ignore the board file's models). Order of precedence: declared geometry, then the board file's
    models, then a courtyard with a stated height, else missing."""
    decl = decl or {}
    T = board.thickness if seat_top is None else seat_top
    out = {}
    for ref, fp in sorted(board.footprints.items()):
        d = decl.get(ref, {})
        comp = _component(board, fp, d, resolver, step_lookup, courtyard_height, T)
        if comp.bodies:
            zs = [b.bbox[5] - T if fp.side == "top" else -b.bbox[2] for b in comp.bodies]
            comp.height_mm = max(zs)
        out[ref] = comp
    return out


def _component(board, fp, d, resolver, step_lookup, courtyard_height, T) -> Component:
    side = fp.side
    if d.get("no_body"):
        return Component(fp.ref, side, fp, "none", f"declared no_body: {d.get('basis', 'project file')}",
                         info_class="declared")
    if fp.dnp and not d:
        return Component(fp.ref, side, fp, "none", "do not populate (DNP attribute in the board file)", info_class="declared")
    bodies, models, notes = [], [], []
    info = "measured"
    if "model" in d:
        path = d["model"]
        M = footprint_matrix(fp, T) @ _placement(d.get("placement", {}))
        try:
            shp = occ.load_model_shape(path)
            bodies.append(Body(occ.moved(shp, M), "exact", f"declared model {path}"))
            info = "declared"
        except Exception as e:  # noqa: BLE001
            notes.append(f"declared model {path} could not be read: {e}")
    if "step" in d and step_lookup is not None:
        sels = d["step"] if isinstance(d["step"], list) else [d["step"]]
        for sel in sels:
            found = step_lookup(sel)
            for name, shp in found:
                bodies.append(Body(shp, "exact", f"assembly solid {name}"))
            if not found:
                notes.append(f"declared assembly solid {sel!r} matched nothing")
        info = "declared"
    if "envelope" in d:
        M = footprint_matrix(fp, T)
        for shp in _envelope_shapes(d["envelope"], M):
            bodies.append(Body(shp, "envelope", f"declared envelope ({d.get('basis', 'project file')})"))
        info = "declared"
    if not bodies and not d.get("exclude_models"):
        for m in fp.models:
            if m.hidden:
                models.append({"path": m.path, "status": "hidden", "file": None, "basis": "model marked hidden in KiCad"})
                continue
            r = resolver.resolve(m.path)
            rec = {"path": m.path, **r.as_dict(), "offset_mm": list(m.offset), "rotate_deg": list(m.rotate),
                   "scale": list(m.scale), "notes": list(m.notes)}
            models.append(rec)
            if r.status in ("resolved", "substituted"):
                try:
                    shp = occ.load_model_shape(r.file)
                except Exception as e:  # noqa: BLE001
                    rec["status"] = "unreadable"
                    rec["basis"] += f"; read failed: {e}"
                    continue
                if any(abs(s - 1) > 1e-9 for s in m.scale):
                    notes.append(f"model {m.path} has scale {m.scale}: applied as written (KiCad's STEP export may not "
                                 f"apply it); unit consistency must be confirmed")
                M = model_matrix(fp, m, T)
                bodies.append(Body(occ.moved(shp, M), "exact", f"board file model {m.path}"))
    if not bodies:
        h = d.get("height_mm", courtyard_height)
        poly = fp.courtyard_polygon()
        if h is not None and poly:
            z0, z1 = (T, T + h) if side == "top" else (-h, 0.0)
            bodies.append(Body(occ.polygon_prism(poly, z0, z1), "courtyard",
                               f"courtyard extruded to {h} mm ({'declared per part' if 'height_mm' in d else 'project default'})"))
            info = "declared" if "height_mm" in d else "inferred"
    if not bodies:
        lib = fp.lib_id
        no_bom = "exclude_from_bom" in fp.attrs and "exclude_from_pos_files" in fp.attrs
        if fp.board_only:
            return Component(fp.ref, side, fp, "none", "board-only footprint (not a placed part)", models=models,
                             notes=notes, info_class="inferred")
        if no_bom and (any(k.lower() in lib.lower() for k in NO_BODY_LIBS) or not fp.models):
            return Component(fp.ref, side, fp, "none", "excluded from BOM and position files (no assembled part)",
                             models=models, notes=notes, info_class="inferred")
        why = "no 3D model in the board file" if not fp.models else \
            "; ".join(f"{m['path']}: {m['status']}" for m in models) or "models not usable"
        return Component(fp.ref, side, fp, "missing", why, models=models, notes=notes, info_class="missing")
    for b in bodies:
        b.bbox = occ.bbox(b.shape)
    worst = max(bodies, key=lambda b: EVIDENCE.index(b.evidence)).evidence
    basis = "; ".join(sorted({b.source for b in bodies}))
    return Component(fp.ref, side, fp, worst, basis, bodies, models, notes=notes, info_class=info)


def _placement(p: dict):
    M = occ.mat_identity()
    if p.get("translate"):
        M = M @ occ.mat_translate(p["translate"])
    rx, ry, rz = p.get("rotate_deg", (0, 0, 0))
    M = M @ occ.mat_rot_axis((0, 0, 1), rz) @ occ.mat_rot_axis((0, 1, 0), ry) @ occ.mat_rot_axis((1, 0, 0), rx)
    return M


def model_envelope(comp: Component, margin: float = 0.0):
    """Conservative envelope (axis-aligned box in the board frame) of a component's bodies."""
    if not comp.bodies:
        return None
    bb = occ.box_union([b.bbox for b in comp.bodies])
    return occ.box([v - margin for v in bb[:3]], [v + margin for v in bb[3:]])


def coverage(components: dict) -> dict:
    by = {k: [] for k in EVIDENCE}
    for ref, c in sorted(components.items()):
        by[c.evidence].append(ref)
    total = len(components)
    bodied = total - len(by["none"])
    return {"total_footprints": total, "with_body": bodied, "by_evidence": {k: len(v) for k, v in by.items()},
            "refs": by, "exact_fraction_of_bodied": round(len(by["exact"]) / bodied, 4) if bodied else None,
            "missing": [{"ref": r, "reason": components[r].basis, "footprint": components[r].footprint.lib_id,
                         "side": components[r].side} for r in by["missing"]]}
