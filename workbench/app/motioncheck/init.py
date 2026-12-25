"""Guided setup for one straight USB boot insertion: STEP files in, commented rule TOML out.

    motioncheck init ENCLOSURE.step BOOT.step --floor 0.25 --out rules/usb.toml
           [--mover SEL] [--stop SEL] [--axis -X] [--pose seated|parked] [--stroke MM]
           [--name NAME] [--answers answers.toml] [--interactive]

    motioncheck init --usb ENCLOSURE.step PLUG.step --floor 0.25 --out rules/usb.toml
           [--basis TEXT] [--mover SEL] [--stop SEL] [--axis +Y] [--seat MM]
      USB mode (phase2/SPEC.md): the plug's shell may enter the receptacle's cavity. The rule
      states the approach (start, axis) and the seated pose; the plug starts outside every
      part's box. A plug exported seated is taken as seated at its drawn pose (seated_at = 0;
      if it is drawn short, the check says by how much). For a plug exported outside, pass
      --seat MM (the travel from the drawn pose to the seat): it is never guessed.

Every answer except the clearance floor has a suggestion, worked out from the part
names and the bounding boxes in the assembly frame. Answers given on the command line,
in an answers file or at the prompts take precedence. The rule says in comments which
values were suggested and which were given. It is written in the schema that
`motioncheck check` accepts today. Exit 0 = rule written, 2 = an answer is missing or invalid.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tomllib

TOL = 0.01        # mm, bbox comparisons
SEAT_TOL = 0.05   # mm, a mover this close to the stop was exported seated
SEAT_MARGIN = 2.0  # mm, extra back-off beyond the enclosure for a seated export
AXES = "XYZ"
MOVER_NAME = re.compile(r"boot|plug|cable|overmold", re.I)
STOP_NAME = re.compile(r"usb|micro|type.?c|receptacle|socket|conn|^j\d+$", re.I)


# ---- the one adapter onto motioncheck's loader (swap here when the CLI grows `parts --json`)

_SCENE = {}


def inventory(paths):
    """[{slot, file, path, label, bbox, selector}] for every solid, from the checker's own merged
    loader, so the selectors written into the rule are exactly the ones `check` resolves."""
    from .step_loader import bbox_tuple, load_steps
    asm = load_steps(list(paths) if len(paths) > 1 else paths[0])
    if not asm.load_check.get("ok"):
        raise SystemExit(f"placement cross-check failed: {asm.load_check}")
    _SCENE["asm"] = asm
    return [{"slot": lf.slot, "file": os.path.abspath(lf.file or asm.source), "path": lf.path,
             "label": lf.label, "bbox": list(bbox_tuple(lf.shape)),
             "selector": asm.selector_for(lf.slot, lf.node_path)} for lf in asm.leaves]


def file_nodes(parts):
    """For each input file with several solids under one common assembly node (a plug made of a
    shell and a boot, say), a part that stands for that node: moving it moves all of them."""
    asm = _SCENE.get("asm")
    out = []
    for slot in sorted({p["slot"] for p in parts}):
        mine = [p for p in parts if p["slot"] == slot]
        if len(mine) < 2:
            continue
        chains = [p["path"].split("/") for p in mine]
        common = []
        for parts_ in zip(*chains):
            if len(set(parts_)) != 1:
                break
            common.append(parts_[0])
        if not common:
            continue
        node = "/".join(common)
        sel = asm.selector_for(slot, node) if asm is not None else node
        b = [min(p["bbox"][i] for p in mine) for i in range(3)] + [max(p["bbox"][i + 3] for p in mine) for i in range(3)]
        out.append({"slot": slot, "file": mine[0]["file"], "path": node, "label": common[-1].split("[")[0],
                    "bbox": b, "selector": sel, "members": [p["path"] for p in mine]})
    return out


def selects_exactly(selector, part, parts):
    """True if `selector` resolves to exactly `part` (as the mover/stop must) in `check`."""
    asm = _SCENE.get("asm")
    if asm is None:
        return selector in (part["label"], part["path"])
    try:
        hit = asm.select([selector], single=True)
    except SystemExit:
        return False
    return len(hit) == 1 and hit[0].path == part["path"] and hit[0].slot == part["slot"]


# ---- pure suggestion logic (bbox = [xmin, ymin, zmin, xmax, ymax, zmax])

def _lo(b, k): return b[k]
def _hi(b, k): return b[k + 3]


def parse_axis(text):
    m = re.fullmatch(r"\s*([+-]?)\s*([xyzXYZ])\s*", text or "")
    if not m:
        raise ValueError(f"axis must look like +X, -Y or Z, not {text!r}")
    return AXES.index(m.group(2).upper()), (-1 if m.group(1) == "-" else 1)


def axis_name(k, sign):
    return ("+" if sign > 0 else "-") + AXES[k]


def gap_along(m, q, k, sign):
    """Distance the mover's leading face must travel along sign*axis k to reach q's facing face."""
    return (_lo(q, k) - _hi(m, k)) if sign > 0 else (_lo(m, k) - _hi(q, k))


def _cross(m, q, k, inside):
    others = [j for j in range(3) if j != k]
    if inside:   # q's cross-section fits inside the mover's (a receptacle behind a boot)
        return all(_lo(q, j) >= _lo(m, j) - TOL and _hi(q, j) <= _hi(m, j) + TOL for j in others)
    return all(_lo(q, j) < _hi(m, j) - TOL and _hi(q, j) > _lo(m, j) + TOL for j in others)


def suggest_mover(parts):
    files = {p["slot"] for p in parts}
    scored = []
    for p in parts:
        alone = len(files) > 1 and sum(q["slot"] == p["slot"] for q in parts) == 1
        why = []
        if alone:
            why.append(f"only solid in {os.path.basename(p['file'])}")
        if MOVER_NAME.search(p["label"]) or (alone and MOVER_NAME.search(os.path.basename(p["file"]))):
            why.append("name looks like a boot/plug/cable")
        if why:
            scored.append((len(why), p, why))
    if not scored:
        return None, "no part is alone in its own STEP file or named like a boot/plug; pass --mover"
    scored.sort(key=lambda t: -t[0])
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        names = ", ".join(t[1]["path"] for t in scored if t[0] == scored[0][0])
        return None, f"several mover candidates ({names}); pass --mover"
    return scored[0][1], "; ".join(scored[0][2])


def suggest_stop(mover, parts, axis=None):
    """Suggest the stop only when it is unambiguous; otherwise refuse and list candidates.
      seated export: the one part the mover's leading face touches, in line with it;
      parked export: the one part ahead whose cross-section fits inside the mover's AND whose
                     name looks like a receptacle. A nearer unnamed part (a light pipe, a rib)
                     is never taken as the stop: choosing it would end the stroke early and leave
                     the real seat unchecked.
    Returns (part, k, sign, gap, reason) or (None, None, None, None, reason)."""
    m = mover["bbox"]
    axes = [axis] if axis else [(k, s) for k in range(3) for s in (1, -1)]
    ahead = []
    several_files = len({p["slot"] for p in parts}) > 1
    for q in parts:
        if q is mover or (several_files and q["slot"] == mover.get("slot")):
            continue
        for k, s in axes:
            g = gap_along(m, q["bbox"], k, s)
            if g >= -TOL and _cross(m, q["bbox"], k, inside=False):
                ahead.append({"q": q, "k": k, "s": s, "gap": g, "inside": _cross(m, q["bbox"], k, inside=True),
                              "named": bool(STOP_NAME.search(q["label"]))})

    def listing(cands):
        return "; ".join(f"{c['q']['path']} {axis_name(c['k'], c['s'])} gap {c['gap']:.3f} mm"
                         for c in sorted(cands, key=lambda c: c["gap"])[:6])

    touching = [c for c in ahead if abs(c["gap"]) <= SEAT_TOL and c["inside"]]
    if len(touching) == 1:
        c = touching[0]
        return c["q"], c["k"], c["s"], c["gap"], ("the mover's leading face touches it in the export (seated), "
                                                  f"in line along {axis_name(c['k'], c['s'])}")
    if len(touching) > 1:
        return None, None, None, None, ("the mover touches several parts in the export (" + listing(touching)
                                        + "); pass --stop with the receptacle's selector")
    named = [c for c in ahead if c["inside"] and c["named"]]
    if len(named) == 1:
        c = named[0]
        return c["q"], c["k"], c["s"], c["gap"], (f"the only receptacle-named part ahead along "
                                                  f"{axis_name(c['k'], c['s'])} whose cross-section fits inside "
                                                  f"the mover's (gap {c['gap']:.3f} mm)")
    why = ("several receptacle-like parts ahead (" + listing(named) + ")" if named else
           "no part ahead is both named like a receptacle and inside the mover's cross-section"
           + (" (in line: " + listing(ahead) + ")" if ahead else ""))
    return None, None, None, None, why + "; pass --stop SEL (and --axis) for the face the plug seats against"


def seated_backoff(mover, stop, parts, k, sign, lateral=0.0):
    """Back-off from a seated pose that takes the mover's leading face clear of every other part
    that comes within `lateral` mm of the mover's cross-section (not only parts in line with it:
    a lip just beside the path further out must also be passed), and the part that sets it."""
    m = mover["bbox"]
    lead = sign * (_hi(m, k) if sign > 0 else _lo(m, k))
    others = [j for j in range(3) if j != k]
    best, who = 0.0, None
    for q in parts:
        if q is mover or q is stop:
            continue
        b = q["bbox"]
        if not all(_lo(b, j) < _hi(m, j) + lateral and _hi(b, j) > _lo(m, j) - lateral for j in others):
            continue
        outer = sign * (_lo(b, k) if sign > 0 else _hi(b, k))
        if lead - outer > best:
            best, who = lead - outer, q
    return best, who


def selector_for(part, parts):
    if part.get("selector"):
        return part["selector"]
    same = [p for p in parts if p["label"] == part["label"]]
    return part["label"] if len(same) == 1 else part["path"]


def find_part(sel, parts):
    hit = [p for p in parts if sel in (p["label"], p["path"]) or selects_exactly(sel, p, parts)]
    if len(hit) != 1:
        raise ValueError(f"{sel!r} matches {len(hit)} solids; use a full path from the list")
    return hit[0]


def plan(parts, given):
    """Fill in the answers. given: dict with optional mover, stop, axis, pose, stroke, floor, name.
    Returns dict of answers, each value paired with 'given' or a 'suggested: ...' note."""
    a = {}
    for n in file_nodes(parts):
        named = MOVER_NAME.search(n["label"]) or MOVER_NAME.search(os.path.basename(n["file"]))
        if given.get("mover") in (n["selector"], n["path"], n["label"]) or (not given.get("mover") and named):
            raise ValueError(f"{os.path.basename(n['file'])} holds several solids under {n['selector']} "
                             f"({', '.join(m.split('/')[-1] for m in n['members'])}); they move together. Use "
                             f"`motioncheck init --usb ...`: the whole node moves, and the plug's shell may enter the "
                             f"receptacle")
    if given.get("mover"):
        a["mover"] = (find_part(given["mover"], parts), "given")
    else:
        p, why = suggest_mover(parts)
        if p is None:
            raise ValueError(why)
        a["mover"] = (p, "suggested: " + why)
    mover = a["mover"][0]
    node = next((n for n in file_nodes(parts) if mover["path"] in n["members"] and n["slot"] == mover["slot"]), None)
    if node is not None:
        # A plug file with several solids (a shell and a boot, say): they move together, and the
        # plug's own shell must never be taken as the stop. General mode cannot express that
        # safely from boxes; USB mode moves the whole node and mates it with the receptacle.
        raise ValueError(f"{os.path.basename(node['file'])} holds several solids under {node['selector']} "
                         f"({', '.join(m.split('/')[-1] for m in node['members'])}); they move together. Use "
                         f"`motioncheck init --usb ...`: the whole node moves, and the plug's shell may enter the "
                         f"receptacle")
    axis = parse_axis(given["axis"]) if given.get("axis") else None
    if given.get("stop"):
        stop = find_part(given["stop"], parts)
        if axis is None:
            opts = [(gap_along(mover["bbox"], stop["bbox"], k, s), k, s) for k in range(3) for s in (1, -1)
                    if gap_along(mover["bbox"], stop["bbox"], k, s) >= -TOL
                    and _cross(mover["bbox"], stop["bbox"], k, inside=False)]
            if not opts:
                raise ValueError(f"{stop['path']} is not in line with {mover['path']}; pass --axis")
            g, k, s = min(opts)
            a["axis"] = ((k, s), f"suggested: {stop['path']} is ahead of the mover along {axis_name(k, s)}")
        else:
            k, s = axis
            g = gap_along(mover["bbox"], stop["bbox"], k, s)
            if g < -TOL:
                raise ValueError(f"{stop['path']} is behind {mover['path']} along {axis_name(k, s)} "
                                 f"(gap {g:.3f} mm): the inward axis is probably {axis_name(k, -s)}")
            a["axis"] = (axis, "given")
        a["stop"] = (stop, "given")
    else:
        stop, k, s, g, why = suggest_stop(mover, parts, axis)
        if stop is None:
            raise ValueError(why)
        a["stop"] = (stop, "suggested: " + why)
        a["axis"] = ((k, s), "given" if axis else "suggested: direction from the mover towards the stop")
    a["gap"] = g
    if given.get("pose"):
        if given["pose"] not in ("seated", "parked"):
            raise ValueError("pose must be 'seated' or 'parked'")
        a["pose"] = (given["pose"], "given")
    else:
        seated = abs(g) <= SEAT_TOL
        a["pose"] = ("seated" if seated else "parked",
                     f"suggested: the mover is {g:.3f} mm from the stop in the export"
                     + (" (touching)" if seated else ""))
    if given.get("floor") is None:
        raise ValueError("no clearance floor: pass --floor MM (your design requirement; 0.25 is only an example)")
    lateral = float(given["floor"]) + 1.0    # anything closer than this beside the path can matter
    back, who = seated_backoff(mover, stop, parts, k, s, lateral)
    a["backoff"] = (back, who)
    if given.get("stroke") is not None:
        a["stroke"] = (float(given["stroke"]), "given")
    elif a["pose"][0] == "parked":
        a["stroke"] = (round(g, 4), "suggested: the gap from the mover's leading face to the stop")
    else:
        why = (f"{back:.3f} mm to bring the leading face clear of {who['path']} (every part within "
               f"{lateral:g} mm of the path) plus {SEAT_MARGIN} mm" if who
               else f"{SEAT_MARGIN} mm (nothing else within {lateral:g} mm of the path)")
        a["stroke"] = (round(back + SEAT_MARGIN, 4), "suggested: " + why)
    if a["stroke"][0] <= 0:
        raise ValueError("stroke must be > 0 mm")
    a["floor"] = (float(given["floor"]), "given")
    a["name"] = given.get("name") or re.sub(r"\W+", "_", f"{mover['label']}_into_{stop['label']}").strip("_").lower()
    return a


def _num(x):
    return f"{x:g}"


def build_rule(a, files, parts, rule_path):
    """Commented TOML text in today's rule schema."""
    mover, stop = a["mover"][0], a["stop"][0]
    (k, s), stroke, pose = a["axis"][0], a["stroke"][0], a["pose"][0]
    msel, ssel = selector_for(mover, parts), selector_for(stop, parts)
    for sel, p in ((msel, mover), (ssel, stop)):
        if not selects_exactly(sel, p, parts):
            raise ValueError(f"cannot write a selector that picks only {p['path']}")
    d = [0, 0, 0]
    d[k] = s
    mb, sb = mover["bbox"], stop["bbox"]
    lead = _hi(mb, k) if s > 0 else _lo(mb, k)
    face = _lo(sb, k) if s > 0 else _hi(sb, k)
    ax, out_ax = axis_name(k, s), axis_name(k, -s)
    rdir = os.path.dirname(os.path.abspath(rule_path))
    start = -stroke if pose == "seated" else 0.0
    L = [f"# motioncheck rule written by `motioncheck init`",
         f"# Check: {mover['path']} pushed {ax} into the enclosure until it seats on {stop['path']}.",
         "# Values marked 'suggested' were inferred from part names and bounding boxes: confirm them in CAD.",
         "# Revised export? Change the file name in [check].assembly and rerun",
         "#   motioncheck check THIS.toml --out NEW.json",
         "# and rerun `motioncheck init` (or `motioncheck parts`) if parts were renamed or moved.",
         "", "[check]", f'name = "{a["name"]}"', "assembly = ["]
    for f in files:
        rel = os.path.relpath(os.path.abspath(f), rdir)
        if rel.startswith(os.path.join("..", "..")):   # far away: keep it absolute, ~ for home
            rel = os.path.abspath(f).replace(os.path.expanduser("~"), "~", 1)
        role = " + ".join(r for r, p in (("mover", mover), ("stop", stop)) if p["file"] == os.path.abspath(f))
        L.append(f'  {json.dumps(rel)},' + (f"   # contains the {role}" if role else ""))
    L += ["]", "", "[motion]",
          f"# MOVER, {a['mover'][1]}", f"#   bbox {mb}",
          f"moving = [{json.dumps(msel)}]",
          f"# INWARD AXIS, {a['axis'][1]}",
          f"#   mover leading face {AXES[k]} = {_num(lead)}, stop facing face {AXES[k]} = {_num(face)}.",
          f"#   Motion runs {ax}; the start is on the {out_ax} side.",
          f"direction = {json.dumps(d)}"]
    if pose == "seated":
        L += [f"# POSE, {a['pose'][1]}",
              f"#   Exported SEATED: the motion starts {_num(stroke)} mm out ({out_ax}) and ends at the pose",
              f"#   drawn in the STEP. `start` is measured along `direction`, so out is negative.",
              f"# STROKE, {a['stroke'][1]}",
              *([f"#   The drawn pose is {_num(round(a['gap'], 4))} mm short of the stop, so the stroke runs that much",
                 f"#   past it and ends touching the stop (the seat must touch for the check to certify it)."]
                if a["gap"] > 1e-4 else []),
              f"start = {_num(start)}", f"travel = {_num(round(stroke + max(a['gap'], 0.0), 4))}"]
    else:
        L += [f"# POSE, {a['pose'][1]}",
              f"#   Exported PARKED outside: the motion starts at the drawn pose (start = 0)",
              f"#   and ends {_num(stroke)} mm further {ax}, on the stop.",
              f"# STROKE, {a['stroke'][1]}",
              "start = 0", f"travel = {_num(stroke)}"]
    L += ["", "[clearance]",
          f"min = {_num(a['floor'][0])}   # mm, YOUR clearance floor (given). 0.25 is only an example in the docs",
          'obstacles = ["*"]   # every other solid in the files above',
          "", "[[allowed_contact]]",
          f"# STOP, {a['stop'][1]}", f"#   bbox {sb}",
          f"parts = [{json.dumps(ssel)}]   # the mover may touch it only at the end of the stroke",
          'scope = "end_of_travel"', ""]
    return "\n".join(L)


