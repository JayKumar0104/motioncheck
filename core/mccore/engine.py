"""Evaluation of a parsed `motioncheck.core/1` input through the pinned checker, in process, under the core policy.

Steps (Release.md enforcement items 1-5):
1. qualify the runtime and run the numerical preflight (exit 5 on failure);
2. read every STEP input once, verify its SHA-256 against the confirmed identity, and evaluate private read-only
   copies of exactly those bytes; re-hash the originals afterwards (a change during the run withholds the result);
3. inventory every solid; each part must resolve to exactly one solid by exact path or label; every solid must be a
   declared part or explicitly ignored with a reason (no silently omitted obstacle); a file with anything in it that the
   importer does not hand over is refused, because the loader does not mention it (contents.py, Phase 17);
4. generate a sanitized checker project containing only the requested checks (no hidden requirement, comparison,
   tolerance, contact allowance or other operation can reach the checker), run it with no child processes;
5. verify the checker delivered exactly the requested checks and nothing else, then decide every check with
   policy.decide from the raw measurements (the checker's own PASS/FAIL words are not used);
6. bind the result to the build, runtime, input bytes, checks, membership, definitions and the checker's raw output.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import os
import re
import tempfile
import time
import uuid
from collections import Counter
from dataclasses import replace
from pathlib import Path

from . import allowlist, closest, contents, extent, form, motion, policy, runtime, schema
from .errors import CoreError, InputRefused, RuntimeRefused
from .schema import Clearance, Move

RESULT_SCHEMA = "motioncheck.core.result/1"
NOT_CLAIMED = [
    "tolerance analysis (nominal CAD only)", "fit, contact, friction, force, stress, deformation or fatigue",
    "any path other than the prescribed straight translation", "free-path planning or rotation",
    "verified repair or comparison between revisions", "hardware suitability or manufacturing approval",
    "universal numerical precision outside the declared domain",
]


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _now():
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def _toml_str(s):
    return json.dumps(s, ensure_ascii=False)


def _strip_index(label):
    return re.sub(r"\[\d+\]$", "", label)


def inventory(asm):
    """[{slot, path, label, bbox, thickness_mm}] for every solid leaf. `bbox` holds the solid for certain (extent.py; the kernel's own box
    of a tilted ring does not); null, with the reason in `no_bbox`, when nobody can say how far the solid reaches."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    out = []
    for lf in asm.leaves:
        bb, why = extent.box(lf.shape)
        if bb is not None and max(abs(x) for x in bb[0] + bb[1]) > policy.DOMAIN["max_abs_coordinate_mm"]:
            bb, _ = extent.closer(lf.shape, bb)
        thick = None
        try:
            # audit A10: a rotation-invariant thickness estimate. 2V/A equals the thickness of a thin plate, the radius
            # of a long pin and a third of a cube's side, so it never overstates how thin a solid is: between two planes w
            # apart V <= w P and A >= 2 P, with P the area the solid covers on them. So a box can only be thicker than it, and
            # where there is no 2V/A nothing is known
            vp, sp = GProp_GProps(), GProp_GProps()
            BRepGProp.VolumeProperties_s(lf.shape, vp)
            BRepGProp.SurfaceProperties_s(lf.shape, sp)
            if sp.Mass() > 0:
                thick = 2.0 * vp.Mass() / sp.Mass()
        except Exception:  # noqa: BLE001
            thick = None
        if bb is not None and thick is not None:
            thick = min(thick, *(h - l for l, h in zip(bb[0], bb[1])))
        out.append({"slot": lf.slot, "path": lf.path, "label": _strip_index(lf.path.rsplit("/", 1)[-1]),
                    "bbox": bb, "thickness_mm": thick, **({} if bb is not None else {"no_bbox": why})})
    return out


def speaks_for(core, things):
    """{name in [ignore]: the things of the inputs it fits}. `things`: solids, surface bodies and components without
    geometry, each {"slot", "path", "label"}, and "kind" for one that is no solid. Looked up here for everybody who asks
    (Phase 17, lane pre): a line gives the reason for one thing, and of several that it fits, one would go unnoticed, maybe
    in the path of a move. The exact name goes before the last name of a path, whatever it is the name of; what is no solid
    is ignored by its exact name only (QA F7), but it counts when the last name of a path has to be the only one."""
    out = {}
    for name in sorted({name for name, _ in core.ignore}):
        exact = [t for t in things if name in (t["path"], f"@{t['slot']}:{t['path']}")]
        last = [t for t in things if t["label"] == name]
        out[name] = exact or (last if any("kind" not in t for t in last) else [])
    return out


def resolve(core, inv, roles, others=()):
    """alias -> leaf (exact path, else unique label), and the completeness of the solid inventory. `others`: what else the
    inputs hold (read_inputs), which an [ignore] entry may name (QA F7) and a part may not be."""
    problems = []
    slot_of = {r: i for i, r in enumerate(roles, 1)}
    chosen = {}
    claimed = {}
    for p in core.parts:
        slot = slot_of[p.input]
        leaves = [x for x in inv if x["slot"] == slot]
        hit = [x for x in leaves if x["path"] == p.select]
        if not hit and any(o["slot"] == slot and o["path"] == p.select for o in others):
            problems.append({"code": "missing_part", "path": f"parts.{p.alias}.select",
                             "message": f"parts.{p.alias}: {p.select!r} in input {p.input} has no solid; name a solid by its "
                                        "exact path"})
            continue
        if not hit:
            hit = [x for x in leaves if x["label"] == p.select]
        if not hit:
            # Phase 17 (QA): exact names, whatever is in them. "post[2]" is the second post, and a CAD name may hold a "*"
            pattern = " (exact names only, no wildcards)" if set(p.select) & set("*?[") else ""
            problems.append({"code": "missing_part", "path": f"parts.{p.alias}.select",
                             "message": f"parts.{p.alias}: no solid named {p.select!r} in input {p.input}{pattern}"})
            continue
        if len(hit) > 1:
            problems.append({"code": "ambiguous_part", "path": f"parts.{p.alias}.select",
                             "message": f"parts.{p.alias}: {p.select!r} matches {len(hit)} solids "
                                        f"({', '.join(x['path'] for x in hit[:6])}); name one exact path"})
            continue
        leaf = hit[0]
        key = (leaf["slot"], leaf["path"])
        if key in claimed:
            problems.append({"code": "duplicate_identity", "path": f"parts.{p.alias}.select",
                             "message": f"parts.{p.alias}: the same solid is already part {claimed[key]!r}"})
            continue
        claimed[key] = p.alias
        chosen[p.alias] = leaf
    ignored = set()

    def exact(x):
        return f"@{x['slot']}:{x['path']}" if len(roles) > 1 else x["path"]
    for name, hits in speaks_for(core, [*inv, *others]).items():
        if not hits:
            problems.append({"code": "dangling_ignore", "path": f"ignore.{name}",
                             "message": f"ignore.{name}: no solid has this path or label (audit B01)"})
        elif any((x["slot"], x["path"]) in claimed for x in hits):
            problems.append({"code": "ignored_part", "path": f"ignore.{name}",
                             "message": f"ignore.{name}: names the solid of a declared part; a part cannot also be "
                                        "ignored (audit B01)"})
        elif len(hits) > 1:
            what = "solids" if all("kind" not in x for x in hits) else "components"
            problems.append({"code": "ambiguous_ignore", "path": f"ignore.{name}",
                             "message": f"ignore.{name}: fits {len(hits)} {what} ({', '.join(map(exact, hits[:12]))}"
                                        f"{' ...' if len(hits) > 12 else ''}); ignore each by its exact path, with its reason"})
        elif "kind" not in hits[0]:                             # else a surface body or the like, ignored with its reason
            ignored.add((hits[0]["slot"], hits[0]["path"]))
    unaccounted = [x for x in inv if (x["slot"], x["path"]) not in claimed and (x["slot"], x["path"]) not in ignored]
    if unaccounted:
        problems.append({"code": "unaccounted_solid", "path": "parts",
                         "message": "solids that are neither a declared part nor in [ignore] with a reason: " +
                                    ", ".join(map(exact, unaccounted[:12])) +
                                    (" ..." if len(unaccounted) > 12 else "")})
    return chosen, problems


POSE_ALLOWANCE_MM = __import__("decimal").Decimal("1e-9")   # Phase 16 C1: outward allowance per moved corner
# Phase 17 (review Phase 16 rc3, boundary qualification): said wherever a box decides the domain
BOX_NOTE = ("the box holds the whole solid and ends outside of it by the file's tolerance, at least 1e-7 mm: this is a conservative box, "
            "not a measured excursion")


def valid_solids(chosen, asm, roles):
    """Phase 17 (C50): a part whose solid is no valid boundary is refused. What of it is there depends on who counts: neither a
    clearance nor a contact that is measured on it is one. (The file itself may be sound: of a turned face that ends on its
    axis, such as a dished end made of an ellipse, the importer keeps the rim and loses the seam and the tip.)"""
    leaves = {(lf.slot, lf.path): lf for lf in asm.leaves}
    for alias, c in chosen.items():
        lf = leaves.get((c["slot"], c["path"]))
        if lf is None:
            continue
        b = closest.boundary(lf.shape).build()
        if b.fault:
            raise InputRefused(f"input {roles[c['slot'] - 1]}: the solid of part {alias!r} is not valid as the importer hands it "
                               f"over ({b.fault}). Nothing that is measured on it means anything: repair it in the CAD system, or "
                               "export it in another form (the profile of a turned face that ends on its axis as a spline; a face on "
                               "a ball or a ring closed by a seam)",
                               code="invalid_solid")


