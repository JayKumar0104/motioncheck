"""Independent cross-check of model placement: this package's KiCad model placement against kicad-cli's own STEP export.

KiCad seats top-side models 0.005 mm lower and bottom-side models 0.085 mm lower than this package's physical
convention (KiCad 10 export: substrate + copper + 0.05 mm extra pad thickness); X and Y must agree exactly.
"""
from __future__ import annotations

import os
import tempfile

from . import geometry, occ
from .kicad import kicad_cli
from .kicad.board import load_board
from .kicad.models3d import Resolver


def crosscheck(board_path, variables=None, xy_tol=0.002, z_tol=0.1):
    b = load_board(board_path)
    comps = geometry.build_components(b, Resolver(board_path, variables))
    with tempfile.TemporaryDirectory(prefix="mcecad-xc-") as tmp:
        out = os.path.join(tmp, "kicad.step")
        log = kicad_cli.export_step(board_path, out)
        sf = occ.load_step(out)
    theirs = {}
    for s in sf.solids:
        parts = s.path.split("/")
        if len(parts) <= 2:
            continue
        k = parts[1]
        theirs[k] = s.bbox if k not in theirs else occ.box_union([theirs[k], s.bbox])
    rep = {"board": board_path, "kicad_cli": kicad_cli.version(), "compared": 0, "max_xy_deviation_mm": 0.0,
           "max_z_deviation_mm": 0.0, "kicad_seat_offset_mm": {"top": -0.005, "bottom": -0.085, "note": "expected"},
           "disagreements": [], "only_kicad": [], "only_mcecad": [], "export_log": log[-5:], "per_ref": {}}
    for ref, c in sorted(comps.items()):
        mine = [bd for bd in c.bodies if "board file model" in bd.source]
        if not mine:
            if ref in theirs:
                rep["only_kicad"].append(ref)
            continue
        if ref not in theirs:
            rep["only_mcecad"].append(ref)
            continue
        m = occ.box_union([bd.bbox for bd in mine])
        t = theirs[ref]
        expect = -(b.thickness - 1.595) if c.side == "top" else -0.085
        dxy = max(abs(m[i] - t[i]) for i in (0, 1, 3, 4))
        dz = max(abs((t[2] - m[2]) - expect), abs((t[5] - m[5]) - expect))
        rep["compared"] += 1
        rep["max_xy_deviation_mm"] = max(rep["max_xy_deviation_mm"], round(dxy, 6))
        rep["max_z_deviation_mm"] = max(rep["max_z_deviation_mm"], round(dz, 6))
        rep["per_ref"][ref] = {"xy_mm": round(dxy, 6), "z_after_seat_offset_mm": round(dz, 6), "side": c.side}
        if dxy > xy_tol or dz > z_tol:
            rep["disagreements"].append({"ref": ref, "xy_mm": round(dxy, 6), "z_mm": round(dz, 6), "mine": [round(v, 4) for v in m],
                                         "kicad": [round(v, 4) for v in t]})
    return rep
