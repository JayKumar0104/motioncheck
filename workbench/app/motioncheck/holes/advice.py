"""Actionable output for `motioncheck holes`: hole names, the in-plane offset vector, what to change
and by how much, where to look in CAD, and the run-level `summary` block.

Nothing here changes a verdict or a measured number. It reads the hole records written by check.py
and adds:

  hole["name"]            mount label from nearby solid names ("H3") when no other hole has the same, else "hole at (x, y)"
  hole["mount_label"]     the label or None
  hole["offset_in_plane"] {"axes": ["X", "Y"], "vector_mm": [dx, dy], "magnitude_mm", "limit_mm"}
                          dx, dy = mating (mount) axis minus board-hole axis at the seating plane
  hole["advice"]          for every FAIL or INCONCLUSIVE hole: {"problems", "change", "inspect", "dimension"}; `change` is all
                          that this hole needs for a PASS: its amounts are enough (rounded up, the limits down), worked
                          out from the numbers that the sentence names
  res["summary"]          {"headline", "lines", "inspect", "dimension", "next_steps", "counts"}

Hole ids: when every candidate hole gets a distinct mount label, the label is also the hole's `id`
(so a FAIL reason reads "H3:offset_violation" for the H3 mount); `index` keeps the positional number.
Otherwise ids stay positional ("H1".."Hn" in sorted centre order) and only `name` carries the label.
"""
from __future__ import annotations

import math
import re

import numpy as np

from ..step_loader import bbox, limits
from . import geometry as G

LABEL = re.compile(r"^([A-Za-z]{1,4}\d{1,3})(?=[_\-. ]|$)")
AXN = "XYZ"
SIG = 0.0005            # mm: smaller offset components are reported as zero
HAIR = 5e-6             # mm: what the kernel and the six decimals of the record can hide


# ---------------------------------------------------------------- formatting

def mm(v):
    """0.8 -> '0.80'; 0.253 -> '0.253' (two decimals unless that would hide a digit)."""
    v = float(v)
    return f"{v:.2f}" if abs(v - round(v, 2)) < 5e-4 else f"{v:.3f}"


def up(v):
    """An amount that has to be enough, in thousandths: rounded up."""
    return math.ceil(round((float(v) + HAIR) * 1000, 6)) / 1000


def down(v):
    """A limit that has to be kept, in thousandths: rounded down."""
    return math.floor(round((float(v) - HAIR) * 1000, 6)) / 1000


def smm(v):
    s = mm(v)
    return s if s.startswith("-") else "+" + s


def xyz(p):
    return "(" + ", ".join(f"{float(c):.2f}" for c in p) + ")"


def plane_axes(n):
    """Board-plane axes: the two principal axes when the board normal is a principal axis, else a frame."""
    n = np.asarray(n, dtype=float)
    i = int(np.argmax(np.abs(n)))
    if abs(abs(n[i]) - 1.0) < 1e-9:
        return [(AXN[j], np.eye(3)[j]) for j in range(3) if j != i], AXN[i]
    e1, e2 = G.frame(n)
    return [("u", e1), ("v", e2)], None


# ---------------------------------------------------------------- names

def _labels_of(names):
    out = set()
    for nm in names:
        m = LABEL.match(nm.rsplit("/", 1)[-1])
        if m:
            out.add(m.group(1))
    return out