def domain_check(core, chosen, inv=None, asm=None):
    """The declared numerical domain. Phase 15 (review rc1 C3): every solid of the STEP inventory counts, including
    ignored and unused ones, not only the declared parts; moving solids also at both stroke ends.
    Review 0.1.4 rc2 (C1): decided on boxes that hold the solid for certain (extent.py). Where the first one reaches beyond the limit
    and the loaded solids (`asm`) are there, a closer one is made, so that no solid is withheld for a loose box.
    Phase 16 C1: decided on exact values, never on a binary subtraction or a raw direction. The stroke span is the exact
    difference of the declared stations; a moved corner is the exact decimal of the box corner plus the declared station
    times the unit direction the probe and the checker apply (schema.unit_direction), widened outward by
    POSE_ALLOWANCE_MM (far above the kernel's own float translation error inside the domain); a pose is inside only
    if every member's widened corners are provably within the limit."""
    from decimal import Decimal
    from fractions import Fraction
    reasons = []
    lim = policy.DOMAIN
    named = {(v.get("slot"), v.get("path")): a for a, v in chosen.items()}
    solids = [(named.get((x.get("slot"), x.get("path")), x.get("path")), x) for x in inv] if inv is not None \
        else list(chosen.items())
    shapes = {(lf.slot, lf.path): lf.shape for lf in asm.leaves} if asm is not None else {}
    limit = Fraction(float(lim["max_abs_coordinate_mm"]))
    allowance = Fraction(POSE_ALLOWANCE_MM)

    def reaches(leaf, shift=(0, 0, 0), more=0):
        """The greatest coordinate of the solid's box, moved by `shift`, as an exact number; of a closer box when this is too much."""
        def far():
            return max(abs(Fraction(float(leaf["bbox"][k][i])) + shift[i]) for k in (0, 1) for i in range(3)) + more
        shape = shapes.pop((leaf["slot"], leaf["path"]), None) if far() > limit else None
        if shape is not None:
            leaf["bbox"], _ = extent.closer(shape, leaf["bbox"])
        return far()
    for alias, leaf in solids:
        if not leaf.get("bbox"):
            reasons.append(f"{alias}: nobody can say how far it reaches ({leaf.get('no_bbox') or 'no bounding box'})")
        elif (far := reaches(leaf)) > limit:
            reasons.append(f"{alias}: coordinates beyond +/-{lim['max_abs_coordinate_mm']} mm (its box reaches {float(far):.12g} mm; {BOX_NOTE})")
        t = leaf.get("thickness_mm")
        if t is None or t < lim["min_feature_mm"]:
            reasons.append(f"{alias}: thinner than {lim['min_feature_mm']} mm (estimate {t})")
    groups = {g.name: g.members for g in core.groups}

    def exact(x, dec=None):
        # Phase 16 rc2 (review rc1 C2): exact rational values (the declared decimal, else the exact binary value), so
        # no exponent the input accepts is lost to a working precision
        return Fraction(dec) if dec is not None else Fraction(float(x))

    for c in core.checks:
        if not isinstance(c, Move):
            continue
        # audit A11: every pose of a straight stroke lies between the two end poses; every member at both ends
        # must be inside the domain (Phase 16 C1: exact corners, unit direction, outward allowance)
        u = [Fraction(float(x)) for x in c.direction]
        ends = ((getattr(c, "from_dec", None), c.from_mm), (getattr(c, "to_dec", None), c.to_mm))
        for m in groups.get(c.moving, (c.moving,)):
            leaf = chosen.get(m) or {}
            if not leaf.get("bbox"):
                reasons.append(f"{c.id}: {m}: nobody can say how far it reaches")
                continue
            for dec, flt in ends:
                worst = reaches(leaf, [exact(flt, dec) * x for x in u], allowance)
                if worst > limit:
                    reasons.append(f"{c.id}: {m} at s = {dec if dec is not None else flt} mm lies beyond "
                                   f"+/-{lim['max_abs_coordinate_mm']} mm (a corner reaches {float(worst):.12g} mm, "
                                   f"including a {POSE_ALLOWANCE_MM} mm outward allowance; {BOX_NOTE})")
                    break
    for c in core.checks:
        if c.min_clearance_mm > lim["max_floor_mm"]:
            reasons.append(f"{c.id}: floor above {lim['max_floor_mm']} mm")
        if isinstance(c, Move):
            to_d, from_d = getattr(c, "to_dec", None), getattr(c, "from_dec", None)
            span = exact(c.to_mm, to_d) - exact(c.from_mm, from_d)
            if abs(span) > Fraction(float(lim["max_stroke_mm"])):
                shown = (to_d - from_d) if to_d is not None and from_d is not None else float(span)
                if isinstance(shown, Decimal) and shown == Decimal(float(lim["max_stroke_mm"])):
                    shown = f"{lim['max_stroke_mm']} + {float(span - Fraction(float(lim['max_stroke_mm']))):.3g}"
                reasons.append(f"{c.id}: stroke above {lim['max_stroke_mm']} mm (declared span {shown} mm, exact)")
    return reasons


def exact_static(core, chosen, asm):
    """Phase 15 (review rc1 C1): the unrounded minimum distance of every static clearance pair, measured by the core on the same
    loaded solids: with the checker's own kernel call (motioncheck.engine._distance, BRepExtrema) between solids with flat faces
    and straight edges, and by the core's own search, with a proof, for every other pair (Phase 17 C46). The checker's record
    carries its distances rounded to 6 decimals; decisions use these values instead.
    Returns {check id: {"a|b": {"distance_mm", "point_a", "point_b", "curved": what was searched and proven}}}."""
    leaves = {(lf.slot, lf.path): lf for lf in asm.leaves}
    out = {}
    for c in core.checks:
        if not isinstance(c, Clearance):
            continue
        rows, ln = {}, policy.Lines(c.min_clearance_mm, c.band_mm)
        for a in c.parts:
            for b in c.against:
                la = leaves.get((chosen[a]["slot"], chosen[a]["path"]))
                lb = leaves.get((chosen[b]["slot"], chosen[b]["path"]))
                if la is None or lb is None:
                    continue
                q = closest.pair(la.shape, lb.shape)
                try:
                    if q is None:
                        d, pa, pb = motion.kernel_distance(la.shape, lb.shape)
                    else:
                        d, pa, pb, low, done = motion.searched_distance(
                            q, la.shape, lb.shape, enough=motion.enough(ln.fail, ln.need))
                except motion.NoReading as e:
                    rows[f"{a}|{b}"] = {"distance_mm": None, "no_reading": str(e)}      # withholds a PASS of the pair
                    if q is not None:
                        rows[f"{a}|{b}"]["curved"] = dict(closest.described(q), complete=False, proven_mm=0.0)
                    continue
                row = {"distance_mm": float(d), "point_a": list(pa), "point_b": list(pb)}
                if q is not None:
                    row["curved"] = dict(closest.described(q), complete=done, proven_mm=policy.down(policy.exact(max(low, 0.0))))
                if float(d) <= policy.DIST_RES_MM:
                    # review rc2 C-C: the checker rounds common volumes to 6 places (2.5e-7 mm3 became 0); the core
                    # measures the common volume of solids within the contact resolution itself (Phase 16 C3: a reading
                    # at or below the distance resolution, not only an exact zero), with the volume's location
                    pr_ = motion.Probe([(a, la.shape)], [(b, lb.shape)], (1.0, 0.0, 0.0))
                    try:
                        v, loc = pr_.common(0.0, 0, 0)
                    except motion.NoReading:
                        rows[f"{a}|{b}"] = row          # contact, and no volume known: it proves no separation
                        continue
                    row["common_volume_mm3"], row["common_volume_source"] = v, "kernel"
                    if loc is not None:
                        row["common_volume_location_mm"] = loc
                    if v <= policy.INTERFERENCE_MIN_MM3:
                        # Phase 16 C3: a zero is checked with translated copies (a measured Boolean failure mode)
                        low = pr_.station_lower_bound(0.0, 0, 0)
                        if low is not None:
                            row["common_volume_mm3"], row["common_volume_source"] = low, "translated_copy"
                            row["common_volume_basis"] = ("proven lower bound from a copy translated by 1e-5 mm "
                                                          "(V(A n O) >= V((A + t) n O) - |t| W, W the area of every face "
                                                          "a ray along t can leave through): the kernel's own Boolean "
                                                          "reads 0 at the pose (an overlap it does not resolve, or a "
                                                          "measured failure mode)")
                rows[f"{a}|{b}"] = row
        out[c.id] = rows
    return out


def required_pairs(core, c):
    """Every ordered pair a check must cover, by the input's aliases: parts x against, or moving members x obstacles."""
    if isinstance(c, Clearance):
        return [(a, b) for a in c.parts for b in c.against]
    groups = {g.name: list(g.members) for g in core.groups}
    return [(m, o) for m in groups.get(c.moving, [c.moving]) for o in c.obstacles]


def whole_components(core, chosen, asm, raw):
    """{check id: {solid that the check names: [the names of all solids that the checker takes for it]}} of the checks whose record in `raw`
    is one of the same check for these solids. (Phase 19.) The checker knows a component by its name alone (docs/SCOPE.md): it takes every
    solid of it when the check names the first, and finds nothing when the check names a later one. So this is what it writes for a clean
    input; `check` says record_not_conforming and uses nothing of it.
    The rules are the ones of every record, asked of all these solids: a pair with another solid, one that is missing or comes twice,
    another stroke or requirement, a bound that its poses do not prove: such a record is not of this kind."""
    solids, ops, reqs, out = {}, _operations(raw), _requirements(raw), {}
    itself, names = lambda name: name, {k: v["path"] for k, v in chosen.items()}
    for lf in asm.leaves:
        solids.setdefault((lf.slot, lf.node_path), []).append(lf.path)
    own = {a: solids.get((leaf["slot"], leaf["path"]), []) for a, leaf in chosen.items()}
    for c in core.checks:
        want = required_pairs(core, c)
        several = {names[a]: own[a] for pair in want for a in pair if own[a] != [names[a]]}
        res = _op_result({"requirement": reqs.get(c.id)} if isinstance(c, Clearance) else ops.get(c.id))
        if not several or not res:
            continue
        if not whole_static(c, res, _solid_of(alias_map(core, chosen, [i.role for i in core.inputs])))[1] if isinstance(c, Clearance) else \
                move_record(c, res, want, names).usable():
            continue                                            # both of its solids are named: it is the record of this check
        if isinstance(c, Clearance):
            parts, against = (tuple(f"@{chosen[a]['slot']}:{n}" for a in side for n in own[a]) for side in (c.parts, c.against))
            sound = not whole_static(replace(c, parts=parts, against=against), res, itself)[1]
        else:
            sound = move_record(c, res, [(m, o) for a, b in want for m in own[a] for o in own[b]]).usable()
        if sound:
            out[c.id] = several
    return out


def unsound_records(core, chosen, raw, probes, aliases, whole=()):
    """Phase 17 (M1, M4): why the recorded evidence of the checks is not sound: a checker record that is not one of its
    check, or a finished probe record that breaks its own rules (motion.record_problems). `check` decides nothing from such
    evidence; replay reports it as a disagreement (of static checks since Phase 19). `whole`: the checks of whole_components, whose
    record is what the checker writes for them. A static check without any pair is one that the checker did not deliver."""
    names, ops, reqs, out = {k: v["path"] for k, v in chosen.items()}, _operations(raw), _requirements(raw), []
    for c in core.checks:
        if isinstance(c, Move):
            want = required_pairs(core, c)
            rec = move_record(c, _op_result(ops.get(c.id)), want, names)
            out += [f"the checker's record of move {c.id} is not one of this check: {x}" for x in rec.problems[:2] if c.id not in whole]
            bad = motion.record_problems(probes.get(c.id), c, want, policy.Lines(c.min_clearance_mm, c.band_mm).fail)
            out += [f"the recorded probe of move {c.id} is not sound: {x}" for x in bad[:2]]
        elif c.id not in whole:
            res = _op_result({"requirement": reqs.get(c.id)})
            if res:
                out += [f"the checker's record of check {c.id} is not one of this check: {x}" for x in whole_static(c, res, _solid_of(aliases))[1][:2]]
    return out


