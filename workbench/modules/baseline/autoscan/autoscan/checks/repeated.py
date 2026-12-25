"""C13 inconsistent repeated features (SPEC section 3).

(a) Holes of one solid that differ slightly from a majority size (one 3.0 among 3.2 siblings).
(b) Near-identical definitions: same face-type counts, volume within the profile's relative tolerance, not equal.
(c) Instances of one definition whose relationships differ from their siblings (contacts, interference class, gap).
All three are inferences about intent (repetition suggests sameness) over exact measurements.
"""
from __future__ import annotations

import collections

import numpy as np

from ..findings import measured

MIN_FACES_NEAR_IDENTICAL = 7


def run(ctx):
    inv, P, F = ctx.inv, ctx.profile, ctx.F
    ctx.progress.begin("repeated", "Consistency of repeated features and parts", planned=3)
    _hole_sizes(ctx)
    ctx.progress.tick()
    _near_identical(ctx)
    ctx.progress.tick()
    _instance_relations(ctx)
    ctx.progress.tick()
    ctx.progress.end()


def _d(v):
    """A diameter as it has to be made: with four digits a hole of 10.125 was called 10.12, and one made like that was an outlier again."""
    return f"{v:.4f}".rstrip("0").rstrip(".")


def _hole_sizes(ctx):
    inv, F = ctx.inv, ctx.F
    for key, holes in inv.holes_by_solid.items():
        allh = [h for h in holes if h.get("shape") == "round" and h.get("diameter_mm")]
        # holes of one pattern share their kind (through or blind) and, when blind, their depth (0.1 mm)
        families = {}
        for h in allh:
            fam = (h.get("kind"), round(float(h.get("depth_mm") or 0.0), 1) if h.get("kind") != "through" else None)
            families.setdefault(fam, []).append(h)
        clusters = []
        for rh in families.values():
            if len(rh) < 3:
                continue
            # clusters of similar diameters (within 15 % of each other)
            rh.sort(key=lambda h: h["diameter_mm"])
            cur = [rh[0]]
            for h in rh[1:]:
                if h["diameter_mm"] <= cur[0]["diameter_mm"] * 1.15:
                    cur.append(h)
                else:
                    clusters.append(cur)
                    cur = [h]
            clusters.append(cur)
        for cl in clusters:
            if len(cl) < 3:
                continue
            vals = collections.Counter(round(h["diameter_mm"], 4) for h in cl)
            major, nmaj = vals.most_common(1)[0]
            if nmaj < 2 or nmaj == len(cl):
                continue
            # only a clear majority defines the "intended" size
            if nmaj <= len(cl) - nmaj:
                continue
            s = inv.by_key[key]
            for h in cl:
                dv = h["diameter_mm"] - major
                if abs(dv) <= 1e-3:
                    continue
                if vals[round(h["diameter_mm"], 4)] > 1:
                    continue        # a consistent minority family (several holes of this size), not a lone outlier
                F.add("C13", "hole_size_outlier", "review",
                      f"{s.label}: one hole is d {_d(h['diameter_mm'])} among {nmaj} of d {_d(major)}",
                      f"In {s.key}, {nmaj} of {len(cl)} similar holes have diameter {_d(major)} mm, but hole {h['id']} "
                      f"is {_d(h['diameter_mm'])} mm ({dv:+.4g} mm). Holes of one pattern are usually the same size; "
                      "a lone different one is often a modelling slip (or a deliberate locating hole).",
                      [s.ref("part")], faces=[{"solid": key, "face_index": int(h["faces"][0]), "surface": "cylinder"}],
                      location=h.get("entry_point_mm"),
                      witness={"query": "hole_diameters", "hole": h["id"],
                               "siblings": [x["id"] for x in cl if x is not h]},
                      measured_values=[measured("hole diameter", h["diameter_mm"], "mm"),
                                       measured("majority diameter", major, "mm"),
                                       measured("difference", dv, "mm")],
                      assumptions=["similar holes in one part are meant to be one size (inferred from the majority)"],
                      evidence="inferred_intent", confidence="medium", priority=3,
                      action=f"Make the hole d {_d(major)} like its siblings, or confirm it is deliberately different.",
                      needs_user_input=True, user_input="Is this hole meant to differ from its siblings?",
                      key=(h["id"],), score=abs(dv))