def summary(a, parts):
    mover, stop = a["mover"][0], a["stop"][0]
    rows = [("mover", f"{selector_for(mover, parts)}  [{mover['path']}]", a["mover"][1]),
            ("stop", f"{selector_for(stop, parts)}  [{stop['path']}]", a["stop"][1]),
            ("inward axis", axis_name(*a["axis"][0]), a["axis"][1]),
            ("exported pose", a["pose"][0], a["pose"][1]),
            ("stroke", f"{_num(a['stroke'][0])} mm", a["stroke"][1]),
            ("floor", f"{_num(a['floor'][0])} mm", a["floor"][1])]
    return "\n".join(f"  {k:<14}{v:<40}{n}" for k, v, n in rows)


# ---- USB mode -----------------------------------------------------------------------------------

def _min_distance(a_paths, b_paths):
    """Exact distance between two sets of solids in the loaded scene (inf if unknown)."""
    asm = _SCENE.get("asm")
    if asm is None:
        return float("inf")
    from .engine import _distance
    shapes = {lf.path: lf.shape for lf in asm.leaves}
    best = float("inf")
    for a in a_paths:
        for b in b_paths:
            r = _distance(shapes[a], shapes[b])
            if r is not None:
                best = min(best, r[0])
    return best


def _node_part(sel, parts):
    """A part standing for whatever node `sel` names (resolved exactly as `check` will), so a plug
    component with several bodies inside a single combined export can be the mover."""
    asm = _SCENE.get("asm")
    try:
        hit = asm.select([sel], single=True) if asm is not None else []
    except SystemExit as e:
        raise ValueError(f"--mover {sel!r}: {getattr(e, 'message', e)}")
    if not hit:
        raise ValueError(f"--mover {sel!r} matches no part; copy a selector from the list")
    paths = {lf.path for lf in hit}
    mine = [p for p in parts if p["path"] in paths and p["slot"] == hit[0].slot]
    b = [min(p["bbox"][i] for p in mine) for i in range(3)] + [max(p["bbox"][i + 3] for p in mine) for i in range(3)]
    return {"slot": hit[0].slot, "file": mine[0]["file"], "path": sel, "label": sel.split("/")[-1], "bbox": b,
            "selector": sel, "members": [p["path"] for p in mine]}