def name_holes(holes, asm, board_paths, rule):
    """Give each hole a name from the solids on or near its axis (never used for pairing or verdicts)."""
    leaves = [lf for lf in asm.leaves if lf.path not in set(board_paths)]
    boxes = None
    for h in holes:
        label = None
        partner = (h.get("partner") or {}).get("parts") or []
        labs = _labels_of(partner)
        if not labs:
            for c in h.get("candidates") or []:
                labs |= _labels_of(c.get("parts", []))
        if not labs and h.get("board_hole"):
            # nearby solids: the hole axis passes within search_radius of their box, and the box is
            # within search_depth of the board along the axis
            if boxes is None:
                boxes = [(lf, limits(bbox(lf.shape))) for lf in leaves]
            n = np.array(h["board_hole"]["axis"], dtype=float)
            ends = [np.array(p) for p in h["board_hole"]["span_end_xyz"]]
            reach = rule.search_radius
            for lf, b in boxes:
                lo, hi = np.array(b[:3]), np.array(b[3:])
                inside = True
                for k in range(3):
                    if abs(n[k]) > 0.999:      # along the axis: within search_depth of the board span
                        a0 = min(e[k] for e in ends) - rule.search_depth
                        a1 = max(e[k] for e in ends) + rule.search_depth
                        inside &= lo[k] <= a1 and hi[k] >= a0
                    else:
                        inside &= lo[k] - reach <= ends[0][k] <= hi[k] + reach
                if inside:
                    labs |= _labels_of([lf.label])
        if len(labs) == 1:
            label = next(iter(labs))
        h["mount_label"] = label
    for h in holes:
        if h["mount_label"] and sum(x["mount_label"] == h["mount_label"] for x in holes) > 1:
            h["_shared"] = True                                       # one solid beside several holes: its label names none of them, and whoever looks a hole up by name would get another one
    for h in holes:
        if h.pop("_shared", False):
            h["mount_label"] = None
        label = h["mount_label"]
        c = h.get("center_seat_xyz") or (h.get("opening_centers_xyz") or [[0, 0, 0]])[0]
        axes, _ = plane_axes((h.get("board_hole") or {}).get("axis", [0, 0, 1]))
        h["name"] = label or f"hole at ({', '.join(f'{float(np.dot(c, e)):.2f}' for _, e in axes)})"
    labels = [h["mount_label"] for h in holes]
    for k, h in enumerate(holes, 1):
        h["index"] = k
    if holes and all(labels) and len(set(labels)) == len(labels):
        for h in holes:
            h["id"] = h["mount_label"]
        key = lambda h: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", h["id"])]  # noqa: E731
        holes.sort(key=key)


# ---------------------------------------------------------------- per-hole advice

def _offset(h, rule):
    v = h.get("offset_vector_seat_xyz")
    if v is None:
        return None
    axes, _ = plane_axes(h["board_hole"]["axis"])
    d = [float(np.dot(v, e)) for _, e in axes]
    return {"axes": [a for a, _ in axes], "vector_mm": [round(x, 6) for x in d],
            "magnitude_mm": round(math.hypot(*d), 6), "offset_max_over_span_mm": h.get("offset_mm"),
            "limit_mm": rule.max_offset}


def _after(h, off):
    """The offset that is left when the mount or the hole is moved as the sentence says, in the decimals that it says: at the seat or, for a tilted axis, at the
    far face of the board."""
    axes, _ = plane_axes(h["board_hole"]["axis"])
    left = [x - (float(mm(x)) if abs(x) >= SIG else 0.0) for x in off["vector_mm"]]
    seat, far = h.get("offset_vector_seat_xyz"), h.get("offset_vector_far_xyz")
    tilt = [float(np.dot(np.subtract(far, seat), e)) for _, e in axes] if seat and far else [0.0, 0.0]
    return max(math.hypot(*left), math.hypot(*(a + b for a, b in zip(left, tilt))))


def _mount_ref(h):
    return f"the {h['mount_label']} mount" if h.get("mount_label") else f"the mount under the {h['name']}"


def _where(h):
    return h["name"] if h.get("mount_label") else f"the {h['name']}"


def _inspect_offset(h, off):
    P = h["center_seat_xyz"]
    Q = (h.get("partner") or {}).get("axis_point_at_seat_xyz") or P
    comps = [(a, x) for a, x in zip(off["axes"], off["vector_mm"]) if abs(x) >= SIG]
    how = (f"in CAD, measure in the board plane from the board-hole axis at {xyz(P)} mm to the "
           f"{h['mount_label'] + ' mount' if h.get('mount_label') else 'mating'} axis at {xyz(Q)} mm")
    if len(comps) == 1 and comps[0][0] in AXN:
        other = [a for a in off["axes"] if a != comps[0][0]][0]
        how += f"; a section plane {other} = {P[AXN.index(other)]:.2f} mm passes through both axes"
    return {"xyz_mm": P, "mount_axis_xyz_mm": Q, "how": how}


