"""Independent verification of a stack result (phase13/SPEC.md S3). Lead-owned, written separately from grammar.py and
solve.py on purpose: it imports neither and shares no helper with them.

It re-reads the stack text itself (its own quantity, unit and coefficient readers), rebuilds the box and the affine
objective, finds the extremum by enumerating **every corner** of the box of non-cancelled dimensions (integer arithmetic
on a common denominator, Gray-code order) instead of the sign rule, evaluates the reported witness through the original
term list, and applies its own reading of the band rule. Any difference is a disagreement: the caller withholds the
outcome. More than BUDGET non-cancelled dimensions is refused (no outcome is shown).
"""
from __future__ import annotations

import math
import re
import tomllib
from fractions import Fraction as Q

BUDGET = 16          # 2**16 = 65,536 corners

_NUM = r"[+-]?[0-9]+(?:\.[0-9]+)?"
_LEN = re.compile(r"[ \t]*(" + _NUM + r")[ \t]*([a-z\u00b5\u03bc]+)[ \t]*\Z")
_COEF = re.compile(r"[ \t]*(" + _NUM + r")(?:/([0-9]+))?[ \t]*\Z")
_PER_MM = {"mm": Q(1), "um": Q(1, 1000), "\u00b5m": Q(1, 1000), "\u03bcm": Q(1, 1000),
           "in": Q(254, 10), "thou": Q(254, 10000), "mil": Q(254, 10000)}


class _Bad(Exception):
    pass


def _len(s):
    m = _LEN.match(s) if isinstance(s, str) else None
    if not m or m.group(2) not in _PER_MM:
        raise _Bad(f"verifier cannot read length {s!r}")
    return Q(m.group(1)) * _PER_MM[m.group(2)]


def _coef(s):
    m = _COEF.match(s) if isinstance(s, str) else None
    if not m:
        raise _Bad(f"verifier cannot read coefficient {s!r}")
    den = int(m.group(2)) if m.group(2) else 1
    if den == 0:
        raise _Bad("zero denominator")
    return Q(m.group(1)) / den


def _unc(src):
    if isinstance(src, dict) and src.get("kind") == "measurement":
        return _len(src["uncertainty"])
    return Q(0)


def _rebuild(text):
    d = tomllib.loads(text)
    st, rq = d["stack"], d["requirement"]
    prob = {"kind": rq["kind"], "limit": _len(rq["limit"]), "band": _len(st["band"]),
            "req_assumption": rq["source"]["kind"] == "assumption", "box": {}, "src": {}, "terms": [],
            "const_assumption": False}
    for name, v in d["dimensions"].items():
        if "source" in v:
            lo_src = hi_src = v["source"]
        else:
            lo_src, hi_src = v["source_lower"], v["source_upper"]
        lo, hi = _len(v["lower"]) - _unc(lo_src), _len(v["upper"]) + _unc(hi_src)
        prob["box"][name] = (lo, hi, _len(v["nominal"]))
        prob["src"][name] = (lo_src.get("kind"), hi_src.get("kind"))
    for t in d["term"]:
        if "dimension" in t:
            prob["terms"].append((t["dimension"], _coef(t["coefficient"]), None))
        else:
            prob["terms"].append((None, None, _len(t["constant"])))
            if t["source"]["kind"] == "assumption":
                prob["const_assumption"] = True
    return prob


def _gray_extremum(K, coeffs, box, want_min):
    """Exact extremum of K + sum c x over every corner of box (names in coeffs). Returns (value, corner dict)."""
    names = list(coeffs)
    k = len(names)
    lo_terms = [coeffs[n] * box[n][0] for n in names]
    flips = [coeffs[n] * (box[n][1] - box[n][0]) for n in names]
    den = 1
    for x in [K, *lo_terms, *flips]:
        den = den * x.denominator // math.gcd(den, x.denominator)
    cur = int((K + sum(lo_terms, Q(0))) * den)
    step = [int(f * den) for f in flips]
    state = 0
    best, best_state = cur, 0
    for i in range(1, 1 << k):
        bit = (i & -i).bit_length() - 1            # Gray code: flip one coordinate per corner
        if state >> bit & 1:
            cur -= step[bit]
        else:
            cur += step[bit]
        state ^= 1 << bit
        if (cur < best) if want_min else (cur > best):
            best, best_state = cur, state
    corner = {n: (box[n][1] if best_state >> j & 1 else box[n][0]) for j, n in enumerate(names)}
    return Q(best, den), corner