def _members(p):
    return p.get("members") or [p["path"]]


def plan_usb(parts, given):
    nodes = file_nodes(parts)
    a = {}
    if given.get("mover"):
        pool = nodes + parts
        hit = [p for p in pool if given["mover"] in (p["selector"], p["path"], p["label"])]
        if len(hit) != 1:
            hit = [_node_part(given["mover"], parts)]
        a["mover"] = (hit[0], "given")
    else:
        alone = [n for n in nodes if len({p["slot"] for p in parts}) > 1]
        named = [n for n in alone if MOVER_NAME.search(n["label"]) or MOVER_NAME.search(os.path.basename(n["file"]))]
        if len(named) == 1:
            a["mover"] = (named[0], f"suggested: the one node holding every solid of {os.path.basename(named[0]['file'])}"
                                    " and named like a plug")
        else:
            p, why = suggest_mover(parts)
            if p is None:
                raise ValueError(why)
            a["mover"] = (p, "suggested: " + why)
    mover = a["mover"][0]
    inside = set(_members(mover))
    others = [p for p in parts if p["path"] not in inside or p["slot"] != mover["slot"]]
    m = mover["bbox"]
    axes = [parse_axis(given["axis"])] if given.get("axis") else [(k, s) for k in range(3) for s in (1, -1)]

    def engaged(q, k, s):
        # q's cross-section fits inside the plug's, and q reaches further along s than the plug's lead
        far_q = _hi(q["bbox"], k) if s > 0 else -_lo(q["bbox"], k)
        far_m = _hi(m, k) if s > 0 else -_lo(m, k)
        near_q = _lo(q["bbox"], k) if s > 0 else -_hi(q["bbox"], k)
        back_m = _lo(m, k) if s > 0 else -_hi(m, k)
        return _cross(m, q["bbox"], k, inside=True) and far_q > far_m + TOL and near_q > back_m + TOL
    if given.get("stop"):
        hit = [p for p in others if given["stop"] in (p["selector"], p["path"], p["label"])]
        if len(hit) != 1:
            raise ValueError(f"--stop {given['stop']!r} matches {len(hit)} parts; copy a selector from the list")
        rec = hit[0]
        a["receptacle"] = (rec, "given")
    else:
        cands = [q for q in others if STOP_NAME.search(q["label"]) and any(engaged(q, k, s) for k, s in axes)]
        if len(cands) > 1:
            # a seated plug touches its receptacle; another connector further along the axis does not
            touching = [q for q in cands if _min_distance(_members(mover), [q["path"]]) <= SEAT_TOL]
            if len(touching) == 1:
                cands = touching
        if len(cands) != 1:
            names = ", ".join(q["path"] for q in cands) or "none"
            raise ValueError(f"cannot pick the receptacle: {len(cands)} receptacle-named parts are in line with the "
                             f"plug ({names}); pass --stop SEL")
        rec = cands[0]
        a["receptacle"] = (rec, "suggested: the receptacle-named part in line with the plug whose cross-section fits "
                                "inside the plug's" + (" and that the seated plug touches"
                                                       if _min_distance(_members(mover), [rec["path"]]) <= SEAT_TOL
                                                       else ""))
    dirs = [(k, s) for k, s in axes if engaged(rec, k, s)]
    if not dirs:
        along = f" along {given['axis']}" if given.get("axis") else ""
        raise ValueError(f"{rec['path']} is not in line with the plug{along}: its cross-section does not fit inside the "
                         "plug's, or it does not reach past the plug's leading end. Is it the receptacle the plug "
                         "seats in? List the parts (`motioncheck parts ...`) and pass --stop with the receptacle")
    if len(dirs) != 1:
        raise ValueError(f"cannot tell the inward axis from the boxes ({len(dirs)} candidates); pass --axis")
    k, s = dirs[0]
    a["axis"] = ((k, s), "given" if given.get("axis") else
                 f"suggested: the receptacle reaches past the plug's leading end along {axis_name(k, s)}")
    d = _min_distance(_members(mover), [rec["path"]])
    if d <= SEAT_TOL:
        if given.get("seat") is not None and abs(float(given["seat"])) > 1e-9:
            raise ValueError("the plug is drawn seated (touching the receptacle); --seat applies to a plug drawn "
                             "outside the port")
        a["seated_at"] = (0.0, f"the plug is drawn touching the receptacle ({d:.4f} mm): the drawn pose is the seat")
    else:
        if given.get("seat") is None:
            raise ValueError(f"the plug is drawn {d:.3f} mm from the receptacle (not seated). The seat cannot be "
                             "guessed safely; measure in CAD how far the plug travels from the drawn pose to fully "
                             "seated and pass --seat MM (or export the plug seated)")
        a["seated_at"] = (float(given["seat"]), "given")
    if given.get("floor") is None:
        raise ValueError("no clearance floor: pass --floor MM (your design requirement; 0.25 is only an example)")
    seat = a["seated_at"][0]
    # approach start: the plug's whole box clear of every other part's box, plus a margin
    lead = (_hi(m, k) + seat) if s > 0 else -(_lo(m, k) - seat)
    back, who = 0.0, None
    for q in others:
        b = q["bbox"]
        if not all(_lo(b, j) < _hi(m, j) and _hi(b, j) > _lo(m, j) for j in range(3) if j != k):
            continue
        face = _lo(b, k) if s > 0 else -_hi(b, k)
        if lead - face > back:
            back, who = lead - face, q
    start = math.floor((seat - back - SEAT_MARGIN) * 10) / 10
    a["start"] = (start, (f"suggested: {back:.3f} mm takes the whole plug clear of {who['path']}'s box" if who else
                          "suggested: nothing else is in line") + f", plus {SEAT_MARGIN} mm")
    a["floor"] = (float(given["floor"]), "given")
    a["basis"] = given.get("basis")
    a["name"] = given.get("name") or re.sub(r"\W+", "_", f"{mover['label']}_into_{rec['label']}").strip("_").lower()
    return a


