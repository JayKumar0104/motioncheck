"""One object for each statement that a page makes about a check: which quantity, how much of it, the limit and its direction, the difference, between what, and where.

Browser review of rc3 (B1, B2): a report put the value of the smallest gap beside the place of the first violation, and held the room of a screw in its hole against the distance of
board and mount. Both times every number was right and the sentence was not, because it was put together from fields of different rows. So a statement is made here, once, from ONE row of
the result, and every surface (terminal, log, pages, report, window, comparison) prints it and works out nothing. What its row does not have is None and is not said.

    row         where in the result the row stands (a path from the requirement)
    role        "deciding": the row that the verdict rests on, or the tightest one; "first": the first violation on a way; "other": every other row that fails, and what else a hole is asked for
    status      of this row: PASS, FAIL, INCONCLUSIVE
    quantity    see QUANTITIES; `says`: in words
    between     [solid, solid] of a gap; `of`: the hole, or the name of what is measured
    value, unit, at_most (the value is only an upper bound), overlap, overlap_mm (overlaps.py)
    limit, sense ("min": at least the limit; "max": at most), difference (never negative), side ("missing", "spare"), difference_at_least (it is more than that: an overlap of unknown depth)
    at          {"param", "value", "unit"}: the station of this value; None at rest. `begins`: the record of an overlap without a depth names the station where it begins
    point_mm, points_mm    of this value
    scenario    the tolerance case it is about, or None: then the place is not the one of the parts as drawn
    sampled     the value was found at the positions of a way that were tried, and can be smaller between them: then more than the difference can be missing
    at_least_mm nothing was measured (value None), and this much is proven for the whole way

Standard library only: the Workbench's server reads this file by its text, as it does enough.py and overlaps.py."""
from __future__ import annotations

import math
import os
import re
import types

QUANTITIES = {                                                      # code: (in words, unit, sense)
    "gap": ("gap", "mm", "min"),
    "screw_room": ("room for the screw in its hole", "mm", "min"),
    "hole_offset": ("offset of the mount from the hole", "mm", "max"),
    "seating_gap": ("gap between the board and its mount", "mm", "max"),
    "seating_overlap": ("how far the mount reaches into the board", "mm", "max"),
    "hole_angle": ("tilt of the mount against the hole", "deg", "max"),
    "hole_count": ("mounting holes found", "count", "min"),
    "plug_room": ("room of the plug in its receptacle", "mm", "min"),
    "stop_gap": ("gap that is left to the declared end stop at the end of the way", "mm", "max"),
    "stop_early": ("how far before the end of the way the part runs into its end stop", "mm", "max"),
}
#: which quantities a kind of check can have
OF_KIND = {
    "clearance": ("gap",), "insertion": ("gap", "stop_gap", "stop_early"), "move": ("gap", "stop_gap", "stop_early"), "tool_approach": ("gap", "stop_gap", "stop_early"), "swing": ("gap",), "slide": ("gap",), "lift_off": ("gap",), "usb_mating": ("gap", "plug_room"),
    "pcb_mounting": ("screw_room", "hole_offset", "seating_gap", "seating_overlap", "hole_angle", "hole_count"), "procedure": (),
}
_beside = {}


def _file(name):
    """A file of this package that stands beside this one."""
    if name not in _beside:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py")
        _beside[name] = types.ModuleType("motioncheck_" + name)
        with open(path, encoding="utf-8") as fh:
            exec(compile(fh.read(), path, "exec"), _beside[name].__dict__)  # noqa: S102 - a file of this package
    return _beside[name]


def _over():
    return _file("overlaps")


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def _d(x):
    return x if isinstance(x, dict) else {}


def _l(x):
    return x if isinstance(x, list) else []


def _point(p):
    return [float(c) for c in p] if isinstance(p, (list, tuple)) and len(p) == 3 and all(_num(c) is not None for c in p) else None


def make(row, role, status, quantity, value, limit, *, between=None, of=None, at=None, points=None, point=None, overlap=None, depth=None, at_most=False, scenario=None, sense=None, sampled=False, low=None):
    """One statement. The difference is that of this value and this limit, and nothing else."""
    says, unit, usual = QUANTITIES[quantity]
    value, limit, sense = _num(value), _num(limit), sense or usual
    points = [p for p in (_point(p) for p in points or []) if p]
    diff = side = None
    more = False
    if value is not None and limit is not None:
        left = round(value - limit if sense == "min" else limit - value, 9) + 0.0
        if overlap and value <= 0:                                  # a distance of 0 has no depth: what is missing is the limit and the depth, where that is recorded
            left, more = -(limit + (depth or 0.0)), not depth
        diff, side = abs(left), "spare" if left >= 0 and not overlap else "missing"
    return {"row": row, "role": role, "status": status, "quantity": quantity, "says": says, "between": list(between) if between else None, "of": of, "value": value, "unit": unit, "at_most": bool(at_most),
            "overlap": overlap if quantity == "gap" else None, "overlap_mm": depth if quantity == "gap" and overlap and depth else None, "limit": limit, "sense": sense, "difference": diff, "side": side,
            "difference_at_least": more, "sampled": bool(sampled and value is not None and value > 0), "at_least_mm": _num(low), "begins": bool(overlap and value is not None and value <= 0 and not depth and at), "at": at, "point_mm": _point(point) or (points[-1] if points else None), "points_mm": points or None, "scenario": scenario}


