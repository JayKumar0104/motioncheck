"""Answers of the Phase 17 analytic cases, in exact fractions, from the case table alone (cases17.py). Nothing here
imports or runs mccore, the checker or a CAD kernel.

usage: <any python3> derive17.py            writes answers17.json and ANSWERS17.md beside this file

Geometry. The distance between two axis-aligned boxes of which one is translated by s u is the square root of a sum of
squares of linear functions of s (piecewise), convex in s. All roots are solved exactly; an irrational root is enclosed
between two fractions 1e-40 apart. A solid is a union of boxes, so its distance is the smallest box distance.

Rule (docs/DATA_MODEL.md; contract section M). g = 0.001, U = 0.00001, L = F - b - g, N = F + b + g + U. A reading d has
the uncertainty u(d) = 1e-8 (2e-7 below 1e-6). FAIL needs d + u(d) < L for some reading, or a common volume above 1e-9;
PASS needs a proven bound >= N; everything else is UNDECIDED. With exact geometry, allowing the kernel's own error u:
  FAIL       some station of the stroke has a true distance below L - 2u, or a resolvable overlap (1e-6 deep or more);
  never FAIL no station has a true distance below L and there is no overlap;
  PASS       the true minimum exceeds N by the margin the bound needs (5e-7 for the checker's six decimals, more where
             the minimum is not at an end: pass_margin of the case), and there is no failure;
  UNDECIDED  no failure and a true minimum below N.
`accept` lists more than one decision only where the case table says why (step_mv1).
A case that falls between these classes is an error of the case table (no answer is written).

Static checks also carry the rule on the recorded reading itself (`by_reading`, `equality`): the grader recomputes the
line and the comparison in fractions from the printed reading, so equality and both neighbouring doubles are decided by
arithmetic, not by the engine.
"""
from __future__ import annotations

import json
from fractions import Fraction as Q
from math import isqrt
from pathlib import Path

import cases17 as C

HERE = Path(__file__).resolve().parent
G, U = Q("0.001"), Q("0.00001")
U_FAR, U_NEAR, NEAR = Q("1e-8"), Q("2e-7"), Q("1e-6")
RES = Q("2e-7")               # a reading at or below this is contact within resolution
OUT = Q("4e-7")               # a true distance above this cannot read within the resolution
SURE = Q("1e-7")              # a true distance at or below this always reads within it
CUT = Q("1e-9")
HALF = Q("5e-7")
DIG = 40


def unc(d):
    return U_NEAR if d < NEAR else U_FAR


