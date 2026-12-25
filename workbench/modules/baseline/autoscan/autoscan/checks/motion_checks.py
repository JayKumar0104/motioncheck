"""C10 obstructed insertion/removal directions and C11 potentially trapped components (SPEC 3.2, 3.3)."""
from __future__ import annotations

import numpy as np

from ..findings import measured
from ..motion import ASSUMED, BLOCKED, FREE, UNRESOLVED, Motion
from ..progress import Cancelled


def _uref(ctx, u, role):
    inv = ctx.inv
    s = inv.solids[u.solids[0]]
    d = s.ref(role)
    d["key"] = s.key if len(u.solids) == 1 else u.id
    d["unit"] = u.id
    d["solids"] = [inv.solids[k].key for k in u.solids]
    return d


def _unit_size(ctx, u):
    b = np.array([ctx.inv.solids[k].box for k in u.solids])
    lo, hi = b[:, :3].min(axis=0), b[:, 3:].max(axis=0)
    return float(np.linalg.norm(hi - lo))


def _rel_witness(ctx, u, k, B, r):
    v, lab, _why = u.dirs[k]
    return {"query": "translation_witness", "moving": [ctx.inv.solids[x].key for x in u.solids],
            "obstacle": [ctx.inv.solids[x].key for x in B.solids], "direction": [float(x) for x in v],
            "direction_label": lab, "first_contact_s_mm": r.s_contact, "witness_s_mm": r.s_witness,
            "common_volume_mm3": r.volume, "common_bbox_mm": r.common_bbox, "contact_point_mm": r.point}