def _status(value, limit, band, overlap=False, sense="min"):
    """The status of one row by the checker's own rule."""
    if value is None or limit is None:
        return "INCONCLUSIVE"
    left = value - limit if sense == "min" else limit - value
    return "FAIL" if overlap or left < -(band or 0.0) - 1e-9 else "PASS" if left >= (band or 0.0) - 1e-6 else "INCONCLUSIVE"


def _keys(q):
    """{the path of a solid: its key "@SLOT:path"} of a requirement; a path that two inputs share has none."""
    out = {}

    def add(k):
        if isinstance(k, str) and k[:1] == "@":
            p = _over()._solid(k)
            out[p] = k if out.get(p, k) == k else None
    for it in _l(q.get("items")):
        for k in _l(_d(it).get("parts")):
            add(k)
    for o in _l(_d(q.get("record")).get("occurrences")):
        for k in _l(_d(o).get("solids")):
            add(k)
    return {k: v for k, v in out.items() if v}


def _order(some, named):
    """The deciding row first: the worst status, of these the one that the checker names, then what lacks most. The first violation keeps its role and stands after it; when no other row
    fails, it is itself what decides (set C of the independent test designer, C-LO4: a contact at the seat, and beside the FAIL stood a gap of 0.5 with 0.2 to spare)."""
    rank = {"FAIL": 0, "INCONCLUSIVE": 1, "PASS": 2}
    another = any(s["status"] == "FAIL" and s["role"] != "first" for s in some)

    def key(s):
        left = 0.0 if s["difference"] is None else s["difference"] if s["side"] == "spare" else -s["difference"]
        return s["role"] == "first" and another, rank.get(s["status"], 1), not named(s), s["unit"] == "deg", left
    some = sorted(some, key=key)
    for k, s in enumerate(some):
        s["role"] = "deciding" if k == 0 else "first" if s["role"] == "first" else "other"
    return some


def at_rest(q, res):
    """Pairs of solids where they are drawn (clearance)."""
    band, out, item = _num(_d(res.get("requirement")).get("band_mm")), [], _d(q.get("margin")).get("item")
    for k, p in enumerate(_l(res.get("pairs"))):
        if not isinstance(p, dict) or _num(p.get("distance_mm")) is None:
            continue                                                # left out by its box: nothing was measured
        pair, value = [p.get("a"), p.get("b")], p["distance_mm"]
        over = _over().of([p], pair, value)
        limit = _num(p.get("requirement_mm"))
        out.append(make(f"result.pairs[{k}]", "other", p.get("status") or _status(value, limit, band, over), "gap", value, limit, between=pair, points=[p.get("point_a"), p.get("point_b")], overlap=over))
    if not out and _l(res.get("pairs")):                             # every pair was left out by its box: a limit was asked for, and nothing was measured
        out.append(make("result.pairs", "other", res.get("verdict") or "INCONCLUSIVE", "gap", None, _d(res.get("requirement")).get("min_clearance_mm")))
    return _order(out, lambda s: bool(s["between"]) and " | ".join(map(str, s["between"])) == item)


