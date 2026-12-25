"""Guided setup for `motioncheck holes`: STEP files in, a commented rule TOML out.

    motioncheck holes init ASSEMBLY.step [more.step ...] [--board SEL] [--mating SEL ...] [--screw D]
                           [--hole-range MIN MAX] [--expected-holes N] [--name NAME] --out RULE.toml

What it works out from the B-rep geometry (names are used only to write selectors):

  board     a thin plate solid (largest planar face; thickness <= 6 mm and <= 10 % of its smaller
            in-plane extent) with round openings of 1.5..7 mm that line up with a full cylinder of
            another solid (axis within 10 deg, within 1.5 mm of the opening centre, axially within
            10 mm of the board). An opening is a MOUNTING hole when one of those coaxial cylinders is
            external and at least as large as the hole (a boss, standoff, spacer or screw head that
            supports the board). Openings with only thinner coaxial features (a lacing cord, a wire)
            are not mounting holes; they are listed in the rule's comments.
  mating    every solid that carries such a cylinder at a mounting hole (boss, pilot, standoff,
            screw, nut, pin), written as exact selectors.
  screw     the diameter of a modelled shank: an external cylinder, smaller than the board hole,
            that passes into the board hole. Otherwise --screw is required.
  range     hole_diameter_range brackets the mounting-hole sizes and excludes every other opening.
  limits    written as EXAMPLE values, each marked CHOOSE.

It refuses (exit 2, and says what to pass) when a choice is ambiguous or missing:
  * no plate-like solid with mounting holes, or more than one       -> --board SEL
  * --board matches no solid, several solids, or a non-plate         -> another --board SEL
  * no modelled shank and no --screw; shanks of different diameters;
    --screw different from the modelled shank                        -> --screw D
  * an opening without any coaxial feature has the size of the
    mounting holes (a mount missing from the export, or not a
    mounting hole?)                                                  -> --hole-range MIN MAX
  * --hole-range would leave out an opening that has a mount         -> a wider --hole-range
  * a mounting hole has two distinct mating axes nearby              -> --mating SEL ...
  * --mating leaves a mounting hole without any coaxial feature      -> fix --mating
It never writes a rule that leaves out a hole it identified as a mounting hole, and it always sets
expected_holes, so a revision that loses a hole is INCONCLUSIVE, not PASS.
Exit 0 = rule written, 2 = refused or bad arguments, 3 = the STEP files cannot be read.
"""
from __future__ import annotations

import argparse
import datetime
import math
import os
import sys

import numpy as np

from . import geometry as G

MOUNT_RANGE = (1.5, 7.0)     # mm, opening sizes considered (M1.6 .. M6 clearance holes)
PLATE_MAX_T = 6.0            # mm
PLATE_RATIO = 0.10           # thickness / smaller in-plane extent
PLATE_MIN_SPAN = 10.0        # mm
SEARCH_RADIUS = 1.5
SEARCH_DEPTH = 10.0
PAIR_ANGLE_DEG = 10.0
RANGE_MARGIN = 0.4           # mm, maximum widening of the range beyond the mounting-hole sizes

EXAMPLE_LIMITS = [
    ("min_radial_clearance", 0.05, "mm, on c = r_b - max(r_s, r_p) - e"),
    ("max_offset", 0.25, "mm, mount axis to board-hole axis"),
    ("max_angle_deg", 0.5, "deg, between the axes"),
    ("max_seating_gap", 0.1, "mm, board face to the mount seat; contact (0) is allowed"),
    ("band", 0.005, "mm, error band: results within +/- band of a limit are INCONCLUSIVE"),
    ("angle_band_deg", 0.01, "deg, the same for angles"),
]


class Refuse(Exception):
    """A choice init cannot make on its own (exit 2)."""


def _vertices(shape):
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_VERTEX
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    e = TopExp_Explorer(shape, TopAbs_VERTEX)
    out = []
    while e.More():
        out.append(G.v3(BRep_Tool.Pnt_s(TopoDS.Vertex(e.Current()))))
        e.Next()
    return np.array(out)