def run(ctx):
    inv, P, F = ctx.inv, ctx.profile, ctx.F
    m = Motion(ctx)
    m.build_units()
    ctx.motion = m
    try:
        m.run(ctx.progress, ctx.control)
    except Cancelled:
        raise
    pos = {u.id: n for n, (u, _k, _st) in enumerate(m.order)}
    big = len(m.order) + 1
    unverified = []
    stuck0 = m.stuck_set(m.remaining, None, ctx.control)
    ctx.progress.begin("motion_findings", "Direction and trapped-part findings", planned=len(m.units))
    near_miss = P["near_miss_mm"]
    from ..inventory import model_diag
    diag = model_diag(inv)
    base = max(m.units, key=lambda x: sum(abs(inv.solids[k].volume or 0.0) for k in x.solids)) if m.units else None
    for u in m.units:
        ctx.control.check()
        ctx.progress.tick()
        upos = pos.get(u.id, big)
        stat = {k: m.table.get((u.id, k), (UNRESOLVED, []))[0] for k in range(len(u.dirs))}
        any_free = any(st in (FREE, ASSUMED) for st in stat.values())
        reported = set()
        # (a) natural direction blocked by a unit that is not removed before this one
        for k in u.natural:
            st, rels = m.table.get((u.id, k), (UNRESOLVED, []))
            if st != BLOCKED:
                continue
            B, r = next((b, r) for b, r in rels if r.status == BLOCKED)
            if pos.get(B.id, big) < upos:
                continue
            if B.id in stuck0:
                continue        # B is part of a trapped cluster on its own: reported once, by C11
            if not m.stuck_while_present(u, B, ctx.control):
                continue        # B can leave first, or its removal is undecided (counted in removal_undecided)
            if m.verify_witness(u, k, B, r) is None:
                unverified.append((u, k, B))
                continue
            undecided_blocker = False
            v, lab, why = u.dirs[k]
            reason = getattr(u, "natural_reason", {}).get(k, why[0])
            label = inv.solids[u.solids[0]].label
            blab = inv.solids[B.solids[0]].label
            intr = f"; it reaches {r.intrusion:.3g} mm into the moving part's path" if r.intrusion is not None else ""
            F.add("C10", "natural_direction_blocked", "review",
                  f"{label} cannot leave along {lab}: {blab} is in the way",
                  f"{u.id} would naturally be inserted or removed along {lab} ({reason}). Moving it along {lab}, it "
                  f"first touches {B.id} at s = {r.s_contact:.4g} mm and overlaps it by {r.volume:.4g} mm^3 at "
                  f"s = {r.s_witness:.4g} mm (exact Boolean witness){intr}. While {u.id} is in place, {B.id} is blocked in "
                  "every candidate direction (each with a witness) once everything else removable is out, so this path "
                  "is blocked in the assembled design"
                  + (f" ({B.id}'s own removal was not decided, so this reading is less certain)." if undecided_blocker
                     else "."),
                  [_uref(ctx, u, "moving"), _uref(ctx, B, "obstacle")], location=r.point,
                  witness=_rel_witness(ctx, u, k, B, r),
                  measured_values=[measured("travel to first contact", r.s_contact, "mm"),
                                   measured("overlap at witness", r.volume, "mm^3")]
                  + ([measured("intrusion into the path", r.intrusion, "mm")] if r.intrusion is not None else []),
                  thresholds=[P.threshold("contact_tol_mm"), P.threshold("volume_tol_mm3")],
                  assumptions=[f"the natural direction is inferred: {reason}",
                               "single straight translation of this unit with the other parts in place"],
                  evidence="exact_witness",
                  confidence="low" if undecided_blocker else ("medium" if u.natural_kind != "support" else "low"),
                  priority=3 if (undecided_blocker or u.natural_kind == "support") else 2,
                  action=(f"If {label} is assembled or serviced along {lab}, open the path through {blab} or change the "
                          "assembly order; otherwise confirm another direction (proposal: move operation)."
                          + (" The intrusion shown is that of the first contact: farther along the way it can be more."
                             if r.intrusion is not None else "")),
                  needs_user_input=True, user_input=f"Is {lab} the direction {label} is assembled or removed along?",
                  key=(lab,), score=1.0)
            reported.add(k)
        # (b) no direction free in the assembled state, but one blocked only by small intrusions (not for the base part:
        # the largest unit, which every other part is removed from)
        if not any_free and u is not base:
            for k in range(len(u.dirs)):
                if k in reported or stat.get(k) != BLOCKED:
                    continue
                if diag and _unit_size(ctx, u) < 0.10 * diag:
                    continue        # small parts (under 10 % of the model) are rarely removed on their own path
                first = next((r for _b, r in m.table.get((u.id, k), (None, []))[1] if r.status == BLOCKED), None)
                if first is None or not first.s_contact or first.s_contact <= 1e-6:
                    continue        # blocked at once (a touching support): not a path that is almost free
                st, rels = m.direction_status(u, k, m.units, complete=True, max_blocked=2)
                blocked = [(b, r) for b, r in rels if r.status == BLOCKED]
                if st != BLOCKED or any(r.status == UNRESOLVED for _b, r in rels) or not blocked:
                    continue
                if len({b.id for b, _r in blocked}) > 1:
                    continue        # several obstacles: their intrusions may close the path between them
                if any(m.verify_witness(u, k, b, r) is None for b, r in blocked):
                    continue
                if not all(r.intrusion is not None and r.intrusion <= near_miss for _b, r in blocked):
                    continue
                v, lab, why = u.dirs[k]
                B, r = blocked[0]
                if m.verify_witness(u, k, B, r) is None:
                    unverified.append((u, k, B))
                    continue
                label = inv.solids[u.solids[0]].label
                F.add("C10", "near_miss_direction", "review",
                      f"{label} is blocked along {lab} only by a {max(x.intrusion for _b, x in blocked):.3g} mm intrusion",
                      f"In the assembled state {u.id} has no free straight removal direction. Along {lab} the only "
                      f"obstruction is {', '.join(b.id for b, _r in blocked)}, reaching at most "
                      f"{max(x.intrusion for _b, x in blocked):.4g} mm into its path (first contact at s = "
                      f"{r.s_contact:.4g} mm, exact Boolean witness). If {lab} is how it is meant to come out "
                      "(for example through a port), this small intrusion is the defect.",
                      [_uref(ctx, u, "moving")] + [_uref(ctx, b, "obstacle") for b, _r in blocked[:4]],
                      location=r.point, witness=_rel_witness(ctx, u, k, B, r),
                      measured_values=[measured("intrusion into the path", max(x.intrusion for _b, x in blocked), "mm"),
                                       measured("travel to first contact", r.s_contact, "mm")],
                      thresholds=[P.threshold("near_miss_mm")],
                      assumptions=["single straight translation with the other parts in place",
                                   f"a path blocked only by intrusions of {near_miss:g} mm or less is a candidate "
                                   "intended path (screening value)"],
                      evidence="exact_witness", confidence="low", priority=3,
                      action=(f"If {label} is removed along {lab}, trim the material that stands in its way. The "
                              "intrusion shown is that of the first contact: farther along the way it can be more."),
                      needs_user_input=True, user_input=f"Is {label} meant to come out along {lab}?",
                      key=("near_miss", lab), score=1.0 / (1.0 + max(x.intrusion for _b, x in blocked)))
    # C11: units left by the restricted sequence; the trapped ones are the stuck set (same definition as C10's)
    by_id = {u.id: u for u in m.units}
    undecided = []
    confirmed = []
    info = {}
    for u in m.remaining:
        ctx.control.check()
        per_dir = []
        for k in range(len(u.dirs)):
            if u.id in stuck0:
                b = m.blocker_in(u, k, stuck0 - {u.id})
                per_dir.append({"direction": u.dirs[k][1], "status": BLOCKED,
                                "blocked_by": [b[0].id] if b else [],
                                "first_contact_s_mm": b[1].s_contact if b else None, "unresolved_against": []})
            else:
                st, rels = m.direction_status(u, k, m.remaining, complete=False)
                blk = [(b, r) for b, r in rels if r.status == BLOCKED]
                per_dir.append({"direction": u.dirs[k][1], "status": st, "blocked_by": [b.id for b, _r in blk][:3],
                                "first_contact_s_mm": blk[0][1].s_contact if blk else None,
                                "unresolved_against": [b.id for b, r in rels if r.status == UNRESOLVED][:3]})
        info[u.id] = per_dir
    for u in m.remaining:
        per_dir = info[u.id]
        if u.id in stuck0:
            ok = True
            for k in range(len(u.dirs)):
                b = m.blocker_in(u, k, stuck0 - {u.id})
                if b is None or m.verify_witness(u, k, b[0], b[1]) is None:
                    ok = False
                    break
            if ok:
                confirmed.append(u)
                continue
            unverified.append((u, None, None))
        undecided.append((u, per_dir, u.id in stuck0))
    clusters = []
    seen = set()
    cu = {u.id: u for u in confirmed}
    for u in confirmed:
        if u.id in seen:
            continue
        comp, todo = [], [u.id]
        while todo:
            x = todo.pop()
            if x in seen or x not in cu:
                continue
            seen.add(x)
            comp.append(cu[x])
            for d in info[x]:
                todo.extend(b for b in d["blocked_by"] if b in cu)
            todo.extend(y for y in cu if x in {b for d in info[y] for b in d["blocked_by"]})
        clusters.append(comp)
    vol = lambda x: sum(abs(inv.solids[k].volume or 0.0) for k in x.solids)  # noqa: E731
    for comp in clusters:
        comp.sort(key=vol)
        u = comp[0]
        label = inv.solids[u.solids[0]].label
        others = [x for x in comp[1:]]
        olab = ", ".join(inv.solids[x.solids[0]].label for x in others[:4])
        F.add("C11", "potentially_trapped", "review",
              (f"{label} is trapped with {olab}: no straight move separates them" if others else
               f"{label} cannot be removed by any straight move examined"),
              f"After every unit that can be removed by a single straight move has been taken out, "
              f"{', '.join(x.id for x in comp)} remain blocked in every candidate direction, each blocking direction "
              "backed by a verified exact Boolean witness, and they block one another. Either they are assembled "
              "together as one unit, one needs a path this analysis does not try, or a part is trapped (for example "
              "captive inside a closed housing).",
              [_uref(ctx, x, "trapped" if x is u else "enclosing") for x in comp[:6]],
              location=list(inv.solids[u.solids[0]].centroid or []) or None,
              witness={"query": "removal_analysis", "units": [{"unit": x.id, "directions": info[x.id]} for x in comp]},
              measured_values=[measured("units in the trapped set", len(comp), "count"),
                               measured("directions examined", len(u.dirs), "count")],
              assumptions=["restricted analysis: single units, single straight translations along the candidate "
                           "directions, other parts fixed (not assembly planning)"],
              evidence="exact_witness", confidence="medium", priority=2,
              action="Check how these parts are assembled: if they go in together, confirm a rigid group (proposal); if "
                     "one needs a path the analysis does not try, confirm it; otherwise open a path or split the "
                     "enclosing part.",
              needs_user_input=True, user_input="How is this part assembled and removed?",
              key=tuple(sorted(x.id for x in comp)), score=1.0)
    if unverified:
        F.add("C10", "witness_unconfirmed", "coverage", f"{len(unverified)} blocking witness(es) not confirmed",
              "A blocked relation that a finding would rest on did not survive the independent recomputation of its "
              "witness Boolean (failed or disagreeing kernel results). Those findings are withheld.",
              [_uref(ctx, u, "unit") for u, _k, _b in unverified[:12]],
              witness={"query": "witness_verification",
                       "relations": [{"unit": u.id, "direction": (u.dirs[k][1] if k is not None else None),
                                      "obstacle": (B.id if B is not None else None)} for u, k, B in unverified]},
              evidence="unresolved", confidence="high", priority=3,
              action="Inspect these parts in CAD; the kernel could not confirm the overlap.",
              key=tuple(sorted(u.id for u, _k, _b in unverified)))
    if undecided:
        names = [inv.solids[u.solids[0]].label for u, _d, _s in undecided]
        causes = sorted({b for _u, dirs, _s in undecided for d in dirs for b in d["unresolved_against"]})
        F.add("C11", "removal_undecided", "coverage",
              f"removal of {len(undecided)} part(s) not decided ({', '.join(names[:4])}{'...' if len(names) > 4 else ''})",
              f"{len(undecided)} unit(s) remain after the restricted removal analysis without being shown trapped: at "
              "least one of their directions, or the removal of a part blocking them, was not decided (usually an "
              "interference at the CAD pose that no fit explains, a grazing contact, a kernel failure or the budget). "
              f"Undecided relations involve: {', '.join(causes[:8]) or 'see the witness'}. They are not reported as "
              "trapped.",
              [_uref(ctx, u, "unit") for u, _d, _s in undecided[:12]],
              witness={"query": "removal_analysis",
                       "units": [{"unit": u.id, "blocked_in_every_direction": st, "directions": dirs}
                                 for u, dirs, st in undecided]},
              measured_values=[measured("undecided units", len(undecided), "count")],
              evidence="unresolved", confidence="high", priority=3,
              action="Fix or confirm the interference findings of these parts, then scan again.",
              key=tuple(sorted(u.id for u, _d, _s in undecided)))
    ctx.progress.end()
    return m