def _operations(raw):
    return {o.get("id"): o for pr_ in raw.get("procedures") or [] if isinstance(pr_, dict)
            for o in pr_.get("operations") or [] if isinstance(o, dict)}


def _requirements(raw):
    return {r.get("id"): r for r in raw.get("requirements") or [] if isinstance(r, dict)}


def _op_result(op):
    """The checker's record of one operation (its requirement result), or {}."""
    q = op.get("requirement") if isinstance(op, dict) else None
    r = q.get("result") if isinstance(q, dict) else None
    return r if isinstance(r, dict) else {}


def exact_moves(core, chosen, asm, raw):
    """Phase 15 rc3 (review rc2 C-C, C-D): the core's exact probe of every move (mccore.motion), keyed by check id."""
    leaves = {(lf.slot, lf.path): lf for lf in asm.leaves}
    names = {k: v["path"] for k, v in chosen.items()}
    ops = _operations(raw)

    def shape(alias):
        lf = leaves.get((chosen[alias]["slot"], chosen[alias]["path"]))
        return None if lf is None else (alias, lf.shape)
    out = {}
    for c in core.checks:
        if not isinstance(c, Move):
            continue
        want = required_pairs(core, c)
        movers = [shape(m) for m in dict.fromkeys(m for m, _ in want)]
        obstacles = [shape(o) for o in c.obstacles]
        if any(x is None for x in movers + obstacles):
            out[c.id] = {"kind": "move_probe", "status": "error", "note": "a member's solid is not loaded"}
            continue
        res = _op_result(ops.get(c.id))
        ln = policy.Lines(c.min_clearance_mm, c.band_mm)
        out[c.id] = motion.probe_move(c, movers, obstacles, res, ln.fail, record=move_record(c, res, want, names), need=ln.need)
    return out


_UNIT_RE = __import__("re").compile(rb"=\s*\(([^;]*?LENGTH_UNIT\s*\(\s*\)[^;]*?)\)\s*;", __import__("re").S)


def step_units(path, model=None):
    """The length units of a STEP file as its importer parses them (review rc2 C-A; replaces a text search that a comment
    could satisfy): the global unit assignment of every representation context, and every length-unit entity of the
    parsed model. Comments, string literals and other text are not entities and cannot declare a unit.
    Returns (contexts, problems): one length unit per representation context; `problems` is empty only when there is at
    least one context, each context assigns exactly one length unit, and every length unit in the model is the
    millimetre. `model`: the file as contents.parse() has parsed it already."""
    import OCP.StepBasic as SB
    P_ = SB.StepBasic_SiPrefix
    prefixes = {P_.StepBasic_spMilli: "millimetre", P_.StepBasic_spCenti: "centimetre", P_.StepBasic_spMicro: "micrometre",
                P_.StepBasic_spKilo: "kilometre", P_.StepBasic_spNano: "nanometre", P_.StepBasic_spDeci: "decimetre"}

    def length_name(u):
        if u is None:
            return None
        tn = u.DynamicType().Name()
        if "LengthUnit" not in tn:
            return None
        if tn == "StepBasic_SiUnitAndLengthUnit":
            if u.Name() != SB.StepBasic_SiUnitName.StepBasic_sunMetre:
                return "unknown"
            return prefixes.get(u.Prefix(), "metre with another prefix") if u.HasPrefix() else "metre"
        if tn == "StepBasic_ConversionBasedUnitAndLengthUnit":
            try:
                return "conversion-based " + u.Name().ToCString()
            except Exception:  # noqa: BLE001
                return "conversion-based"
        return "unknown"

    if model is None:
        with runtime.NativeStdoutToStderr():
            _, model = contents.parse(path)
    if model is None:
        return [], ["the file cannot be parsed as STEP"]
    m = model
    contexts, every = [], []
    for i in range(1, m.NbEntities() + 1):
        e = m.Value(i)
        n = length_name(e)
        if n is not None:
            every.append(n)
        g = None
        if hasattr(e, "GlobalUnitAssignedContext"):
            try:
                g = e.GlobalUnitAssignedContext()
            except Exception:  # noqa: BLE001
                g = None
        elif e.DynamicType().Name() == "StepRepr_GlobalUnitAssignedContext":
            g = e
        if g is not None:
            us = g.Units()
            ls = [] if us is None else [length_name(us.Value(j)) for j in range(us.Lower(), us.Upper() + 1)]
            ls = [x for x in ls if x is not None]
            contexts.append(ls[0] if len(ls) == 1 else ("none" if not ls else "mixed (" + ", ".join(ls) + ")"))
    problems = []
    if not contexts:
        problems.append("no representation context assigns a length unit")
    bad = sorted({c for c in contexts if c != "millimetre"} | {u for u in every if u != "millimetre"})
    if bad:
        problems.append("length unit(s) other than the millimetre: " + ", ".join(bad))
    return contexts, problems


sweep_band = policy.sweep_band      # the band handed to the checker's sweep for a move (a search target, no decision)


def copy_name(inp):
    """The file name of an input's copy in the run's temporary folder."""
    return f"{inp.role}{Path(inp.file).suffix.lower()}"


def input_lines(copies, roles):
    """The table of input files of the checker project: the only lines of it that name the run's temporary folder."""
    return [f"{r} = {_toml_str(str(copies[r]))}" for r in roles]


def checker_project(core, chosen, copies, roles):
    """The sanitized checker project: only the typed checks, exact selectors, no other construct."""
    slot_of = {r: i for i, r in enumerate(roles, 1)}
    L = ["# generated by motioncheck-core from a validated motioncheck.core/1 input; do not edit", "[project]",
         f"name = {_toml_str(core.name)}", 'units = "mm"', "", "[inputs]", *input_lines(copies, roles), "", "[parts]"]
    for p in core.parts:
        leaf = chosen[p.alias]
        L.append(f"{p.alias} = {{ input = {_toml_str(p.input)}, select = "
                 f"{_toml_str('@' + str(slot_of[p.input]) + ':' + leaf['path'])} }}")
    for g in core.groups:
        L += ["", f"[groups.{g.name}]", f"members = {json.dumps(list(g.members))}",
              f"basis = {_toml_str('confirmed: ' + g.confirmed_by)}"]
    for c in core.checks:
        if isinstance(c, Clearance):
            L += ["", "[[requirement]]", f"id = {_toml_str(c.id)}", 'kind = "clearance"',
                  f"parts = {json.dumps(list(c.parts))}", f"against = {json.dumps(list(c.against))}",
                  f"min_clearance_mm = {c.min_clearance_mm!r}", f"band_mm = {c.band_mm!r}",
                  f"basis = {_toml_str(c.basis)}"]
    moves = [c for c in core.checks if isinstance(c, Move)]
    if moves:
        L += ["", "[[state]]", 'id = "assembled"', 'present = "*"', 'basis = "every part at its CAD pose"', "",
              "[[procedure]]", 'id = "core"', 'basis = "prescribed straight translations (motioncheck-core)"']
        for c in moves:
            L += ["", "[[procedure.operation]]", f"id = {_toml_str(c.id)}", 'state = "assembled"', 'kind = "move"',
                  f"moving = {_toml_str(c.moving)}", f"direction = {json.dumps([float(x) for x in c.direction])}",
                  f"from_mm = {c.from_mm!r}", f"to_mm = {c.to_mm!r}", f"min_clearance_mm = {c.min_clearance_mm!r}",
                  f"band_mm = {sweep_band(c.band_mm)!r}", f"obstacles = {json.dumps(list(c.obstacles))}",
                  f"basis = {_toml_str(c.basis)}"]
    return "\n".join(L) + "\n"


def _num(x):
    """A finite number, or None: a value that is not finite is no evidence of anything."""
    return float(x) if motion.is_number(x) else None


def alias_map(core, chosen, roles):
    """Checker solid key ("@slot:path") -> the part alias the user declared."""
    return {f"@{roles.index(p.input) + 1}:{chosen[p.alias]['path']}": p.alias for p in core.parts if p.alias in chosen}


def _pair_key(a, b):
    return f"{a}|{b}"


def _reading_rank(d, source="core"):
    """Readings within the contact resolution cannot be told apart: among them the names decide, not the digits."""
    return 0.0 if source == "core" and d <= policy.DIST_RES_MM else d


def _solid_of(aliases):
    """The checker's own name of a declared part ("@slot:path"), from alias_map: the only name under which it writes that part."""
    known = {alias: key for key, alias in (aliases or {}).items()}
    return lambda alias: known.get(alias, alias)


def static_record(c, res, solid):
    """({(a, b): the checker's row}, problems): the checker's record of a static check, if it is one for this check (M4): this
    requirement, also in every row, finite numbers, and exactly the required ordered pairs, each once, under the names of their solids
    (`solid`: part -> name; review 0.1.4 rc2, C2: an alias in place of a name counted, too, and a row that is none was left out)."""
    rows = res.get("pairs")
    want = {(solid(a), solid(b)): (a, b) for a in c.parts for b in c.against}
    if not isinstance(rows, (list, tuple)) or not rows:
        return {}, ["it holds no pair"]
    if not all(isinstance(p, dict) and isinstance(p.get("a"), str) and isinstance(p.get("b"), str) for p in rows):
        return {}, ["a row of it names no pair"]
    have, need, out = Counter((p["a"], p["b"]) for p in rows), Counter(list(want)), []
    part = {k: alias for keys, names in want.items() for k, alias in zip(keys, names)}
    for label, diff in (("missing", need - have), ("repeated or not required", have - need)):
        if diff:
            out.append(f"pair(s) {label}: " + ", ".join(sorted(f"{part.get(a, a)} / {part.get(b, b)}" for a, b in diff))[:200])
    if [q for q, v in motion._walk(res) if not motion.is_number(v)]:
        out.append("a number in it is not finite")
    rq = res.get("requirement") if isinstance(res.get("requirement"), dict) else {}
    if (rq.get("min_clearance_mm"), rq.get("band_mm")) != (c.min_clearance_mm, c.band_mm):
        out.append("its requirement is not the one of this check")
    if any(p.get("requirement_mm", c.min_clearance_mm) != c.min_clearance_mm for p in rows):
        out.append("the requirement of a row is not the one of this check")
    return ({} if out else {want[p["a"], p["b"]]: p for p in rows}), out


