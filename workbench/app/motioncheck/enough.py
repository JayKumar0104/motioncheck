"""How far a face has to give way so that a check passes (Phase 19, second look of the critic, B).

The checker's own correction reaches the minimum: overlap plus requirement, or what is missing of it. A PASS takes more. At rest the distance has to be the
requirement plus the band. Along a motion every stretch between two measured positions has to be proven to keep that, and the proof takes off half
of the way between them (engine.PairSearch._lb). The search halves a stretch until that is little enough, and stops at MAX_EVALS positions
for a pair: a part that slides 8 mm past another at the same distance is measured every 0.05 mm at best, and needs 0.025 mm more. So the
amount depends on the motion. It is worked out by the engine's own rule on the distances that the result holds, moved by the amount.

One rule for all advice (review before publication, 7 to 12). An amount "for a PASS" stands here only when it is certain from the record:
  the gap along the direction that is printed is known, or how deep the parts are in each other along it (`_gap`, `_depth`);
  what the declared tolerances take is their range, not what a distance lost (a distance ends at 0, a play does not): `_range`;
  the search is the one of this check, with its own settings;
  a move that is not across the way makes room at the end of the way where it is closest, and nowhere else (`_free`);
  and it is rounded up last, so that the record and the sentence hold one number.
Where one of these is missing the sentence names the place, and neither an amount nor a direction. Nothing here is found again by its sentence alone: two checks, and two pairs of one
check, can have the same sentence and need different amounts.

This is about the one pair, and about a face that moves as a whole. A result holds the closest place of a pair and no second one: a card in a slot, 0.1 mm from each of its two
rails, does not pass when one rail is moved (examples/quickstart). So every sentence says that it is enough only if no other face of the same part is too close as well. Everything here is arithmetic on a result: no geometry is loaded, and the Workbench's
server reads the same file (server/evidence.py), so that the page, the report and the text of the command line name one number."""
from __future__ import annotations

import bisect
import copy
import heapq
import math
import re

MAX_EVALS, S_RESOLUTION, BOUNDARY, MARGIN = 300, 1e-3, 0.002, 1.0            # engine.Settings; a project file cannot change them, the file of a single rule can
KERNEL = 2e-6                                                                 # what a distance of the kernel and six decimals can hide
POINT = 1.8e-4                                                                # how far the difference of two recorded points (four decimals) can be off
LIMIT_MM = 50.0                                                               # no amount above this is looked for


def passes(least, rows, need, band, lo, hi, search=(MAX_EVALS, S_RESOLUTION, MARGIN), moved=None, back=0.0, inward=0.0, lean=0.0):
    """Would the engine's search prove this pair clear? `least`: the smallest distance once the face has moved; `rows`: [(position, distance)] before, 0 where
    the parts overlapped. The face moves by `moved`, away from the part: elsewhere on the way it is no nearer than hypot(distance before, moved). `back`: how much nearer the part may stand
    everywhere before that; `inward`: how deep the two were in each other along the direction of the move, and `lean`: how far that direction can be off. `search`: the most positions, the
    shortest stretch and the reach of the search that this check has."""
    moved = max(least - min(r[1] for r in rows), 0.0) if moved is None else moved
    evals, shortest, reach = search
    near, cap = need + band, max(need, 0.0) + band + reach
    at, dist = [r[0] for r in rows], [r[1] for r in rows]

    def before(s):
        k = bisect.bisect_left(at, s)
        low = 0.0
        if k < len(at):
            low = max(low, dist[k] - (at[k] - s))
        if k > 0:
            low = max(low, dist[k - 1] - (s - at[k - 1]))
        return max(low - back, 0.0)

    def d(s):
        b = before(s)
        return max(least, math.sqrt(max(b * b + moved * moved - 2.0 * moved * (inward + lean * b), 0.0)))

    def bound(a, b):
        return (min(got[a], cap) + min(got[b], cap) - (b - a)) / 2.0
    way = hi - lo
    n = min(64, max(1, math.ceil(way / max(near, 0.5))))
    got = {lo + way * i / n: 0.0 for i in range(n + 1)}
    for s in got:
        got[s] = d(s)
    if min(got.values()) < near:
        return False
    order = sorted(got)
    heap = [(bound(a, b), a, b) for a, b in zip(order, order[1:])]
    heapq.heapify(heap)
    while heap:
        low, a, b = heapq.heappop(heap)
        if low >= near:
            return True                                                      # the least of them is proven, and so are all others
        if b - a <= shortest or len(got) >= evals:
            return False
        m = (a + b) / 2.0
        got[m] = d(m)
        if got[m] < near:
            return False
        heapq.heappush(heap, (bound(a, m), a, m))
        heapq.heappush(heap, (bound(m, b), m, b))
    return True


def _up(x):
    """In thousandths, rounded up; a hair of binary noise is no thousandth."""
    return math.ceil(round(x * 1000, 6))


def _least(start, good):
    """The least amount in thousandths of a millimetre from `start` on that is good; None when none is found."""
    k = max(_up(start), 1)
    if k / 1000.0 > LIMIT_MM:
        return None
    if good(k / 1000.0):
        return k / 1000.0
    step = 1
    while not good((k + step) / 1000.0):
        step *= 2
        if (k + step) / 1000.0 > LIMIT_MM:
            return None
    low, high = k + step // 2, k + step
    while high - low > 1:
        mid = (low + high) // 2
        low, high = (low, mid) if good(mid / 1000.0) else (mid, high)
    return high / 1000.0