def motion_json(ctx):
    m = ctx.motion
    if m is None:
        return None
    if not getattr(m, "units", None):
        return {"units": [], "sequence": [], "not_removed": [], "relations_evaluated": dict(m.stats),
                "method": "not run", "partial": True}
    inv = ctx.inv
    pos = {u.id: n for n, (u, _k, _st) in enumerate(m.order)}
    units = []
    for u in m.units:
        dirs = []
        for k, (v, lab, why) in enumerate(u.dirs):
            st, rels = m.table.get((u.id, k), (None, []))
            blk = next(((b, r) for b, r in rels if r.status == BLOCKED), None)
            dirs.append({"label": lab, "vector": [round(float(x), 9) for x in v], "reasons": why,
                         "natural": k in u.natural, "assembled_state": st,
                         "first_blocker": blk[0].id if blk else None,
                         "first_blocker_relation": blk[1].to_json() if blk else None,
                         "unresolved_against": [b.id for b, r in rels if r.status == UNRESOLVED][:4],
                         "assumed": [r.note for _b, r in rels if r.status == ASSUMED][:2]})
        units.append({"unit": u.id, "kind": u.kind, "solids": [inv.solids[k].key for k in u.solids],
                      "joined": getattr(u, "join_reasons", []), "directions": dirs,
                      "removal_order": pos.get(u.id)})
    return {"units": units, "partial": not bool(m.order or m.remaining) or len(m.table) <
            sum(len(u.dirs) for u in m.units),
            "sequence": [{"step": n + 1, "unit": u.id, "direction": u.dirs[k][1], "status": st}
                         for n, (u, k, st) in enumerate(m.order)],
            "not_removed": [u.id for u in m.remaining],
            "relations_evaluated": dict(m.stats),
            "method": "restricted: single units, straight translations along candidate directions; exact certificates "
                      "(projection, behind, contact-face exclusion with a 1-Lipschitz distance sweep) or exact Boolean "
                      "witnesses; fasteners in threads and inferred insertions withdraw by assumption"}