def root(q):
    """(lo, hi) fractions enclosing sqrt(q), equal when exact."""
    if q <= 0:
        return Q(0), Q(0)
    n, m = isqrt(q.numerator), isqrt(q.denominator)
    if n * n == q.numerator and m * m == q.denominator:
        return Q(n, m), Q(n, m)
    k = 10 ** DIG
    r = isqrt(q.numerator * k * k // q.denominator)
    return Q(r, k), Q(r + 1, k)


def fbox(b):
    return tuple(Q(x) for x in b)


class BoxPair:
    """Squared distance and overlap of box a + s u and box b as exact piecewise functions of s."""

    def __init__(self, a, b, u):
        self.lin = []                          # per axis: the two linear gaps (p - u s, q + u s) as (const, slope)
        self.a, self.b, self.u = a, b, u
        cuts = set()
        for i in range(3):
            g1 = (b[i] - a[i + 3], -u[i])
            g2 = (a[i] - b[i + 3], u[i])
            self.lin.append((g1, g2))
            for c, m in (g1, g2):
                if m:
                    cuts.add(-c / m)
        self.cuts = sorted(cuts)

    def corners(self):
        """Stations at which an overlap length changes slope: equal lower or upper faces along the motion."""
        return [(self.b[k] - self.a[k]) / self.u[k % 3] for k in range(6) if self.u[k % 3]]

    def gap(self, i, s):
        return max(Q(0), *(c + m * s for c, m in self.lin[i]))

    def d2(self, s):
        return sum(self.gap(i, s) ** 2 for i in range(3))

    def pieces(self, s0, s1):
        xs = [s0] + [c for c in self.cuts if s0 < c < s1] + [s1]
        return list(zip(xs, xs[1:])) if s1 > s0 else [(s0, s0)]

    def quad(self, p, q):
        """(A, B, C) with d2 = A s^2 + B s + C on [p, q]."""
        m = (p + q) / 2
        A = B = K = Q(0)
        for i in range(3):
            best = max(((c + k * m), c, k) for c, k in self.lin[i])
            if best[0] > 0:
                _, c, k = best
                A += k * k
                B += 2 * c * k
                K += c * c
        return A, B, K

    def minimum(self, s0, s1):
        """(smallest d2, first station, last station) on [s0, s1] (stations exact rationals)."""
        best = None
        for p, q in self.pieces(s0, s1):
            A, B, K = self.quad(p, q)
            cand = [p, q]
            if A:
                v = -B / (2 * A)
                if p < v < q:
                    cand.append(v)
            for s in cand:
                k = self.d2(s)
                if best is None or k < best[0]:
                    best = [k, s, s]
                elif k == best[0]:
                    best[1], best[2] = min(best[1], s), max(best[2], s)
        return tuple(best)

    def first_below(self, T2, s0, s1, strict=True):
        """Enclosure (lo, hi) of the first station with d2 < T2 (or <= T2), None if there is none. T2 >= 0."""
        def hit(x):
            return x < T2 if strict else x <= T2
        if hit(self.d2(s0)):
            return s0, s0
        for p, q in self.pieces(s0, s1):
            A, B, K = self.quad(p, q)
            v = -B / (2 * A) if A else None
            low = q if v is None or v >= q else p if v <= p else v
            if not hit(self.d2(low)):
                continue
            # d2 decreases on [p, low] from at least T2 to below it: the smaller root of A s^2 + B s + K = T2
            lo, hi = root(B * B - 4 * A * (K - T2))
            r = ((-B - hi) / (2 * A), (-B - lo) / (2 * A))
            return max(p, r[0]), min(low, max(p, r[1]))
        return None

    def overlap(self, s):
        v = Q(1)
        for i in range(3):
            lo = max(self.a[i] + self.u[i] * s, self.b[i])
            hi = min(self.a[i + 3] + self.u[i] * s, self.b[i + 3])
            if hi <= lo:
                return Q(0), Q(0)
            v *= hi - lo
        depth = min(min(self.a[i + 3] + self.u[i] * s, self.b[i + 3]) - max(self.a[i] + self.u[i] * s, self.b[i])
                    for i in range(3))
        return v, depth


class Pair:
    def __init__(self, name, A, B, u):
        self.name = name
        self.bp = [BoxPair(fbox(a), fbox(b), u) for a in A for b in B]

    def d2(self, s):
        return min(p.d2(s) for p in self.bp)

    def minimum(self, s0, s1):
        ms = [p.minimum(s0, s1) for p in self.bp]
        k = min(m[0] for m in ms)
        return k, min(m[1] for m in ms if m[0] == k), max(m[2] for m in ms if m[0] == k)

    def first_below(self, T, s0, s1, strict=True):
        if T < 0 or (T == 0 and strict):
            return None
        rs = [r for r in (p.first_below(T * T, s0, s1, strict) for p in self.bp) if r is not None]
        return min(rs) if rs else None

    def volume(self, s):
        vs = [p.overlap(s) for p in self.bp]
        return sum(v for v, _ in vs), max((d for _, d in vs), default=Q(0))

    def first_volume(self, s0, s1):
        """(enclosure of the first station with a common volume above the cutoff, largest volume, largest depth):
        boxes of one solid are disjoint (or the case never overlaps), motion along an axis, so V is piecewise linear."""
        cuts = sorted({s0, s1} | {c for p in self.bp for c in p.cuts + p.corners() if s0 < c < s1})
        vmax = dmax = Q(0)
        first = None
        for c in cuts:
            v, d = self.volume(c)
            vmax, dmax = max(vmax, v), max(dmax, d)
        for p, q in zip(cuts, cuts[1:]):
            vp, vq = self.volume(p)[0], self.volume(q)[0]
            if first is None and vp > CUT:
                first = (p, p)
            if first is None and vq > CUT:
                x = p + (CUT - vp) * (q - p) / (vq - vp)
                first = (x, x)
        if first is None and self.volume(s0)[0] > CUT:
            first = (s0, s0)
        return first, vmax, dmax


def dec(x, digits=30, up=None):
    """A fraction as decimal text; exact when it terminates within `digits`, else rounded (down by default)."""
    n, d = x.numerator, x.denominator
    k = 10 ** digits
    v = n * k
    q_, r = divmod(v, d)
    if r and up:
        q_ += 1
    s = ("-" if q_ < 0 else "") + str(abs(q_)).rjust(digits + 1, "0")
    neg = s.startswith("-")
    s = s.lstrip("-")
    s = s[:-digits] + "." + s[-digits:]
    s = s.rstrip("0").rstrip(".")
    return ("-" if neg and s != "0" else "") + s


def enc(r):
    return None if r is None else [dec(r[0]), dec(r[1], up=True)]


def move_answer(cid, c):
    u = tuple(Q(x) for x in c["dir"])
    assert sum(x * x for x in u) == 1, cid
    s0, s1 = (Q(x) for x in c["s"])
    F, b = Q(c["F"]), Q(c["b"])
    L, N = F - b - G, F + b + G + U
    pairs = [Pair((m, o), c["solids"][m], c["solids"][o], u) for m in c["movers"] for o in c["obstacles"]]
    mins = {p.name: p.minimum(s0, s1) for p in pairs}
    d2 = min(m[0] for m in mins.values())
    dlo, dhi = root(d2)
    at = [(m[1], m[2], n) for n, m in mins.items() if m[0] == d2]
    axis = sum(1 for x in u if x) == 1
    vols = {p.name: (p.first_volume(s0, s1) if axis and not c.get("bridge") else (None, Q(0), Q(0))) for p in pairs}
    vmax, depth = max(v[1] for v in vols.values()), max(v[2] for v in vols.values())
    a = {"type": "move", "fail_line": dec(L), "need": dec(N), "min_distance": [dec(dlo), dec(dhi, up=True)],
         "stroke": [c["s"][0], c["s"][1]]}
    # events: the first true crossing over all pairs, and every pair that crosses at the same station
    def first(fn):
        rs = {p.name: fn(p) for p in pairs}
        rs = {n: r for n, r in rs.items() if r is not None}
        if not rs:
            return None, []
        r = min(rs.values())
        return r, sorted(n for n, x in rs.items() if x == r)
    below, below_pairs = first(lambda p: p.first_below(L, s0, s1))
    # a station whose reading is below the line beyond its uncertainty whatever the kernel's error: the uncertainty steps
    # at 1e-6 mm, so just below L - 2e-8 a reading of 1.01e-6 or more still decides
    level = L - 2 * U_FAR if L - 2 * U_FAR >= NEAR + U_FAR else L - 2 * U_NEAR
    sure, _ = first(lambda p: p.first_below(level, s0, s1))
    near, _ = first(lambda p: p.first_below(L + Q("1.1e-6"), s0, s1))
    vol, vol_pairs = first(lambda p: vols[p.name][0])
    contact, _ = first(lambda p: p.first_below(OUT, s0, s1))      # strictly: at 4e-7 the smallest reading is 2e-7
    reads, _ = first(lambda p: p.first_below(Q("2.42e-7"), s0, s1, False))
    certain, _ = first(lambda p: p.first_below(SURE, s0, s1, False))
    fail_d, fail_v = sure is not None, depth >= Q("1e-6")
    assert fail_d or below is None, f"{cid}: distance between L - 2u and L"
    assert fail_v or vmax == 0, f"{cid}: an overlap too thin to resolve"
    margin = HALF + Q(c.get("pass_margin", "0"))
    if fail_d or fail_v:
        a["decision"] = "FAIL"
    elif dlo >= N + margin:
        a["decision"] = "PASS"
    else:
        assert dhi < N, f"{cid}: minimum between N and N + margin"
        a["decision"] = "UNDECIDED"
    a["accept"] = c.get("accept") or [a["decision"]]
    if fail_d:
        ev = {"pairs": [list(p) for p in below_pairs], "crossing": enc(below)}
        # the event is a clean crossing when the near-line stretch before it is short
        clean = near is not None and sure[1] - near[0] <= Q("8e-6")
        if below[0] == below[1] == s0 and sure[0] == s0:
            ev.update(at_start=True, established=True)
        else:
            ev.update(at_start=False, established=True if clean else None)
        a["threshold"] = ev
    else:
        a["threshold"] = None
    a["volume"] = None if not fail_v else {"pairs": [list(p) for p in vol_pairs], "crossing": enc(vol)}
    a["contact"] = ("present" if certain is not None else "optional" if contact is not None else "absent")
    a["contact_not_before"] = enc(contact)
    if contact is not None:
        a["contact_low_end_at_most"] = enc(reads)
    if a["decision"] == "FAIL":
        a["first"] = "threshold" if fail_d and (not fail_v or below <= vol) else "volume"
    else:
        a["first"] = None
    # the smallest distance of the stroke: known exactly where it lies at a stroke end (the core measures both ends)
    ends = [x for x in at if x[0] == x[1] and x[0] in (s0, s1)]
    exact_end = len(at) == len(ends)
    a["closest"] = {"at_end": exact_end, "stations": sorted({(dec(x[0]), dec(x[1])) for x in at}),
                    "pairs": sorted([list(x[2]) for x in at])}
    R = F + b + G + U + 1                     # the checker's search distance (floor + band handed to it + 1 mm)
    a["search_distance"] = dec(R)
    a["above_search_distance"] = dlo > R + Q("1e-6")
    return a


def static_answer(cid, c):
    F, b = Q(c["F"]), Q(c["b"])
    L, N = F - b - G, F + b + G + U
    zero = (Q(0), Q(0), Q(0))
    rows = {}
    for x in c["parts"]:
        for y in c["against"]:
            p = Pair((x, y), c["solids"][x], c["solids"][y], zero)
            v, depth = p.volume(Q(0))
            rows[(x, y)] = (root(p.d2(Q(0))), v, depth)
    a = {"type": "static", "fail_line": dec(L, 400), "need": dec(N, 400),
         "pairs": {f"{x}|{y}": {"distance": [dec(r[0][0]), dec(r[0][1], up=True)], "volume": dec(r[1])}
                   for (x, y), r in rows.items()}}
    # the decision for readings equal to the exact distances (all gaps here are decimals; the rule allows no slack)
    def below(d):
        return d + unc(d) < L
    ev = sorted((r[0][0], n) for n, r in rows.items() if below(r[0][0]))
    inter = [n for n, r in rows.items() if r[1] > CUT]
    low = min(r[0][0] for r in rows.values())
    a["decision"] = "FAIL" if ev or inter else "PASS" if low >= N else "UNDECIDED"
    a["threshold_pairs"] = [list(n) for d, n in ev if d == ev[0][0]] if ev else None
    a["interference_pairs"] = sorted(list(n) for n in inter)
    if c.get("by_reading") or c.get("equality"):
        a["exact_reading"] = dec(low)
        a["rule"] = ("the decision holds for a reading equal to exact_reading; for another reading within 1e-9 of it the "
                     "grader applies the same rule to the reading itself (fractions)")
    else:
        # robust: the same answer for every reading within the kernel's error
        for d_ in (low - unc(low), low + unc(low)):
            if low > 0 and d_ > 0:
                alt = "FAIL" if inter or any(below(max(Q(0), r[0][0] + (d_ - low))) for r in rows.values()) else \
                    "PASS" if d_ >= N else "UNDECIDED"
                if alt != a["decision"]:
                    a["by_reading"] = True
                    a["exact_reading"] = dec(low)
    return a


KEYS = """Keys applied to every check (the grader computes with fractions and the exact model of `derive17.py`, never mccore):

- decision in `accept`; exit code of the sheet from its decisions.
- threshold / volume event: absent where the answer is null, otherwise present, its pair among the pairs of the first true
  crossing (or every such pair named beside it), station at or after the crossing, bracket lower end at or before it. With
  `at_start` the station and the bracket are exactly the stroke's own start. `established: true` must be reported so;
  null means either. An event reported as established must contain the true crossing in a bracket no wider than 1e-5.
- contact event: present / absent / optional; station not before `contact_not_before`; an established bracket starts at or
  before `contact_low_end_at_most`.
- smallest distance: no reported distance is below the true minimum by more than 2e-8 (2e-7 below 1e-6). Where the
  minimum lies at a stroke end (`at_end`) the lowest measured distance is that minimum, at that end.
- closest pose: with every distance above the search distance (`above_search_distance`) the record says that the closest pose
  is not established (`limiting_event.closest_pose_established` false, the text says so) and never calls the reported
  distance an exact minimum; otherwise it is true.
- in stroke: every station, bracket end and range in the check record, in the core's probe record and in the printed text is
  finite, ordered and inside the declared stroke.
- distances belong to their stations: every distance the core reports with a station and a pair equals the exact model's
  distance of that pair at that station within the uncertainty.
- decision and events agree: a threshold event exists exactly when a reading of the check is below the FAIL line beyond its
  uncertainty (exact decimals); a FAIL without interference or containment has one; with a FAIL line at or below 0 there
  is none.
- printed relations hold for the printed numbers (inside the band, below / at or above a line, uncertainty), and every
  printed common volume names its source.
- variants of a sheet (order of obstacles, members, parts, part tables) give the same decisions, stations, brackets,
  distances and pairs.
- `replay` and `replay --recheck` of every sheet exit 0.""".splitlines()


def main():
    out = {"schema": "motioncheck.analytic17/1", "source": "exact fractions from cases17.py; no engine",
           "constants": {"guard": "0.001", "u": "0.00001", "distance_uncertainty": "1e-8 (2e-7 below 1e-6)",
                         "resolution": "2e-7", "volume_cutoff": "1e-9"},
           "sheets": {}}
    md = ["# Phase 17 analytic answers (exact fractions; sealed before the Phase 17 code ran on them)", "",
          "Stations and distances are those of the case's own frame; they are invariant under the sheet's frame. See",
          "`derive17.py` for the rule and `cases17.py` for the drawings.", "", *KEYS, ""]
    n = {}
    for name, sh in C.SHEETS.items():
        ans = {}
        md += [f"## {name} (frame {sh['frame']}, variants {', '.join(sh['variants'])})", "",
               "| check | decision | smallest distance | first true crossing of the FAIL line | first overlap | contact |",
               "|---|---|---|---|---|---|"]
        for cid, c in sh["checks"].items():
            a = move_answer(cid, c) if c["type"] == "move" else static_answer(cid, c)
            ans[cid] = a
            n[a["decision"]] = n.get(a["decision"], 0) + 1
            if a["type"] == "move":
                th, vo = a["threshold"], a["volume"]
                f = lambda e: "-" if not e else f"{e['crossing'][0][:22]} ({', '.join('/'.join(p) for p in e['pairs'])})"  # noqa: E731
                md.append(f"| {cid} | {a['decision']} | {a['min_distance'][0][:18]} | {f(th)} | {f(vo)} | {a['contact']} |")
            else:
                low = min(a["pairs"].values(), key=lambda r: Q(r["distance"][0]))["distance"][0]
                md.append(f"| {cid} | {a['decision']} | {low[:18]} | "
                          f"{', '.join('/'.join(p) for p in a['threshold_pairs'] or []) or '-'} | "
                          f"{', '.join('/'.join(p) for p in a['interference_pairs']) or '-'} | |")
        out["sheets"][name] = ans
        md.append("")
    md.append(f"Totals: {sum(n.values())} checks: " + ", ".join(f"{k} {v}" for k, v in sorted(n.items())) + ".")
    (HERE / "answers17.json").write_text(json.dumps(out, indent=1) + "\n")
    (HERE / "ANSWERS17.md").write_text("\n".join(md) + "\n")
    print(md[-1])


if __name__ == "__main__":
    main()