def on_a_way(q, res, param="s", exact=None):
    """Pairs of a straight stroke (move, insertion, tool approach, plug): the closest place of each, and the first violation. `exact(limit)`: up to which distance the checker measures exactly."""
    keys, floor, band = _keys(q), _num(_d(res.get("requirement")).get("min_clearance_mm")), _num(_d(res.get("requirement")).get("band_mm"))
    name = lambda x: keys.get(x, x)  # noqa: E731
    out, item, rows = [], _d(q.get("margin")).get("item"), [p for p in _l(res.get("pairs")) if isinstance(p, dict)]
    fv, stopped = _d(res.get("first_violation")), set()
    start = next((x["travel_mm"] - x["stroke_mm"] for x in (*(_d(p.get("closest")) for p in rows), fv) if None not in (_num(x.get("travel_mm")), _num(x.get("stroke_mm")))), None)
    for k, p in enumerate(_l(res.get("pairs"))):
        c = _d(_d(p).get("closest"))
        value = _num(c.get("distance_mm"))
        if not isinstance(p, dict):
            continue
        pair, limit = [name(p.get("moving")), name(p.get("obstacle"))], _num(p.get("requirement_mm"))
        limit = floor if limit is None else limit
        if p.get("allowed_contact") == "end_of_travel" and p.get("status") != "PASS":            # a declared end stop is asked to be touched where the way ends, and nowhere before. The required gap is not its limit
            state, x = _file("scope").seat(p)
            end = _num(_d(p.get("stop_certificate")).get("seat_travel_mm"))
            if state in ("not_reached", "early"):
                station = None if end is None else end if state == "not_reached" else round(end - x, 6) if x is not None else None
                out.append(make(f"result.pairs[{k}].stop_certificate", "other", p.get("status"), "stop_gap" if state == "not_reached" else "stop_early", x, 0.0, between=pair,
                                at=None if station is None else {"param": param, "value": station, "unit": "mm"}))
                stopped.add((p.get("moving"), p.get("obstacle")))
                continue
        if p.get("allowed_contact") and p.get("status") != "FAIL":
            continue
        over = _over().of([p], pair, value)
        depth = _d(p.get("dimension"))
        if over and (_num(depth.get("overlap_mm")) or 0) > 0:       # how far they overlap was measured at a station of its own, and not where they first touched: that measurement is the row
            there = _num(depth.get("measured_at_stroke_mm"))
            out.append(make(f"result.pairs[{k}].dimension", "other", p.get("status") or "FAIL", "gap", 0.0, limit, between=pair, overlap=True, depth=depth["overlap_mm"], point=depth.get("xyz_mm"),
                            at={"param": param, "value": round(there + start, 6), "unit": "mm"} if None not in (there, start) else None))
            continue
        if value is None:                                           # a plug in its socket has no closest place in the record: what is left is the first stretch that fails
            v = _d(next(iter(_l(p.get("violations"))), None))
            if p.get("status") == "FAIL" and _num(v.get("min")) is not None and _num(v.get("s_from")) is not None:
                out.append(make(f"result.pairs[{k}].violations[0]", "other", "FAIL", "gap", v["min"], limit, between=pair, at={"param": param, "value": v["s_from"], "unit": "mm"}, overlap=over, sampled=True))
            continue
        top = exact(limit) if exact and limit is not None else None
        out.append(make(f"result.pairs[{k}].closest", "other", p.get("status") or _status(value, limit, band, over), "gap", value, limit, between=pair,
                        at={"param": param, "value": c.get("travel_mm"), "unit": "mm"} if _num(c.get("travel_mm")) is not None else None, points=[c.get("point_on_moving"), c.get("point_on_obstacle")],
                        overlap=over, at_most=top is not None and value > top + 1e-9, sampled=True))
    s = _num(fv.get("travel_mm"))
    if s is not None and (fv.get("moving"), fv.get("obstacle")) not in stopped:
        p = next((p for p in rows if (p.get("moving"), p.get("obstacle")) == (fv.get("moving"), fv.get("obstacle"))), {})
        value = next((r[1] for r in _l(p.get("profile")) if isinstance(r, (list, tuple)) and len(r) == 2 and _num(r[0]) is not None and abs(r[0] - s) <= 1e-6), None)
        limit = _num(p.get("requirement_mm")) if _num(p.get("requirement_mm")) is not None else floor
        pair = [name(fv.get("moving")), name(fv.get("obstacle"))]
        w = next((w for w in (_d(w) for w in _l(q.get("witnesses"))) if _num(w.get("travel_mm")) is not None and abs(w["travel_mm"] - s) <= 1e-6 and
                  {_over()._solid(x) for x in (w.get("moving"), w.get("obstacle")) if isinstance(x, str)} == {_over()._solid(x) for x in pair if isinstance(x, str)}), {})
        value = 0.0 if value is None and fv.get("kind") == "interference" else value
        over = True if fv.get("kind") == "interference" and (value is None or value <= 0) else _over().of([], pair, value) if value is not None else None
        out.append(make("result.first_violation", "first", "FAIL", "gap", value, limit, between=pair, at={"param": param, "value": s, "unit": "mm"},
                        points=[w.get("point_on_moving"), w.get("point_on_obstacle")], overlap=over))
    for k, it in enumerate(_l(q.get("items"))):                     # a plug in its receptacle has a room of its own
        if _d(it).get("kind") == "mating_pair" and _num(it.get("value_mm")) is not None:
            out.append(make(f"items[{k}]", "other", it.get("status"), "plug_room", it["value_mm"], it.get("requirement_mm"), of=it.get("label")))
    return _order(out, lambda s: bool(s["between"]) and " | ".join(map(str, s["between"])) == item)


_STATIONS = (("at_deg", "angle", "deg"), ("angle_deg", "angle", "deg"), ("at_t_mm", "t", "mm"), ("t_mm", "t", "mm"))


def _station(row, param=None):
    k, name, unit = next(((k, n, u) for k, n, u in _STATIONS if _num(row.get(k)) is not None), (None, None, None))
    return {"param": param or name, "value": row[k], "unit": unit} if k else None


def _closest_rows(x, out):
    """Every record of a closest place in the result of a stage motion: a station, a distance and its two points."""
    if isinstance(x, list):
        for v in x:
            _closest_rows(v, out)
    elif isinstance(x, dict):
        if _num(x.get("distance_mm")) is not None and _station(x):
            out.append(x)
        for v in x.values():
            if isinstance(v, (dict, list)):
                _closest_rows(v, out)
    return out