def amount(needed, need, band, rows=None, lo=None, hi=None, share=1.0):
    """The least amount in thousandths of a millimetre that passes: `needed`: what the face has to move to reach the requirement itself; `share`: how much of
    the way that it moves counts for the distance (1 when it moves along the gap). None when none is found."""
    def good(t):
        distance = need + (t - needed) * share
        return distance >= need + band + KERNEL and (not rows or passes(distance - KERNEL, rows, need, band, lo, hi))
    return _least(needed + (band + KERNEL) / share, good)


# ---- from the record of a pair to the amount, what it is made of, and one sentence
_SURFACE = re.compile(r"^move the (.+?) surface near \([^)]*\) at least \d+\.\d+ mm toward ((?:[+-][XYZ])+|\([^)]*\)) \(away from (.+?)\), or ")
_TOWARD = re.compile(r" (?:toward|face toward) ((?:[+-][XYZ])+|\([^)]*\))")
_BOTH = re.compile(r" on both ([XYZ]) sides ")
_NEAR = re.compile(r"near (?:XYZ )?\((-?\d+(?:\.\d+)?), (-?\d+(?:\.\d+)?), (-?\d+(?:\.\d+)?)\)")
_READ = (TypeError, ValueError, KeyError, IndexError, AttributeError, OverflowError, ZeroDivisionError)      # a file can hold anything: then it is not known
AXES = ("x_mm", "y_mm", "z_mm")


def _leaf(name):
    return str(name).split(":", 1)[-1].rsplit("/", 1)[-1]


def _finite(*x):
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in x)


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _d(x):
    return x if isinstance(x, dict) else {}


def _rows(x):
    return [v for v in x if isinstance(v, dict)] if isinstance(x, list) else []


def _point(x):
    return isinstance(x, (list, tuple)) and len(x) == 3 and _finite(*x)


def _gap(a, b):
    """From the closest point a to the closest point b: (the unit vector, how far it can be off, an axis when it is one as far as the record tells) or None."""
    if not (_point(a) and _point(b)):
        return None
    v = [y - x for x, y in zip(a, b)]
    n = math.sqrt(_dot(v, v))
    if n <= 1e-9:
        return None
    k = max(range(3), key=lambda i: abs(v[i]))
    axis = "+-"[v[k] < 0] + "XYZ"[k] if all(abs(x) <= 1.01e-4 for i, x in enumerate(v) if i != k) else None
    unit = [(1.0 if v[k] > 0 else -1.0) if i == k else 0.0 for i in range(3)] if axis else [x / n for x in v]
    return unit, min(POINT / n, 1.0), axis


def _said(vector, axis):
    return axis or f"({', '.join(f'{x:.3f}' for x in vector)})"


def _share(vector, axis, off):
    """How much of the way along the printed direction makes room at least: the direction has three decimals, and the one it is made of can be off."""
    along = 1.0 if axis else min(_dot([round(x, 3) for x in vector], vector), 1.0)
    return along * math.sqrt(max(1.0 - off * off, 0.0)) - (0.0 if axis else off * 1e-3)


def _range(case, tolerances, way=None):
    """What the declared tolerances do to a pair: {"centre": the middle of the relative shifts of the part that moves, "radius": how far they reach around it, "off": what the profiles take,
    "ends": how much longer a straight way gets at its two ends} or None when the record does not say it, or when something turns. The proof (tolerance.py) takes the pair at the middle and takes
    the radius off; along an axis of the way it lengthens the way instead."""
    if not tolerances:
        return {"centre": [0.0] * 3, "radius": 0.0, "off": 0.0, "ends": (0.0, 0.0), "least": [0.0] * 3, "most": [0.0] * 3}
    some, off = _d(_d(case).get("relative_range_mm")), _d(case).get("profile_sum_mm")
    if not all(isinstance(some.get(k), (list, tuple)) and len(some[k]) == 2 and _finite(*some[k]) for k in AXES) or not _finite(off) or "angular_radius_mm" in case or "angle_range_deg" in case:
        return None
    lo, hi = [min(some[k]) for k in AXES], [max(some[k]) for k in AXES]
    centre, half, ends = [(a + b) / 2 for a, b in zip(lo, hi)], [(b - a) / 2 for a, b in zip(lo, hi)], (0.0, 0.0)
    if way is not None:
        k = next((i for i in range(3) if abs(way[i]) > 1 - 1e-9), None)
        if k is not None:
            ends = (min(way[k] * lo[k], way[k] * hi[k], 0.0), max(way[k] * lo[k], way[k] * hi[k], 0.0))
            centre[k] = half[k] = 0.0
    return {"centre": centre, "radius": math.sqrt(_dot(half, half)), "off": max(off, 0.0), "ends": ends, "least": lo, "most": hi}


