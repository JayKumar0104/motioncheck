"""Write a KiCad board from a JSON spec with KiCad's own pcbnew API (fixtures for tests, examples and qualification).

Run with KiCad's bundled Python, never the checker's:
    KICAD_CONFIG_HOME=<scratch> /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 \
        tools/kicad_boardgen.py SPEC.json OUT.kicad_pcb

The board file is therefore written by KiCad itself (format, footprint flipping, model records). Spec keys:
  thickness, title, rev, outline: {"rect": [x0, y0, x1, y1], "radius": r} or {"poly": [[x, y], ...]},
  cutouts: [{"rect": [...], "radius": r} | {"circle": [cx, cy, r]}],
  footprints: [{"lib": "Resistor_SMD", "name": "R_0805_2012Metric", "ref": "R1", "value": "10k", "x": .., "y": ..,
                "rot": deg, "side": "top"|"bottom", "models": "keep"|"none"|[{"file", "offset", "rotate", "scale"}],
                "attrs": {"dnp": bool, "exclude_from_bom": bool, "exclude_from_pos_files": bool, "board_only": bool}}]
Coordinates are KiCad file coordinates (mm, y down).
"""
import json
import os
import sys

import pcbnew

FP_ROOT = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints"


def mm(v):
    return pcbnew.FromMM(float(v))


def pt(x, y):
    return pcbnew.VECTOR2I(mm(x), mm(y))


def seg(board, a, b, layer=pcbnew.Edge_Cuts):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(pt(*a))
    s.SetEnd(pt(*b))
    s.SetLayer(layer)
    s.SetWidth(mm(0.05))
    board.Add(s)


def arc(board, start, mid, end, layer=pcbnew.Edge_Cuts):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_ARC)
    s.SetArcGeometry(pt(*start), pt(*mid), pt(*end))
    s.SetLayer(layer)
    s.SetWidth(mm(0.05))
    board.Add(s)


def circle(board, cx, cy, r, layer=pcbnew.Edge_Cuts):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_CIRCLE)
    s.SetCenter(pt(cx, cy))
    s.SetEnd(pt(cx + r, cy))
    s.SetLayer(layer)
    s.SetWidth(mm(0.05))
    board.Add(s)


def rounded_rect(board, x0, y0, x1, y1, r):
    if r <= 0:
        for a, b in [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]:
            seg(board, a, b)
        return
    k = r * (1 - 0.5 ** 0.5)
    seg(board, (x0 + r, y0), (x1 - r, y0))
    arc(board, (x1 - r, y0), (x1 - k, y0 + k), (x1, y0 + r))
    seg(board, (x1, y0 + r), (x1, y1 - r))
    arc(board, (x1, y1 - r), (x1 - k, y1 - k), (x1 - r, y1))
    seg(board, (x1 - r, y1), (x0 + r, y1))
    arc(board, (x0 + r, y1), (x0 + k, y1 - k), (x0, y1 - r))
    seg(board, (x0, y1 - r), (x0, y0 + r))
    arc(board, (x0, y0 + r), (x0 + k, y0 + k), (x0 + r, y0))


def main(spec_path, out_path):
    with open(spec_path) as fh:
        spec = json.load(fh)
    board = pcbnew.NewBoard(out_path)
    ds = board.GetDesignSettings()
    ds.SetBoardThickness(mm(spec.get("thickness", 1.6)))
    tb = board.GetTitleBlock()
    tb.SetTitle(spec.get("title", "fixture"))
    tb.SetRevision(spec.get("rev", "A"))
    tb.SetDate(spec.get("date", "2026-12-19"))
    tb.SetCompany(spec.get("company", "motioncheck-ecad fixtures"))
    o = spec["outline"]
    if "rect" in o:
        rounded_rect(board, *o["rect"], o.get("radius", 0))
    else:
        pts = o["poly"]
        for a, b in zip(pts, pts[1:] + pts[:1]):
            seg(board, a, b)
    for c in spec.get("cutouts", []):
        if "rect" in c:
            rounded_rect(board, *c["rect"], c.get("radius", 0))
        elif "circle" in c:
            circle(board, *c["circle"])
    for f in spec.get("footprints", []):
        lib = os.path.join(spec.get("fp_root", FP_ROOT), f["lib"] + ".pretty")
        fp = pcbnew.FootprintLoad(lib, f["name"])
        if fp is None:
            raise SystemExit(f"footprint not found: {f['lib']}:{f['name']}")
        fp.SetReference(f["ref"])
        fp.SetValue(f.get("value", f["name"]))
        board.Add(fp)
        fp.SetPosition(pt(f["x"], f["y"]))
        if f.get("side", "top") == "bottom":
            fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_TOP_BOTTOM)
        fp.SetOrientationDegrees(float(f.get("rot", 0)))
        models = f.get("models", "keep")
        if models == "none":
            fp.Models().clear()
        elif isinstance(models, list):
            base = list(fp.Models())
            fp.Models().clear()
            for m in models:
                fm = pcbnew.FP_3DMODEL()
                fm.m_Filename = m.get("file", base[0].m_Filename if base else "")
                fm.m_Offset = pcbnew.VECTOR3D(*m.get("offset", (0, 0, 0)))
                fm.m_Rotation = pcbnew.VECTOR3D(*m.get("rotate", (0, 0, 0)))
                fm.m_Scale = pcbnew.VECTOR3D(*m.get("scale", (1, 1, 1)))
                fm.m_Show = not m.get("hidden", False)
                fp.Add3DModel(fm)
        attrs = f.get("attrs", {})
        a = fp.GetAttributes()
        if attrs.get("exclude_from_bom"):
            a |= pcbnew.FP_EXCLUDE_FROM_BOM
        if attrs.get("exclude_from_pos_files"):
            a |= pcbnew.FP_EXCLUDE_FROM_POS_FILES
        if attrs.get("board_only"):
            a |= pcbnew.FP_BOARD_ONLY
        if attrs.get("dnp"):
            a |= pcbnew.FP_DNP
        fp.SetAttributes(a)
    if not pcbnew.SaveBoard(out_path, board):
        raise SystemExit("save failed")
    print("wrote", out_path)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
