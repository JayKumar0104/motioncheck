"""C00 identity, C01 invalid geometry, C02 units and coordinates (SPEC section 3)."""
from __future__ import annotations

import collections
import math

import numpy as np

from ..findings import measured


def run(ctx):
    inv, P, F = ctx.inv, ctx.profile, ctx.F
    ctx.progress.begin("geometry_checks", "Checking validity, identity, units and coordinates",
                       planned=len(inv.solids) + len(inv.files))
    # ---- C00 identity: two solids with one occurrence path
    if inv.duplicate_keys:
        counts = collections.Counter(s.key for s in inv.solids)
        for k in sorted(set(inv.duplicate_keys)):
            sols = [s for s in inv.solids if s.key == k]
            F.add("C00", "ambiguous_identity", "review",
                  f"{counts[k]} solids share the occurrence path {k}",
                  f"{counts[k]} solids are exported under the same occurrence path, so their solid key and selector "
                  "are identical: the checker, the Workbench and every finding naming this key cannot tell them "
                  "apart. AutoScan still analyses each solid separately (by load order).",
                  [s.ref("solid") for s in sols], evidence="exact_measurement", confidence="high", priority=2,
                  action="Rename the parts in CAD so no product name ends in [n] or repeats under one parent, then "
                         "re-export.", key=(k,),
                  measured_values=[measured("solids sharing the path", counts[k], "count")])
    # ---- C01 per solid
    for s in inv.solids:
        ctx.progress.tick()
        if s.volume is None:
            F.add("C01", "not_measured", "coverage", f"{s.label}: properties could not be measured",
                  "The exact volume or validity query failed for this solid, so its geometry checks are incomplete.",
                  [s.ref("solid")], evidence="unresolved", confidence="high", priority=2,
                  action="Open the solid in CAD and re-export it; check it with the CAD tool's own geometry check.",
                  key=("not_measured",))
            continue
        loc = list(s.centroid) if s.centroid else [float(x) for x in (s.box[:3] + s.box[3:]) / 2]
        problems = []
        if s.valid is False:
            problems.append(("invalid_brep", "fails the OCCT B-rep validity check (BRepCheck_Analyzer)"))
        if s.free_edges:
            problems.append(("open_shell", f"has {s.free_edges} free (unshared) edge(s): the shell is not closed"))
        if s.volume <= 0:
            problems.append(("negative_volume", f"has volume {s.volume:.6g} mm^3: inside-out or degenerate"))
        size = s.size()
        if 0 < s.volume < P["min_solid_volume_mm3"] or size < P["min_solid_extent_mm"]:
            problems.append(("sliver", f"is a sliver: volume {s.volume:.3g} mm^3, largest extent {size:.3g} mm"))
        for code, text in problems:
            F.add("C01", code, "defect", f"{s.label} {text.split(':')[0]}",
                  f"Solid {s.key} {text}. Distances, Booleans and classifications on an invalid or open solid can be "
                  "wrong, so every finding that involves it is less reliable.",
                  [s.ref("solid")], location=loc, evidence="exact_measurement", confidence="high", priority=1,
                  action="Repair the body in CAD (heal or stitch, remove sliver features) and re-export it as a "
                         "closed solid.", key=(code,),
                  measured_values=[measured("volume", s.volume, "mm^3"), measured("free edges", s.free_edges, "count"),
                                   measured("largest extent", size, "mm")])
        if s.valid is None:
            F.add("C01", "validity_unknown", "coverage", f"{s.label}: validity could not be analysed",
                  "The B-rep validity analyser failed on this solid; its validity is unknown.", [s.ref("solid")],
                  evidence="unresolved", confidence="high", priority=3,
                  action="Check the body with the CAD tool's geometry check.", key=("validity_unknown",))
        if s.tolerance is not None and s.tolerance > P["max_tolerance_mm"]:
            F.add("C02", "loose_tolerance", "review",
                  f"{s.label} carries a {s.tolerance:.3g} mm shape tolerance",
                  f"The largest vertex/edge/face tolerance of {s.key} is {s.tolerance:.4g} mm. Contacts and gaps "
                  "smaller than this cannot be told apart on this solid; AutoScan widens its contact tolerance for "
                  "pairs that include it (effective tolerance = sum of both solids' tolerances).",
                  [s.ref("solid")], location=loc, evidence="exact_measurement", confidence="high", priority=3,
                  thresholds=[P.threshold("max_tolerance_mm")],
                  measured_values=[measured("max shape tolerance", s.tolerance, "mm")],
                  action="Re-export with a tighter precision setting (STEP export precision / healing tolerance).",
                  key=("loose_tolerance",), score=s.tolerance)
    for body in inv.non_solid:
        F.add("C01", "surface_body", "coverage", f"surface body {body} is not checked",
              f"The occurrence {body} has faces but no closed solid (a surface body or open shell). The loader keeps "
              "only solids, so it is not analysed by any check: interference or blocking by it would be missed.",
              [{"key": body, "selector": body, "label": body.rsplit('/', 1)[-1], "component": body}],
              evidence="exact_measurement", confidence="high", priority=2,
              action="Make the body a closed solid in CAD (stitch or thicken) and re-export.", key=(body,))
    # ---- C02 per file
    for f in inv.files:
        ctx.progress.tick()
        _file_checks(ctx, f)
    _frame_checks(ctx)
    ctx.progress.end()