def whole_static(c, res, solid):
    """static_record, and the form of the whole table (form.py): what the product uses. When it is not in form, nothing in it is used."""
    rows, problems = static_record(c, res, solid)
    problems = problems or form.static_result(c, res, [(solid(a), solid(b)) for a in c.parts for b in c.against])
    return {} if problems else rows, problems


def move_record(c, res, want, names=None):
    """The same for a move: motion.checker_record, and the form of the whole table."""
    names = names or {}
    try:
        rec = motion.checker_record(c, res, want, names)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as e:                  # a value of another kind than it has there
        rec = motion.CheckerRecord()
        rec.delivered, rec.problems = True, [f"it is malformed ({type(e).__name__})"]
    if rec.usable():
        rec.problems += form.move_result(c, res, [(names.get(a, a), names.get(b, b)) for a, b in want])
        if rec.problems:
            rec.bounds, rec.rows, rec.hints, rec.volumes = {}, {}, [], []
    return rec


def _static_clash(p, d):
    """Why the core's own reading at the CAD pose cannot be true together with the checker's row of the same pair. (Not for a
    pair with curved parts: the checker's distances, its boxes and its containment are no evidence there.)"""
    r, box, tol = _num(p.get("distance_mm")), _num(p.get("pruned_bound_mm")), policy.add(motion.HALF, policy.dist_unc(d),
                                                                                         policy.dist_unc(d))
    if box is not None and policy.exact(d) < policy.sub(box, tol):
        return f"the checker's bounding boxes are {policy.plain(box)} mm apart"
    if r is not None and r > 0 and policy.sub(d, r).copy_abs() > tol:
        return f"the checker recorded {policy.plain(r)} mm"
    if r is not None and r <= 0 and policy.exact(d) > policy.add(policy.CONTACT_RESOLUTION_MM, tol):
        return "the checker recorded contact or containment"
    if d > policy.DIST_RES_MM and (_num(p.get("overlap_mm3")) or 0.0) > policy.INTERFERENCE_MIN_MM3:
        return f"the checker recorded a common volume of {policy.vol_text(p['overlap_mm3'])}"
    return None


def _clearance_decision(c, req, in_domain, tol, aliases=None, exact=None, record=None):
    """Static clearance of one check. `exact`: {"a|b": {"distance_mm", "point_a", "point_b"}} measured unrounded by the
    core (engine.exact_static) for every pair; where that is missing the checker's 6-decimal record is used with
    directed rounding (review rc1 C1). Any common volume above numerical zero is interference (C2).
    Phase 17 (M5-M7, M10): the check fails on a distance exactly when some reading is below the FAIL line beyond its own
    uncertainty, and that reading is the threshold event; pairs are taken from the input, ties are broken by name. `record`: the
    checker's rows and what is wrong with them (whole_static; only static_record when it is not given)."""
    exact, res = exact or {}, req.get("result") if isinstance(req.get("result"), dict) else {}
    ln = policy.Lines(c.min_clearance_mm, c.band_mm)
    rows, problems = record or static_record(c, res, _solid_of(aliases))
    out_pairs, bounds, readings, events, clash, unread = [], [], [], [], [], []
    complete, half = not problems, motion.HALF
    inter = cont = False
    for a in c.parts:
        for b in c.against:
            p = rows.get((a, b)) or {}
            ex = exact.get(_pair_key(a, b)) or exact.get(_pair_key(b, a)) or {}
            d_x, d_r, box = _num(ex.get("distance_mm")), _num(p.get("distance_mm")), _num(p.get("pruned_bound_mm"))
            ov, ov_src = _num(ex.get("common_volume_mm3")), ex.get("common_volume_source", "kernel")
            curved = ex.get("curved")
            d_r, box = (None, None) if curved else (d_r, box)            # what the checker's kernel found there measures nothing
            if d_x is not None:
                why = None if curved else _static_clash(p, d_x)
                if why:
                    clash.append(f"{a} / {b} measures {policy.meas_text(d_x)}, but {why}")
            else:
                ov, ov_src = _num(p.get("overlap_mm3")), "checker"       # 6 decimals: lowered by half a step to count
            counts = ov is not None and policy.sub(ov, half if ov_src == "checker" else 0) > \
                policy.exact(policy.INTERFERENCE_MIN_MM3)
            contained = bool(p.get("contained")) and not curved
            source = "core" if d_x is not None else "checker" if d_r is not None else None
            rec = {"a": a, "b": b, "distance_mm": d_x if d_x is not None else d_r, "source": source,
                   "distance_source": {"core": "exact (measured by the core, unrounded)",
                                       "checker": "checker record (6 decimals)"}.get(source),
                   "checker_distance_mm": d_r, "pruned_lower_bound_mm": box, "overlap_mm3": ov,
                   "overlap_source": ov_src if ov is not None else None, "contained": contained,
                   "points": ([ex.get("point_a"), ex.get("point_b")] if d_x is not None and ex.get("point_a") else
                              [p.get("point_a"), p.get("point_b")] if p.get("point_a") else None)}
            if curved and d_x is not None:
                rec["curved"] = curved
            out_pairs.append(rec)
            if contained:
                cont = True
                events.append({"kind": "containment", "member_a": a, "member_b": b, "pose": "CAD", "overlap_mm3": ov,
                               "volume_source": rec["overlap_source"]})
            if counts:
                inter = True
                events.append({"kind": "interference", "member_a": a, "member_b": b, "pose": "CAD", "overlap_mm3": ov,
                               "volume_source": ov_src, "volume_basis": {
                                   "kernel": "kernel common volume", "translated_copy": ex.get("common_volume_basis"),
                                   "checker": policy.VOLUME_SOURCES["checker"]}[ov_src]})
            if source is None and box is not None:
                bounds.append((max(policy.sub(box, half), policy.exact(0.0)), a, b, "bounding-box separation, less the "
                               "checker's rounding (certified bound; no distance measured)"))
            elif source is None:
                complete = False
            elif ex.get("no_reading"):
                # the kernel gave the core no usable distance: the checker's record can show a violation, never a clearance
                complete = False
                readings.append((_reading_rank(d_r, source), a, b, d_r, source))
                unread.append({"code": "no_reading", "message": f"{a} / {b}: {ex['no_reading']}: no positive claim"})
            else:
                d = rec["distance_mm"]
                readings.append((_reading_rank(d, source), a, b, d, source))
                # a pair the checker pruned by its boxes is still measured exactly by the core (review rc2 C-E): one basis
                # (a reading within the contact resolution proves no separation: 0)
                if curved and policy.exact(curved["proven_mm"]) < ln.need <= policy.exact(d):
                    unread.append(_unproven(f"{a} / {b}", curved, d))
                bounds.append((policy.exact(curved["proven_mm"]), a, b, CURVED_BASIS.format("at the CAD pose"))
                              if curved else (policy.exact(_reading_rank(d)), a, b,
                                            "exact distance at the CAD pose (measured by the core, unrounded)")
                              if source == "core" else
                              (max(policy.sub(d, half), policy.exact(0.0)), a, b,
                               "checker record (6 decimals), less half a step"))
    if clash:                        # evidence that contradicts itself: the rows are kept, nothing is derived from them
        bounds, readings, events, inter, cont = [], [], [], False, False
    lb, basis = (None, None)
    if bounds and complete:
        low = min(bounds, key=lambda x: x[:3])
        lb, basis = policy.written_down(low[0]), low[3]
    events.sort(key=lambda e: (e["kind"], e["member_a"], e["member_b"]))
    readings.sort(key=lambda r: r[:3])
    definite = [r for r in readings if ln.violated(r[3], r[4])]

    def near(r, among):
        """The other pairs of `among` whose reading cannot be told apart from r's."""
        limit = policy.add(r[0], policy.dist_unc(r[3]))
        return [{"member_a": x[1], "member_b": x[2], "distance_mm": x[3]} for x in among
                if x[1:3] != r[1:3] and policy.exact(r[0]) <= policy.exact(x[0]) <= limit]
    # Phase 16 C3: the distance-threshold, contact and volume events at the CAD pose, never conflated
    ev3 = {"distance_threshold": None, "contact": None, "volume": None}
    if definite:
        _, a, b, d, source = definite[0]
        ev3["distance_threshold"] = {
            "kind": "distance_threshold", "pose": "CAD", "member_a": a, "member_b": b, "distance_mm": d, "source": source,
            "fail_line_mm": float(ln.fail), "fail_line_exact_mm": policy.plain(ln.fail),
            "tied_pairs": near(definite[0], definite),
            "note": "definitely below the FAIL line (reading plus uncertainty below it)" if source == "core" else
                    "definitely below the FAIL line (the checker's record plus its rounding and uncertainty below it)"}
    touch = [r for r in readings if r[4] == "core" and r[3] <= policy.DIST_RES_MM]
    if touch:
        ev3["contact"] = {"kind": "contact", "pose": "CAD", "member_a": touch[0][1], "member_b": touch[0][2],
                          "distance_mm": touch[0][3], "source": "core",
                          "tied_pairs": [{"member_a": r[1], "member_b": r[2], "distance_mm": r[3]} for r in touch[1:]],
                          "note": "within the distance resolution of contact: the solids "
                                  "touch, overlap (a distance of 0 bounds no overlap depth) "
                                  "or are apart by a few 1e-7 mm; not a proven touch"}
    extra = sorted(unread, key=lambda x: x["message"])
    for rec in sorted(out_pairs, key=lambda r: (r["a"], r["b"])):
        if rec["source"] != "core":
            continue
        d, v = rec["distance_mm"], rec["overlap_mm3"]
        ex = exact.get(_pair_key(rec["a"], rec["b"])) or exact.get(_pair_key(rec["b"], rec["a"])) or {}
        rec["contact_within_resolution"] = d <= policy.DIST_RES_MM
        if not rec["contact_within_resolution"] or v is None or clash:
            continue
        counts = v > policy.INTERFERENCE_MIN_MM3
        if v > 0.0 and (ev3["volume"] is None or v > ev3["volume"]["common_volume_mm3"]):
            ev3["volume"] = {"kind": "volume", "pose": "CAD", "member_a": rec["a"], "member_b": rec["b"],
                             "common_volume_mm3": v, "location_mm": ex.get("common_volume_location_mm"),
                             "volume_source": rec["overlap_source"],
                             "volume_basis": ex.get("common_volume_basis", "kernel common volume"),
                             "counts_as_interference": counts}
        # Phase 16 rc3 (review rc2 C2): a zero Boolean (no common volume resolved) and a measured volume at or below the
        # cutoff (disclosed, not counted) are different facts; neither bounds an overlap's depth
        rec["interpenetration"] = "resolved" if counts else "none resolved" if v <= 0.0 else "below the volume cutoff"
        if v <= 0.0:
            extra.append({"code": "interpenetration_unresolved",
                          "message": f"{rec['a']} / {rec['b']}: within the distance resolution of contact and "
                                     "the kernel's Boolean resolves no common volume (a zero is not proof of "
                                     "no overlap): an overlap the kernel does not resolve can neither be "
                                     "confirmed nor excluded"})
        elif not counts:
            extra.append({"code": "sub_cutoff_volume",
                          "message": f"{rec['a']} / {rec['b']}: a {policy.volume_text(v, rec['overlap_source'])} was "
                                     f"measured, {policy.vol_relation(v)} by the rule; a small volume bounds "
                                     "no overlap depth"})
    itext = None
    if inter or cont:
        itext = "positive-volume interference measured: " + "; ".join(
            f"{e['member_a']} / {e['member_b']}" + (f", {policy.volume_text(e['overlap_mm3'], e['volume_source'])}"
                                                    if e.get("overlap_mm3") is not None else "") +
            (" (one inside the other)" if e["kind"] == "containment" else "") for e in events[:4])
    if problems:
        extra.insert(0, _nonconforming(problems))
    low = readings[0] if readings else None
    meas, src = (low[3], low[4]) if low else (None, None)
    dec, why = policy.decide(
        floor=c.min_clearance_mm, band=c.band_mm, lower_bound=lb, measured=meas, interference=inter, containment=cont,
        in_domain=in_domain, complete=complete, measured_exact=src != "checker", interference_text=itext,
        extra_reasons=extra[:4], blocked=[_inconsistent(clash)] if clash else (),
        evidence=None if not definite else {"distance_mm": definite[0][3], "source": definite[0][4],
                                            "pair": f"{definite[0][1]} / {definite[0][2]}"})
    points = next((r["points"] for r in out_pairs if low and (r["a"], r["b"]) == low[1:3]), None)
    return {"decision": dec, "reasons": why, "lower_bound_mm": lb, "lower_bound_basis": basis, "measured_mm": meas,
            "measured_source": src,
            "measured_basis": (WITHHELD if clash else None if meas is None else
                               "exact minimum distance at the CAD pose (measured by the core, unrounded)" if src == "core"
                               else f"recorded as contact: at most {policy.CONTACT_RESOLUTION_MM} mm (the checker's "
                                    "contact resolution) at the CAD pose" if meas <= 0.0
                               else "minimum distance at the CAD pose (checker record, 6 decimals)"),
            "pairs": out_pairs,
            "limiting_event": ({"kind": "limiting", "member_a": low[1], "member_b": low[2], "pose": "CAD",
                                "points": points, "distance_mm": low[3], "source": src,
                                "distance_source": "exact (measured by the core, unrounded)" if src == "core" else
                                "checker record (6 decimals)",
                                "tied_pairs": near(low, readings)} if low else None),
            "first_event": None,
            "events": ev3,
            "interference_events": events,
            "coverage": dict(res.get("coverage") or {}, pairs_measured_exactly_by_core=sum(
                1 for r in out_pairs if r["source"] == "core"))}