def verify(text, primary):
    """Check `primary` (the solve.evaluate dict) against an independent reconstruction of `text`."""
    out = {"method": "corner enumeration over the box of non-cancelled dimensions (Gray code, exact integers); "
                     "witness evaluated through the written terms", "checks": [], "corners": 0}

    def check(name, ok, detail=""):
        out["checks"].append({"check": name, "ok": bool(ok), "detail": detail})
        return ok

    try:
        P = _rebuild(text)
    except (_Bad, KeyError, TypeError, ValueError, tomllib.TOMLDecodeError, AttributeError) as e:
        out.update(status="disagrees", reason=f"the verifier could not rebuild the stack: {e}")
        return out
    net = {}
    K = Q(0)
    for name, c, k in P["terms"]:
        if name is None:
            K += k
        else:
            net[name] = net.get(name, Q(0)) + c
    active = {n: c for n, c in net.items() if c != 0}
    want_min = P["kind"] == "min"

    check("kind", P["kind"] == primary["kind"], f"{P['kind']} vs {primary['kind']}")
    check("limit", P["limit"] == primary["limit"], f"{P['limit']} vs {primary['limit']}")
    check("band", P["band"] == primary["band"], f"{P['band']} vs {primary['band']}")
    check("constant", K == primary["constant"], f"{K} vs {primary['constant']}")
    prim_rows = {r["name"]: r for r in primary["dimensions"]}
    check("dimension set", set(prim_rows) == set(P["box"]), f"{sorted(P['box'])} vs {sorted(prim_rows)}")
    for n, (lo, hi, _nom) in P["box"].items():
        r = prim_rows.get(n)
        if r is None:
            continue
        check(f"interval {n}", (lo, hi) == (r["eff_lower"], r["eff_upper"]),
              f"[{lo}, {hi}] vs [{r['eff_lower']}, {r['eff_upper']}]")
        check(f"net coefficient {n}", net.get(n, Q(0)) == r["net"], f"{net.get(n, Q(0))} vs {r['net']}")
    check("cancelled", sorted(n for n in P["box"] if net.get(n, Q(0)) == 0) == sorted(primary["cancelled"]))

    if len(active) > BUDGET:
        out.update(status="refused", reason=f"{len(active)} non-cancelled dimensions exceed the independent "
                                             f"enumeration budget of {BUDGET} (2^{BUDGET} corners)")
        return out
    out["corners"] = 1 << len(active)
    ext, corner = _gray_extremum(K, active, P["box"], want_min)
    check("extremum", ext == primary["worst"], f"enumerated {ext} vs reported {primary['worst']}")

    w = primary["witness"]
    inside = all(n in w and P["box"][n][0] <= w[n] <= P["box"][n][1] for n in P["box"])
    check("witness inside the box", inside)
    if inside:
        val = sum(((c * w[n]) if n is not None else k) for n, c, k in P["terms"])
        check("witness value through the written terms", val == primary["worst"],
              f"{val} vs {primary['worst']}")
        check("witness at the enumerated corner", all(w[n] == corner[n] for n in active),
              "the reported active endpoints are not the extremal corner")

    margin = (ext - P["limit"]) if want_min else (P["limit"] - ext)
    check("margin", margin == primary["margin"], f"{margin} vs {primary['margin']}")
    # active endpoint sources at the enumerated corner (a degenerate interval: both endpoints count)
    assumption = P["req_assumption"] or P["const_assumption"]
    for n in active:
        lo, hi, _ = P["box"][n]
        kinds = P["src"][n]
        if lo == hi:
            used = list(kinds)
        else:
            used = [kinds[1] if corner[n] == hi else kinds[0]]
        if "assumption" in used:
            assumption = True
    if assumption:
        verdict = "open_assumption"
    elif margin >= P["band"]:
        verdict = "clears"
    elif margin < -P["band"]:
        verdict = "violates"
    else:
        verdict = "open_band"
    check("outcome", verdict == primary["outcome"], f"{verdict} vs {primary['outcome']}")
    bad = [c for c in out["checks"] if not c["ok"]]
    out["status"] = "agrees" if not bad else "disagrees"
    if bad:
        out["reason"] = "; ".join(f"{c['check']}: {c['detail']}" for c in bad)
    return out
