"""How far a face has to give way so that a check passes (Phase 19, second look of the critic, B).

The checker's own correction reaches the minimum: overlap plus requirement, or what is missing of it. A PASS takes more. At rest the distance has to be the
requirement plus the band. Along a motion every stretch between two measured positions has to be proven to keep that, and the proof takes off half
of the way between them (engine.PairSearch._lb). The search halves a stretch until that is little enough, and stops at MAX_EVALS positions
for a pair: a part that slides 8 mm past another at the same distance is measured every 0.05 mm at best, and needs 0.025 mm more. So the
amount depends on the motion. It is worked out by the engine's own rule on the distances that the result holds, moved by the amount.

This is about the one pair, and about a face that moves as a whole. A result holds the closest place of a pair and no second one: a card in a slot, 0.1 mm from each of its two
rails, does not pass when one rail is moved (examples/quickstart). So every sentence says that it is enough only if no other face of the same part is too close as well. Everything here is arithmetic on a result: no geometry is loaded, and the Workbench's
server reads the same file (server/evidence.py), so that the page, the report and the text of the command line name one number."""
from __future__ import annotations

import bisect
import heapq
import math
import re

MAX_EVALS, S_RESOLUTION, BOUNDARY, MARGIN = 300, 1e-3, 0.002, 1.0            # engine.Settings; a project file cannot change them
KERNEL = 2e-6                                                                 # what a distance of the kernel and six decimals can hide
LIMIT_MM = 50.0                                                               # no amount above this is looked for


def passes(least, rows, need, band, lo, hi):
    """Would the engine's search prove this pair clear? `least`: the smallest distance once the face has moved; `rows`: [(position, distance)] before, 0 where
    the parts overlapped. What the smallest distance gains, `shift`, the pair gains sideways everywhere: elsewhere it is no nearer than
    hypot(distance before, shift), as long as the face moves away from the part and not toward it."""
    shift = max(least - min(r[1] for r in rows), 0.0)
    near, cap = need + band, max(need, 0.0) + band + MARGIN
    at, dist = [r[0] for r in rows], [r[1] for r in rows]

    def before(s):
        k = bisect.bisect_left(at, s)
        low = 0.0
        if k < len(at):
            low = max(low, dist[k] - (at[k] - s))
        if k > 0:
            low = max(low, dist[k - 1] - (s - at[k - 1]))
        return low

    def d(s):
        return max(least, math.hypot(before(s), shift))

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
        if b - a <= S_RESOLUTION or len(got) >= MAX_EVALS:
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


def amount(needed, need, band, rows=None, lo=None, hi=None, share=1.0):
    """The least amount in thousandths of a millimetre that passes: `needed`: what the face has to move to reach the requirement itself; `share`: how much of
    the way that it moves counts for the distance (1 when it moves along the gap). None when none is found."""
    def distance(t):
        return need + (t - needed) * share

    def good(k):
        t = k / 1000.0
        return distance(t) >= need + band + KERNEL and (not rows or passes(distance(t) - KERNEL, rows, need, band, lo, hi))
    k = _up(needed + (band + KERNEL) / share)
    if k / 1000.0 > LIMIT_MM:
        return None
    if good(k):
        return k / 1000.0
    step = 1
    while not good(k + step):
        step *= 2
        if (k + step) / 1000.0 > LIMIT_MM:
            return None
    low, high = k + step // 2, k + step
    while high - low > 1:
        mid = (low + high) // 2
        low, high = (low, mid) if good(mid) else (mid, high)
    return high / 1000.0


# ---- from the record of a pair to the amount, what it is made of, and one sentence
_SURFACE = re.compile(r"^move the (.+?) surface near \([^)]*\) at least \d+\.\d+ mm toward ((?:[+-][XYZ])+) \(away from (.+?)\), or ")
_BOTH = re.compile(r" on both ([XYZ]) sides ")


def _leaf(name):
    return str(name).split(":", 1)[-1].rsplit("/", 1)[-1]


def _finite(*x):
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in x)


def _vector(a, b):
    """The unit vector from a to b, or None."""
    if not (isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b) == 3 and _finite(*a, *b)):
        return None
    v = [y - x for x, y in zip(a, b)]
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n > 1e-9 else None