WITHHELD = "withheld: the evidence is not sound (see the reasons)"
CURVED_BASIS = "proven {} by the core's own search over every face and edge of both solids"


def _unproven(pair, curved, d):
    """Why the bound of a pair with curved parts is lower than what was measured."""
    n, m = sum(curved["faces"]), sum(curved["edges"])
    what = " and ".join(f"{k} curved {w}{'s' if k > 1 else ''}" for k, w in ((n, "face"), (m, "edge")) if k)
    what = f" ({what})" if what else ""
    return {"code": "curved", "message": f"{pair}: {policy.meas_text(d)} was measured, but this pair{what} " + (
        f"is proven to stay only {policy.bound_text(curved['proven_mm'])} mm apart" if not curved["cannot_bound"] else
        f"cannot be bounded ({curved['cannot_bound']}), so that nothing is proven")}


def _nonconforming(problems):
    return {"code": "record_not_conforming", "message": "the checker's record is not a record of this check (" +
            "; ".join(problems[:3]) + "): nothing in it is used and no positive claim is made"}


def _inconsistent(clash):
    return {"code": "evidence_inconsistent", "message": "the core's own measurement contradicts the checker's record: " +
            "; ".join(clash[:3]) + ". Nothing is decided from evidence that contradicts itself"}


def _checker_events(record, stroke, ln):
    """Without a usable probe (a kernel error) the checker's own record can still show a violation, with directed rounding
    (M3). Its stations are rounded records, so each is given as the range of the stroke it can stand for, never as a pose.
    Returns (lowest recorded distance as a limiting case, threshold event or None, interference events)."""
    def pose(lo, hi):
        return {"s_mm": None, "bracket_mm": None, "station_range_mm": stroke.enclose(lo, hi),
                "note": "a rounded record of the checker's station, not a measured pose"}
    lows = sorted((d, x, a, b) for x, a, b, d, field, _ in record.hints
                  if field == "closest approach" and _num(d) is not None)
    lim = th = None
    if lows:
        d, x, a, b = lows[0]
        lim = {"kind": "limiting", "member_a": a, "member_b": b, "pose": pose(x, x), "points": None, "distance_mm": d,
               "source": "checker", "distance_source": "checker record (6 decimals)", "tied_pairs": []}
        if ln.violated(d, "checker"):
            th = {"kind": "distance_threshold", "member_a": a, "member_b": b, "pose": pose(x, x), "distance_mm": d,
                  "source": "checker", "established": False, "tied_pairs": [], "fail_line_mm": float(ln.fail),
                  "fail_line_exact_mm": policy.plain(ln.fail),
                  "note": "the checker's 6-decimal record, below the FAIL line with its rounding and uncertainty; the core "
                          "could not measure this move itself"}
    ev = [{"kind": "interference", "source": "checker", "member_a": v["pair"][0], "member_b": v["pair"][1],
           "violation_interval_mm": v["range"], "overlap_max_mm3": v["overlap_mm3"], "volume_source": "checker",
           "volume_basis": policy.VOLUME_SOURCES["checker"],
           "note": "the checker sampled a common volume at a station of this range (its stations are rounded records); the "
                   "core could not measure this move itself"}
          for v in sorted(record.volumes, key=lambda v: (v["range"], v["pair"]))
          if policy.sub(v["overlap_mm3"], motion.HALF) > policy.exact(policy.INTERFERENCE_MIN_MM3)]
    return lim, th, ev


UNRESOLVED_TEXT = {
    "checker_volume_not_confirmed": "the checker sampled a common volume there that the core's own measurement does not "
                                    "confirm: no interference is counted and no positive claim is made",
    "budget": "the evaluation budget ran out before it was analyzed; no positive claim",
    "curved": "the search for the closest place on curved parts ended there without a proof; no positive claim",
    "no_reading": "the kernel gave no usable reading there; no positive claim"}