def _file_ref(f):
    return {"key": f"@{f['slot']}", "selector": f"@{f['slot']}:*", "label": f["path"].rsplit("/", 1)[-1],
            "component": f"@{f['slot']}"}


def _file_checks(ctx, f):
    inv, F = ctx.inv, ctx.F
    units = f.get("length_units") or []
    ref = [_file_ref(f)]
    pc = f.get("placement_check") or {}
    if pc and not pc.get("ok", True):
        F.add("C02", "placement_mismatch", "defect", f"{ref[0]['label']}: solid placements disagree with OCCT",
              f"The loader's placement cross-check failed ({pc}): some solids may not be where the CAD put them.",
              ref, evidence="exact_measurement", confidence="high", priority=1,
              action="Re-export the assembly; if it persists, report the file.", key=("placement",))
    bad = [u for u in units if u.get("mm_per_unit") is None]
    if bad:
        F.add("C02", "unknown_units", "defect", f"{ref[0]['label']}: length unit not understood",
              f"The STEP file declares a length unit the reader does not understand: {bad}. Every length is "
              "suspect.", ref, evidence="exact_measurement", confidence="high", priority=1,
              action="Export with millimetre (or a standard SI/inch) units.", key=("unknown_units",))
    if len({u.get("mm_per_unit") for u in units}) > 1:
        F.add("C02", "mixed_units", "review", f"{ref[0]['label']}: several length units",
              f"The file declares several length units: {units}.", ref, evidence="exact_measurement",
              confidence="high", priority=2, action="Export the whole assembly with one unit (mm).",
              key=("mixed_units",))
    sols = [s for s in inv.solids if s.slot == f["slot"] and s.obox is not None]
    if not sols:
        return
    a = np.array([s.obox for s in sols])
    box = np.concatenate([a[:, :3].min(axis=0), a[:, 3:].max(axis=0)])
    size = float(np.max(box[3:] - box[:3]))
    f["loaded_extent_mm"] = size
    f["bbox_mm"] = [float(x) for x in box]
    raw = f.get("raw_vertex_extent") or 0.0
    good = [u for u in units if u.get("mm_per_unit")]
    if good and raw > 0:
        fac = good[0]["mm_per_unit"]
        ratio = size / raw
        converted = abs(math.log(max(ratio, 1e-12) / fac)) < 0.01
        f["unit_conversion"] = {"file_unit": good[0]["unit"], "mm_per_unit": fac, "loaded_over_raw": ratio,
                                "consistent": converted}
        if abs(fac - 1.0) > 1e-12:
            if converted:
                F.add("C02", "non_mm_units", "info", f"{ref[0]['label']} is in {good[0]['unit']}; converted to mm",
                      f"The file's length unit is {good[0]['unit']} ({fac:g} mm per unit). The loaded geometry is "
                      f"{ratio:.6g} times the raw coordinates, as the unit requires, so every reported value is in mm.",
                      ref, evidence="exact_measurement", confidence="high", priority=4,
                      measured_values=[measured("loaded size / raw size", ratio, "ratio")],
                      action="None needed; export in mm to avoid confusion when measuring in CAD.",
                      key=("non_mm_units",))
            else:
                F.add("C02", "unit_not_applied", "defect", f"{ref[0]['label']}: unit {good[0]['unit']} not applied",
                      f"The file declares {good[0]['unit']} ({fac:g} mm per unit) but the loaded geometry is "
                      f"{ratio:.6g} times the raw coordinates: the importer did not scale it.", ref,
                      evidence="exact_measurement", confidence="high", priority=1,
                      measured_values=[measured("loaded size / raw size", ratio, "ratio")],
                      action="Export in millimetres.", key=("unit_not_applied",))
    if size < 1.0 or size > 5000.0:
        F.add("C02", "implausible_size", "review", f"{ref[0]['label']} is {size:.4g} mm across",
              f"The whole model is {size:.4g} mm across: outside 1 mm to 5 m, which usually means a unit mistake "
              "(modelled in metres or inches in a mm document).", ref, location=[float(x) for x in (box[:3] + box[3:]) / 2],
              evidence="exact_measurement", confidence="medium", priority=2,
              measured_values=[measured("largest model dimension", size, "mm")],
              action="Measure one known dimension in CAD and compare; fix the document units and re-export.",
              key=("implausible_size",))
    far = float(np.max(np.abs(box)))
    if far > 10000.0:
        F.add("C02", "far_from_origin", "review", f"{ref[0]['label']} lies {far / 1000:.3g} m from the origin",
              f"Geometry reaches {far:.6g} mm from the origin. Far from the origin, double-precision coordinates and "
              "the kernel's 1e-7 relative tolerances lose resolution, so very small gaps and contacts are less "
              "certain.", ref, evidence="exact_measurement", confidence="medium", priority=3,
              measured_values=[measured("largest coordinate", far, "mm")],
              action="Move the assembly near the origin in CAD (or export relative to a local frame).",
              key=("far",))