def _two_points(x):
    w = _d(x.get("witness")) or x
    a = next((w[k] for k in ("moving_xyz_mm", "mover_xyz_mm", "point_on_moving") if _point(w.get(k))), None)
    b = next((w[k] for k in ("base_xyz_mm", "obstacle_xyz_mm", "xyz_mm", "point_on_obstacle") if _point(w.get(k))), None)
    return [a, b] if a and b else []


def in_stages(q, res, param=None):
    """Lift-off, slide and swing: the row with the smallest margin over its own floor (`limiting`), the first failure, and the other rows that fail."""
    lim, ff, band, out = _d(res.get("limiting")), _d(res.get("first_failure")), _num(_d(res.get("requirement")).get("band_mm")), []
    places = _closest_rows({k: v for k, v in res.items() if k not in ("first_failure", "limiting")}, [])
    value, margin = _num(lim.get("worst_observed_mm")), _num(lim.get("margin_mm"))
    pair = lim.get("pair") if len(_l(lim.get("pair"))) == 2 else None
    if value is not None and pair:
        limit = round(value - margin, 6) if margin is not None else None            # its own floor: near a seat that is another one than on the way
        at = _station(lim, param)
        here = next((p for p in places if at and abs(_station(p)["value"] - at["value"]) <= 1e-6 and abs(p["distance_mm"] - value) <= 1e-6 and _two_points(p)), {})
        over = _over().of(res, pair, value) if value <= 0 else False
        out.append(make("result.limiting", "other", _status(value, limit, band, over), "gap", value, limit, between=pair, at=at, points=_two_points(here), overlap=over, sampled=True))
    rule, seat = _d(res.get("requirement")), _num(_d(res.get("near_seat")).get("floor_mm"))
    varied = _d(_d(res.get("variation")).get("first_failure"))
    for row, x in (("result.first_failure", ff), ("result.variation.first_failure", varied)):
        if not x or len(_l(x.get("pair"))) != 2:
            continue
        fv, vol, stage, at = _num(x.get("distance_mm")), _num(x.get("common_volume_mm3")), x.get("stage"), _station(x, param)
        there = _d(res.get(stage)) if stage in ("seated", "start") else {}           # where the way begins the two parts were looked at once, as they are drawn, with what they share
        vol = _num(there.get("common_volume_mm3")) if vol is None and there.get("boolean_ok") is True else vol
        over = True if x.get("kind") == "interference" or (vol or 0) > _over().VOLUME_MM3 else False if (fv or 0) > 0 or vol is not None and vol <= _over().NONE_MM3 else None
        limit = {"seated": seat, "near_seat": seat, "traces": _num(rule.get("contact_floor_mm"))}.get(stage, _num(rule.get("min_clearance_mm")))      # that of its own stage
        case = {"configuration": x.get("configuration")} if row != "result.first_failure" else None
        out.append(make(row, "first", "FAIL", "gap", fv, limit, between=x["pair"], at=None if case and x.get("piece") else at, points=_two_points(x), overlap=over, scenario=case))
    item = _d(q.get("margin")).get("item")
    for k, it in enumerate(_l(q.get("items"))):                     # (their stations are those of a first violation, and not of the value: they are not said)
        it = _d(it)
        if it.get("status") == "FAIL" and it.get("key") != item and len(_l(it.get("parts"))) == 2 and (not pair or set(it["parts"]) != set(pair)):
            v = _num(it.get("value_mm"))
            over = _over().of(res, it["parts"], v) if v is not None and v <= 0 else False if v is not None else None
            out.append(make(f"items[{k}]", "other", "FAIL", "gap", v, it.get("requirement_mm"), between=it["parts"], overlap=over, sampled=True))
    if not out:                                                     # nothing had to be measured: every channel was proven clear for the whole way. That is said with what is proven (C-SW2)
        lows = [(x["certified_lower_bound_mm"], k, x) for k, x in enumerate(_l(res.get("others"))) if isinstance(x, dict) and x.get("status") == "PASS" and
                _num(x.get("certified_lower_bound_mm")) is not None and isinstance(x.get("moving"), str) and isinstance(x.get("obstacle"), str)]
        if lows:
            low, k, x = min(lows, key=lambda t: t[:2])
            out.append(make(f"result.others[{k}]", "other", "PASS", "gap", None, _num(rule.get("min_clearance_mm")), between=[x["moving"], x["obstacle"]], low=low))
    return _order(out, lambda s: s["row"] == "result.limiting")


_TESTS = {"clear": "PASS", "violation": "FAIL", "indeterminate": "INCONCLUSIVE"}