def plate_info(lf):
    """(normal, thickness, in-plane extents) if the solid is plate-like, else None."""
    from ..step_loader import bbox, limits
    b = limits(bbox(lf.shape))
    ext = sorted(b[i + 3] - b[i] for i in range(3))
    if ext[1] < PLATE_MIN_SPAN:
        return None
    try:
        n = G.board_normal(lf.shape)
    except Exception:
        return None
    pts = _vertices(lf.shape)
    if len(pts) < 4:
        return None
    e1, e2 = G.frame(n)
    t = float(np.ptp(pts @ n))
    a, c = float(np.ptp(pts @ e1)), float(np.ptp(pts @ e2))
    if t <= PLATE_MAX_T and t <= PLATE_RATIO * min(a, c):
        return {"normal": n, "thickness": t, "extent": (a, c)}
    return None


def _near_box(b, lo, hi, pad):
    return all(b[i] <= hi[i] + pad and b[i + 3] >= lo[i] - pad for i in range(3))


def board_holes(lf, others_feats, pinfo):
    """Openings of a board in MOUNT_RANGE with their coaxial partner features (from other solids)."""
    n, openings = G.board_openings(lf.shape)
    bcyl = [f for f in G.cylinder_features(lf.shape, lf.path) if f["internal"] and f["full"]]
    out = []
    for op in openings:
        if not (MOUNT_RANGE[0] <= op["size"] <= MOUNT_RANGE[1]):
            continue
        rec = {"shape": op["shape"], "size": op["size"], "center": op["openings"][0], "partners": [],
               "board_cyl": None}
        if op["shape"] == "round":
            rec["board_cyl"] = next((f for f in bcyl if abs(f["r"] - op["r"]) <= G.COAX_TOL
                                     and G.line_dist(op["center"], f["point"], f["dir"]) <= G.COAX_TOL), None)
        ends = [np.array(c) for c in op["openings"]]
        if rec["board_cyl"] is not None:
            ends = list(rec["board_cyl"]["end_pts"])
        ts = sorted(float(np.dot(e, n)) for e in ends)
        if ts[1] - ts[0] < 1e-6:
            ts = [ts[0] - pinfo["thickness"], ts[0] + pinfo["thickness"]]
        for f in others_feats:
            if math.degrees(G.angle_between_axes(n, f["dir"])) > PAIR_ANGLE_DEG:
                continue
            if min(G.line_dist(e, f["point"], f["dir"]) for e in ends) > SEARCH_RADIUS:
                continue
            ft = sorted(float(np.dot(p, n)) for p in f["end_pts"])
            if ft[1] < ts[0] - SEARCH_DEPTH or ft[0] > ts[1] + SEARCH_DEPTH:
                continue
            rec["partners"].append(f)
        rec["board_span"] = ts
        # a MOUNT supports the board: some coaxial external cylinder at least as large as the hole
        # (boss, standoff, spacer or screw head). A cord or wire through a lacing hole is not a mount.
        r_b = rec["board_cyl"]["r"] if rec["board_cyl"] is not None else op["size"] / 2
        rec["mount"] = any(not f["internal"] and f["r"] >= r_b - 1e-6 for f in rec["partners"])
        out.append(rec)
    return n, out


def _axes_groups(feats):
    return G.group_coaxial(feats)


def _fmt_xy(p, n):
    axes = [i for i in range(3) if abs(n[i]) < 0.999] if max(abs(n)) > 0.999 else [0, 1, 2]
    return "(" + ", ".join(f"{p[i]:.2f}" for i in axes) + ")"