def _entry(part, other, direction, vector, mm, contains, only_if, each=False, end=False, moving=True, play=0.0):
    c = {"overlap_mm": None, "missing_mm": None, "required_mm": None, "band_mm": None, "tilt_mm": None, "tolerance_mm": play or None, "proof_mm": None, **contains}
    c["proof_mm"] = max(round(mm - sum(v for v in c.values() if v is not None), 6), 0.0)
    # in thousandths, so that the numbers of the sentence add up: what rounding leaves over goes to the last one
    # (the band is a word of the checker: in the sentence it is part of what the proof takes; `contains` keeps the two apart)
    shown = {k: round(v * 1000) for k, v in c.items() if v is not None and k not in ("proof_mm", "band_mm")}
    shown["proof_mm"] = round(mm * 1000) - sum(shown.values())
    if shown["proof_mm"] < 0:
        most = max(shown, key=shown.get)
        shown[most], shown["proof_mm"] = shown[most] + shown["proof_mm"], 0
    why = [f"{shown[k] / 1000:.3f} mm {what}" for k, what in (
        ("overlap_mm", "into the path"), ("missing_mm", "missing"), ("required_mm", "required"), ("tilt_mm", "because the faces are tilted"), ("tolerance_mm", "for the tolerances"),
        ("proof_mm", "so that it can be proven" + (" between the measured positions" if moving else ""))) if shown.get(k)]
    only_if = (f"{only_if}, and " if only_if else "") + f"no other face of {part} is too close to {other} as well"
    say = (f"{'each face' if each else 'the face'} of {part} has to give way by at least {mm:.3f} mm toward {direction} for a PASS: " + ", ".join(why) +
           f". This is enough if {only_if}. Or {other} is made smaller there by the same {mm:.3f} mm" + (", or the motion ends earlier" if end else ""))
    return {"amount_mm": mm, "contains": c, "only_if": only_if, "direction": direction, "direction_vector": vector, "text": say[0].upper() + say[1:]}


NOT_KNOWN = " (no amount and no direction is given for this one: check again after a change)"


def _unit(way):
    n = math.sqrt(_dot(way, way)) if _point(way) else 0.0
    return [x / n for x in way] if n > 1e-9 else None


def _free(vector, off, way, rows, lo, hi):
    """Does a move along `vector` make room everywhere on the way? A plane at right angles to it stands between the two at the closest position. Where the way runs along that plane, it stands between
    them on all of it. Where the way leads through it, the plane is no help on one side of the closest position: so that has to be the last one of the way, or the first (a part that moves away
    from another one; review before publication, 12). Else a face that is moved there is only met later, or needs more than the gap that is missing (review of rc4, W3)."""
    along, least = _dot(vector, way), min(r[1] for r in rows)
    if abs(along) <= off + 1e-6:
        return True
    (s, d) = rows[-1] if along > 0 else rows[0]
    return d <= least + 1e-6 and abs(s - (hi if along > 0 else lo)) <= 1e-6


def _boxes(pair, axis, sign, way, lo, hi):
    """How deep the two are in each other along an axis, by the boxes around them on all of the way; None when the record has no boxes."""
    m, o = pair.get("bbox_moving"), pair.get("bbox_obstacle")
    if not all(isinstance(b, (list, tuple)) and len(b) == 6 and _finite(*b) for b in (m, o)):
        return None
    shift = [way[axis] * s for s in (lo, hi)]
    return max(m[axis + 3] + max(shift) - o[axis], 0.0) if sign > 0 else max(o[axis + 3] - m[axis] - min(shift), 0.0)


def _motion(pair):
    return sorted((r[0], r[1]) for r in pair.get("profile") or [] if isinstance(r, (list, tuple)) and len(r) == 2 and _finite(*r))