def _frame_checks(ctx):
    """Several input files: are they in one frame (the doctor's rule: motioncheck.doctor.diagnose)?"""
    inv, F = ctx.inv, ctx.F
    if len(inv.files) < 2:
        return
    boxes = {f["slot"]: np.array(f["bbox_mm"]) for f in inv.files if f.get("bbox_mm")}
    if 1 not in boxes:
        return
    enc = boxes[1]
    ediag = float(np.linalg.norm(enc[3:] - enc[:3]))
    for f in inv.files[1:]:
        b = boxes.get(f["slot"])
        if b is None:
            continue
        d = np.maximum(0.0, np.maximum(b[:3] - enc[3:], enc[:3] - b[3:]))
        gap = float(np.linalg.norm(d))
        limit = max(50.0, ediag)
        pdiag = float(np.linalg.norm(b[3:] - b[:3]))
        at_origin = all(b[k] - (0.01 * pdiag + 0.01) <= 0.0 <= b[k + 3] + (0.01 * pdiag + 0.01) for k in range(3))
        if gap > limit:
            F.add("C02", "frame_mismatch", "defect", f"file {f['slot']} is {gap:.1f} mm from file 1",
                  f"The parts of file {f['slot']} lie {gap:.1f} mm from file 1's box (limit {limit:.0f} mm): the "
                  "exports do not share one frame" + ("; this file sits on the origin, as if exported at its own "
                                                      "origin" if at_origin else "") + ".",
                  [_file_ref(f)], evidence="exact_measurement", confidence="high", priority=1,
                  measured_values=[measured("gap to file 1", gap, "mm")],
                  action="Export every file from the same CAD assembly frame.", key=("frame", f["slot"]))
        elif at_origin and not (enc[:3] <= 0).all():
            F.add("C02", "frame_suspect", "review", f"file {f['slot']} contains the origin",
                  f"File {f['slot']}'s box contains the origin while file 1 does not: if it was exported at its own "
                  "origin, its placement in this scan is meaningless.", [_file_ref(f)],
                  evidence="inferred_intent", confidence="low", priority=3,
                  action="Confirm the part really sits there in the assembly design.", key=("frame_suspect", f["slot"]))
