"""Visualization-ready scene (``mcecad.scene``, schema 1) for a future 3D viewer, and an optional GLB.

Everything here is DISPLAY ONLY: triangles come from OpenCASCADE's mesher with a stated deflection and never decide a
verdict. Objects carry the identities the result uses (``component:J1``, ``solid:<path>``, ``hole:H1``, ``board``),
their evidence class or role, and the findings' markers and segments are copied from the result, so a viewer can
highlight exactly what a finding names.
"""
from __future__ import annotations

import json
import math

import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopAbs import TopAbs_REVERSED
from OCP.TopLoc import TopLoc_Location

from . import occ

EVIDENCE_COLOR = {"exact": [0.24, 0.49, 0.65], "envelope": [0.56, 0.72, 0.82], "courtyard": [0.85, 0.71, 0.29],
                  "missing": [0.85, 0.33, 0.31], "none": [0.73, 0.73, 0.73]}
ROLE_COLOR = {"enclosure": [0.62, 0.64, 0.66], "fasteners": [0.45, 0.47, 0.5], "modules": [0.4, 0.55, 0.45],
              "board_parts": [0.8, 0.8, 0.85], "board": [0.2, 0.45, 0.3], "ignore": [0.9, 0.9, 0.9]}


def mesh(shape, deflection=0.05):
    """(vertices (n,3), triangles (m,3)) of a shape; display only."""
    BRepMesh_IncrementalMesh(shape, deflection, False, 0.3, True)
    vs, ts = [], []
    for f in occ.faces(shape):
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(f, loc)
        if tri is None:
            continue
        trsf = loc.Transformation()
        base = len(vs)
        for i in range(1, tri.NbNodes() + 1):
            p = tri.Node(i).Transformed(trsf)
            vs.append((p.X(), p.Y(), p.Z()))
        rev = f.Orientation() == TopAbs_REVERSED
        for i in range(1, tri.NbTriangles() + 1):
            a, b, c = tri.Triangle(i).Get()
            ts.append((base + a - 1, base + c - 1, base + b - 1) if rev else (base + a - 1, base + b - 1, base + c - 1))
    return np.array(vs, float).reshape(-1, 3), np.array(ts, int).reshape(-1, 3)


def _obj(oid, kind, shape, color, deflection, **meta):
    v, t = mesh(shape, deflection)
    bb = occ.bbox(shape)
    return {"id": oid, "type": kind, "color": color, **meta, "bbox": [round(x, 4) for x in bb],
            "mesh": {"vertices": [round(float(x), 4) for x in v.reshape(-1)], "triangles": [int(x) for x in t.reshape(-1)]}}


def build_scene(ctx, result=None, deflection=0.05) -> dict:
    T = ctx.T
    objs = []
    objs.append(_obj("board", "board", ctx.board_solid, [0.18, 0.42, 0.28], deflection,
                     evidence="exact", note="board solid from the KiCad outline"))
    for ref, comp in sorted(ctx.components.items()):
        if comp.evidence == "none":
            continue
        if comp.evidence == "missing":
            poly = comp.region_polygon()
            z = ctx.board.thickness if comp.side == "top" else 0.0
            pts = [occ.apply(T, (x, y, z)) for x, y in poly]
            objs.append({"id": f"component:{ref}", "type": "missing_region", "ref": ref, "evidence": "missing",
                         "color": EVIDENCE_COLOR["missing"], "polygon": [[round(c, 4) for c in p] for p in pts],
                         "note": comp.basis})
            continue
        for k, (body, shp) in enumerate(ctx.bodies(ref)):
            objs.append(_obj(f"component:{ref}" + (f"#{k + 1}" if len(comp.bodies) > 1 else ""), "component", shp,
                             EVIDENCE_COLOR[body.evidence], deflection, ref=ref, evidence=body.evidence,
                             source=body.source, side=comp.side))
    for s in ctx.asm.solids:
        if s.role in ("board", "board_parts", "ignore") or s.kind != "solid":
            continue
        objs.append(_obj(f"solid:{s.path}", s.role, s.shape, ROLE_COLOR.get(s.role, [0.6, 0.6, 0.6]), deflection,
                         role=s.role, role_basis=s.role_basis))
    holes = []
    for h in ctx.board.holes:
        if h.kind in ("mounting", "tooling", "locating"):
            holes.append({"id": f"hole:{h.name}", "kind": h.kind, "diameter_mm": h.diameter,
                          "centre": [round(c, 4) for c in occ.apply(T, (h.x, h.y, 0.0))],
                          "axis": [round(c, 6) for c in occ.apply_dir(T, (0, 0, 1))]})
    markers = []
    if result:
        for c in result.get("checks", []):
            for f in c["findings"]:
                v = f.get("viewer") or {}
                loc = f.get("location") or {}
                if f["verdict"] == "PASS" and not v.get("segments"):
                    continue
                markers.append({"finding": f["id"], "verdict": f["verdict"], "highlight": v.get("highlight", []),
                                "segments": v.get("segments", []), "points": loc.get("points", [])})
    return {"kind": "mcecad.scene", "schema": 1, "display_only": True, "units": "mm", "frame": "assembly (STEP) frame",
            "deflection_mm": deflection, "board_to_assembly": [[round(float(x), 9) for x in row] for row in T],
            "legend": {"evidence": EVIDENCE_COLOR, "roles": ROLE_COLOR}, "objects": objs, "holes": holes,
            "markers": markers}


def write_glb(scene: dict, path):
    import trimesh
    sc = trimesh.Scene()
    for o in scene["objects"]:
        if "mesh" not in o or not o["mesh"]["triangles"]:
            continue
        v = np.array(o["mesh"]["vertices"]).reshape(-1, 3)
        t = np.array(o["mesh"]["triangles"]).reshape(-1, 3)
        m = trimesh.Trimesh(vertices=v, faces=t, process=False)
        rgba = [int(255 * c) for c in o["color"]] + [255 if o.get("evidence") != "envelope" else 140]
        m.visual.face_colors = np.tile(rgba, (len(t), 1))
        sc.add_geometry(m, node_name=o["id"][:120], geom_name=o["id"][:120])
    sc.export(path)


def scene_from_project(project, out_json, glb=None, result_path=None, overrides=None):
    from .run import prepare
    res = {}
    ctx = prepare(project, overrides or {}, res)
    if ctx is None:
        raise SystemExit(f"no scene: {res.get('blocked')}")
    result = None
    if result_path:
        with open(result_path) as fh:
            result = json.load(fh)
    sc = build_scene(ctx, result)
    with open(out_json, "w") as fh:
        json.dump(sc, fh)
    if glb:
        write_glb(sc, glb)
    return sc