def build_rule_usb(a, files, parts, rule_path):
    mover, rec = a["mover"][0], a["receptacle"][0]
    (k, s), start, seat = a["axis"][0], a["start"][0], a["seated_at"][0]
    asm = _SCENE.get("asm")
    for sel, p in ((mover["selector"], mover), (rec["selector"], rec)):
        if asm is not None:
            hit = asm.select([sel], single=True)
            if sorted(lf.path for lf in hit) != sorted(_members(p)):
                raise ValueError(f"cannot write a selector that picks exactly {p['path']}")
    d = [0, 0, 0]
    d[k] = s
    rdir = os.path.dirname(os.path.abspath(rule_path))
    L = ["# motioncheck rule written by `motioncheck init --usb` (USB mode, phase2/SPEC.md)",
         f"# Check: {mover['path']} pushed {axis_name(k, s)} until it seats in {rec['path']}. The plug's shell may",
         "# enter the receptacle's cavity; interference with it is never allowed, and every other part must keep",
         "# [clearance] min. Values marked 'suggested' come from names and boxes: confirm them in CAD.",
         "", "[check]", f'name = "{a["name"]}"', "assembly = ["]
    for f in files:
        rel = os.path.relpath(os.path.abspath(f), rdir)
        if rel.startswith(os.path.join("..", "..")):
            rel = os.path.abspath(f).replace(os.path.expanduser("~"), "~", 1)
        L.append(f"  {json.dumps(rel)},")
    L += ["]", "", "[motion]", f"# PLUG, {a['mover'][1]}", f"#   bbox {[round(v, 3) for v in mover['bbox']]}",
          f"moving = [{json.dumps(mover['selector'])}]", f"# APPROACH AXIS, {a['axis'][1]}",
          f"direction = {json.dumps(d)}",
          f"# APPROACH START, {a['start'][1]}",
          "#   (a STEP-frame offset along direction; the plug must start fully outside every part's box)",
          f"start = {_num(start)}", f"travel = {_num(round(seat - start, 6))}   # = seated_at - start", "",
          "[usb]", f"# RECEPTACLE, {a['receptacle'][1]}", f"#   bbox {[round(v, 3) for v in rec['bbox']]}",
          f"receptacle = [{json.dumps(rec['selector'])}]",
          f"# SEAT: {a['seated_at'][1]}", f"seated_at = {_num(seat)}", "",
          "[clearance]",
          f"min = {_num(a['floor'][0])}   # mm, YOUR clearance floor (given); it does not apply to the receptacle"]
    if a.get("basis"):
        L.append(f"basis = {json.dumps(a['basis'])}")
    else:
        L.append('# basis = "why min has this value"   # optional; shown with every result')
    L += ['obstacles = ["*"]   # every other solid in the files above', ""]
    return "\n".join(L)