def _every_hole(q, res):
    """A board on its mounts: every hole is asked for several things, and each has a limit of its own. All of them, the deciding one first."""
    lim, out = _d(res.get("parameters")), []
    items = [_d(it) for it in _l(q.get("items"))]                    # one for each hole, in the same order; (an earlier version could give several holes one name)
    for k, h in enumerate(_l(res.get("holes"))):
        if not isinstance(h, dict):
            continue
        t, seat, name = _d(h.get("tests")), _d(h.get("seating")), h.get("name") or h.get("id")
        pair = items[k].get("parts") if k < len(items) and items[k].get("key") == f"hole:{name}" else next((it.get("parts") for it in items if it.get("key") == f"hole:{name}"), None)
        pair = pair[:2] if len(_l(pair)) >= 2 else None
        axes = [h.get("center_seat_xyz"), _d(h.get("partner")).get("axis_point_at_seat_xyz")]
        rows = [("screw_room", h.get("clearance_mm"), lim.get("min_radial_clearance_mm"), t.get("clearance"), {"points": axes, "point": h.get("center_seat_xyz")}),
                ("hole_offset", h.get("offset_mm"), lim.get("max_offset_mm"), t.get("offset"), {"points": axes, "point": h.get("center_seat_xyz")}),
                ("hole_angle", h.get("angle_deg"), lim.get("max_angle_deg"), t.get("angle"), {"point": h.get("center_seat_xyz")})]
        gap = _num(seat.get("gap_mm"))
        if gap is not None and t.get("seating_interference") == "violation" and gap < 0:
            rows.append(("seating_overlap", -gap, 0.0, "violation", {"point": seat.get("contact_xyz"), "between": pair, "of": name}))
        elif gap is not None:
            rows.append(("seating_gap", max(gap, 0.0), lim.get("max_seating_gap_mm"), t.get("seating_gap"), {"point": seat.get("contact_xyz"), "between": pair, "of": name}))
        for quantity, value, limit, test, more in rows:
            if _num(value) is not None:
                out.append(make(f"result.holes[{k}]", "other", _TESTS.get(test, "INCONCLUSIVE"), quantity, value, limit, **{"of": name, **more}))
    found, want = len(_l(res.get("holes"))), _num(lim.get("expected_holes"))
    if want is not None and found != want:
        out.append(make("result.parameters.expected_holes", "other", "INCONCLUSIVE", "hole_count", found, want, sense="min" if found < want else "max"))
    # What misses its own limit by the most decides, of all holes and quantities. Of a board that passes it is the smallest reserve of a screw's room or an offset, as in the checker's margin: a
    # board that sits on its mounts has a gap and a tilt of 0 by design, and nobody wants to read that as the tightest place
    return _order(out, lambda s: s["status"] != "PASS" or s["quantity"] in ("screw_room", "hole_offset"))


def of_holes(q, res):
    """What is said of a board: what fails, or is open, of every hole; and everything that the hole of the first of them is asked for."""
    out = _every_hole(q, res)
    return [s for s in out if s["status"] != "PASS" or s["row"] == out[0]["row"]]


def of_items(q):
    """A result without the record of its pairs (an older one): its items have a value and a limit; a place that belongs to the value they do not have."""
    out = []
    for k, it in enumerate(_l(q.get("items"))):
        if not isinstance(it, dict) or _num(it.get("value_mm")) is None or it.get("margin_kind") == "at_least":
            continue
        row, v = f"items[{k}]", it["value_mm"]
        if it.get("kind") == "hole":
            name = str(it.get("key") or "").removeprefix("hole:")
            out.append(make(row, "other", _status(v, _num(it.get("requirement_mm")), 0.005), "screw_room", v, it.get("requirement_mm"), of=name))
            if _num(it.get("offset_mm")) is not None:
                out.append(make(row, "other", _status(it["offset_mm"], _num(it.get("max_offset_mm")), 0.005, sense="max"), "hole_offset", it["offset_mm"], it.get("max_offset_mm"), of=name))
        elif it.get("kind") == "mating_pair":
            out.append(make(row, "other", it.get("status"), "plug_room", v, it.get("requirement_mm"), of=it.get("label")))
        elif len(_l(it.get("parts"))) == 2:
            out.append(make(row, "other", it.get("status"), "gap", v, it.get("requirement_mm"), between=it["parts"], overlap=_over().of({}, it["parts"], v)))
    item = str(_d(q.get("margin")).get("item") or "")
    return _order(out, lambda s: (" | ".join(map(str, s["between"])) if s["between"] else f"hole:{s['of']}") == item)


FIXED = "tolerance.worst_evaluated.lower_margin_not_affected_by_tolerances"