def _move_decision(c, op, in_domain, tol, mx=None, record=None, broken=()):
    """A straight move. The certified lower bound is the checker's (its 6-decimal record, lowered by half a step; the
    4-decimal pruning bound by half of its step). Phase 15 rc3 (review rc2 C-C, C-D): `mx`, the core's exact probe of
    the same move (mccore.motion), supplies the measured distances (its own, at stations of the stroke), every
    interpenetration (exact common volume, never rounded away; searched over the whole stroke when the checker left it
    unproven or the FAIL line is not positive) and the first event (first station below the FAIL line by certified
    tracing, or the first interpenetration when the FAIL line is not positive).
    Phase 17: `record`, the checker's record once it is known to be one of this check (motion.checker_record): when it is
    not, nothing in it is used and there is no positive claim (M4). `broken`: why the finished probe record is unsound
    (motion.record_problems): then nothing is decided (M1). A probe that contradicts the checker's record decides nothing
    either. Only when the kernel failed the probe can the checker's own record still show a violation (M3)."""
    res = _op_result(op)
    cov = res.get("coverage") if isinstance(res.get("coverage"), dict) else {}
    pairs = [p for p in res.get("pairs") or [] if isinstance(p, dict)]
    ln, stroke = policy.Lines(c.min_clearance_mm, c.band_mm), motion.Stroke(c.from_mm, c.to_mm)
    ends = stroke.ends()
    status = mx.get("status") if isinstance(mx, dict) else None
    usable = status in ("ok", "budget", "no_reading") and not broken
    conforms = record is None or record.usable()
    counts = cov if conforms else {}
    pairs = pairs if conforms else []                       # of a record that is not one of this check nothing is used
    complete = bool(pairs) and status == "ok" and not broken and conforms
    # the certified bound over every required pair
    lbs, boxes, unbounded = [], [], 0
    # Phase 17 (C46): a pair with curved parts is bounded by the core's own search alone, a pair with flat faces by the checker
    curved = list(mx.get("curved") or []) if usable else []
    own = [policy.exact(r["proven_mm"]) for r in curved]
    if curved and record is not None and record.usable():
        mine = {(r["member_a"], r["member_b"]) for r in curved}
        pairs = [p for k, rows in record.rows.items() if k not in mine for p in rows]
        complete = complete or status == "ok" and not broken
        if any((p.get("coverage") or {}).get(k) for p in pairs if p.get("status") != "FAIL" for k in (
                "could_hide_violation_mm", "not_proven_above_band_mm")):
            complete = False
    for p in pairs:
        if p.get("allowed_contact"):
            complete = False
        b = motion.rounded_bound(p, stroke)
        if b is not None:
            (boxes if isinstance(p.get("pruned"), dict) else lbs).append(max(b, policy.exact(0.0)))
        elif p.get("status") == "PASS" and not p.get("profile") and not p.get("closest"):
            unbounded += 1           # a pruned pair without a bound of its own: the common bound of the pruned pairs covers it
        else:
            complete = False         # an evaluated pair without a bound over the whole stroke
    if unbounded:
        pb = _num(counts.get("pruned_pairs_lower_bound_mm"))
        if pb is None or curved or unbounded + len(boxes) != counts.get("pairs_pruned"):
            complete = False
        else:
            boxes.append(policy.sub(pb, policy.MOVE_PRUNE_ROUNDING_MM))   # W3 F2: the checker rounds it to 4 decimals
    if (counts.get("unproven_intervals") or 0) > 0 and not curved:
        complete = False
    lb = basis = None
    if complete and lbs + boxes + own:
        low = min(lbs + boxes + own)
        lb = policy.written_down(low)
        basis = (CURVED_BASIS.format("over the whole stroke") if low in own else
                 "certified lower bound over every interval of the stroke, less the checker's rounding" if low in lbs else
                 "bounding-box pruning bound over the whole stroke, less the checker's rounding (no distance measured "
                 "for the pruned pairs)")
    # M4: no proven bound lies above a distance the core measured
    low, clash = (mx.get("limiting") or {}).get("distance_mm") if usable else None, []
    if lb is not None and low is not None and policy.exact(lb) > policy.true_at_most(low):
        clash.append(f"its lower bound of {policy.bound_text(lb)} mm for the whole stroke is above a measured distance: "
                     f"{policy.meas_text(low)}")
        usable = complete = False
        lb = basis = None
    # evidence of a violation
    lim = first = earliest = first_note = None
    events, unres, extra = [], [], []
    ev3 = {"distance_threshold": None, "contact": None, "volume": None}
    if usable:
        events, unres = list(mx.get("interference") or []), list(mx.get("unresolved") or [])
        lim = mx.get("limiting")
        for k in ev3:
            e = (mx.get("events") or {}).get(k)
            if e:
                ev3[k] = {kk: vv for kk, vv in e.items() if kk not in ("s_mm", "bracket_mm")}
                ev3[k]["pose"] = {"s_mm": e["s_mm"], "bracket_mm": e["bracket_mm"]}
        if lim is not None:
            pair = (lim["member_a"], lim["member_b"])
            bound = next((policy.exact(r["proven_mm"]) for r in curved if (r["member_a"], r["member_b"]) == pair),
                         record.bounds.get(pair) if record is not None else None)
            known = bool(lim.get("closest_pose_established"))
            radius = policy.written_down(record.radius) if record is not None and record.radius is not None else None
            lim = {"kind": "limiting", "member_a": pair[0], "member_b": pair[1], "pose": {"s_mm": lim["s_mm"]},
                   "points": lim.get("points"), "distance_mm": lim["distance_mm"], "source": "core",
                   "distance_source": "exact (measured by the core, unrounded) at this station of the stroke",
                   "tied_pairs": lim.get("tied_pairs") or [],
                   "certified_lower_bound_mm": None if bound is None else policy.written_down(bound),
                   "search_distance_mm": radius, "closest_pose_established": known}
            if not known:
                lim["note"] = ("the closest pose of the stroke is not established: " +
                               (f"no distance at or below {policy.plain(radius)} mm was measured, and above that the "
                                "checker's samples are upper bounds only" if radius else
                                "the checker's samples are not usable") +
                               (f"; proven: at least {policy.bound_text(lb, ln)} mm everywhere" if lb is not None else
                                "; no lower bound is proven"))
    elif status != "inconsistent" and not broken and not clash and record is not None and record.usable():
        lim, ev3["distance_threshold"], events = _checker_events(record, stroke, ln)
    meas = lim["distance_mm"] if lim else None
    src = lim["source"] if lim else None
    # Phase 16 C2/C3: intervals the probe could not resolve (contact within resolution, unsupported sweep, budget, a
    # distance within the uncertainty of the FAIL line) are never clear
    if unres:
        complete = False
        for tag, code, what, tail in (
                ("contact", "unresolved_contact", "contact or near-contact interval(s) not resolved",
                 "within the distance resolution of contact, an overlap the kernel does not resolve (or one at or below the "
                 "volume cutoff) can neither be confirmed nor excluded there as interference; no positive claim"),
                ("fail_line", "unresolved_fail_line", "interval(s) not resolved against the FAIL line", "")):
            us = [u for u in unres if u.get("analysis") == tag]
            if us:
                u0 = us[0]
                tail = UNRESOLVED_TEXT.get(u0["why"], tail)
                extra.append({"code": code, "message": f"{len(us)} {what}, first {u0['member_a']} / {u0['member_b']} s = "
                                                       f"{policy.range_text(*u0['range_mm'], ends)} mm ({u0['why']})" +
                                                       (f": {tail}" if tail else "")})
    for r in curved:
        if policy.exact(r["proven_mm"]) < ln.need and not ev3["distance_threshold"]:
            near = r["found_mm"] if r["found_mm"] is not None else lim["distance_mm"]
            extra.append(_unproven(f"{r['member_a']} / {r['member_b']}", r, near))
    if record is not None and record.problems:
        extra.insert(0, _nonconforming(record.problems))
    elif record is not None and not record.delivered:
        extra.insert(0, {"code": "not_delivered", "message": "the checker delivered no per-pair record of this move"})
    blocked = []
    if broken:
        blocked = [{"code": "invalid_evidence_record", "message": "the core's probe record of this move is not sound (" +
                    "; ".join(broken[:3]) + "): nothing is decided from it"}]
    elif status == "inconsistent":
        blocked = [{"code": "probe_inconsistent", "message": str(mx.get("note"))}]
    elif clash:
        blocked = [_inconsistent(clash)]
    th = ev3["distance_threshold"]
    dec, why = policy.decide(
        floor=c.min_clearance_mm, band=c.band_mm, lower_bound=lb, measured=meas, interference=bool(events),
        in_domain=in_domain, complete=complete, measured_exact=src != "checker", extra_reasons=extra, blocked=blocked,
        interference_text="positive-volume interference: " + "; ".join(_inter_text(e, ends) for e in events[:4]),
        evidence={"distance_mm": th["distance_mm"], "source": th["source"],
                  "pair": f"{th['member_a']} / {th['member_b']}" + _where(th["pose"], ends)} if th else None)
    if isinstance(mx, dict) and status not in ("ok", "inconsistent") and dec != "FAIL" and not broken:
        why = list(why) + [{"code": "probe_" + str(status), "message": str(mx.get("note"))}]

    def _ev(fe):
        return {"kind": fe["kind"], "member_a": fe["member_a"], "member_b": fe["member_b"],
                "pose": {"s_mm": fe["s_mm"], "bracket_mm": fe["bracket_mm"]},
                "distance_mm": fe.get("distance_mm"), "common_volume_mm3": fe.get("common_volume_mm3"),
                "location_mm": fe.get("location_mm"), "established": bool(fe.get("established")),
                "volume_source": fe.get("volume_source"), "volume_basis": fe.get("volume_basis"),
                "tied_pairs": fe.get("tied_pairs") or [], "lower_end_basis": fe.get("lower_end_basis"),
                "note": fe.get("note")}
    if usable and mx.get("earliest_event"):
        earliest = _ev(mx["earliest_event"])
    if dec == "FAIL":
        if usable and mx.get("first_event"):
            first = _ev(mx["first_event"])
        else:
            first_note = (mx.get("first_event_note") if usable else None) or (
                "first entry not established; no completeness claim: the first event was not located (no usable exact "
                "probe" + (f": {mx['note']}" if isinstance(mx, dict) and mx.get("note") else "") + ")")
    if lim is not None and events and lim["distance_mm"] <= policy.DIST_RES_MM and "note" not in lim:
        lim["note"] = "closest sampled approach is contact; the interference itself is listed under interference_events"
    coverage = {k: cov.get(k) for k in ("poses_evaluated", "pairs_evaluated", "pairs_pruned",
                                        "pruned_pairs_lower_bound_mm", "unproven_intervals", "method")}
    if record is not None and not (usable and record.usable() and not any(
            "pruned" in p for r in curved for p in record.rows.get((r["member_a"], r["member_b"]), ()))):
        coverage["pruned_pairs_lower_bound_mm"] = None                      # the kernel's boxes of curved solids bound nothing (C1)
    if isinstance(mx, dict):
        coverage["core_probe"] = {k: mx.get(k) if not broken or k in ("status", "note") else None for k in (
            "status", "evaluations", "budgets", "searched", "sweep_support", "pairs", "boolean_failures_detected",
            "checker_record", "curved", "note")}
    return {"decision": dec, "reasons": why, "lower_bound_mm": lb, "lower_bound_basis": basis, "measured_mm": meas,
            "measured_source": src,
            "measured_basis": (WITHHELD if blocked else None if meas is None else
                               "lowest distance measured by the core, unrounded, over both stroke ends of every pair, the "
                               "checker's closest approaches (measured again at stations of the stroke) and the stations of "
                               "the core's searches: a sample, not a bound" +
                               ("" if lim["closest_pose_established"] else "; the closest pose is not established")
                               if src == "core" else
                               f"recorded as contact: at most {policy.CONTACT_RESOLUTION_MM} mm (the checker's contact "
                               "resolution) at an evaluated station" if meas <= 0.0 else
                               "closest approach among the evaluated stations (a sample, not a bound; checker record, "
                               "6 decimals)"),
            "first_event": first, "first_event_note": first_note, "earliest_event": earliest, "events": ev3,
            "unresolved_intervals": unres, "limiting_event": lim,
            "interference_events": events, "coverage": coverage}


def _where(pose, stroke):
    """' at s = ... mm' for a measured station, or the range a rounded record of the checker can stand for."""
    if not isinstance(pose, dict):
        return " at the CAD pose"
    if pose.get("s_mm") is not None:
        return f" at s = {policy.st_text(pose['s_mm'])} mm"
    r = pose.get("station_range_mm")
    return f" within s = {policy.range_text(*r, stroke)} mm (the checker's rounded record)" if r else ""


def _inter_text(e, stroke=None):
    if e.get("first_interpenetrating_s_mm") is not None:
        nr = e.get("no_resolved_interpenetration_before_mm")
        loc = e.get("location_mm")
        return (f"{e['member_a']} / {e['member_b']} witnessed at s = {policy.st_text(e['first_interpenetrating_s_mm'])} "
                f"mm (recorded station; entry bracket {policy.bracket_text(e.get('entry_bracket_mm'), stroke)} mm rounded "
                f"outward, apart by distance before its lower end" +
                (f"; the swept solid shows no common volume above the cutoff before {policy.lo_text(nr, stroke)} mm"
                 if isinstance(nr, (int, float)) and nr > ((e.get("entry_bracket_mm") or [nr])[0]) else "") + "), " +
                f"{policy.volume_text(e['common_volume_mm3'], e.get('volume_source') or 'kernel')} there, "
                f"{policy.vol_relation(e['common_volume_mm3'])}" +
                (f" around ({', '.join(f'{x:.4f}' for x in loc)})" if loc else ""))
    rng = e.get("violation_interval_mm")
    return (f"{e['member_a']} / {e['member_b']}" + (f", {policy.volume_text(e['overlap_max_mm3'], 'checker')}"
                                                    if e.get("overlap_max_mm3") is not None else "") +
            (f" at a station within s = {policy.range_text(*rng, stroke)} mm (rounded record)" if rng else ""))