def draft(paths, board_sel=None, mating_sel=None, screw=None, hole_range=None, expected=None, name=None):
    """Returns (findings dict) or raises Refuse. Pure analysis; writing is separate."""
    from ..step_loader import bbox, limits, load_steps
    asm = load_steps(list(paths) if len(paths) > 1 else paths[0])
    if not asm.load_check.get("ok"):
        raise SystemExit(f"placement cross-check failed: {asm.load_check}")

    # ---- board
    if board_sel:
        try:
            hit = asm.select([board_sel], what="board")
        except SystemExit as e:
            raise Refuse(f"--board {board_sel!r}: {e}") from None
        if len(hit) != 1:
            raise Refuse(f"--board {board_sel!r} matches {len(hit)} solids "
                         f"({[h.path for h in hit][:8]}): pass one board solid's selector from `motioncheck parts`")
        pinfo = plate_info(hit[0])
        if pinfo is None:
            raise Refuse(f"--board {board_sel!r} ({hit[0].path}) is not a thin plate (thickness <= {PLATE_MAX_T} mm "
                         f"and <= {PLATE_RATIO:.0%} of its width); holes checks need a plate-like board")
        boards = [(hit[0], pinfo)]
    else:
        boards = [(lf, p) for lf in asm.leaves for p in [plate_info(lf)] if p is not None]

    if mating_sel:
        try:
            mating_leaves = asm.select(list(mating_sel), what="mating")
        except SystemExit as e:
            raise Refuse(f"--mating: {e}") from None
    else:
        mating_leaves = None

    feats_cache = {}

    def feats_of(lf):
        if lf.path not in feats_cache:
            feats_cache[lf.path] = [f for f in G.cylinder_features(lf.shape, lf.path) if f["full"]]
        return feats_cache[lf.path]

    found = []
    for lf, pinfo in boards:
        b = limits(bbox(lf.shape))
        lo, hi = b[:3], b[3:]
        pool = mating_leaves if mating_leaves is not None else asm.leaves
        others = [o for o in pool if o.path != lf.path and _near_box(limits(bbox(o.shape)), lo, hi, SEARCH_DEPTH)]
        feats = [f for o in others for f in feats_of(o)]
        try:
            n, holes = board_holes(lf, feats, pinfo)
        except Exception as e:  # not analysable as a board
            if board_sel:
                raise Refuse(f"--board {board_sel!r}: cannot read its openings ({e})") from None
            continue
        mounting = [h for h in holes if h["mount"]]
        if mounting or board_sel:
            found.append({"leaf": lf, "plate": pinfo, "normal": n, "holes": holes, "mounting": mounting})
    cand = [f for f in found if f["mounting"]]
    if not board_sel:
        if not cand:
            plates = [f"{lf.path} (t {p['thickness']:.2f} mm)" for lf, p in boards]
            raise Refuse("no board found: no plate-like solid has round openings of "
                         f"{MOUNT_RANGE[0]}..{MOUNT_RANGE[1]} mm with a boss, standoff or screw head of another "
                         f"part on their axis. Plate-like solids: {plates or 'none'}. Pass --board SEL (see `motioncheck parts`), "
                         "and check that the mount parts are in the files")
        if len(cand) > 1:
            raise Refuse("more than one board candidate: " + "; ".join(
                f"{asm.selector_for(f['leaf'].slot, f['leaf'].node_path)} ({len(f['mounting'])} mounting hole(s))"
                for f in cand) + ". Pass --board SEL with the one to check")
    B = cand[0] if cand else found[0]
    lf, n = B["leaf"], B["normal"]
    if not B["mounting"]:
        raise Refuse(f"the board {lf.path} has {len(B['holes'])} opening(s) of {MOUNT_RANGE[0]}..{MOUNT_RANGE[1]} mm "
                     f"but none has a boss, standoff or screw head (an external cylinder at least as large as "
                     f"the hole) on its axis in "
                     + ("the --mating parts" if mating_sel else "another part")
                     + ": are the mounts in these files? Pass --mating SEL ... with the parts that carry them")
    mounting, other = B["mounting"], [h for h in B["holes"] if not h["mount"]]

    # ---- ambiguous partners: two distinct axes at one hole (only when init chooses the mating parts)
    if not mating_sel:
        for h in mounting:
            groups = _axes_groups(h["partners"])
            if len(groups) > 1:
                desc = "; ".join(f"{sorted({m['part'] for m in g['members']})} at "
                                 f"{_fmt_xy(g['point'], n)}" for g in groups)
                raise Refuse(f"the hole at {_fmt_xy(h['center'], n)} has {len(groups)} distinct mating axes within "
                             f"{SEARCH_RADIUS} mm: {desc}. Pass --mating SEL ... with the parts that carry the mount")

    # ---- screw diameter from modelled shanks
    shanks = []
    for h in mounting:
        r_b = h["board_cyl"]["r"] if h["board_cyl"] is not None else h["size"] / 2
        ts = h["board_span"]
        for f in h["partners"]:
            if f["internal"] or f["r"] >= r_b:
                continue
            ft = sorted(float(np.dot(p, n)) for p in f["end_pts"])
            if ft[0] < ts[1] - 1e-6 and ft[1] > ts[0] + 1e-6:      # enters the board hole
                shanks.append((round(2 * f["r"], 4), f["part"], _fmt_xy(h["center"], n)))
    shank_d = sorted({d for d, _, _ in shanks})
    if screw is not None:
        if shank_d and any(abs(d - screw) > 1e-3 for d in shank_d):
            raise Refuse(f"--screw {screw} disagrees with the modelled shank diameter(s) {shank_d} "
                         f"({sorted({p for _, p, _ in shanks})[:6]}): pass the diameter that is right, or fix the model")
        screw_d, screw_src = float(screw), "given with --screw" + (" (equals the modelled shank)" if shank_d else "")
    elif len(shank_d) == 1:
        holes_with = sorted({w for _, _, w in shanks})
        screw_d = shank_d[0]
        screw_src = (f"from the modelled shank d={screw_d:g} in {sorted({p for _, p, _ in shanks})}"
                     f" ({len(holes_with)} of {len(mounting)} holes)")
    elif len(shank_d) > 1:
        raise Refuse(f"modelled shanks have different diameters {shank_d}: pass --screw D")
    else:
        raise Refuse("no modelled screw shank passes through the board holes: pass --screw D, the nominal screw "
                     "diameter in mm (e.g. --screw 3.0 for M3)")

    # ---- hole_diameter_range
    sizes = sorted(h["size"] for h in mounting)
    lo0, hi0 = sizes[0], sizes[-1]
    others_sz = sorted(h["size"] for h in other)
    if hole_range:
        lo, hi = hole_range
        left_out = [h for h in mounting if not (lo - 1e-9 <= h["size"] <= hi + 1e-9)]
        if left_out:
            raise Refuse(f"--hole-range {lo} {hi} leaves out mounting hole(s) with a mount: "
                         + ", ".join(f"d {h['size']:.3f} at {_fmt_xy(h['center'], n)}" for h in left_out)
                         + f"; use a range that includes {lo0:.3f}..{hi0:.3f}")
        range_src = "given with --hole-range"
    else:
        clash = [h for h in other if lo0 - 1e-6 <= h["size"] <= hi0 + 1e-6]
        if clash:
            raise Refuse(f"{len(clash)} board opening(s) have the size of the mounting holes ({lo0:.3f}..{hi0:.3f} mm) "
                         "but no boss, standoff or screw head on their axis: "
                         + ", ".join(f"d {h['size']:.3f} at {_fmt_xy(h['center'], n)}"
                                     + (f" (coaxial: {sorted({f['part'] for f in h['partners']})})" if h["partners"] else "")
                                     for h in clash[:8])
                         + ". Is their mount missing from the files, or are they not mounting holes? Add the "
                         "missing parts, or pass --hole-range MIN MAX to say which sizes are mounting holes (openings "
                         "in the range without a mount make the check INCONCLUSIVE)")
        below = [s for s in others_sz if s < lo0]
        above = [s for s in others_sz if s > hi0]
        lo = max(lo0 - RANGE_MARGIN, (below[-1] + lo0) / 2 if below else -math.inf)
        hi = min(hi0 + RANGE_MARGIN, (above[0] + hi0) / 2 if above else math.inf)
        lo, hi = math.floor(lo * 1000) / 1000, math.ceil(hi * 1000) / 1000
        range_src = (f"brackets the mounting-hole sizes {sorted(set(round(s, 3) for s in sizes))} mm"
                     + (f"; next smaller other opening {below[-1]:.3f} mm" if below else "")
                     + (f"; next larger other opening {above[0]:.3f} mm" if above else ""))
    in_range_unpaired = [h for h in other if lo - 1e-9 <= h["size"] <= hi + 1e-9]

    # ---- mating parts
    if mating_sel:
        mating = list(mating_sel)
        mating_src = "given with --mating"
        if any(m.path == lf.path for m in mating_leaves):
            raise Refuse("--mating includes the board itself")
    else:
        parts = {}
        for h in mounting:
            for f in h["partners"]:
                parts[f["part"]] = True
        by_path = {o.path: o for o in asm.leaves}
        mating = []
        for p in parts:
            o = by_path[p]
            sel = asm.selector_for(o.slot, o.node_path)
            if sel not in mating:
                mating.append(sel)
        import re
        nat = lambda x: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", x)]  # noqa: E731
        mating.sort(key=nat)
        mating_src = "every solid with a cylinder coaxial with a mounting hole"
    return {
        "asm": asm, "paths": list(paths), "board": asm.selector_for(lf.slot, lf.node_path), "board_leaf": lf,
        "plate": B["plate"], "normal": n, "mounting": mounting, "other": other, "in_range_unpaired": in_range_unpaired,
        "screw_d": screw_d, "screw_src": screw_src, "range": (lo, hi), "range_src": range_src,
        "expected": expected if expected is not None else len(mounting) + len(in_range_unpaired)
        if hole_range else len(mounting),
        "mating": mating, "mating_src": mating_src,
        "name": name or f"{lf.label}_mounts".replace(" ", "_"),
    }