def of_motion(pair, band, lo, hi, way=None, tol=None, search=(MAX_EVALS, S_RESOLUTION, MARGIN)):
    """The amount for one pair of a straight motion (a row of `result.pairs`): None when the record does not hold what this takes. `way`: its direction. `tol`: `_range` of its tolerances.
    `search`: what the search of this check may do."""
    dim, need, way = _d(pair.get("dimension")), pair.get("requirement_mm"), _unit(way)
    rows, tol = _motion(pair), tol or _range(None, False)
    if not rows or not way or not search or not _finite(need, band, lo, hi, dim.get("change_mm")) or pair.get("status") != "FAIL" or pair.get("allowed_contact"):
        return None
    least, part, other = min(r[1] for r in rows), _leaf(pair.get("obstacle")), _leaf(pair.get("moving"))
    if least > 1e-6:                                                         # a gap: how the two faces look at each other is told by its two points
        near = _d(pair.get("closest"))
        v = _gap(near.get("point_on_moving"), near.get("point_on_obstacle"))
        if not v or not _finite(near.get("distance_mm")) or abs(near["distance_mm"] - least) > 1e-5 or not _free(v[0], v[1], way, rows, lo, hi):
            return None
        vector, off, axis = v
        gap, made_of, room = least, {"missing_mm": round(need - least, 6)}, _share(vector, axis, off)
    else:                                                                    # an overlap is told by its size across the motion: it is all of it where the boxes around the parts say the same
        axis, inside = dim.get("direction"), dim.get("overlap_mm") or 0.0
        if not isinstance(axis, str) or not re.fullmatch("[+-][XYZ]", axis) or not _finite(inside) or _BOTH.search(str(dim.get("text"))):
            return None
        k, sign = "XYZ".index(axis[1]), 1.0 if axis[0] == "+" else -1.0
        deep = _boxes(pair, k, sign, way, lo, hi)
        if deep is None or abs(deep - max(inside, 0.0)) > 2e-3:
            return None
        vector, off, gap, room = [sign if i == k else 0.0 for i in range(3)], 0.0, -deep - 1e-4, 1.0
        made_of = {"overlap_mm": round(deep, 6) or None, "required_mm": need}
    if room < 0.9:
        return None
    c, lost = tol["centre"], 0.0
    lost = _dot(c, vector) + max(_dot(vector, way) * tol["ends"][0], _dot(vector, way) * tol["ends"][1])      # how much nearer the part stands along the move at the middle of the tolerances
    size, more = math.sqrt(_dot(c, c)), tol["radius"] + tol["off"]
    loose = bool(more or size or tol["ends"] != (0.0, 0.0))

    def good(t):
        drawn = gap + t * room
        if drawn < need + band + KERNEL or not passes(drawn - KERNEL, rows, need, band, lo, hi, search, t * room, 0.0, max(-gap, 0.0), off):
            return False
        # with tolerances the search may run over a part of the way alone, with other first positions: it is given half of the positions here
        return not loose or drawn - lost >= need + more + band + KERNEL and passes(drawn - lost - KERNEL, rows, need + more, band, lo + tol["ends"][0], hi + tol["ends"][1],
                                                                               (search[0] // 2, *search[1:]), t * room, size, max(lost - gap, 0.0), off)
    takes = max(lost + more, 0.0)
    mm = _least((need + takes + band + KERNEL - gap) / room, good)
    if mm is None:
        return None
    return _entry(part, other, _said(vector, axis), vector, mm, {**made_of, "band_mm": band}, None, play=round(takes, 6),
                  end=EARLIER in str(dim.get("text")) and lies(pair, lo, hi) == "end")


def at_rest(item, band, tol=None):
    """The same for one item of a check at rest (`items` of a clearance)."""
    m, d, need, w, tol = _SURFACE.match(str(item.get("correction"))), item.get("value_mm"), item.get("requirement_mm"), _d(item.get("where")), tol or _range(None, False)
    v = _gap(w.get("mover_xyz_mm"), w.get("xyz_mm"))
    if not m or not v or item.get("status") != "FAIL" or not _finite(d, need, band) or d <= 0:
        return None
    vector, off, axis = v
    room, takes = _share(vector, axis, off), max(_dot(tol["centre"], vector) + tol["radius"] + tol["off"], 0.0)
    mm = _least((need + takes + band + KERNEL - d) / room, lambda t: True) if room >= 0.9 else None
    return mm and _entry(m[1], m[3], _said(vector, axis), vector, mm, {"missing_mm": round(need - d, 6), "band_mm": band}, None, moving=False, play=round(takes, 6))


def _apart(tol):
    """How much more than the requirement and the band two parts have to stand apart as drawn, whatever way they lie: what the tolerances can take of any gap."""
    return math.sqrt(_dot(tol["centre"], tol["centre"])) + tol["radius"] + tol["off"]


def search_of(res, rule=False):
    """(positions, shortest stretch, reach) of the search of this check, or None when they are not known: a project cannot change them, a single rule can."""
    st = _d(res.get("settings"))
    if not st:
        return None if rule else (MAX_EVALS, S_RESOLUTION, MARGIN)
    some = st.get("max_evals"), st.get("s_resolution"), st.get("margin")
    return some if _finite(*some) and st.get("uniform_step") is None else None


def _tolerances(q):
    """(do tolerances decide this check, {key of a pair: its row in their record})."""
    tol = _d(q.get("tolerance"))
    return bool(tol) and tol.get("verdict") not in (None, "NOT_RUN", "none"), {t.get("key"): t for t in _rows(tol.get("items")) if isinstance(t.get("key"), str)}


ALONE = " (this reaches the minimum alone; a PASS takes more, and how much is not known here)"
DRAWN = " (this reaches the minimum as drawn alone; the tolerances and a PASS take more, and how much is not known here)"
DEEPER = " (in this case the parts touch or overlap, and the record does not say which: the depth of an overlap comes on top of this amount)"
EARLIER = ", or end the stroke earlier"                                 # mating.py says this of every gap along the way that is too small
OPENING = re.compile(r"(?P<head>\S.* runs into (?P<part>.+?) across its whole section .*?): the opening is missing, too small in both directions, or misplaced")
OPENS = ("usb_mating", "insertion")                                     # the checks that are about an opening: a plug, a part that is put into one


def _place(part, other, gap, at):
    """In the place of an advice that is not certain: where it is, and that the rest is not known."""
    near = "touches or overlaps" if gap is not None and gap <= 1e-4 else f"comes within {math.ceil(round(gap * 1000, 6)) / 1000:.3f} mm of" if gap is not None else "is too close to"
    return f"{part} {near} {other}" + (f" near ({', '.join(f'{x:.2f}' for x in at)})" if _point(at) else "") + NOT_KNOWN


def _spot(text, *points):
    m = _NEAR.search(str(text))
    return next((p for p in points if _point(p)), [float(x) for x in m.groups()] if m else None)


def _honest(text, v):
    """Is the direction that a sentence of the checker names the one of the gap? It writes "+X" for everything within 17 degrees of it. (No direction in it: nothing to be wrong.)"""
    m = _TOWARD.search(str(text))
    if not m:
        return True
    return v is not None and v[2] == m[1] and v[1] < 0.05


def _finals(q, kind=None, rule=False, opening=None):
    """[{"at": ("items", k) or ("cases", k) or ("worst",), "key", "said": the checker's sentence, "text": the one that a user reads, "entry"}] of one check, each by its own record. `opening`: the kind of
    a step, whose requirement calls every straight motion an insertion."""
    res, kind = _d(q.get("result")), q.get("kind") if kind is None else kind
    band, out = _d(res.get("requirement")).get("band_mm"), []
    motion = _d(res.get("motion"))
    ends, way, search = motion.get("travel_mm"), _unit(motion.get("direction")), search_of(res, rule)
    moves = isinstance(ends, (list, tuple)) and len(ends) == 2 and _finite(*ends) and "direction" in motion
    pairs = _rows(res.get("pairs"))
    loose, cases = _tolerances(q)
    items = _rows(q.get("items"))
    twice = {n for n in (_leaf(x) for x in {s for it in items for s in (it.get("parts") if isinstance(it.get("parts"), list) else []) if isinstance(s, str)}) if n}
    solids = [_leaf(s) for s in {s for it in items for s in (it.get("parts") if isinstance(it.get("parts"), list) else []) if isinstance(s, str)}]
    twice = {n for n in twice if solids.count(n) > 1}

    def named(text, it):
        """Two solids of one name, from two files: each with its input."""
        for s in it.get("parts") if isinstance(it.get("parts"), list) and twice else []:
            if isinstance(s, str) and s[:1] == "@" and _leaf(s) in twice:
                text = re.sub(rf"(?<![\w:@/]){re.escape(_leaf(s))}(?![\w/])", lambda _m, s=s: s, text)
        return text

    def pair_of(it):
        if rule:
            return it["row"]
        mine = [p for p in pairs if _d(p.get("dimension")).get("text") == it["correction"]]
        if len(mine) > 1:
            mine = [p for p in mine if _overlaps().same_pair((p.get("moving"), p.get("obstacle")), it.get("parts"))]
        return mine[0] if len(mine) == 1 else None

    def of_item(it):
        said, status = it["correction"], it.get("status")
        tol = _range(cases.get(it.get("key")), loose, way if moves else None)
        if kind == "pcb_mounting":
            return said, None
        if moves:
            p = pair_of(it)
            e = of_motion(p, band, *ends, way, tol, search) if p and tol and _finite(band) else None
            if e:
                return e["text"], e
            now = fitted(said, opening or kind, p, *ends)
            if not p or p.get("status") != "FAIL" or p.get("allowed_contact"):
                return with_limits(now, kind, loose), None
            near, rows = _d(p.get("closest")), _motion(p)
            gap = near.get("distance_mm") if _finite(near.get("distance_mm")) else min((r[1] for r in rows), default=None)
            v = _gap(near.get("point_on_moving"), near.get("point_on_obstacle"))
            if gap is not None and gap > 1e-4:
                fine = way and v and _honest(said, v) and (_free(v[0], v[1], way, rows, *ends) if rows else abs(_dot(v[0], way)) <= v[1] + 1e-6)
            else:                                                            # (nothing is known of the direction but the axis that the checker measured the overlap on)
                m = str(_d(p.get("dimension")).get("direction"))
                fine = way and (not re.fullmatch("[+-][XYZ]", m) or abs(way["XYZ".index(m[1])]) < 1e-6)
            return (with_limits(now, kind, loose) if fine else _place(_leaf(p.get("obstacle")), _leaf(p.get("moving")), gap, _spot(None, near.get("point_on_obstacle"), _d(p.get("dimension")).get("xyz_mm")))), None
        if kind != "clearance":
            return with_limits(fitted(said, opening or kind), kind, loose), None
        over = _overlaps()
        if over.told(said, None) != said:                                    # "A and B overlap" of a distance of 0
            now = over.told(said, over.of(res, it.get("parts"), it.get("value_mm")), band if tol else None, _apart(tol) if tol else 0.0)
            return with_limits(now, kind, loose), None
        e = at_rest(it, band, tol) if tol and _finite(band) else None
        if e:
            return e["text"], e
        w = _d(it.get("where"))
        if status == "FAIL" and _SURFACE.match(said) and not _honest(said, _gap(w.get("mover_xyz_mm"), w.get("xyz_mm"))):
            m = _SURFACE.match(said)
            return _place(m[1], m[3], it.get("value_mm") if _finite(it.get("value_mm")) else None, _spot(said, w.get("xyz_mm"))), None
        return with_limits(said, kind, loose), None

    def of_case(x, key):
        said, it = x["correction"], next((i for i in items if i.get("key") == key), {})
        if kind == "pcb_mounting":
            return said
        parts = [_leaf(s) for s in it.get("parts") or [] if isinstance(s, str)] if isinstance(it.get("parts"), list) else []
        low, need, w = next((x[k] for k in ("margin_mm", "worst_margin_mm") if _finite(x.get(k))), None), it.get("requirement_mm"), _d(x.get("where"))
        gap = low + need if low is not None and _finite(need) else None
        zero = gap is not None and gap <= 1e-9
        v = _gap(w.get("mover_xyz_mm"), w.get("xyz_mm"))
        if v is None and zero:                                               # at a distance of 0 there is no direction: the checker takes it from the closest case with a gap, as drawn this one is
            w0 = _d(it.get("where"))
            v = _gap(w0.get("mover_xyz_mm"), w0.get("xyz_mm")) if _finite(it.get("value_mm")) and it["value_mm"] > 1e-4 else None
        if _TOWARD.search(said) and (not _honest(said, v) or moves and v and not (way and abs(_dot(v[0], way)) <= v[1] + 1e-6)):
            m = re.match(r"^move the (.+?) surface near ", said)
            part = m[1] if m else parts[-1] if parts else "the part"
            return _place(part, next((p for p in parts if p != part), "the other part"), gap, _spot(said))
        return said + DEEPER if zero else with_limits(said, kind)

    def add(at, x, key, made):
        try:
            text, e = made()
        except _READ:
            text, e = with_limits(x["correction"], kind), None
        try:                                                                 # (what the checker's sentence says beside the amount has to be true of this pair as well)
            fit = fitted(x["correction"], opening or kind, pair_of(x) if moves and at[0] == "items" else None, *(ends if moves else ()))
        except _READ:
            fit = fitted(x["correction"], opening or kind)
        out.append({"at": at, "key": key, "said": x["correction"], "fit": fit, "text": named(text, next((i for i in items if i.get("key") == key), {})), "entry": e})
        if e and out[-1]["text"] != e["text"]:
            e["text"] = out[-1]["text"]
    for k, it in enumerate(q.get("items") if isinstance(q.get("items"), list) else []):
        if isinstance(it, dict) and isinstance(it.get("correction"), str):
            add(("items", k), it, it.get("key"), lambda it=it: of_item(it))
    tol = _d(q.get("tolerance"))
    for k, x in enumerate(tol.get("items") if isinstance(tol.get("items"), list) else []):
        if isinstance(x, dict) and isinstance(x.get("correction"), str):
            add(("cases", k), x, x.get("key"), lambda x=x: (of_case(x, x.get("key")), None))
    x = tol.get("worst_evaluated")
    if isinstance(x, dict) and isinstance(x.get("correction"), str):
        add(("worst",), x, x.get("item"), lambda: (of_case(x, x.get("item")), None))
    return out


def _one(some, first=None):
    """What stands for one sentence of the checker in a text that does not say which pair it is about: `first`, the pair that decides, or the one that holds for all of them: the largest amount
    where every one of them has one, and else what names none."""
    texts = {x["text"] for x in some}
    if len(texts) == 1:
        return texts.pop()
    mine = {x["text"] for x in some if first is not None and x["key"] == first}
    if len(mine) == 1:
        return mine.pop()
    if all(x["entry"] for x in some):
        return max(some, key=lambda x: x["entry"]["amount_mm"])["text"]
    said, gaps = some[0]["said"], [float(m[1]) for x in some for m in [re.search(r"a gap of at least (\d+\.\d+) mm", x["text"])] if m]
    if gaps and len(gaps) == len(some):                                      # two parts at a distance of 0, in checks that ask for different gaps
        return _overlaps().told(said, None, 0.0, gap=max(gaps))
    m = re.match(r"^(?:move the )?(.+?) (?:surface near|and|comes within|touches|reaches) ", said)
    return f"{m[1] if m else 'this place'}: what helps depends on the check; each one says its own" + NOT_KNOWN


def _by_sentence(finals, first=None):
    out = {}
    for x in finals:
        out.setdefault(x["said"], []).append(x)
    return {k: _one(v, first) for k, v in out.items()}


def fixes(q, kind=None, opening=None):
    """{a sentence of the checker: the one that a user reads} for the texts of one check, or step."""
    now = _by_sentence(_finals(q, kind, opening=opening), _d(q.get("margin")).get("item"))
    for p in _rows(_d(q.get("result")).get("pairs")):                         # (the record of its pairs says it too)
        said = _d(p.get("dimension")).get("text")
        if isinstance(said, str) and said not in now:
            now[said] = with_limits(fitted(said, opening or q.get("kind"), p, *_ends(q.get("result"))), q.get("kind"))
    return {a: b for a, b in now.items() if a != b}


def bare(text):
    """Without the words about what the amount reaches, for a place that says them itself."""
    return text.replace(ALONE, "").replace(DRAWN, "")


def shown(final):
    """The checker's own sentence of one pair where it holds, and else the one in its place: for a table, and beside `aside`."""
    e = final["entry"]
    return (final["fit"] if aside(final["said"], e) else e["text"]) if e else bare(final["text"])


def on_page(q, opening=None):
    """The same for the page, which shows the checker's own sentence and says beside it what it reaches: only those that do not hold of their pair."""
    out = {}
    for a, some in ((a, [x for x in _finals(q, opening=opening) if x["said"] == a]) for a in dict.fromkeys(x["said"] for x in _finals(q, opening=opening))):
        if not all(x["entry"] and aside(a, x["entry"]) for x in some):
            out[a] = bare(_one(some, _d(q.get("margin")).get("item")))
        else:                                                                # the end of the way is advised only where it helps each of them
            out[a] = min((x["fit"] for x in some), key=len)
    for a, b in fixes(q, opening=opening).items():
        if a not in {x["said"] for x in _finals(q, opening=opening)}:
            out[a] = bare(b)
    return {a: b for a, b in out.items() if a != b}


def _ends(res):
    ends = _d(_d(res).get("motion")).get("travel_mm")
    return ends if isinstance(ends, (list, tuple)) and len(ends) == 2 else (None, None)


def of_requirement(req):
    """{key of an item: its entry} for one requirement of a project result, or the requirement of an operation."""
    return {x["key"]: x["entry"] for x in _finals(req) if x["entry"]}


def as_check(res):
    """The result of a single rule (`motioncheck check`) as one check of a project: its pairs are its items."""
    return {"result": res, "kind": None, "items": [{"key": f"{p.get('moving')} | {p.get('obstacle')}", "parts": [p.get("moving"), p.get("obstacle")], "status": p.get("status"),
                                                    "correction": _d(p.get("dimension")).get("text"), "requirement_mm": p.get("requirement_mm"), "row": p} for p in _rows(_d(res).get("pairs"))]}


def of_rule(res):
    """{"moving | obstacle": its entry} for the result of a single rule."""
    return {x["key"]: x["entry"] for x in _finals(as_check(res), rule=True) if x["entry"]}


def of_cases(q):
    """{(the key of the pair, or None for the worst one): the sentence for its tolerance case}."""
    return {x["key"] if x["at"][0] == "cases" else None: x["text"] for x in _finals(q) if x["at"][0] != "items"}


def aside(said, entry):
    """What stands between the checker's own sentence and the amount that is enough; None when the checker's names another direction, and does not reach even the minimum: then it is not shown."""
    m = _TOWARD.search(str(said))
    if m and m[1] != entry["direction"]:
        return None
    return "This reaches the minimum as drawn alone." if entry["contains"].get("tolerance_mm") else "This reaches the minimum alone."


def lies(pair, lo, hi):
    """Where on the way lo .. hi a pair is too close: "start", "end", "whole", "middle" (or in several places), or None when the record does not say."""
    runs = [(r["s_from"], r["s_to"]) for r in (pair.get("violations") if isinstance(pair.get("violations"), list) else []) if isinstance(r, dict) and _finite(r.get("s_from"), r.get("s_to"))]
    if not runs or not _finite(lo, hi):
        return None
    first, last = min(min(r) for r in runs) <= min(lo, hi) + 1e-3, max(max(r) for r in runs) >= max(lo, hi) - 1e-3
    return "middle" if len(runs) > 1 else "whole" if first and last else "start" if first else "end" if last else "middle"


def fitted(said, kind=None, pair=None, lo=None, hi=None):
    """A sentence of the checker without what is not true here. To end the motion earlier helps where the parts are too close at its end, and nowhere else (set C, 17); and an opening is
    spoken of only in a check that is about one: elsewhere the other part stands in the way."""
    if EARLIER in said and (pair is None or lies(pair, lo, hi) != "end"):
        said = said.replace(EARLIER, "")
    return OPENING.sub(lambda m: f"{m['head']}: {m['part']} stands in the way", said) if kind is not None and kind not in OPENS else said


def replaced(x, fixes):
    """The same for every text in a record."""
    if isinstance(x, str):
        return _swap(x, fixes)
    if isinstance(x, list):
        return [replaced(v, fixes) for v in x]
    return {k: replaced(v, fixes) for k, v in x.items()} if isinstance(x, dict) else x


def _swap(text, fixes):
    """In one pass: one sentence can begin like another."""
    return re.sub("|".join(re.escape(c) for c in sorted(fixes, key=len, reverse=True)), lambda m: fixes[m[0]], text) if fixes else text


def with_limits(said, kind=None, loose=False):
    """A sentence of the checker for which the amount that is enough is not known. (The advice for board holes counts the band: holes/advice.py, tolerance.py.)"""
    done = kind == "pcb_mounting" or any(x in said for x in (ALONE, DRAWN, DEEPER, NOT_KNOWN, " for a PASS", "across its whole section")) or not re.search(r"\d mm", said)
    return said if done else said + (DRAWN if loose else ALONE)


_modules = {}


def _overlaps():
    """overlaps.py, which stands beside this file; the server reads both by their text."""
    if "overlaps" not in _modules:
        import os
        import types
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "overlaps.py")
        module = types.ModuleType("motioncheck_overlaps")
        with open(path, encoding="utf-8") as fh:
            exec(compile(fh.read(), path, "exec"), module.__dict__)  # noqa: S102 - a file of this package
        _modules["overlaps"] = module
    return _modules["overlaps"]


# ---- a whole result: each check by its own record

def _checks(result):
    """[(a check, the kind of the step it belongs to, the step or None)]"""
    out = [(q, None, None) for q in _rows(_d(result).get("requirements"))]
    return out + [(o["requirement"], o.get("kind"), o) for p in _rows(_d(result).get("procedures")) for o in _rows(p.get("operations")) if isinstance(o.get("requirement"), dict)]


def _lines_of(result):
    """[(k of a line of the project's summary, the check that it was copied from)]: they stand there in the order of the checks."""
    lines, out, k = _d(_d(result).get("summary")).get("lines"), [], 0
    if not isinstance(lines, list):
        return out
    for q in _rows(result.get("requirements")):
        mine = [str(x).strip() for x in (_d(q.get("summary")).get("lines") if isinstance(_d(q.get("summary")).get("lines"), list) else [])]
        start = next((i for i in range(k, len(lines) - len(mine) + 1) if mine and [str(x).strip() for x in lines[i:i + len(mine)]] == mine), None)
        if start is not None:
            out += [(i, q) for i in range(start, start + len(mine))]
            k = start + len(mine)
    return out


def all_of(result):
    """What stands for a sentence of the checker in a text that does not say of which check it is."""
    if not _checks(result):
        q = as_check(_d(result))
        some = _finals(q, rule=True)
        return {a: b for a, b in _by_sentence(some).items() if a != b}
    return {a: b for a, b in _by_sentence([x for q, op, _o in _checks(result) for x in _finals(q, opening=op)]).items() if a != b}


def told(text, result):
    """`text`, printed from this result, with every correction in it as an amount that is enough, or with the words that it is not (where a user reads it, a bare
    amount is advice, and to follow it gave no PASS)."""
    return of_the_pair(_swap(text, all_of(result)), result)


def of_the_pair(text, result):
    """The checker writes "proven >= x mm everywhere" with the bound of the closest pair at the measured positions. Of several, another one can come closer between them: x is that pair's alone."""
    others = _rows(_d(result).get("pairs"))
    return text.replace(" mm everywhere after ", " mm for this pair, everywhere on the way, after ") if isinstance(text, str) and len(others) != 1 else text


def summary_lines(result, fixes=fixes):
    """The lines of the summary of a project, each with the sentence of its own check."""
    lines = _d(_d(result).get("summary")).get("lines")
    if not isinstance(lines, list):
        return []
    mine, every = {k: q for k, q in _lines_of(result)}, None
    out = []
    for k, x in enumerate(lines):
        if isinstance(x, str) and "change: " in x:
            if k in mine:
                x = _swap(x, fixes(mine[k]))
            else:
                every = all_of(result) if every is None else every
                x = _swap(x, every)
        out.append(x)
    return out


class Marked:
    """A copy of a result with a mark in the place of every sentence of the checker that asks for a change. A text that is made from it can be worked on, and `text` then puts in what stands for each: the
    sentence of that check and that pair, and never that of another one which reads the same."""

    def __init__(self, result):
        self.result, self.marks = copy.deepcopy(result), {}
        lines = _lines_of(self.result)
        for q, op, _o in _checks(self.result):
            finals = _finals(q, opening=op)
            every = _by_sentence(finals, _d(q.get("margin")).get("item"))
            own = {a: self.mark(b) for a, b in every.items()}
            for x in finals:
                it = q["items"][x["at"][1]] if x["at"][0] == "items" else q["tolerance"]["items"][x["at"][1]] if x["at"][0] == "cases" else q["tolerance"]["worst_evaluated"]
                it["correction"] = self.mark(x["text"])
            if isinstance(_d(q.get("summary")).get("lines"), list):
                q["summary"]["lines"] = replaced(q["summary"]["lines"], own)
            for k in [k for k, x in lines if x is q]:
                self.result["summary"]["lines"][k] = replaced(self.result["summary"]["lines"][k], own)

    def mark(self, text):
        m = f"\u2063{len(self.marks)}\u2063"
        self.marks[m] = text
        return m

    def text(self, said):
        return re.sub("\u2063\\d+\u2063", lambda m: self.marks.get(m[0], ""), said)


def tell(result):
    """In place, in every text of a result: two parts that touch are not called an overlap, in the file of the bare command line and on its page no more than in the terminal (external review of rc6,
    B). An overlap is said only where the run recorded a common volume or a containment (overlaps.py). A sentence that is corrected already is not found again. Each check by its own record; a line that
    stands for several says what is true for all of them."""
    if not isinstance(result, dict):
        return result

    def zeros(q):
        return [{**x, "text": bare(x["text"])} for x in _finals(q) if x["at"][0] == "items" and _overlaps().told(x["said"], None) != x["said"]]

    def walk(x, now):
        for k, v in list(x.items() if isinstance(x, dict) else enumerate(x)):
            if isinstance(v, str) and not (isinstance(x, dict) and (str(k).startswith("checker_") or k in ("basis", "name", "file"))):
                x[k] = _swap(v, now)
            elif isinstance(v, (dict, list)) and k not in ("definition", "semantic", "witnesses", "witness"):
                walk(v, now)
    each, lines = [(q, zeros(q)) for q, _op, _o in _checks(result)], _lines_of(result)
    every = {a: b for a, b in _by_sentence([x for _q, some in each for x in some]).items() if a != b}
    for q, some in each:
        if some:
            now = {a: b for a, b in _by_sentence(some, _d(q.get("margin")).get("item")).items() if a != b}
            for x in some:
                q["items"][x["at"][1]]["correction"] = x["text"]
            for k in [k for k, x in lines if x is q]:
                result["summary"]["lines"][k] = replaced(result["summary"]["lines"][k], now)
            walk(q, now)
    if every:
        kept = [(q, dict(q)) for q, _some in each]
        for q, _was in kept:
            q.clear()
        walk(result, every)
        for q, was in kept:
            q.update(was)
    return result