def of_tolerance(q, tol):
    """The worst tolerance case that was checked: its row has a margin over the requirement, a place and a scenario."""
    we, out = _d(tol.get("worst_evaluated")), []
    if q.get("kind") == "pcb_mounting":
        lim = _d(_d(q.get("result")).get("parameters"))
        for k, it in enumerate(_l(tol.get("items"))):
            it = _d(it)
            for quantity, value, limit in (("screw_room", it.get("c_worst_mm"), lim.get("min_radial_clearance_mm")), ("hole_offset", it.get("e_worst_mm"), lim.get("max_offset_mm"))):
                if _num(value) is not None and (it.get("status") != "PASS" or it.get("key") == we.get("item")):
                    test = _d(it.get("tests")).get("clearance" if quantity == "screw_room" else "offset")
                    out.append(make(f"tolerance.items[{k}]", "other", _TESTS.get(test, it.get("status")), quantity, value, limit, of=str(it.get("key") or "").removeprefix("hole:"), point=_d(it.get("where")).get("xyz_mm"),
                                    scenario=it.get("scenario")))
        return _order(out, lambda s: s["of"] == str(we.get("item") or "").removeprefix("hole:"))
    pair, margin = str(we.get("item") or "").split(" | "), _num(we.get("margin_mm"))
    limit = _num(_d(_d(q.get("result")).get("requirement")).get("min_clearance_mm"))
    if len(pair) != 2 or margin is None or limit is None:
        return []
    w, value = _d(we.get("where")), round(margin + limit, 6)
    band = _num(_d(_d(q.get("result")).get("requirement")).get("band_mm"))
    over = False if value > 0 else None                             # (a margin below the whole limit is an overlap in this case: its record says so by the margin alone)
    if value < -1e-9:
        over, depth, value = True, -value, 0.0
    else:
        depth = None
    out = [make("tolerance.worst_evaluated", "other", _status(value, limit, band, over), "gap", value, limit, between=pair, points=[w.get("mover_xyz_mm"), w.get("xyz_mm")], overlap=over, depth=depth,
                scenario=we.get("scenario") or {})]
    fixed = _d(we.get("lower_margin_not_affected_by_tolerances"))      # a pair that no tolerance moves, with less room than the worst case of those that one does: then it decides, in every case
    two, less = str(fixed.get("item") or "").split(" | "), _num(fixed.get("margin_mm"))
    if len(two) == 2 and less is not None and less < margin:
        mine = next((s for s in of(q) if s["between"] and set(s["between"]) == set(two) and s["value"] is not None), None)
        own_ = round(less + limit, 6)
        out.append({**mine, "row": FIXED} if mine else make(FIXED, "other", _status(own_, limit, band, own_ < -1e-9), "gap", max(own_, 0.0), limit, between=two, overlap=own_ < -1e-9 or (False if own_ > 0 else None),
                                                            depth=-own_ if own_ < -1e-9 else None))
    return _order(out, lambda s: False)


def of(q, kind=None, param=None, exact=None):
    """The statements of one requirement (or operation) of a project result, the deciding one first."""
    if not isinstance(q, dict):
        return []
    kind, res = kind or q.get("kind"), _d(q.get("result"))
    if kind == "pcb_mounting":
        out = of_holes(q, res)
    elif kind in ("lift_off", "slide", "swing"):
        out = in_stages(q, res, param)
    elif "stroke" in res or res.get("motion") or res.get("closest_approach"):
        out = on_a_way(q, res, param or "s", exact)
    else:
        out = at_rest(q, res)
    return out or of_items(q)


def place(q, it):
    """(the place of an item, all of it of one row; the number of the pair whose depth it is, or None). For parts that overlap the checker's `where` has the point at which the depth was
    measured, and beside it the stroke and the mover's point of the first contact."""
    w = it.get("where") if isinstance(it.get("where"), dict) else None
    there, parts = _num(_d(w).get("at_stroke_mm")), {_over()._solid(x) for x in _l(it.get("parts")) if isinstance(x, str)}
    for k, p in enumerate(_l(_d(_d(q).get("result")).get("pairs")) if there is not None and it.get("status") == "FAIL" else []):
        d = _d(_d(p).get("dimension"))
        own_, xyz = _num(d.get("measured_at_stroke_mm")), _point(d.get("xyz_mm"))
        if own_ is not None and abs(own_ - there) > 1e-6 and xyz and xyz == _point(w.get("xyz_mm")) and {_over()._solid(str(p.get(x))) for x in ("moving", "obstacle")} == parts:
            return {**{n: v for n, v in w.items() if n != "mover_xyz_mm"}, "at_stroke_mm": own_}, k
    return w, None


def hole(q, it=None):
    """(the statement that decides about a board on its mounts, or about the one hole `it`; the number of its hole). The checker's item of a hole has the value and the limit of the screw's
    room, and beside them the smaller of two reserves, that room's or the offset's; and its margin names the hole with the smallest reserve, though another one can fail for its tilt or its
    seat (B2; set C of the independent test designer). (None, None) when the result says nothing of it."""
    if _d(q).get("kind") != "pcb_mounting":
        return None, None
    some = _every_hole(q, _d(q.get("result"))) or of_items(q)
    if it is not None:
        k = next((k for k, x in enumerate(_l(q.get("items"))) if x is it), None)
        some = [s for s in some if _number(s) == k and k is not None]
    return (some[0], _number(some[0])) if some else (None, None)