def _action(c, d, several=()):
    """What to do about a check. It follows the reasons the decision gave (or, for a bare record, where its lowest
    measured distance lies), never the wording of any other field (M9). `several`: the components with several solids for which the record
    of the checker is not used (_components). That is a documented limit (docs/SCOPE.md): it comes again with every run, so the way out is
    another export, and not a second run or a report."""
    ln = policy.Lines(c.min_clearance_mm, c.band_mm)
    codes = {r.get("code") for r in d.get("reasons") or [] if isinstance(r, dict)}
    le = d.get("limiting_event") or {}
    # recheck A15: the PASS line includes the uncertainty u (exactly floor + band + guard stays UNDECIDED). review rc1 C6:
    # the exact sum rounded UP to 6 places, so the printed target is always sufficient (0.500000000001 -> 0.506011)
    need_up = policy.up_text(ln.need, 6)
    if d["decision"] == "FAIL":
        if codes & {"interference", "containment"}:
            ev = (d.get("interference_events") or [{}])[0]
            ma, mb = ev.get("member_a") or le.get("member_a"), ev.get("member_b") or le.get("member_b")
            return (f"change the design: remove the positive-volume overlap between {ma} and {mb} (one solid runs "
                    f"into or lies inside the other), then keep at least {need_up} mm (floor + band + guard + "
                    "uncertainty, rounded up) and rerun")
        ev = (d.get("events") or {}).get("distance_threshold") or le
        pair, low = (ev.get("member_a"), ev.get("member_b")), (le.get("member_a"), le.get("member_b"))
        more = f", and between {low[0]} and {low[1]} (the lowest distance measured)" if le and low != pair else ""
        return (f"change the design: open the gap between {pair[0]} and {pair[1]}{more} to at least "
                f"{need_up} mm (floor + band + guard + uncertainty, rounded up), then rerun")
    if d["decision"] != "UNDECIDED":
        return "none required by this check (nominal geometry only; see not_claimed)"
    export = (f"export the bodies of the component{'s' if len(several) > 1 else ''} {contents.few(list(several))} as components of their own, or "
              "join them to one solid, and check that file: the checker takes a component only as a whole, so that no PASS is possible as it is") if several else ""
    also = f"; and {export}" if several else ""
    if "outside_validated_domain" in codes:
        return ("bring the geometry inside the validated domain (see the reasons), or decide this check by other "
                "means; outside the domain no PASS is possible") + also
    if codes & {"invalid_evidence_record", "probe_inconsistent", "evidence_inconsistent"} or "record_not_conforming" in codes and not several:
        return ("not decided: the evidence contradicts itself or is not a record of this check (see the reasons); run the "
                "check again on this build, and report the input if it repeats")
    meas, core = d.get("measured_mm"), d.get("measured_source") != "checker"
    where = ln.place(meas, "core" if core else "checker") if meas is not None else None
    keep = "lowering the requirement only to obtain a PASS hides the question"
    if where in ("within_distance_uncertainty", "measured_inside_band", "contact_within_resolution"):
        unc = f" ({policy.unc_text(meas)})" if core and meas > policy.DIST_RES_MM else ""
        lowest = f"decide in CAD: the lowest measured clearance, {policy.dist_text(meas, exact=core, lines=ln)}{unc}, "
        if where == "within_distance_uncertainty":
            return (f"{lowest}is below the FAIL line {policy.plain(ln.fail)} mm by no more than its uncertainty, so it is "
                    f"neither a proven violation nor a PASS; open the gap to at least {need_up} mm or measure; {keep}{also}")
        if where == "contact_within_resolution":
            return (f"{lowest}cannot be told apart from the FAIL line {policy.plain(ln.fail)} mm, which lies within that "
                    f"resolution; open the gap to at least {need_up} mm or measure; {keep}{also}")
        return (f"{lowest}lies inside the protected band [{policy.plain(ln.fail)}, {policy.plain(ln.need)}) mm; open the gap "
                f"or measure; {keep}{also}")
    if several:
        return f"{export}; this is not a measured problem, and {keep}"
    if codes == {"inside_protected_band"}:
        return (f"not proven: every pair and interval was covered, but the proven lower bound stays below the "
                f"{policy.plain(ln.need)} mm a PASS needs; this is not a measured problem; open the gap or measure; {keep}")
    return ("not proven: the evidence does not cover every pair and interval (see the reasons); this is not a "
            f"measured problem, and {keep}")


def _dicts(x):
    return [r for r in x if isinstance(r, dict)] if isinstance(x, (list, tuple)) else []


def _components(core, c, raw, names):
    """(those that the checker takes whole, those that it does not find) of the solids that a check names: [(part, solid, how many solids its
    component has or None)]. The checker finds each solid but the later ones of a component (`two#1`), so what it does not find is one."""
    parts, whole, lost = {str(p.get("alias")): p for p in _dicts(raw.get("parts"))}, [], []
    for a in dict.fromkeys(a for pair in required_pairs(core, c) for a in pair):
        p = parts.get(a) or {}
        n = sum(x["solids"] for x in _dicts(p.get("nodes")) if type(x.get("solids")) is int)
        if p.get("status") == "missing":
            lost.append((a, names.get(a, a), None))
        elif n > 1:
            whole.append((a, names.get(a, a), n))
    return whole, lost


def _checker_note(said, unused, whole, lost, d):
    """In words, of a check for which nothing of the checker's record is used: the solid it is about, what the checker said, and whose
    measurement the decision rests on. (Review 0.1.4 rc3, C15: the reasons of a FAIL are the violation alone, and no reason named a solid that the
    checker did not find.) None when the record is used. It decides nothing: `d` is the finished decision. `said`: the checker's requirement
    result, `unused`: why it is not used, `whole` and `lost`: _components."""
    if not unused:
        return None
    held = isinstance(said.get("result"), dict)
    why = [f"{what} {contents.few(those)}" for what, those in (
        ("takes", [f"{solid} with all its {n} solids (part {a} is the first of them)" for a, solid, n in whole if held]),
        ("finds no solid", [f"{solid} (part {a})" for a, solid, _ in lost])) if those]
    codes = ", ".join(dict.fromkeys(str(r["code"]) for r in _dicts(said.get("reasons")) if r.get("code")))
    return (f"the checker's record of this check is not used ({'; '.join(unused[:3])})" if held else "the checker has no record of this check") + (
        ": the checker knows a component by its name alone, and " + " and ".join(why) if why else "") + (
        f". Its own verdict, {said['verdict']}{f' ({codes})' if codes else ''}, is not used" if isinstance(said.get("verdict"), str) else "") + (
        ". The FAIL rests on the core's own measurement alone" if d["decision"] == "FAIL" else
        ". The distance given is the core's own measurement; without a record of exactly this check there is no PASS" if d.get("measured_mm") is not None else
        ". No measurement is used either, and nothing is decided")


def decide_checks(core, raw, dom, aliases=None, exact=None):
    """The public decisions of every check, derived only from the checker's raw record and the domain verdict (a pure
    function: replay recomputes it from the embedded record and compares, audit A12)."""
    reqs = {r.get("id"): r for r in raw.get("requirements") or [] if isinstance(r, dict)}
    ops = _operations(raw)
    names = {alias: key.split(":", 1)[-1] for key, alias in (aliases or {}).items()}
    tol = (((next(iter(ops.values()), {}).get("requirement") or {}).get("result") or {}).get("settings") or {}).get(
        "overlap_vol_tol", 0.001) if ops else 0.001
    checks = []
    for c in core.checks:
        base = {"id": c.id, "route": c.route, "floor_mm": c.min_clearance_mm, "band_mm": c.band_mm,
                "guard_mm": policy.GUARD_MM, "basis": c.basis}
        src = reqs.get(c.id) if isinstance(c, Clearance) else ops.get(c.id)
        said, unused = (src if isinstance(c, Clearance) else (src or {}).get("requirement")) or {}, ["there is none"]
        if src is None:
            d = {"decision": "UNDECIDED", "reasons": [{"code": "not_delivered",
                                                       "message": "the checker delivered no result for this check"}]}
        elif isinstance(c, Clearance):
            record = whole_static(c, _op_result({"requirement": src}), _solid_of(aliases))
            unused = record[1]
            d = _clearance_decision(c, src, not dom, tol, aliases, (exact or {}).get(c.id), record)
        else:
            # Phase 17 (M1, M4): the checker's record must be one of this check, and the core's own finished record
            # sound, before anything is decided from them; replay runs the same two tests on the recorded ones
            want, mx = required_pairs(core, c), (exact or {}).get(c.id)
            record = move_record(c, _op_result(src), want, names)
            unused = record.problems or ([] if record.delivered else ["it holds no pair"])
            broken = motion.record_problems(mx, c, want, policy.Lines(c.min_clearance_mm, c.band_mm).fail)
            d = _move_decision(c, src, not dom, tol, mx, record, broken)
            d["moving"] = c.moving
            d["direction"] = list(c.direction)
            d["stroke_mm"] = [c.from_mm, c.to_mm]
            d["obstacles"] = list(c.obstacles)
            d["excluded"] = [{"part": n, "reason": r} for n, r in c.excluded]
        if dom:
            d.setdefault("domain_reasons", dom)
        base.update(d)
        whole, lost = _components(core, c, raw, names) if unused else ([], [])
        base["checker_note"] = _checker_note(said if isinstance(said, dict) else {}, unused, whole, lost, d)
        base["action"] = _action(c, base, sorted({solid for _, solid, _ in whole} | {solid.rsplit("#", 1)[0] for _, solid, _ in lost}))
        checks.append(base)
    return checks


TOOL_STATUS = ("EXPERIMENTAL 0.1.4 - MIT license; positive results are bounded "
               "engineering evidence for the named checks only")
WITNESS_RULE = ("replay re-measures exactly this set; a check decided on a measured distance has at least one "
                "witness")
# fields of a result that are recorded, not derived (provenance and timing); every other field is a public value
RECORDED_ONLY = ("schema", "created_at", "nonce", "runtime", "checker", "seconds")