def hole_advice(h, rule):
    """Problems, the change to make and where to look, for one FAIL or INCONCLUSIVE hole."""
    t = h.get("tests") or {}
    problems, changes, dim, told = [], [], None, set()               # `told`: changes that explain and ask for nothing
    off = h.get("offset_in_plane")
    inspect = None
    band = rule.band
    name, ref = h["name"], _mount_ref(h)
    if off:
        inspect = _inspect_offset(h, off)
    if t.get("offset") in ("violation", "indeterminate"):
        e = h["offset_mm"]
        comps = [(a, x) for a, x in zip(off["axes"], off["vector_mm"]) if abs(x) >= SIG]
        mv = " and ".join(f"{smm(-x)} mm in {a}" for a, x in comps) or f"{mm(e)} mm toward the hole axis"
        hv = " and ".join(f"{smm(x)} mm in {a}" for a, x in comps) or f"{mm(e)} mm toward the mount axis"
        rel = ">" if t["offset"] == "violation" else f"is within +/-{mm(band)} mm of"
        text = (f"move {ref} by {mv}, or move the board hole by {hv}; "
                f"offset {mm(e)} mm {rel} {mm(rule.max_offset)} mm")
        min_change = max(0.0, e - (rule.max_offset - band))
        problems.append(f"{name}: mount axis is {mm(e)} mm off the board-hole axis (dx {smm(off['vector_mm'][0])}, "
                        f"dy {smm(off['vector_mm'][1])} mm in {off['axes'][0]}{off['axes'][1]}); "
                        f"limit {mm(rule.max_offset)} mm" + ("" if t["offset"] == "violation"
                                                             else f" (within the +/-{mm(band)} mm band: undecided)"))
        changes.append(text)
        if len(comps) == 1:
            axis, direction = comps[0][0], ("-" if comps[0][1] > 0 else "+") + comps[0][0]
        else:
            axis = "".join(a for a, _ in comps) or None
            direction = ", ".join(f"{smm(-x)} {a}" for a, x in comps) or None
        dim = {"quantity": "offset", "part": f"{h['mount_label']} mount" if h.get("mount_label") else name,
               "parts": (h.get("partner") or {}).get("parts"), "axis": axis,
               "offset_mm": e, "offset_vector_mm": dict(zip(off["axes"], off["vector_mm"])),
               "limit_mm": rule.max_offset, "change_mm": round(math.hypot(*[x for _, x in comps]) if comps else e, 6),
               "min_change_mm": round(min_change, 6), "direction": direction, "text": text}
    if t.get("clearance") in ("violation", "indeterminate"):
        c = h["clearance_mm"]
        r_b = h["board_hole"]["radius"]
        passing = r_b - c - h["offset_mm"]
        c0 = r_b - passing
        problems.append(f"{name}: radial clearance {mm(c)} mm "
                        + ("<" if t["clearance"] == "violation" else "is within the band of")
                        + f" {mm(rule.min_clearance)} mm ({h.get('clearance_formula', '')})")
        moved = t.get("offset") in ("violation", "indeterminate")
        rest = _after(h, off)
        if c0 - rest - HAIR < rule.min_clearance + band:
            # to move the mount onto the axis is not enough: the hole has to be larger, by as much as is missing where the mount is then
            e = rest if moved else h["offset_mm"]
            need = up(2 * (passing + e + rule.min_clearance + band))
            text = (f"enlarge the {name} board hole from d {mm(2 * r_b)} to at least {mm(need)} mm, or use a "
                    f"screw of at most d {mm(down(2 * (r_b - e - rule.min_clearance - band)))} mm; "
                    + (f"centred clearance is {mm(c0)} mm" if moved or h["offset_mm"] < SIG else f"clearance is {mm(c)} mm, centred {mm(c0)} mm")
                    + f", and {mm(rule.min_clearance)} mm and the band of {mm(band)} mm are required (whether the board has the room, and the screw head stays larger than the hole, is "
                      "not looked at here)")
            if need > rule.hole_range[1]:
                text += f"; hole_diameter_range ends at {mm(rule.hole_range[1])} mm and has to include it"
            changes.append(text)
            if dim is None:
                dim = {"quantity": "clearance", "part": f"board hole {name}", "parts": [h["board_part"]],
                       "axis": None, "offset_mm": h["offset_mm"], "limit_mm": rule.min_clearance,
                       "change_mm": round(need - 2 * r_b, 6), "direction": "larger diameter", "text": text}
        elif t.get("offset") in ("violation", "indeterminate"):
            changes.append(f"the clearance follows from the offset: centred, it is {mm(c0)} mm")
            told.add(changes[-1])
        else:
            comps = [(a, x) for a, x in zip(off["axes"], off["vector_mm"]) if abs(x) >= SIG]
            need = max(0.0, rule.min_clearance + band - c)
            mv = " and ".join(f"{smm(-x)} mm in {a}" for a, x in comps)
            hv = " and ".join(f"{smm(x)} mm in {a}" for a, x in comps)
            rel = "<" if t["clearance"] == "violation" else f"is within +/-{mm(band)} mm of"
            far = math.dist(h.get("offset_vector_far_xyz") or [0] * 3, h.get("offset_vector_seat_xyz") or [0] * 3)
            text = (f"move {ref} by {mv}, or move the board hole by {hv}"
                    + (f" (at least {mm(up(need))} mm toward each other)" if far < 1e-6 else "") + f"; clearance {mm(c)} mm {rel} {mm(rule.min_clearance)} mm, centred {mm(c0)} mm")
            changes.append(text)
            if dim is None:
                dim = {"quantity": "clearance", "part": f"{h['mount_label']} mount" if h.get("mount_label") else name,
                       "parts": (h.get("partner") or {}).get("parts"),
                       "axis": comps[0][0] if len(comps) == 1 else "".join(a for a, _ in comps),
                       "offset_mm": h["offset_mm"], "offset_vector_mm": dict(zip(off["axes"], off["vector_mm"])),
                       "clearance_mm": c, "limit_mm": rule.min_clearance,
                       "change_mm": round(math.hypot(*[x for _, x in comps]), 6), "min_change_mm": round(need, 6),
                       "direction": (("-" if comps[0][1] > 0 else "+") + comps[0][0]) if len(comps) == 1
                       else ", ".join(f"{smm(-x)} {a}" for a, x in comps), "text": text}
    if t.get("angle") in ("violation", "indeterminate"):
        problems.append(f"{name}: mount axis tilted {h['angle_deg']:.3f} deg from the board-hole axis "
                        f"(limit {rule.max_angle_deg} deg)")
        text = f"square {ref} to the board: tilt {h['angle_deg']:.3f} deg > {rule.max_angle_deg} deg"
        changes.append(text)
        if dim is None:
            dim = {"quantity": "angle", "part": f"{h['mount_label']} mount" if h.get("mount_label") else name,
                   "parts": (h.get("partner") or {}).get("parts"), "axis": None, "offset_mm": h["offset_mm"],
                   "angle_deg": h["angle_deg"], "limit_deg": rule.max_angle_deg, "change_deg": h["angle_deg"],
                   "direction": None, "text": text}
    s = h.get("seating") or {}
    _, nax = plane_axes(h["board_hole"]["axis"]) if h.get("board_hole") else (None, None)
    if t.get("seating_gap") in ("violation", "indeterminate") and s.get("gap_mm") is not None:
        g = s["gap_mm"]
        text = (f"close the {mm(g)} mm gap under the board at {_where(h)}: raise the seat of {ref} or lower the "
                f"board by {mm(max(0.0, down(g)))} mm (at least {mm(up(max(0.0, g - rule.max_gap + band)))} mm); limit {mm(rule.max_gap)} mm")
        problems.append(f"{name}: board sits {mm(g)} mm above the nearest mount surface "
                        f"(lower bound {s.get('gap_lower_bound_mm')}); limit {mm(rule.max_gap)} mm")
        changes.append(text)
        if s.get("contact_xyz"):
            inspect = {"xyz_mm": s["contact_xyz"], "how": f"in CAD, measure along the board normal at {xyz(s['contact_xyz'])} mm"}
        if dim is None:
            dim = {"quantity": "seating_gap", "part": f"{h['mount_label']} mount" if h.get("mount_label") else name,
                   "parts": (h.get("partner") or {}).get("parts"), "axis": nax, "offset_mm": h["offset_mm"],
                   "gap_mm": g, "limit_mm": rule.max_gap, "change_mm": g,
                   "direction": h.get("side"), "text": text}
    if t.get("seating_interference") == "violation":
        g, ov = s.get("gap_mm"), s.get("overlap_volume_mm3")
        shank = bool((h.get("partner") or {}).get("pin_radii"))
        if shank and h.get("clearance_mm", 1) < 0:
            problems.append(f"{name}: the modelled screw/pin shank cuts into the board-hole wall "
                            f"(common volume {ov:.3f} mm^3), a consequence of the offset")
        else:
            problems.append(f"{name}: board and mount overlap by {mm(-g)} mm along the hole axis "
                            f"(common volume {ov:.3f} mm^3)")
            text = f"remove the {mm(-g)} mm overlap between the board and {ref} at {_where(h)}"
            changes.append(text)
            if s.get("contact_xyz"):
                inspect = {"xyz_mm": s["contact_xyz"], "how": f"in CAD, section through {xyz(s['contact_xyz'])} mm "
                                                              f"along the board normal"}
            if dim is None:
                dim = {"quantity": "seating_interference",
                       "part": f"{h['mount_label']} mount" if h.get("mount_label") else name,
                       "parts": (h.get("partner") or {}).get("parts"), "axis": nax, "offset_mm": h.get("offset_mm"),
                       "overlap_mm": -g, "limit_mm": 0.0, "change_mm": -g, "direction": None, "text": text}
    # reasons without a measurement
    rs = {r.split(":")[0] for r in h.get("reasons", [])}
    sr = rule.search_radius
    if "unpaired" in rs:
        near = h.get("nearby_axes_without_hole_or_pin") or []
        part = h.get("nearby_partial_cylinders") or []
        problems.append(f"{name}: no mating hole, pin or screw axis within {mm(sr)} mm of the hole axis"
                        + (f"; nearby axes without a hole or pin: {[a['axis_point_xyz'] for a in near]}" if near else "")
                        + (f"; partial cylinders nearby: {len(part)}" if part else ""))
        changes.append(f"check that the parts of the mount under {_where(h)} are in [mating] parts; if they are, the "
                       f"mount is more than {mm(sr)} mm off or missing: look in CAD at the hole axis")
    if "ambiguous" in rs:
        cs = h.get("candidates") or []
        problems.append(f"{name}: {len(cs)} candidate mating axes: "
                        + "; ".join(f"{c['parts']} at {c['axis_point_xyz']} ({c['side']}, offset "
                                    f"{c['offset_at_seat_mm']} mm)" for c in cs))
        changes.append(f"the check does not guess between them: narrow [mating] parts or set [mating] side so "
                       f"only the intended mount remains near {_where(h)}")
    if "unsupported_hole_shape" in rs:
        problems.append(f"{name}: the board opening is a {h['shape']} ({h.get('size_mm')} mm), not analysed")
        changes.append(f"check {_where(h)} by hand, or exclude it with hole_diameter_range only if it is not a "
                       "mounting hole")
    if "tilted_hole" in rs:
        problems.append(f"{name}: the hole ({h.get('size_mm')} mm) is tilted by {h.get('tilt_deg')} deg against the board normal, not analysed")
        changes.append(f"look at {_where(h)} in CAD: a hole that should be at right angles to the board has to be corrected there")
    if "stepped_hole" in rs:
        problems.append(f"{name}: the hole ({h.get('size_mm')} mm) has more than one diameter on its way through the board, or a recess or a chamfer at both ends, or does not go through; not analysed")
        changes.append(f"look at {_where(h)} in CAD and check it by hand: this check measures a bore that goes through the board and is nowhere narrower")
    if "non_cylindrical_wall" in rs:
        problems.append(f"{name}: round opening without a cylindrical wall in the board")
        changes.append("re-export the board with true cylindrical hole walls")
    if "no_seat_found" in rs:
        problems.append(f"{name}: no mating surface found under the board in the probe annulus")
        changes.append(f"check that the part the board rests on at {_where(h)} is in [mating] parts")
    if "evaluation_failure" in rs:
        problems.append(f"{name}: evaluation failed: {h.get('error', '')}")
        changes.append("rerun; if it repeats, re-export the parts or report the file")
    if inspect is None:
        P = h.get("center_seat_xyz") or (h.get("opening_centers_xyz") or [None])[0]
        if P:
            inspect = {"xyz_mm": P, "how": f"in CAD, look at the board hole and the parts below it at {xyz(P)} mm"}
    return {"name": name, "status": h.get("status"), "offset_in_plane": off, "clearance_mm": h.get("clearance_mm"),
            "problems": problems, "change": "; and ".join(x for x in changes if x not in told) or None, "changes": changes,
            "inspect": inspect, "dimension": dim}