def _entry(part, other, direction, vector, mm, contains, only_if, each=False, end=False, moving=True):
    c = {"overlap_mm": None, "missing_mm": None, "required_mm": None, "band_mm": None, "tilt_mm": None, "proof_mm": None, **contains}
    c["proof_mm"] = max(round(mm - sum(v for v in c.values() if v is not None), 6), 0.0)
    # in thousandths, so that the numbers of the sentence add up: what rounding leaves over goes to the last one
    # (the band is a word of the checker: in the sentence it is part of what the proof takes; `contains` keeps the two apart)
    shown = {k: round(v * 1000) for k, v in c.items() if v is not None and k not in ("proof_mm", "band_mm")}
    shown["proof_mm"] = round(mm * 1000) - sum(shown.values())
    if shown["proof_mm"] < 0:
        most = max(shown, key=shown.get)
        shown[most], shown["proof_mm"] = shown[most] + shown["proof_mm"], 0
    why = [f"{shown[k] / 1000:.3f} mm {what}" for k, what in (
        ("overlap_mm", "into the path"), ("missing_mm", "missing"), ("required_mm", "required"), ("tilt_mm", "because the faces are tilted"),
        ("proof_mm", "so that it can be proven" + (" between the measured positions" if moving else ""))) if shown.get(k)]
    only_if = (f"{only_if}, and " if only_if else "") + f"no other face of {part} is too close to {other} as well"
    how = f" (that is ({', '.join(f'{x:.3f}' for x in vector)}))" if vector and max(map(abs, vector)) < 0.9999995 and len(direction) > 2 else ""
    say = (f"{'each face' if each else 'the face'} of {part} has to give way by at least {mm:.3f} mm toward {direction}{how} for a PASS: " + ", ".join(why) +
           f". This is enough if {only_if}. Or {other} is made smaller there by the same {mm:.3f} mm" + (", or the motion ends earlier" if end else ""))
    return {"amount_mm": mm, "contains": c, "only_if": only_if, "direction": direction, "direction_vector": vector, "text": say[0].upper() + say[1:]}


def of_motion(pair, band, lo, hi):
    """The same for one pair of a straight motion (a row of `result.pairs`): None when the record does not hold what this takes."""
    dim, need = pair.get("dimension") or {}, pair.get("requirement_mm")
    rows = sorted((r[0], r[1]) for r in pair.get("profile") or [] if isinstance(r, (list, tuple)) and len(r) == 2 and _finite(*r))
    if not rows or not _finite(need, band, lo, hi, dim.get("change_mm")) or not dim.get("direction") or pair.get("status") != "FAIL" or pair.get("allowed_contact"):
        return None
    least, inside, axis = min(r[1] for r in rows), dim.get("overlap_mm") or 0.0, dim["direction"][1:]
    both, part, other = _BOTH.search(str(dim.get("text"))), _leaf(pair.get("obstacle")), _leaf(pair.get("moving"))
    if least > 1e-6:                                                         # a gap: how the two faces look at each other is told by its two points
        near = pair.get("closest") or {}
        v = _vector(near.get("point_on_moving"), near.get("point_on_obstacle"))
        share = abs(v["XYZ".index(axis)]) if v and axis in ("X", "Y", "Z") else None
        if not share or share < 0.5:
            return None
        missing = need - least
        mm = amount(missing / share, need, band, rows, lo, hi, share)
        part_of, only_if = {"missing_mm": round(missing, 6), "tilt_mm": round((missing + band) * (1 / share - 1), 6) if share < 0.9999995 else None}, None
    else:                                                                    # the overlap is told by its size across the motion, and not how its face stands
        mm = amount(inside + 5e-5 + need, need, band, rows, lo, hi) if inside > 0 else None
        part_of, only_if = {"overlap_mm": round(inside, 6), "required_mm": need}, f"the face is flat and at right angles to {axis}"
    if mm is None:
        return None
    vector = [0.0, 0.0, 0.0]
    vector["XYZ".index(axis)] = 1.0 if dim["direction"][0] == "+" else -1.0
    return _entry(part, other, f"both {both[1]} sides" if both else dim["direction"], None if both else vector, mm, {**part_of, "band_mm": band}, only_if, each=bool(both),
                  end=EARLIER in str(dim.get("text")) and lies(pair, lo, hi) == "end")


def at_rest(item, band):
    """The same for one item of a check at rest (`items` of a clearance)."""
    m, d, need, w = _SURFACE.match(str(item.get("correction"))), item.get("value_mm"), item.get("requirement_mm"), item.get("where") or {}
    v = _vector(w.get("mover_xyz_mm"), w.get("xyz_mm"))
    if not m or not v or item.get("status") != "FAIL" or not _finite(d, need, band) or d <= 0:
        return None
    mm = amount(need - d, need, band)
    return _entry(m[1], m[3], m[2], v, mm, {"missing_mm": round(need - d, 6), "band_mm": band}, None, moving=False)