def summary_usb(a):
    rows = [("plug", f"{a['mover'][0]['selector']}", a["mover"][1]),
            ("receptacle", f"{a['receptacle'][0]['selector']}", a["receptacle"][1]),
            ("approach axis", axis_name(*a["axis"][0]), a["axis"][1]),
            ("start", f"{_num(a['start'][0])} mm", a["start"][1]),
            ("seated_at", f"{_num(a['seated_at'][0])} mm", a["seated_at"][1]),
            ("floor", f"{_num(a['floor'][0])} mm", a["floor"][1] + (f" ({a['basis']})" if a.get("basis") else ""))]
    return "\n".join(f"  {k:<14}{v:<34}{n}" for k, v, n in rows)


def _ask(label, default):
    got = input(f"{label} [{default}]: ").strip()
    return got or default


def main(argv=None):
    ap = argparse.ArgumentParser(prog="motioncheck init", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("steps", nargs="+", help="enclosure STEP(s) and the boot STEP, same CAD frame")
    ap.add_argument("--out", help="rule TOML to write (omit to only list parts and suggestions)")
    for f in ("mover", "stop", "axis", "pose", "name"):
        ap.add_argument(f"--{f}")
    ap.add_argument("--stroke", type=float)
    ap.add_argument("--floor", type=float)
    ap.add_argument("--usb", action="store_true", help="write a USB-mode rule (shell may enter the receptacle)")
    ap.add_argument("--seat", type=float, help="USB mode, plug drawn outside: travel from the drawn pose to seated")
    ap.add_argument("--basis", help="why the floor has its value (shown with every result)")
    ap.add_argument("--answers", help="TOML with any of: mover stop axis pose stroke floor name")
    ap.add_argument("--list", action="store_true", help="print every solid, not just the first 12")
    ap.add_argument("--interactive", action="store_true", help="prompt for each answer, suggestion as default")
    o = ap.parse_args(argv)

    given = {}
    if o.answers:
        with open(o.answers, "rb") as fh:
            given.update(tomllib.load(fh))
    given.update({k: v for k, v in vars(o).items()
                  if k in ("mover", "stop", "axis", "pose", "stroke", "floor", "name", "seat", "basis")
                  and v is not None})

    parts = inventory(o.steps)
    print(f"{len(parts)} solids in {len(o.steps)} file(s):", flush=True)
    print(f"  [file] {'selector':<28} {'path':<34} bbox in assembly frame, mm [xmin ymin zmin xmax ymax zmax]")
    for i, p in enumerate(parts):
        if i == 12 and not o.list and len(parts) > 14:
            print(f"  ... {len(parts) - 12} more (--list shows all)")
            break
        print(f"  [{p['slot']}] {selector_for(p, parts):<28} {p['path']:<34} bbox {[round(v, 2) for v in p['bbox']]}")

    if o.usb:
        try:
            a = plan_usb(parts, given)
        except ValueError as e:
            print(f"mc_init: {e}", file=sys.stderr)
            return 2
        print("answers:\n" + summary_usb(a))
        if not o.out:
            return 0
        text = build_rule_usb(a, o.steps, parts, o.out)
        os.makedirs(os.path.dirname(os.path.abspath(o.out)) or ".", exist_ok=True)
        with open(o.out, "w") as fh:
            fh.write(text)
        print(f"wrote {o.out}")
        return 0
    try:
        if o.interactive:
            a = plan(parts, {**given, "floor": given.get("floor", 0.0)})
            given["mover"] = _ask("mover", selector_for(a["mover"][0], parts))
            a = plan(parts, {**given, "floor": 0.0})
            given["stop"] = _ask("stop (the part it seats against)", selector_for(a["stop"][0], parts))
            a = plan(parts, {**given, "floor": 0.0})
            given["axis"] = _ask("inward axis (+X/-X/+Y/-Y/+Z/-Z)", axis_name(*a["axis"][0]))
            a = plan(parts, {**given, "floor": 0.0})
            given["pose"] = _ask("boot exported seated or parked", a["pose"][0])
            a = plan(parts, {**given, "floor": 0.0})
            given["stroke"] = float(_ask("stroke mm", _num(a["stroke"][0])))
            given["floor"] = float(_ask("clearance floor mm (no default; your requirement)", ""))
        a = plan(parts, given)
    except (ValueError, EOFError) as e:
        print(f"mc_init: {e}", file=sys.stderr)
        return 2
    print("answers:\n" + summary(a, parts))
    if not o.out:
        return 0
    text = build_rule(a, o.steps, parts, o.out)
    os.makedirs(os.path.dirname(os.path.abspath(o.out)) or ".", exist_ok=True)
    with open(o.out, "w") as fh:
        fh.write(text)
    print(f"wrote {o.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
