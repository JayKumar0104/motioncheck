"""Exact worst-case evaluation of a closed-box affine stack (phase13/SPEC.md S2). Lead-owned.

The sign rule: for value = K + sum c_i x_i with x_i in [L_i, U_i] independent, the minimum is attained with every x_i
at L_i when c_i > 0 and at U_i when c_i < 0 (and the maximum the other way round). Every quantity is a Fraction in mm.
The outcome follows rc5 RELEASE.md G1: margin >= +delta clears, margin < -delta violates, otherwise open; an active
bound (or the requirement) that rests on an assumption makes the outcome open whatever the margin.
"""
from __future__ import annotations

from fractions import Fraction

OUTCOMES = ("clears", "violates", "open_band", "open_assumption")


def band_outcome(margin, band):
    if margin >= band:
        return "clears"
    if margin < -band:
        return "violates"
    return "open_band"


def evaluate(si):
    """StackInput -> result dict with exact Fractions (serialise with `to_json`)."""
    net = {d.name: Fraction(0) for d in si.dimensions}
    for t in si.terms:
        if t.dimension is not None:
            net[t.dimension] += t.coefficient
    K = sum((t.constant_mm for t in si.terms if t.dimension is None), Fraction(0))
    want_min = si.kind == "min"

    rows = []
    worst = best = nominal = K
    witness = {}
    assumptions = []
    total_span = Fraction(0)
    for d in si.dimensions:
        c = net[d.name]
        L, U = d.eff_lower_mm, d.eff_upper_mm
        row = {"name": d.name, "title": d.title, "net": c, "nominal": d.nominal_mm, "lower": d.lower_mm,
               "upper": d.upper_mm, "eff_lower": L, "eff_upper": U, "widened": (L != d.lower_mm or U != d.upper_mm),
               "text": d.text, "source_lower": d.source_lower, "source_upper": d.source_upper,
               "shared_source": d.shared_source}
        nominal += c * d.nominal_mm
        if c == 0:
            row.update(active=None, active_value=None, contribution=Fraction(0), shift=Fraction(0),
                       span=Fraction(0), sensitivity=Fraction(0), cancelled=True)
            witness[d.name] = d.nominal_mm
        else:
            low_is_active = (c > 0) == want_min
            a_end, a_val = ("lower", L) if low_is_active else ("upper", U)
            o_val = U if low_is_active else L
            worst += c * a_val
            best += c * o_val
            span = abs(c) * (U - L)
            total_span += span
            src = d.source_lower if a_end == "lower" else d.source_upper
            # a degenerate interval (L == U) attains both endpoints at once: both sources must be evidenced
            used = [(a_end, src)] if L != U else [("lower", d.source_lower), ("upper", d.source_upper)]
            for end, s in used:
                if s.kind == "assumption" and not any(a["dimension"] == d.name for a in assumptions):
                    assumptions.append({"where": f"dimensions.{d.name}."
                                                 f"{'source' if d.shared_source else 'source_' + end}",
                                        "dimension": d.name, "endpoint": end, "ref": s.ref})
            row.update(active=a_end, active_value=a_val, contribution=c * a_val, shift=c * (a_val - d.nominal_mm),
                       span=span, sensitivity=(c if want_min else -c), cancelled=False,
                       active_source=src)
            witness[d.name] = a_val
        rows.append(row)
    for row in rows:
        row["share"] = (row["span"] / total_span) if total_span else Fraction(0)

    for t in si.terms:
        if t.dimension is None and t.source.kind == "assumption":
            assumptions.append({"where": f"term[{t.index}].source", "dimension": None, "endpoint": None,
                                "ref": t.source.ref})
    if si.requirement_source.kind == "assumption":
        assumptions.append({"where": "requirement.source", "dimension": None, "endpoint": None,
                            "ref": si.requirement_source.ref})

    margin = (worst - si.limit_mm) if want_min else (si.limit_mm - worst)
    nominal_margin = (nominal - si.limit_mm) if want_min else (si.limit_mm - nominal)
    banded = band_outcome(margin, si.band_mm)
    outcome = "open_assumption" if assumptions else banded
    ranking = sorted((r for r in rows if not r["cancelled"]), key=lambda r: (-r["span"], r["name"]))
    return {"id": si.id, "kind": si.kind, "limit": si.limit_mm, "band": si.band_mm, "constant": K,
            "worst": worst, "best": best, "nominal": nominal, "margin": margin, "nominal_margin": nominal_margin,
            "outcome": outcome, "band_outcome": banded, "assumptions": assumptions, "witness": witness,
            "dimensions": rows, "controlling": [r["name"] for r in ranking], "total_span": total_span,
            "cancelled": [r["name"] for r in rows if r["cancelled"]]}