def of_requirement(req):
    """{key of an item: its entry} for one requirement of a project result, or the requirement of an operation."""
    res = req.get("result") if isinstance(req.get("result"), dict) else {}
    rule = res.get("requirement") if isinstance(res.get("requirement"), dict) else {}
    band, out = rule.get("band_mm"), {}
    if not _finite(band):
        return out
    way = (res.get("motion") or {}).get("travel_mm") if isinstance(res.get("motion"), dict) else None
    rows = [p for p in res.get("pairs") or [] if isinstance(p, dict)]
    for it in req.get("items") or []:
        if not isinstance(it, dict) or it.get("status") != "FAIL" or not isinstance(it.get("correction"), str):
            continue
        try:
            if isinstance(way, (list, tuple)) and len(way) == 2:
                pair = next((p for p in rows if (p.get("dimension") or {}).get("text") == it["correction"]), None)
                e = of_motion(pair, band, *way) if pair else None
            else:
                e = at_rest(it, band) if req.get("kind") == "clearance" else None
        except (TypeError, ValueError, KeyError, IndexError, AttributeError, OverflowError):      # a file can hold anything: then it is not known
            e = None
        if e:
            out[it.get("key")] = e
    return out


ALONE = " (this reaches the minimum alone; a PASS takes more, and how much is not known here)"


def of_rule(res):
    """{the checker's sentence: its entry} for the result of a single rule (`motioncheck check`)."""
    rule, way, out = res.get("requirement"), res.get("motion"), {}
    way = way.get("travel_mm") if isinstance(way, dict) else None
    band = rule.get("band_mm") if isinstance(rule, dict) else None
    if isinstance(way, (list, tuple)) and len(way) == 2 and _finite(band, *way):
        for p in res.get("pairs") or []:
            try:
                e = of_motion(p, band, *way)
            except (TypeError, ValueError, KeyError, IndexError, AttributeError, OverflowError):
                e = None
            if e and isinstance(p["dimension"].get("text"), str):
                out[p["dimension"]["text"]] = e
    return out


def _corrections(q):
    """The checker's sentences of one requirement that ask for an amount: of its items, and of its tolerance cases."""
    tol = q.get("tolerance") if isinstance(q.get("tolerance"), dict) else {}
    some = [*(q.get("items") or []), *(tol.get("items") or []), tol.get("worst_evaluated")]
    return [x["correction"] for x in some if isinstance(x, dict) and isinstance(x.get("correction"), str)]


DEEPER = " (in this case the parts touch or overlap, and the record does not say which: the depth of an overlap comes on top of this amount)"


def of_cases(q):
    """{the checker's sentence for a tolerance case: with what its amount leaves out}, where the distance in that case is 0. The amount is the required gap then, and reaches the
    minimum only if the parts merely touch."""
    tol, out = q.get("tolerance") if isinstance(q.get("tolerance"), dict) else {}, {}
    if q.get("kind") == "pcb_mounting":
        return out
    needs = {it.get("key"): it.get("requirement_mm") for it in q.get("items") or [] if isinstance(it, dict)}
    for x, key in [(x, "key") for x in tol.get("items") or []] + [(tol.get("worst_evaluated"), "item")]:
        if isinstance(x, dict) and isinstance(x.get("correction"), str):
            low, need = next((x[k] for k in ("margin_mm", "worst_margin_mm") if _finite(x.get(k))), None), needs.get(x.get(key))
            if low is not None and _finite(need) and low + need <= 1e-9:
                out[x["correction"]] = x["correction"] + DEEPER
    return out


EARLIER = ", or end the stroke earlier"                                 # mating.py says this of every gap along the way that is too small
OPENING = re.compile(r"(?P<head>\S.* runs into (?P<part>.+?) across its whole section .*?): the opening is missing, too small in both directions, or misplaced")
OPENS = ("usb_mating", "insertion")                                     # the checks that are about an opening: a plug, a part that is put into one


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