def _number(s):
    """Of "result.holes[3]" or "items[3]": 3."""
    x = s["row"].rsplit("[", 1)[-1].rstrip("]")
    return int(x) if x.isdigit() else None


def own(q, it=None):
    """That statement when it is about something else than the room of a screw: then the numbers of the checker's item are not of one row, and this is what is said. None: they are."""
    s, _k = hole(q, it)
    return s if s and s["quantity"] != "screw_room" else None


#: reasons for which the checker writes a code and no sentence
REASONS = {
    "tilted_hole": "a hole of the board is not at right angles to it, and this check cannot measure the room of a screw in such a hole",
    "stepped_hole": "a hole of the board has more than one diameter on its way through, or a recess or a chamfer at both ends, or it does not go through, and this check cannot measure the room of a screw in such a hole",
    "unsupported_hole_shape": "an opening of the board that can be one of the holes asked for is not a round hole, and this check cannot measure the room of a screw in it",
    "non_cylindrical_wall": "a round opening of the board that can be one of the holes asked for has no straight round wall, and this check cannot measure the room of a screw in it",
}


def reason(r):
    """The words of one recorded reason: the checker's own, or those for its code. A reason that is damaged is said to be so, and none is made up."""
    if not isinstance(r, dict):
        return "a reason is recorded here that can not be read"
    code, msg = r.get("code"), r.get("message")
    if msg and isinstance(msg, str):
        return msg
    if isinstance(code, str):
        return REASONS.get(code, "")
    return "" if code is None and msg is None else "a reason is recorded here that can not be read"


def _finite(*xs):
    return all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in xs)


def seat_row(it):
    """(value, requirement) that belong to the margin of the row of a seat. The row holds the numbers of the place at the seat, and the margin of the way beyond it when that one is smaller: 3.000
    less 0.100 stood beside +0.700 (review of rc4, W6). There the room that was measured is the floor plus the margin. None when the row's own numbers belong together."""
    it = _d(it)
    low, floor, m = it.get("clear_segment_margin_mm"), it.get("floor_mm"), it.get("margin_mm")
    v, need = it.get("value_mm"), it.get("requirement_mm")
    if it.get("kind") != "seat_pair" or not _finite(low, floor, m) or abs(low - m) > 1e-9 or _finite(v, need) and abs(v - need - m) <= 1e-6:
        return None
    return round(floor + m, 6), floor


def lines(q, some):
    """The checker's lines about one check, all of the pair or hole that decides: it says what limits the check of the one, and "change:" of the first in its list that fails."""
    q, items = _d(q), [_d(it) for it in _l(_d(q).get("items"))]
    s, k = own(q), hole(q)[1]
    named = items[k] if k is not None and k < len(items) else next((it for it in items if it.get("key") == _d(q.get("margin")).get("item")), {})
    fix = named.get("correction") if named.get("status") == "FAIL" and isinstance(named.get("correction"), str) else None
    others = {it["correction"] for it in items if isinstance(it.get("correction"), str)}
    tol = _d(q.get("tolerance"))
    if fix is None and tol.get("verdict") == "FAIL" and q.get("verdict") != "FAIL":          # only a tolerance case fails: then it is the worst one that was checked
        we, cases = _d(tol.get("worst_evaluated")), [_d(it) for it in _l(tol.get("items"))]
        fix = next((x for x in (we.get("correction"), *(it.get("correction") for it in cases if it.get("key") == we.get("item"))) if isinstance(x, str)), None)
        others = {it["correction"] for it in cases if isinstance(it.get("correction"), str)}

    seat = seat_row(named)
    we = _d(tol.get("worst_evaluated"))
    worst_of = next((it.get("label") for it in items if it.get("key") == we.get("item") and isinstance(it.get("label"), str)), None)

    def line(x):
        head, _, rest = x.partition("change: ")
        if seat and x.strip().startswith("limiting: "):
            return re.sub(r"\(value [^,()]* mm, requirement [^,()]* mm\)", lambda _m: f"(value {seat[0]:.4f} mm, requirement {seat[1]:g} mm)", x)
        if worst_of and x.strip().startswith("worst within tolerance: margin "):            # it stands under the pair that has the least room as drawn, and can be of another
            return x.replace("worst within tolerance: ", f"worst within tolerance, {worst_of}: ", 1)
        if s and x.strip().startswith("limiting: "):
            return x.split("limiting: ")[0] + "limiting: " + words(s)
        return f"{head}change: {fix}" if fix and not head.strip() and rest in others else x
    return [line(x) for x in some]