def witness_digest(raw):
    """The digest of all witness records of the checker's raw record."""
    from motioncheck.replay import collect
    return hashlib.sha256(json.dumps([w for _, w in collect(raw)], sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def witness_block(raw, checks):
    from motioncheck.replay import collect
    wit = collect(raw)
    per = {c["id"]: sum(1 for path, _ in wit if f"[{c['id']}]" in path) for c in checks}
    return {"expected": [path for path, _ in wit], "per_check": per,
            "digest": witness_digest(raw), "rule": WITNESS_RULE}


def public_fields(core, chosen, raw, dom, aliases, build, exact=None):
    """Every public value of a result, derived only from the input file, the resolved solids, the checker's raw record,
    the domain verdict and the build. `evaluate` writes exactly these; `replay` recomputes all of them and compares
    (recheck N01: scope, policy, domain, coverage and every check field, not a selection)."""
    checks = decide_checks(core, raw, dom, aliases, exact)
    return {
        "tool": {"name": "motioncheck-core", **(build or {}), "status": TOOL_STATUS},
        "policy": policy.describe(), "routes": sorted({c["route"] for c in checks}),
        "input": {"file": core.path, "sha256": core.sha256, "schema": schema.SCHEMA},
        "inputs": [{"role": i.role, "file": i.file, "sha256": i.sha256} for i in core.inputs],
        "parts": [{"alias": p.alias, "input": p.input, "select": p.select, "solid": chosen[p.alias]["path"],
                   "confirmed_by": p.confirmed_by} for p in core.parts],
        "groups": [{"name": g.name, "members": list(g.members), "confirmed_by": g.confirmed_by} for g in core.groups],
        "ignored": [{"solid": n, "reason": r} for n, r in core.ignore],
        "domain": {"inside": not dom, "reasons": dom},
        "checks": checks, "overall": policy.overall([c["decision"] for c in checks]),
        "setup_reasons": [r for r in raw.get("reasons") or [] if isinstance(r, dict)],
        "not_claimed": NOT_CLAIMED,
        "witnesses": witness_block(raw, checks),
    }


def read_inputs(core, copies, roles):
    """(assembly, what is no solid) of the STEP inputs, private copies of exactly the hashed bytes. Refused: a file
    that is not in millimetres; a file with anything in it that no check would see and that nobody would mention (Phase 17
    C14, contents.py); surface bodies and components without geometry that [ignore] does not name."""
    from motioncheck.step_loader import load_steps
    file_of = {i.role: os.path.basename(i.file) for i in core.inputs}
    ignored, left, seen = {n for n, _ in core.ignore}, [], []

    def told(slot, problems):
        r = roles[slot - 1]
        return [{"code": code, "path": f"inputs.{r}", "message": f"input {r}: {file_of[r]} {what}"} for code, what in problems]
    for slot, r in enumerate(roles, 1):
        with runtime.NativeStdoutToStderr():
            reader, model = contents.parse(copies[r])
        if model is None:
            raise InputRefused(f"input {r}: {file_of[r]} cannot be read as STEP: it is cut off, or no STEP file. Export it again",
                               code="unreadable_step")
        with runtime.NativeStdoutToStderr():
            seen.append(contents.survey(reader, model, copies[r]))
        # on exactly the hashed bytes (review rc2 C-A); of a file that cannot be read as it is written that is said, not this
        _, unit_problems = step_units(copies[r], model) if not seen[-1].damaged else ([], [])
        if unit_problems:
            raise InputRefused(f"input {r}: {file_of[r]}: {'; '.join(unit_problems)}. "
                               "motioncheck-core accepts only STEP files whose every representation context is in "
                               "millimetres (the importer would convert other units without telling you): "
                               "re-export in millimetres", code="step_units")
        del reader, model
        # surfaces beside the solids of a component that no line can mean; which ones a line does mean is known below
        maybe = {p for p in seen[-1].beside
                 if ignored & {p, f"@{slot}:{p}", p.rsplit("/", 1)[-1], _strip_index(p.rsplit("/", 1)[-1])}}
        left += told(slot, seen[-1].left_over(maybe))
    if left:
        raise InputRefused(left[0]["message"], code=left[0]["code"], reasons=left[1:])
    try:
        with runtime.NativeStdoutToStderr():
            asm = load_steps([str(copies[r]) for r in roles] if len(roles) > 1 else str(copies[roles[0]]))
    except (Exception, SystemExit) as e:  # noqa: BLE001 - QA F4: an unreadable STEP is refused input (2)
        msg = str(e)
        for r in roles:                     # name the user's file, never the private temporary copy
            msg = msg.replace(str(copies[r]), file_of[r])
        raise InputRefused(f"a STEP input cannot be read as an assembly: {msg}", code="unreadable_step")
    if not asm.load_check.get("ok"):
        raise InputRefused("STEP placement cross-check failed: re-export the assembly", code="bad_step")
    surfaces, empty, others = list(getattr(asm, "non_solid", []) or []), [], []
    for slot, c in enumerate(seen, 1):
        at = f"@{slot}:" if len(roles) > 1 else ""            # how the loader names what is no solid
        listed = (sum(1 for lf in asm.leaves if lf.slot == slot and lf.path == lf.node_path),
                  sum(1 for n in surfaces if n.startswith(at)))
        if listed != (c.solids, len(c.surfaces)):
            raise InputRefused(f"input {roles[slot - 1]}: {file_of[roles[slot - 1]]}: two readings of the assembly do not "
                               f"agree ({listed[0]} and {c.solids} components with solids): re-export it", code="bad_step")
        empty += [at + n for n in c.empty]
        others += [{"slot": slot, "path": n, "label": _strip_index(n.rsplit("/", 1)[-1]), "kind": kind}
                   for kind, names in (("surface body", [n.removeprefix(at) for n in surfaces if n.startswith(at)]),
                                       ("without geometry", c.empty)) for n in names]
    for code, names, what in (("non_solid", surfaces, "surface bodies without solids"),
                              ("no_geometry", empty, "components without any geometry that could be read, or of curves and "
                                                     "points alone,")):
        names = [n for n in names if n not in ignored]
        if names:
            raise InputRefused(f"{what} must be listed in [ignore] with a reason: {contents.few(names)}", code=code)
    # surfaces beside the solids of a component need nothing when somebody ignores that component: every solid of it
    solids = [{"slot": lf.slot, "path": lf.path, "label": _strip_index(lf.path.rsplit("/", 1)[-1])} for lf in asm.leaves]
    given = {(t["slot"], t["path"]) for hits in speaks_for(core, solids + others).values() if len(hits) == 1 for t in hits
             if "kind" not in t}
    for slot, c in enumerate(seen, 1):
        parts = {p: {(slot, lf.path) for lf in asm.leaves if lf.slot == slot and lf.node_path == p} for p in c.beside}
        left += told(slot, c.left_over({p for p, own in parts.items() if own and own <= given}))
    if left:
        raise InputRefused(left[0]["message"], code=left[0]["code"], reasons=left[1:])
    return asm, others


def evaluate(core, *, progress=None, build=None):
    progress = progress or (lambda s: None)
    t0 = time.time()
    rt = runtime.qualify()
    pre = runtime.numerical_preflight()
    roles = [i.role for i in core.inputs]
    used_roles = {p.input for p in core.parts}
    orphan = [r for r in roles if r not in used_roles]
    if orphan:
        raise InputRefused("inputs used by no part: " + ", ".join(orphan), code="orphan_input",
                           reasons=[{"code": "orphan_input", "path": f"inputs.{r}", "message": "used by no part"}
                                    for r in orphan])
    for c in core.checks:
        if allowlist.route_of("clearance" if isinstance(c, Clearance) else "move") != c.route:
            raise InputRefused(f"{c.id}: route {c.route} is not in the first-cut allowlist", code="not_allowlisted")
    with tempfile.TemporaryDirectory(prefix="mccore-") as td:
        td = Path(td)
        copies, hashes = {}, {}
        for inp in core.inputs:
            try:
                data = Path(inp.file).read_bytes()
            except OSError as e:
                raise InputRefused(f"input {inp.role}: cannot read {inp.file}: {e}", code="missing_step")
            h = _sha(data)
            if h != inp.sha256:
                raise InputRefused(f"input {inp.role}: {os.path.basename(inp.file)} has SHA-256 {h[:16]}..., not the "
                                   f"confirmed {inp.sha256[:16]}...: confirm the new file before checking it",
                                   code="identity_mismatch")
            dst = td / copy_name(inp)
            dst.write_bytes(data)
            dst.chmod(0o400)
            copies[inp.role], hashes[inp.role] = dst, h
        with runtime.NoChildren():
            progress("loading STEP inputs")
            asm, others = read_inputs(core, copies, roles)
            inv = inventory(asm)
            chosen, probs = resolve(core, inv, roles, others)
            if probs:
                raise InputRefused(f"{len(probs)} identity problem(s); nothing was evaluated", reasons=probs,
                                   code="identity")
            valid_solids(chosen, asm, roles)
            dom = domain_check(core, chosen, inv, asm)
            aliases = alias_map(core, chosen, roles)
            text = checker_project(core, chosen, copies, roles)
            tp = td / "project.toml"
            tp.write_text(text)
            from motioncheck.project import load_project, run_project
            try:
                prj = load_project(str(tp))
                progress("evaluating")
                raw = run_project(prj, progress=progress, no_tolerance=True)
            except SystemExit as e:                     # the checker's SetupError: it takes this project for one that cannot be checked
                msg = str(getattr(e, "message", None) or e)
                for r in roles:                         # name the user's files, never the private temporary copies
                    msg = msg.replace(str(copies[r]), os.path.basename(next(i.file for i in core.inputs if i.role == r)))
                msg = msg.replace(str(tp), "input").replace(f"{tp.name}: ", "")
                raise InputRefused(f"the checker refuses this input: {msg}", code="checker_setup")
            progress("measuring static pairs unrounded")
            exact = exact_static(core, chosen, asm)
            progress("probing moves exactly")
            exact.update(exact_moves(core, chosen, asm, raw))
        runtime.check_loaded(runtime.load_pin())
        loaded = runtime.loaded_native()
    for inp in core.inputs:
        try:
            now = _sha(Path(inp.file).read_bytes())
        except OSError:
            now = None
        if now != inp.sha256:
            raise InputRefused(f"input {inp.role} changed or disappeared while it was checked: the result is not "
                               "evidence for either version", code="changed_during_run")
    # ---- exactly the requested evaluation set, nothing else (hidden checks, comparisons, tolerance)
    reqs = Counter(r.get("id") for r in raw.get("requirements") or [])
    ops = Counter(o.get("id") for p in raw.get("procedures") or [] for o in p.get("operations") or [])
    want_c = Counter(c.id for c in core.checks if isinstance(c, Clearance))
    want_m = Counter(c.id for c in core.checks if isinstance(c, Move))
    extra = (reqs - want_c) + (ops - want_m)                              # one that nobody asked for, or one that comes twice
    if raw.get("comparison") or extra or (raw.get("options") or {}).get("tolerance"):
        raise CoreError("the checker delivered more than the requested checks (comparison, tolerance or extra "
                        f"checks {sorted(extra)}): result withheld", code="unrequested_output")
    pub = public_fields(core, chosen, raw, dom, aliases, build, exact)
    out = {"schema": RESULT_SCHEMA, "created_at": _now(), "nonce": uuid.uuid4().hex, "tool": pub["tool"],
           "runtime": {"observed": {k: rt[k] for k in ("system", "machine", "implementation", "python", "packages")},
                       "native_pinned": rt["native"], "native_loaded": loaded, "preflight": pre,
                       "kernel_threads": rt["kernel_threads"],
                       "children": "none (refused for the whole run)"}}
    out.update({k: v for k, v in pub.items() if k != "tool"})
    out["checker"] = {"project_text": text, "result": raw, "slot_roles": roles, "exact": exact}
    out["seconds"] = round(time.time() - t0, 2)
    return out