def corrected(result):
    """{a sentence of the checker: the same without what is not true here}, for all of a result: the one source for every surface that repeats its advice."""
    out, some = {}, lambda x, k: [v for v in x.get(k) if isinstance(v, dict)] if isinstance(x, dict) and isinstance(x.get(k), list) else []      # (a file can hold anything)

    def one(res, kind):
        res = res if isinstance(res, dict) else {}
        way = res.get("stroke") if isinstance(res.get("stroke"), dict) else {}
        for p in some(res, "pairs"):
            said = (p.get("dimension") or {}).get("text") if isinstance(p.get("dimension"), dict) else None
            if isinstance(said, str):
                now = fitted(said, kind, p, way.get("start_travel_mm"), way.get("end_travel_mm"))
                if now != said:
                    out[said] = now
    for q in some(result, "requirements"):
        one(q.get("result"), q.get("kind"))
    for p in some(result, "procedures"):
        for o in some(p, "operations"):
            if isinstance(o.get("requirement"), dict):
                one(o["requirement"].get("result"), o.get("kind"))             # (its requirement calls every straight motion an insertion)
    if some(result, "pairs"):
        one(result, None)
    return out


def replaced(x, fixes):
    """The same for every text in a record."""
    if isinstance(x, str):
        for old, new in fixes.items():
            x = x.replace(old, new)
        return x
    if isinstance(x, list):
        return [replaced(v, fixes) for v in x]
    return {k: replaced(v, fixes) for k, v in x.items()} if isinstance(x, dict) else x


def with_limits(said, kind=None):
    """A sentence of the checker for which the amount that is enough is not known. (The advice for board holes counts the band: holes/advice.py, tolerance.py.)"""
    return said if kind == "pcb_mounting" or ALONE in said or "across its whole section" in said or not re.search(r"\d mm", said) else said + ALONE


def _zeros(result):
    """{the checker's sentence "A and B overlap": what its record shows} for pairs whose distance is 0 without an overlap (overlaps.py)."""
    out = {}
    for q in _requirements(result):
        res = q.get("result") if isinstance(q.get("result"), dict) else {}
        rule = res.get("requirement") if isinstance(res.get("requirement"), dict) else {}
        for it in q.get("items") or []:
            if isinstance(it, dict) and isinstance(it.get("correction"), str):
                now = _overlaps().told(it["correction"], _overlaps().of(res, it.get("parts"), it.get("value_mm")), rule.get("band_mm"))
                if now != it["correction"]:
                    out[it["correction"]] = now
    return out


_module = None


def _overlaps():
    """overlaps.py, which stands beside this file; the server reads both by their text."""
    global _module
    if _module is None:
        import os
        import types
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "overlaps.py")
        _module = types.ModuleType("motioncheck_overlaps")
        with open(path, encoding="utf-8") as fh:
            exec(compile(fh.read(), path, "exec"), _module.__dict__)  # noqa: S102 - a file of this package
    return _module


def told(text, result):
    """`text`, printed from this result, with every correction in it as an amount that is enough, or with the words that it is not (where a user reads it, a bare
    amount is advice, and to follow it gave no PASS)."""
    known, bare, fixes = sentences(result), {}, corrected(result)
    for q in _requirements(result):
        bare.update({c: with_limits(fixes.get(c, c), q.get("kind")) for c in _corrections(q) if c not in known})
        bare.update({c: x for c, x in of_cases(q).items() if c not in known})
    if not _requirements(result):
        known = {c: e["text"] for c, e in of_rule(result).items()}
        dims = [p.get("dimension") for p in result.get("pairs") or [] if isinstance(p, dict)] + [(result.get("summary") or {}).get("dimension")]
        bare = {d["text"]: with_limits(fixes.get(d["text"], d["text"])) for d in dims if isinstance(d, dict) and isinstance(d.get("text"), str) and d["text"] not in known}
    more = {**fixes, **bare, **known, **_zeros(result)}
    if not more:
        return text
    return re.sub("|".join(re.escape(c) for c in sorted(more, key=len, reverse=True)), lambda m: more[m[0]], text)      # (in one pass: one sentence can begin like another)


def _requirements(result):
    ops = [o.get("requirement") for p in result.get("procedures") or [] if isinstance(p, dict) for o in p.get("operations") or [] if isinstance(o, dict)]
    return [q for q in [*(result.get("requirements") or []), *ops] if isinstance(q, dict)]


def sentences(result):
    """{the checker's sentence: the one with the amount that is enough} for a whole project result."""
    out = {}
    for q in _requirements(result):
        known = of_requirement(q)
        out.update({it["correction"]: known[it.get("key")]["text"] for it in q.get("items") or [] if isinstance(it, dict) and it.get("key") in known})
    return out