def together(drawn, cases):
    """The statements of a check that is made with tolerances: of the parts as drawn, and of the worst case that was checked. What fails already as drawn decides, unless the worst case lacks more; else it is the worst case,
    which has less room than the drawing (C-TO1, C-TO3: a check that fails only with its tolerances was headed by the 0.2 mm that the drawing has to spare)."""
    if not cases:
        return drawn
    if cases[0].get("row") == FIXED:                                     # the pair that decides has no tolerance: it is one of the parts as drawn, and what it has is so in every case
        mine = next((s for s in drawn if s["quantity"] == "gap" and set(s["between"] or []) == set(cases[0]["between"] or [])), cases[0])
        some = [mine, *cases[1:], *(s for s in drawn if s is not mine)]
        return [{**s, "role": "deciding" if k == 0 else "first" if s["role"] == "first" else "other"} for k, s in enumerate(some)]
    short = lambda s: (s["difference"] if s["side"] != "spare" else -s["difference"]) if s.get("difference") is not None else None  # noqa: E731
    a, b = short(drawn[0]) if drawn else None, short(cases[0])
    # both fail: the one that lacks more decides, of the same quantity (review of rc4: 0.100 mm stood at the head where 0.150 are missing with the tolerances)
    worse = cases[0]["status"] == "FAIL" and a is not None and b is not None and drawn[0]["quantity"] == cases[0]["quantity"] and b > a + 1e-9
    some = [*drawn, *cases] if any(s["status"] == "FAIL" for s in drawn) and not worse else [*cases, *drawn]
    return [{**s, "role": "deciding" if k == 0 else "first" if s["role"] == "first" else "other"} for k, s in enumerate(some)]


# PASS and FAIL are words for a check as it is stated, with its tolerances. Its two halves, the parts as drawn and the cases of the tolerances, are said in these words, on every surface
# (decision after C-TO1: the page of a check that fails had a PASS at its head, that of the drawing).
HALF = {"PASS": "meets the limit", "FAIL": "does not meet the limit"}
_V = r"(PASS|FAIL|INCONCLUSIVE|ERROR|n/a)"
_ITS_OWN = re.compile(r"^(?P<head>.*\([\w ]+\)): " + _V + r"(?P<note> \(not proven; [^)]*\))? nominal, " + _V + " within tolerance")
_OF_ALL = re.compile("nominal " + _V + ", within tolerance " + _V)


def half(verdict):
    return HALF.get(verdict, "not settled")


def both(drawn, cases):
    return f"as drawn: {half(drawn)}; with tolerances: {half(cases)}"


def worst(*verdicts):
    return next((v for v in ("FAIL", "ERROR", "INCONCLUSIVE", "PASS") if v in verdicts), "INCONCLUSIVE")


def halves(text):
    """The checker's sentences "x (clearance): PASS nominal, FAIL within tolerance" and "(nominal PASS, within tolerance FAIL)" in these words. What a user typed (a basis) stays."""
    def line(x):
        if x.lstrip().startswith("basis:"):
            return x
        m = _ITS_OWN.match(x)
        if m:
            x = f"{m['head']}: {worst(m[2], m[4])}{m['note'] or ''}; {both(m[2], m[4])}" + x[m.end():]
        return _OF_ALL.sub(lambda m: both(m[1], m[2]), x)
    return "\n".join(map(line, text.split("\n"))) if isinstance(text, str) else text


_WORST = re.compile(r"worst margin of this pair ([+-]?\d+(?:\.\d+)?) mm")


def measured(text):
    """The checker's line about a blocked step gives the margin that it found at the positions it tried as the worst one (C-SW1: -0.0616; it is -0.084 between two of them)."""
    return _WORST.sub(r"smallest margin of this pair at the measured positions \1 mm (between them it can be smaller)", text)


def words(s, solid=lambda x: str(x).split(":", 1)[-1].rsplit("/", 1)[-1], digits=4):
    """One statement as a sentence of the terminal: all of it from this one object."""
    who = f"{solid(s['between'][0])} / {solid(s['between'][1])}" if s["between"] else s["of"]
    who = f"{who}, {s['of']}" if s["between"] and s["of"] else who
    u = {"mm": " mm", "deg": " deg", "count": ""}[s["unit"]]
    n = (lambda x: f"{x:.0f}") if s["unit"] == "count" else (lambda x: f"{x:.{digits}f}")
    out = f"{who}: " if who else ""
    if s["value"] is None:
        return out + s["says"] + " not measured" + (f", at least {n(s['at_least_mm'])}{u}" if s["at_least_mm"] is not None else "")
    zero = s["quantity"] == "gap" and s["value"] <= 0
    out += f"they {_over().SAID[s['overlap']]}" if zero else f"{s['says']} {'at most ' if s['at_most'] else ''}{n(s['value'])}{u}"
    if s["limit"] is not None:
        out += f", required {'at least' if s['sense'] == 'min' else 'at most'} {n(s['limit'])}{u}"
    if s["difference"] is not None:
        out += f", {'more than ' if s['difference_at_least'] else ''}{n(s['difference'])}{u} " + ("to spare" if s["side"] == "spare" else "missing" if s["sense"] == "min" else "too much") + \
            (" where it was measured" if s["sampled"] and s["side"] == "missing" else "")
    return out