def _near_identical(ctx):
    inv, P, F = ctx.inv, ctx.profile, ctx.F
    defs = {d["id"]: d for d in inv.definitions}
    first = {}
    for s in inv.solids:
        if s.definition and s.definition not in first:
            first[s.definition] = s
    reps = list(first.values())
    rt = P["repeat_rel_tol"]
    for a in range(len(reps)):
        sa = reps[a]
        if not sa.volume or sa.volume <= 0:
            continue
        for b in range(a + 1, len(reps)):
            sb = reps[b]
            if not sb.volume or sb.volume <= 0 or sa.face_types != sb.face_types:
                continue
            if len(sa.faces) < MIN_FACES_NEAR_IDENTICAL:
                continue        # plain blocks and plates are too generic to infer that two were meant to be one part
            if abs(sa.volume - sb.volume) > rt * max(sa.volume, sb.volume):
                continue
            if abs(sa.volume - sb.volume) <= 1e-4 * max(sa.volume, sb.volume):
                continue        # numerically the same part (integration noise), not a variant
            ea = np.sort(sa.obox[3:] - sa.obox[:3])
            eb = np.sort(sb.obox[3:] - sb.obox[:3])
            if np.max(np.abs(ea - eb)) > max(1.0, 0.1 * float(np.max(ea))):
                continue
            na, nb = defs[sa.definition]["count"], defs[sb.definition]["count"]
            diff_ext = [float(x) for x in (eb - ea)]
            F.add("C13", "near_identical_parts", "review",
                  f"{sa.label} and {sb.label} are nearly but not exactly the same part",
                  f"Definitions {sa.definition} ({na} instance(s), e.g. {sa.key}) and {sb.definition} ({nb}, e.g. "
                  f"{sb.key}) have the same face-type counts and volumes within {rt:.0%} "
                  f"({sa.volume:.5g} vs {sb.volume:.5g} mm^3), sorted box extents differing by "
                  f"{', '.join(f'{x:+.4g}' for x in diff_ext)} mm. Repeated parts that differ slightly are often an "
                  "outdated copy (a standoff 10.0 vs 10.2 mm) or a deliberate variant.",
                  [sa.ref("variant_a"), sb.ref("variant_b")], location=list(sb.centroid) if sb.centroid else None,
                  witness={"query": "definition_signatures", "a": sa.definition, "b": sb.definition},
                  measured_values=[measured("volume difference", sb.volume - sa.volume, "mm^3"),
                                   measured("largest extent difference", float(np.max(np.abs(eb - ea))), "mm")],
                  thresholds=[P.threshold("repeat_rel_tol")],
                  assumptions=["parts with the same topology and nearly equal size are meant to be identical"],
                  evidence="inferred_intent", confidence="low", priority=3,
                  action="Check whether both variants are intended; replace the outdated one if not.",
                  needs_user_input=True, user_input="Are these meant to be the same part?",
                  key=(sa.definition, sb.definition), score=abs(sb.volume - sa.volume) / max(sa.volume, sb.volume))


def _instance_relations(ctx):
    inv, F = ctx.inv, ctx.F
    rel = collections.defaultdict(lambda: {"contacts": 0, "interference": collections.Counter()})
    for pr in ctx.pairs.values():
        if pr.status == "touching":
            rel[pr.i]["contacts"] += 1
            rel[pr.j]["contacts"] += 1
        elif pr.status == "interfering":
            c = ctx.classes.get((pr.i, pr.j), {})
            if c.get("cls") in ("duplicate", "coincident"):
                continue        # a duplicate copy is its own finding (C03); it says nothing about how parts mount
            rel[pr.i]["interference"][c.get("cls", "?")] += 1
            rel[pr.j]["interference"][c.get("cls", "?")] += 1
    for d in inv.definitions:
        if d["count"] < 3:
            continue
        dups = {inv.solids[j].key for (i, j), c in ctx.classes.items() if c.get("cls") == "duplicate"}
        inst = [inv.by_key[k] for k in d["instances"] if k in inv.by_key and k not in dups]
        if len(inst) < 3:
            continue
        sig = {}
        for s in inst:
            r = rel[s.idx]
            sig[s.key] = (min(r["contacts"], 3), tuple(sorted(r["interference"].items())))
        cnt = collections.Counter(sig.values())
        major, nmaj = cnt.most_common(1)[0]
        if nmaj < 2 or nmaj == len(inst) or nmaj <= len(inst) - nmaj:
            continue
        for s in inst:
            if sig[s.key] == major:
                continue
            mine = sig[s.key]
            fnd = F.add("C13", "instance_differs", "review",
                  f"{s.label} sits differently from {nmaj} identical siblings",
                  f"{nmaj} of {len(inst)} instances of definition {d['id']} have {_desc(major)}, but {s.key} has "
                  f"{_desc(mine)}. Identical parts in one assembly are usually mounted the same way; a lone "
                  "different one is often misplaced, missing a mate, or not seated.",
                  [s.ref("instance")], location=list(s.centroid) if s.centroid else None,
                  witness={"query": "instance_relationships", "definition": d["id"], "instance": s.key,
                           "majority": _desc(major), "this": _desc(mine)},
                  measured_values=[measured("contacts", mine[0], "count")],
                  assumptions=["identical parts are mounted the same way (inferred from the majority)"],
                  evidence="inferred_intent", confidence="medium", priority=3,
                  action="Compare this instance with its siblings in CAD and fix its placement if it is not intended.",
                  needs_user_input=True, user_input="Is this instance meant to be mounted differently?",
                  key=(d["id"],), score=1.0)
            for (i, j), c in ctx.classes.items():
                if s.idx in (i, j) and c.get("finding") and c.get("kind") in ("defect", "review"):
                    F.link(fnd, F.get(c["finding"]))


def _desc(sig):
    contacts, inter = sig
    parts = [f"{contacts}{'+' if contacts == 3 else ''} contact(s)"]
    if inter:
        parts.append("interference " + ", ".join(f"{k} x{v}" for k, v in inter))
    else:
        parts.append("no interference")
    return " and ".join(parts)
