"""Compatibility matrix: which KiCad file versions and which board features are supported, and how each was tested.

``MATRIX`` is the single source for ``mcecad compat`` and docs/COMPATIBILITY.md; ``board_report`` applies it to one
board. Status values: ``tested`` (real or KiCad-written files in the regression suite), ``synthetic`` (parsed and
tested only on hand-written fixtures of that format), ``supported_untested`` (read the same way, no fixture),
``unsupported`` (rejected or reported, never guessed).
"""
from __future__ import annotations

VERSIONS = [
    {"series": "5 and earlier", "format": "< 20211014 or (module ...)", "status": "unsupported",
     "note": "rejected with a message: open and save the board in KiCad 6 or later"},
    {"series": "6", "format": "20211014", "status": "synthetic", "note": "hand-written KiCad 6 fixture (fp_text references, "
                                                                          "tstamp, bare locked)"},
    {"series": "7", "format": "20221018", "status": "synthetic", "note": "hand-written KiCad 7 fixture"},
    {"series": "8", "format": "20240108", "status": "synthetic", "note": "hand-written KiCad 8 fixture ((property \"Reference\"), "
                                                                          "uuid, generator_version)"},
    {"series": "9", "format": "20241229", "status": "synthetic", "note": "hand-written KiCad 9 fixture (board-level net table)"},
    {"series": "10", "format": "20260206 (10.0.8)", "status": "tested",
     "note": "two real boards, and boards written by KiCad 10.0.8's pcbnew for the fixtures; "
             "model placement compared with kicad-cli 10.0.8's STEP export"},
]

FEATURES = [
    ("Board outline: lines, three-point arcs, circles, rectangles, polygons with arcs (Edge.Cuts)", "tested",
     "kept exact; B-rep edges are lines and circular arcs"),
    ("Board outline: rounded rectangles (gr_rect with radius)", "synthetic", "four lines and four arcs"),
    ("Board outline: Bezier curves (gr_curve)", "synthetic", "exact Bezier edge in B-rep; sampled for 2D logic"),
    ("Board outline drawn inside footprints (fp_* on Edge.Cuts)", "tested", "transformed with the footprint"),
    ("Internal cutouts", "tested", "inner loops; islands inside cutouts are rejected"),
    ("Several outer contours (panels)", "unsupported", "reported; select one board"),
    ("Open, branching or self-crossing outlines", "unsupported", "reported as outline problems; nothing is repaired"),
    ("Board thickness: (general (thickness))", "tested", "used as the nominal thickness"),
    ("Board thickness: stackup layer sum", "synthetic", "reported; used when no general thickness"),
    ("Coordinate frame: KiCad y-down to board frame (X, -Y, Z up from the bottom face)", "tested",
     "matches kicad-cli STEP export without origin options"),
    ("Drill / place origin and grid origin", "tested", "reported in the board frame; not applied"),
    ("Holes: round and oval (slot) drills, plated and non-plated, drill offsets", "tested",
     "a hole is at the pad position; the offset moves the copper only"),
    ("Mounting holes", "tested", "inferred from the footprint library name or reference prefix and size (listed with the "
                                 "basis); declare them explicitly to override"),
    ("Vias", "tested", "counted; not cut into the board solid (conservative)"),
    ("Footprints: position, rotation, side (F.Cu / B.Cu), flipped graphics", "tested",
     "bottom-side models verified against kicad-cli export"),
    ("Footprint attributes: smd, through_hole, board_only, exclude_from_bom, exclude_from_pos_files, dnp", "tested",
     "board_only and BOM+position-excluded footprints have no body (inferred, listed); DNP has no body (declared)"),
    ("Reference designators: (property \"Reference\") and (fp_text reference)", "tested", "duplicates are renamed and "
                                                                                           "reported"),
    ("Courtyards (F.CrtYd / B.CrtYd), chained into polygons", "tested", "open pieces fall back to their convex hull "
                                                                        "(noted)"),
    ("Keepouts: zones with (keepout ...) rules, board and footprint level", "tested",
     "footprints not_allowed is checked against courtyards"),
    ("3D models: (offset), (rotate), (scale), several models per footprint, (hide yes)", "tested",
     "placement equals kicad-cli 10.0.8 export to 0.000 mm in X/Y; non-unity scale is applied as KiCad does and flagged"),
    ("3D models: legacy (at (xyz)) offsets in inches", "synthetic", "converted x25.4 and noted"),
    ("3D model paths: ${KICADn_3DMODEL_DIR}, ${KISYS3DMOD}, ${KIPRJMOD}, kicad_common.json variables, relative paths",
     "tested", "resolution source recorded per model"),
    ("3D models: VRML (.wrl) references", "tested", "a STEP file of the same name is substituted (noted); VRML alone "
                                                    "is missing evidence"),
    ("3D models: compressed STEP (.stpz), IGES", "supported_untested", "read through OpenCASCADE"),
    ("3D models embedded in the board (kicad-embed://)", "unsupported", "reported as missing (not extracted)"),
    ("Component seating height", "tested", "top parts on the top face, bottom parts on the bottom face; KiCad 10's "
                                           "export seats them 0.005 mm lower (top) and 0.085 mm lower (bottom)"),
    ("Variants (KiCad 10)", "supported_untested", "the base design is used; variants are reported"),
    ("Tracks, zones, silkscreen, nets", "not_needed", "not mechanical; ignored (routing changes do not alter the "
                                                      "mechanical fingerprint)"),
]

STEP = [
    ("STEP AP203 / AP214 / AP242 assemblies with names (XCAF)", "tested", "solid paths from the assembly tree"),
    ("STEP length units mm, cm, m, inch", "tested", "OpenCASCADE converts to mm; declared units are reported"),
    ("KiCad-exported boards inside MCAD assemblies (KiCad 10 export: 1.51 mm substrate for a 1.6 mm stackup)", "tested",
     "matched by holes and outline; the thickness difference is reported, not an error"),
    ("Open shells (surface bodies)", "tested", "listed; never obstacles for proofs"),
]


def matrix() -> dict:
    return {"kicad_versions": VERSIONS,
            "board_features": [{"feature": f, "status": s, "note": n} for f, s, n in FEATURES],
            "step": [{"feature": f, "status": s, "note": n} for f, s, n in STEP]}


def board_report(board) -> dict:
    series = board.series
    row = next((v for v in VERSIONS if v["series"] == series), None)
    status = row["status"] if row else "unknown"
    used = []
    kinds = set()
    if board.outline.outer is not None:
        for p in board.outline.outer.prims:
            kinds.add(p.kind)
        for c in board.outline.cutouts:
            for p in c.prims:
                kinds.add(p.kind)
    used.append({"feature": "outline primitives", "value": sorted(kinds)})
    used.append({"feature": "cutouts", "value": len(board.outline.cutouts)})
    models = [m for f in board.footprints.values() for m in f.models]
    used.append({"feature": "3D model references", "value": len(models)})
    if any(m.notes for m in models):
        used.append({"feature": "model notes", "value": sorted({n for m in models for n in m.notes})})
    if board.embedded_files:
        used.append({"feature": "embedded files", "value": board.embedded_files})
    bottom = sum(1 for f in board.footprints.values() if f.side == "bottom")
    used.append({"feature": "bottom-side footprints", "value": bottom})
    return {"kicad_series": series, "format_version": board.version, "generator": board.generator,
            "generator_version": board.generator_version, "status": status,
            "note": row["note"] if row else "format version not in the matrix",
            "features_used": used, "outline_problems": board.outline.problems, "unsupported_items": board.unsupported}