# ---------------------------------------------------------------- run summary

_RUN_REASON = {
    "hole_count_mismatch": "found {n} candidate hole(s) in hole_diameter_range {rng} mm, expected {exp}: a mounting "
                           "hole is missing from the export, or the range catches other openings",
    "no_holes_found": "no board opening in hole_diameter_range {rng} mm",
    "fail_witness_unreliable_placement": "a hole fails, but the STEP placement cross-check failed, so the "
                                         "witness is not trusted",
}


def summarize(res, rule, counts):
    holes = res.get("holes") or []
    for h in holes:
        off = _offset(h, rule) if h.get("board_hole") and "offset_mm" in h else None
        if off:
            h["offset_in_plane"] = off
        if h.get("status") in ("FAIL", "INCONCLUSIVE"):
            h["advice"] = hole_advice(h, rule)
    v = res["verdict"]
    lines, steps, inspect, dim = [], [], None, None
    bad = [h for h in holes if h.get("status") != "PASS"]
    if v == "FAIL":
        fails = [h for h in holes if h["status"] == "FAIL"]
        worst = max(fails, key=lambda h: ((h["advice"]["dimension"] or {}).get("quantity") == "offset",
                                          h.get("offset_mm") or 0))
        head = f"FAIL: {', '.join(h['name'] for h in fails)}: " + (worst["advice"]["problems"][0].split(': ', 1)[-1]
                                                                    if worst["advice"]["problems"] else "")
        lines.append(head)
        inspect, dim = worst["advice"]["inspect"], worst["advice"]["dimension"]
    elif v == "PASS":
        lim = min(holes, key=lambda h: h["clearance_mm"])
        lines.append(f"PASS: all {len(holes)} mounting hole(s) aligned with their mounts")
        lines.append(f"limiting: {lim['name']} clearance {mm(lim['clearance_mm'])} mm (minimum "
                     f"{mm(rule.min_clearance)} mm); largest offset {mm(max(h['offset_mm'] for h in holes))} mm "
                     f"(limit {mm(rule.max_offset)} mm)")
        P = lim["center_seat_xyz"]
        inspect = {"xyz_mm": P, "how": f"in CAD, the tightest hole is {lim['name']}, axis at {xyz(P)} mm"}
    else:
        first = next((p for h in bad for p in (h.get("advice") or {}).get("problems", [])), None)
        lines.append("INCONCLUSIVE (" + (", ".join(sorted(set(res.get("reasons", [])))) or "not proven") + ")"
                     + (f": {first}" if first else ""))
        if bad and bad[0].get("advice"):
            inspect = bad[0]["advice"]["inspect"]
    hole_lines = []
    for h in holes:
        if "offset_mm" in h:
            o = h.get("offset_in_plane") or {}
            vec = o.get("vector_mm", [0, 0])
            ax = o.get("axes", ["X", "Y"])
            hole_lines.append(f"{h['name']}: {h['status']}  offset {mm(h['offset_mm'])} mm "
                              f"(d{ax[0]} {smm(vec[0])}, d{ax[1]} {smm(vec[1])}; limit {mm(rule.max_offset)})  "
                              f"clearance {mm(h['clearance_mm'])} mm (min {mm(rule.min_clearance)})")
        else:
            hole_lines.append(f"{h['name']}: {h['status']}  {', '.join(h.get('reasons', []))}")
    lines += hole_lines
    for h in bad:
        a = h.get("advice") or {}
        for p in a.get("problems", []):
            if p not in lines and not (v == "FAIL" and lines[0].endswith(p.split(': ', 1)[-1])):
                lines.append(p)
        for c in a.get("changes", []):
            if c not in steps:
                steps.append(c)
    for r in sorted(set(res.get("reasons", []))):
        if r in _RUN_REASON:
            lines.append(_RUN_REASON[r].format(n=len(holes), rng=list(rule.hole_range), exp=rule.expected_holes))
    if res.get("selector_error"):
        lines.append(f"selector error: {res['selector_error']}")
        steps.append("list the solids with `motioncheck parts FILE` and copy the selectors into the rule")
    elif res.get("board_error"):
        lines.append(f"board error: {res['board_error']}")
    elif not res.get("assembly"):
        steps.append("check the assembly path(s) in the rule and that the file is a STEP export")
    if bad or v == "FAIL":
        steps.append("fix it in CAD, re-export in the same frame and rerun this rule")
    if inspect:
        inspect = {"xyz_mm": inspect["xyz_mm"], "how": inspect["how"]}
    return {"headline": lines[0] if lines else v, "lines": lines, "inspect": inspect, "dimension": dim,
            "next_steps": steps, "counts": counts, "hole_lines": hole_lines}