def _q(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def write_rule(d, out):
    rdir = os.path.dirname(os.path.abspath(out))
    n = d["normal"]
    files = [os.path.relpath(os.path.abspath(p), rdir) for p in d["paths"]]
    sha = {f: s for _, f, s in (d["asm"].files or [(1, d["asm"].source, d["asm"].sha256)])}
    L = ["# PCB mounting-hole rule drafted by `motioncheck holes init` "
         f"({datetime.date.today().isoformat()}). Check with:",
         f"#   motioncheck holes check {os.path.basename(out)} --out result.json",
         "#",
         "# What init found in the geometry (names were used only to write the selectors):"]
    for p in d["paths"]:
        L.append(f"#   file {p}  sha256 {sha.get(str(p), '')[:16]}")
    pl = d["plate"]
    L.append(f"#   board {d['board']}: plate {pl['thickness']:.3f} mm thick, normal "
             f"{[round(float(x), 4) for x in n]}, {pl['extent'][0]:.1f} x {pl['extent'][1]:.1f} mm")
    for h in sorted(d["mounting"], key=lambda h: tuple(round(float(x), 3) for x in h["center"])):
        parts = sorted({f["part"] for f in h["partners"]})
        L.append(f"#   mounting hole d {h['size']:.3f} at {_fmt_xy(h['center'], n)}: {', '.join(parts)}")
    if d["other"]:
        by = {}
        for h in d["other"]:
            by.setdefault((h["shape"], round(h["size"], 3)), []).append(h)
        for (sh, sz), hs in sorted(by.items(), key=lambda x: x[0][1]):
            inr = d["range"][0] <= sz <= d["range"][1]
            co = sorted({f["part"] for h in hs for f in h["partners"]})
            why = (f"coaxial {', '.join(co[:6])}{' ...' if len(co) > 6 else ''} but no boss, standoff or head"
                   if co else "no coaxial feature in another part")
            L.append(f"#   {'JUDGED, no mount found' if inr else 'not a mounting hole, not judged'}: {len(hs)} x {sh} "
                     f"d {sz:.3f} ({why}), e.g. at {_fmt_xy(hs[0]['center'], n)}")
    L += ["#", "# Review every line marked CHOOSE before you rely on a PASS.", "",
          "[check]", f"name = {_q(d['name'])}"]
    if len(files) == 1:
        L.append(f"assembly = {_q(files[0])}")
    else:
        L.append("assembly = [" + ", ".join(_q(f) for f in files) + "]")
    lo, hi = d["range"]
    L += ["", "[board]", f"parts = [{_q(d['board'])}]",
          f"hole_diameter_range = [{lo:g}, {hi:g}]    # {d['range_src']}",
          f"expected_holes = {d['expected']}    # mounting holes found; a revision that loses or gains one is "
          "INCONCLUSIVE", "",
          "[mating]", f"# {d['mating_src']}",
          "parts = [" + ", ".join(_q(m) for m in d["mating"]) + "]",
          f"search_radius = {SEARCH_RADIUS}    # mm: a mount further off than this is reported unpaired "
          "(INCONCLUSIVE), never paired",
          f"search_depth = {SEARCH_DEPTH}    # mm along the hole axis from the board face",
          "", "[screw]", f"diameter = {d['screw_d']:g}    # {d['screw_src']}", "",
          "[limits]",
          "# EXAMPLE values, not requirements. CHOOSE each one on purpose: screw and board-hole tolerances,",
          "# PCB fabrication tolerance, print or machining accuracy of the mounts."]
    for k, v, why in EXAMPLE_LIMITS:
        L.append(f"{k} = {v:g}    # CHOOSE: example value; {why}")
    L.append("seat_annulus = 1.0    # mm, width of the seating probe ring around each hole")
    with open(out, "w") as fh:
        fh.write("\n".join(L) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="motioncheck holes init", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", nargs="+")
    ap.add_argument("--board", help="selector of the board solid (default: found from the geometry)")
    ap.add_argument("--mating", nargs="+", help="selectors of the parts that carry the mounts (default: found)")
    ap.add_argument("--screw", type=float, help="nominal screw diameter, mm (default: a modelled shank)")
    ap.add_argument("--hole-range", nargs=2, type=float, metavar=("MIN", "MAX"),
                    help="opening diameters judged as mounting holes, mm")
    ap.add_argument("--expected-holes", type=int)
    ap.add_argument("--name")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.screw is not None and not a.screw > 0:
        print("refused: --screw must be > 0", file=sys.stderr)
        return 2
    if a.hole_range and not 0 < a.hole_range[0] <= a.hole_range[1]:
        print("refused: --hole-range needs 0 < MIN <= MAX", file=sys.stderr)
        return 2
    try:
        d = draft(a.step, a.board, a.mating, a.screw, a.hole_range, a.expected_holes, a.name)
    except Refuse as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    except SystemExit as e:          # the loader's SetupError, or a failed placement check
        print(f"error: {getattr(e, 'message', None) or e}", file=sys.stderr)
        return 3
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    write_rule(d, a.out)
    from .rules import load_rule
    load_rule(a.out)                 # the drafted rule must parse with the checker's own loader
    print(f"answers:\n  board   {d['board']}\n  holes   {len(d['mounting'])} mounting hole(s), range "
          f"{list(d['range'])} mm, expected_holes {d['expected']}\n  mating  {d['mating']}\n  screw   "
          f"{d['screw_d']:g} mm ({d['screw_src']})\n  limits  EXAMPLE values: choose them on purpose\n"
          f"wrote {a.out}")
    if d["in_range_unpaired"]:
        print(f"note: {len(d['in_range_unpaired'])} opening(s) in the range have no mount; the check will be "
              "INCONCLUSIVE until that is resolved")
    return 0
