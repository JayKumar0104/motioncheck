"""Visual report for one motioncheck result: a self-contained, offline HTML file.

    motioncheck report RESULT.json --out report.html [--no-geometry]

It shows the verdict and the limiting or blocking pair, and clearance against stroke
for every evaluated pair. The stroke chart marks the threshold, the below-floor,
contact and end-of-travel windows, and any unproven intervals. It also gives the
witness coordinates and a bbox side view at the worst pose, with the motion arrow.
The bboxes are read from the STEP files named in the result (or taken from
bbox_moving/bbox_obstacle if the JSON carries them). Without them the side view is skipped.

Honesty rules: each plotted point is an exact B-rep distance at an evaluated pose
(a *sampled* value). Between poses only the 1 mm-per-mm lower bound is proven, and
it is drawn dashed. The headline gives both numbers and never calls the sampled
minimum the exact continuous minimum.
"""
from __future__ import annotations

import argparse
import html
import json
import math
import os
import sys

from . import bounds, enough, overlaps, transitions, words

AXES = "XYZ"
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]


# ---------------------------------------------------------------- the one JSON adapter

def _get(d, *keys, default=None):
    for k in keys:
        if isinstance(d, dict) and d.get(k) is not None:
            return d[k]
    return default


def normalize(r):
    """Map a motioncheck result (snapshot schema, tolerant of the coming one) to a view.

    Consumed: verdict, rule.name, motion.{moving,direction,travel_mm}, requirement.
    {min_clearance_mm,band_mm}, settings.{band,margin}, closest_approach, first_violation,
    coverage, pairs[].{moving,obstacle,status,reason,allowed_contact,requirement_mm,
    certified_lower_bound_mm,closest,violations,contact_intervals,end_of_travel_window,
    coverage.{could_hide_violation_mm,not_proven_above_band_mm},pruned,profile}.
    Optional newer fields, used when present: stroke_mm (on samples), stroke_from_mm /
    stroke_to_mm (on intervals), witness {point_on_moving, point_on_obstacle} and
    bbox_moving / bbox_obstacle on pairs.
    """
    motion = r.get("motion") or {}
    s_lo, s_hi = (list(motion.get("travel_mm") or []) + [0.0, 0.0])[:2]
    st = lambda s: None if s is None else round(s - s_lo, 6)
    req, settings = r.get("requirement") or {}, r.get("settings") or {}
    floor = _get(req, "min_clearance_mm")
    band = _get(req, "band_mm", default=_get(settings, "band", default=0.0))

    def sample(x):
        if not x:
            return None
        w = x.get("witness") or {}
        return {"distance": x.get("distance_mm"), "travel": x.get("travel_mm"),
                "stroke": _get(x, "stroke_mm", default=st(x.get("travel_mm"))),
                "translation": x.get("translation_mm"), "overlap": x.get("overlap_mm3"),
                "p_moving": _get(w, "point_on_moving", default=x.get("point_on_moving")),
                "p_obstacle": _get(w, "point_on_obstacle", default=x.get("point_on_obstacle"))}

    def interval(v, kind=None):
        w = v.get("witness") or {}
        return {"kind": kind or v.get("kind", ""), "min": v.get("min"), "overlap_max": v.get("overlap_max"),
                "witness": _get(w, "point_on_obstacle", default=v.get("point_on_obstacle")),
                "from": _get(v, "stroke_from_mm", default=st(v.get("s_from"))),
                "to": _get(v, "stroke_to_mm", default=st(v.get("s_to"))),
                "entry": [st(x) for x in v.get("bracket_from") or []]}

    def profile(p):
        out = []
        for e in p.get("profile") or []:
            if isinstance(e, dict):
                out.append((_get(e, "stroke_mm", default=st(e.get("travel_mm"))), e.get("distance_mm")))
            else:
                out.append((st(e[0]), e[1]))
        return sorted(x for x in out if x[0] is not None and x[1] is not None)

    pairs = []
    for p in r.get("pairs") or []:
        cov, eot = p.get("coverage") or {}, p.get("end_of_travel_window")
        unproven = [interval({"s_from": a, "s_to": b}, "not proven")
                    for a, b in (cov.get("could_hide_violation_mm") or []) + (cov.get("not_proven_above_band_mm") or [])]
        pairs.append({
            "moving": p.get("moving"), "obstacle": p.get("obstacle"), "status": p.get("status"),
            "reason": p.get("reason", ""), "allowed_contact": p.get("allowed_contact"),
            "requirement": _get(p, "requirement_mm", default=floor),
            "lower_bound": p.get("certified_lower_bound_mm"), "closest": sample(p.get("closest")),
            "violations": [interval(v) for v in p.get("violations") or []],
            "contacts": [interval(v) for v in p.get("contact_intervals") or []],
            "window": None if not eot else interval({"s_from": eot["window_mm"][0], "s_to": eot["window_mm"][1]},
                                                    "end-of-travel window"),
            "unproven": unproven, "profile": profile(p),
            "pruned_bound": (p.get("pruned") or {}).get("bounding_box_lower_bound_mm"),
            "bbox_moving": p.get("bbox_moving"), "bbox_obstacle": p.get("bbox_obstacle"),
            "mating": p.get("mating"), "dimension": p.get("dimension")})

    fv = r.get("first_violation")
    if fv:
        fv = {"moving": fv.get("moving"), "obstacle": fv.get("obstacle"), "kind": fv.get("kind"),
              "stroke": _get(fv, "stroke_mm", default=st(fv.get("travel_mm"))), "travel": fv.get("travel_mm"),
              "bracket": [st(x) for x in fv.get("bracket_mm") or []]}
    verdict = r.get("verdict", "?")
    key = None
    if verdict == "FAIL":
        key = (fv["moving"], fv["obstacle"]) if fv else next(((p["moving"], p["obstacle"]) for p in pairs
                                                               if p["status"] == "FAIL"), None)
    elif verdict == "INCONCLUSIVE":
        key = next(((p["moving"], p["obstacle"]) for p in pairs if p["status"] == "INCONCLUSIVE"), None)
    ca = r.get("closest_approach")
    if key is None and ca:
        key = (ca.get("moving"), ca.get("obstacle"))
    limiting = next((p for p in pairs if (p["moving"], p["obstacle"]) == key), None)
    cov = r.get("coverage") or {}
    return {"verdict": verdict, "name": _get(r.get("rule") or {}, "name", default="?"),
            "rule_file": _get(r.get("rule") or {}, "file"), "assembly": _get(r.get("assembly") or {}, "file", default=""),
            "direction": motion.get("direction") or [0, 0, 0], "s_lo": s_lo, "s_hi": s_hi, "stroke": s_hi - s_lo,
            "floor": floor, "band": band, "cap": (floor or 0) + (band or 0) + settings.get("margin", 1.0),
            "closest": sample(ca), "closest_lower_bound": _get(ca or {}, "certified_lower_bound_mm"),
            "closest_plateau": [st(x) for x in (ca or {}).get("attained_over_travel_mm") or []],
            "first_violation": fv, "pairs": pairs, "limiting": limiting,
            "coverage": {k: cov.get(k) for k in ("poses_evaluated", "pairs_evaluated", "pairs_pruned",
                                                 "pruned_pairs_lower_bound_mm", "unproven_intervals", "method")},
            "summary": _summary(r), "usb": r.get("usb"), "mode": r.get("mode"), "basis": req.get("basis")}


# ---------------------------------------------------------------- pure helpers

def axis_label(direction):
    k = max(range(3), key=lambda i: abs(direction[i]))
    return ("+" if direction[k] >= 0 else "-") + AXES[k], k


def lower_bound_envelope(profile, cap):
    """The line of what the samples prove between them (bounds.certified_line: 1 mm/mm, rounding and kernel taken off, and 0 where nothing is proven). It was the checker's own
    until the audit of rc3: 4e-7 mm above the truth, and up to 0.1 mm where two samples prove nothing between them."""
    return bounds.certified_line([(a, f) for a, f in profile], cap) if profile and cap is not None else []


def _f(x, n=4):
    return "?" if x is None else f"{x:.{n}f}"


def _low(x, n=4):
    """A proven lower bound in a cell of its own (bounds.lower_text)."""
    return "?" if x is None else bounds.lower_text(x, n)


def _xyz(p):
    return "n/a" if not p else "(" + ", ".join(f"{v:.2f}" for v in p) + ")"


def _bracket(b, stroke=None):
    """' (boundary in [a, b])' when the bracket is wider than the printed precision; rounded outward, so that the boundary lies in it (overlaps.outward)."""
    if len(b) == 2 and None not in b and b[1] - b[0] >= 0.0005:
        lo, hi = overlaps.outward(*b, digits=4, way=(0.0, stroke))
        return f" (boundary in [{_f(lo, 4)}, {_f(hi, 4)}])"
    return ""


def headline(v):
    """Plain-language verdict sentences (no HTML)."""
    lim, ax, fv = v["limiting"], axis_label(v["direction"])[0], v["first_violation"]
    if not lim:
        return [f"{v['verdict']}: no evaluated pair (all pairs pruned by bounding box "
                f">= {v['coverage'].get('pruned_pairs_lower_bound_mm')} mm)."]
    pair = f"{lim['moving']} / {lim['obstacle']}"
    out = []
    if v["verdict"] == "FAIL":
        out.append(f"FAIL: {pair}.")
        if fv and (fv["moving"], fv["obstacle"]) == (lim["moving"], lim["obstacle"]):
            out.append(f"Clearance first drops below {v['floor']} mm about {_f(fv['stroke'], 3)} mm into the {ax} "
                       f"stroke{_bracket(fv['bracket'], v['stroke'])}.")
        hits = sorted((c for c in lim["contacts"] if "allowed" not in c["kind"]), key=lambda c: c["from"])
        if hits:
            h = hits[0]
            out.append(f"First contact about {_f(h['from'], 3)} mm into the stroke{_bracket(h['entry'], v['stroke'])}.")
            vol = [c for c in hits if "interference" in c["kind"]]
            if vol:
                out.append(f"Interference (positive overlap volume) from {_f(vol[0]['from'], 3)} to "
                           f"{_f(vol[-1]['to'], 3)} mm, up to {_f(max(c['overlap_max'] or 0 for c in vol), 2)} mm^3 "
                           f"at sampled poses; penetration depth is not computed.")
            if h["witness"]:
                out.append(f"Inspect {lim['obstacle']} near assembly XYZ {_xyz(h['witness'])} mm "
                           f"(where the parts first meet).")
                return out
    elif v["verdict"] == "PASS":
        c = v["closest"] or lim["closest"]
        out.append(f"PASS: closest sampled clearance {_f(c['distance'])} mm, {pair}, "
                   f"{_f(c['stroke'], 3)} mm into the {ax} stroke"
                   + (f" (same sampled value from {_f(v['closest_plateau'][0], 3)} to {_f(v['closest_plateau'][1], 3)} mm)."
                      if len(v["closest_plateau"]) == 2 and v["closest_plateau"][1] - v["closest_plateau"][0] > 1e-3 else "."))
        if v["closest_lower_bound"] is not None:
            # of all pairs that keep the floor: another one than the closest at the measured positions can come closer between them
            least = min([v["closest_lower_bound"], *(x for p in v["pairs"] if not p["allowed_contact"] for x in (p["lower_bound"], p["pruned_bound"]) if x is not None)])
            apart = ", apart from the declared contact" if any(p["allowed_contact"] for p in v["pairs"]) else ""
            out.append(f"Proven over the whole stroke: >= {_f(least)} mm{apart}, so the continuous "
                       f"minimum lies in [{_f(least)}, {bounds.upper_text(c['distance'])}] mm "
                       f"(floor {v['floor']} mm).")
    else:
        out.append(f"INCONCLUSIVE: {pair}: {lim['reason']}")
        if lim["unproven"]:
            out.append("Not proven over stroke " + ", ".join(f"[{_f(u['from'], 3)}, {_f(u['to'], 3)}]"
                                                              for u in lim["unproven"]) + " mm.")
    c = lim["closest"]
    if c and c["p_obstacle"]:
        out.append(f"Inspect {lim['obstacle']} near assembly XYZ {_xyz(c['p_obstacle'])} mm "
                   f"(witness at {_f(c['stroke'], 3)} mm into the stroke).")
    return out


# ---------------------------------------------------------------- SVG pieces

def _esc(s):
    return html.escape(str(s), quote=True)


def _nice_step(span, ticks=5):
    raw = span / ticks
    mag = 10 ** math.floor(math.log10(raw))
    return next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)


def chart_svg(v, W=760, H=300):
    ml, mr, mt, mb = 56, 84, 26, 40
    pw, ph = W - ml - mr, H - mt - mb
    ev = [p for p in v["pairs"] if p["profile"]]
    floor = v["floor"] or 0.0
    lim_d = (v["limiting"] or {}).get("closest") or {}
    data_max = max((d for p in ev for _, d in p["profile"]), default=1.0)
    ymax = min(data_max, max(4 * floor, 1.0, 1.5 * (lim_d.get("distance") or 0))) or 1.0
    ymax = max(ymax, 1.5 * floor, 0.1)
    ystep = _nice_step(ymax)
    ymax = ystep * math.ceil(ymax / ystep - 1e-9)
    xstep = _nice_step(v["stroke"] or 1.0)
    X = lambda s: ml + pw * (s / v["stroke"] if v["stroke"] else 0)
    Y = lambda d: mt + ph * (1 - min(d, ymax * 1.02) / ymax)
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="clearance along the stroke">',
         f'<defs><clipPath id="plot"><rect x="{ml}" y="{mt - 4}" width="{pw}" height="{ph + 4}"/></clipPath></defs>']
    for i in range(int(round(ymax / ystep)) + 1):
        y = ystep * i
        o.append(f'<line class="grid" x1="{ml}" x2="{ml + pw}" y1="{Y(y):.1f}" y2="{Y(y):.1f}"/>'
                 f'<text class="tick" x="{ml - 6}" y="{Y(y) + 4:.1f}" text-anchor="end">{y:g}</text>')
    for i in range(int(v["stroke"] / xstep + 1e-9) + 1):
        s = xstep * i
        o.append(f'<text class="tick" x="{X(s):.1f}" y="{mt + ph + 16}" text-anchor="middle">{s:g}</text>')
    o.append(f'<line class="axis" x1="{ml}" x2="{ml + pw}" y1="{mt + ph}" y2="{mt + ph}"/>')
    o.append(f'<text class="tick" x="{ml + pw / 2}" y="{H - 4}" text-anchor="middle">stroke from motion start, mm '
             f'({axis_label(v["direction"])[0]})</text>')
    o.append(f'<text class="tick" x="12" y="{mt + ph / 2}" transform="rotate(-90 12 {mt + ph / 2})" '
             f'text-anchor="middle">clearance, mm</text>')
    o.append(f'<line class="floor" x1="{ml}" x2="{ml + pw}" y1="{Y(floor):.1f}" y2="{Y(floor):.1f}"/>'
             f'<text class="flabel" x="{ml + pw + 6}" y="{Y(floor) + 4:.1f}">floor {floor} mm</text>')
    o.append('<g clip-path="url(#plot)">')
    for i, p in enumerate(ev):
        c = SERIES[i % len(SERIES)]
        env = lower_bound_envelope(p["profile"], v["cap"])
        o.append(f'<polyline fill="none" stroke="{c}" stroke-width="1" stroke-dasharray="3 3" opacity="0.55" '
                 f'points="{bounds.pixels(env, X, Y, (ph / ymax) / (pw / (v["stroke"] or 1.0)))}" class="proved"/>' if env and not v.get("open") else "")
        o.append(f'<polyline fill="none" stroke="{c}" stroke-width="2" '
                 f'points="{" ".join(f"{X(s):.1f},{Y(d):.1f}" for s, d in p["profile"])}"/>')
        for s, d in p["profile"]:
            o.append(f'<circle cx="{X(s):.1f}" cy="{Y(d):.1f}" r="2.6" fill="{c}" class="pt">'
                     f'<title>{_esc(p["obstacle"])}: sampled {d:.4f} mm at stroke {s:.4f} mm</title></circle>')
    o.append('</g>')
    if data_max > ymax:
        o.append(f'<text class="tick" x="{ml}" y="12">values above {ymax:.2f} mm are drawn at the top edge</text>')
    o.append('</svg>')
    # interval lanes, one row per evaluated pair, same x scale
    rows = ev
    lh = 30
    o.append(f'<svg viewBox="0 0 {W} {len(rows) * lh + 8}" width="100%" role="img" aria-label="intervals per pair">')
    for r_i, p in enumerate(rows):
        y = 4 + r_i * lh
        o.append(f'<text class="tick" x="{ml}" y="{y + 9}">{_esc(p["moving"])} vs {_esc(p["obstacle"])}'
                 f'{" (stop)" if p["allowed_contact"] else ""}</text>'
                 f'<rect x="{ml}" y="{y + 13}" width="{pw}" height="{lh - 16}" class="lane"/>')
        marks = ([(w, "win") for w in [p["window"]] if w] + [(u, "unp") for u in p["unproven"]]
                 + [(x, "low") for x in p["violations"] if "interference" not in x["kind"]]
                 + [(x, "hit" if "interference" in x["kind"] else "touch") for x in p["contacts"]
                    if "allowed" not in x["kind"]])
        for iv, cls in marks:
            a, b = iv["from"], iv["to"]
            left = math.floor(X(a) * 10) / 10                                  # (a stretch that is not proven, or too close, is not drawn shorter than it is)
            wpx = max(math.ceil((X(b) - left) * 10) / 10, 2.5)
            lo, hi = overlaps.outward(a, b, 4, (0.0, v["stroke"]))
            o.append(f'<rect class="{cls}" x="{left:.1f}" y="{y + 13}" width="{wpx:.1f}" height="{lh - 16}">'
                     f'<title>{_esc(iv["kind"])}: stroke {lo:.4f}..{hi:.4f} mm</title></rect>')
    o.append('</svg>')
    legend = "".join(f'<span><i style="background:{SERIES[i % len(SERIES)]}"></i>{_esc(p["moving"])} vs '
                     f'{_esc(p["obstacle"])}</span>' for i, p in enumerate(ev))
    return "\n".join(o), legend


def side_view_svg(v, bbox_of, W=560, H=300):
    """Bbox projection onto (motion axis, the perpendicular axis that holds the witness)."""
    lim = v["limiting"]
    if not lim or not lim["closest"]:
        return None
    c = lim["closest"]
    mb = lim["bbox_moving"] or bbox_of(lim["moving"])
    ob = lim["bbox_obstacle"] or bbox_of(lim["obstacle"])
    if not mb or not ob:
        return None
    ax, k = axis_label(v["direction"])
    t = c["translation"] or [0, 0, 0]
    t0 = [d * v["s_lo"] for d in v["direction"]]
    moved = lambda b, tr: [b[i] + tr[i % 3] for i in range(6)]
    mw, m0 = moved(mb, t), moved(mb, t0)
    perps = [j for j in range(3) if j != k]
    w = c["p_moving"]
    j = (min(perps, key=lambda j: min(abs(w[j] - mw[j]), abs(w[j] - mw[j + 3]))) if w
         else min(perps, key=lambda j: mw[j + 3] - mw[j]))
    lo_h = min(mw[k], m0[k]); hi_h = max(mw[k + 3], m0[k + 3])
    lo_v, hi_v = mw[j], mw[j + 3]
    ph, pv = (hi_h - lo_h) * 0.15 + 1, (hi_v - lo_v) * 0.6 + 1
    lo_h, hi_h, lo_v, hi_v = lo_h - ph, hi_h + ph, lo_v - pv, hi_v + pv
    sc = min((W - 40) / (hi_h - lo_h), (H - 50) / (hi_v - lo_v))
    X = lambda x: 20 + (x - lo_h) * sc
    Y = lambda y: H - 30 - (y - lo_v) * sc

    def rect(b, cls, label):
        x0, x1 = max(b[k], lo_h), min(b[k + 3], hi_h)
        y0, y1 = max(b[j], lo_v), min(b[j + 3], hi_v)
        if x1 <= x0 or y1 <= y0:
            return ""
        return (f'<rect class="{cls}" x="{X(x0):.1f}" y="{Y(y1):.1f}" width="{(x1 - x0) * sc:.1f}" '
                f'height="{(y1 - y0) * sc:.1f}"><title>{_esc(label)}</title></rect>')

    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="side view at the worst pose">',
         '<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
         'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="arrowhead"/></marker></defs>',
         rect(ob, "obox", f"{lim['obstacle']} bounding box (the real part may have openings)"),
         rect(m0, "mstart", f"{lim['moving']} at motion start"),
         rect(mw, "mworst", f"{lim['moving']} at stroke {_f(c['stroke'], 3)} mm")]
    cy = (mw[j] + mw[j + 3]) / 2
    xa, xb = (m0[k] + m0[k + 3]) / 2, (mw[k] + mw[k + 3]) / 2
    o.append(f'<line class="arrow" x1="{X(xa):.1f}" y1="{Y(cy):.1f}" x2="{X(xb):.1f}" y2="{Y(cy):.1f}" '
             f'marker-end="url(#ah)"/>')
    for pt, cls in ((c["p_obstacle"], "wob"), (c["p_moving"], "wmv")):
        if pt:
            o.append(f'<circle class="{cls}" cx="{X(pt[k]):.1f}" cy="{Y(pt[j]):.1f}" r="5">'
                     f'<title>witness {_xyz(pt)}</title></circle>')
    o.append(f'<text class="tick" x="{X(max(ob[k], lo_h)) + 4:.1f}" y="{Y(min(ob[j + 3], hi_v)) + 13:.1f}">'
             f'{_esc(lim["obstacle"])} (bbox)</text>')
    o.append(f'<text class="tick" x="{X(mw[k]) + 4:.1f}" y="{Y(mw[j]) - 6:.1f}">{_esc(lim["moving"])} at '
             f'{_f(c["stroke"], 3)} mm</text>')
    if c["p_obstacle"]:
        p = c["p_obstacle"]
        o.append(f'<text class="tick" x="{X(p[k]) + 8:.1f}" y="{Y(p[j]) - 8:.1f}">{_xyz(p)}</text>')
    o.append(f'<text class="tick" x="20" y="{H - 8}">horizontal: {AXES[k]} (motion {ax}); vertical: {AXES[j]}; '
             f'mm, assembly frame; boxes are bounding boxes</text>')
    o.append('</svg>')
    return "\n".join(o)


# ---------------------------------------------------------------- page

CSS = """
.viz-root{--surface:#fff;--page:#f9f9f9;--ink:#191919;--ink2:#666;--grid:#e7e7e7;--axis:#c2c2c2;
--crit:#dc3c3d;--warn:#fbb315;--serious:#f18a59;--good:#0aac23;--win:#9dc8f7;--unp:#9c9c9c;color-scheme:light}
@media (prefers-color-scheme:dark){.viz-root{--surface:#191919;--page:#0b0b0b;--ink:#efefef;--ink2:#9c9c9c;
--grid:#303030;--axis:#474747;--win:#1b64be;--unp:#666;color-scheme:dark}}
body{margin:0;background:var(--page)}
.viz-root{font:14px/1.45 -apple-system,system-ui,sans-serif;color:var(--ink);background:var(--page);padding:20px;max-width:820px;margin:auto}
.card{background:var(--surface);border:1px solid rgba(128,128,128,.2);border-radius:8px;padding:14px 16px;margin:12px 0}
h1{font-size:20px;margin:0 0 6px} h2{font-size:15px;margin:0 0 8px}
.badge{display:inline-block;padding:2px 10px;border-radius:6px;font-weight:700;color:#fff;margin-right:8px}
.PASS{background:var(--good)} .FAIL{background:var(--crit)} .INCONCLUSIVE{background:var(--warn);color:#0b0b0b}
.muted,.tick,.flabel{color:var(--ink2);fill:var(--ink2);font-size:11px}
.grid{stroke:var(--grid);stroke-width:1} .axis{stroke:var(--axis)}
.floor{stroke:var(--crit);stroke-width:1.5;stroke-dasharray:6 4} .flabel{fill:var(--crit)}
.lane{fill:var(--grid)} .low{fill:var(--warn)} .hit{fill:var(--crit)} .touch{fill:var(--serious)}
.win{fill:var(--win)} .unp{fill:var(--unp)}
.obox{fill:var(--grid);stroke:var(--ink2);stroke-dasharray:4 3}
.mstart{fill:none;stroke:#257de0;stroke-dasharray:3 3} .mworst{fill:#257de0;fill-opacity:.35;stroke:#257de0;stroke-width:2}
.arrow{stroke:var(--ink);stroke-width:2} .arrowhead{fill:var(--ink)} .wob{fill:var(--crit);stroke:var(--surface);stroke-width:2}
.wmv{fill:none;stroke:var(--ink);stroke-width:1.5}
.legend span{margin-right:14px;font-size:12px;white-space:nowrap} .legend.muted span{white-space:normal} .legend i{display:inline-block;width:14px;height:3px;vertical-align:middle;margin-right:5px}
.legend i.box{height:10px;border-radius:2px}
table{border-collapse:collapse;width:100%;font-size:12px} td,th{text-align:left;padding:3px 6px;border-bottom:1px solid var(--grid);vertical-align:top}
code{font-size:12px}
"""


def _summary(r):
    """The summary with every amount of a correction as one that is enough, or with the words that it is not (enough.py)."""
    sm = r.get("summary")
    if not isinstance(sm, dict) or not isinstance(sm.get("lines"), list):
        return sm
    return {**sm, "lines": [enough.told(x, r) if isinstance(x, str) else x for x in sm["lines"]]}


def summary_lines(v):
    """The checker's own plain-language summary (mode-aware), when the result carries one."""
    sm = v.get("summary") or {}
    if not sm.get("lines"):
        return None
    lines = [x for x in sm["lines"] if not x.startswith("stroke checked")]
    head = [x for x in lines if not x.startswith("change:")][:2]
    rest = [x for x in lines if x not in head]
    out = head + [x for x in rest if x.startswith("change:")]
    ins = sm.get("inspect") or {}
    if ins.get("xyz_mm"):
        out.append(f"Inspect {str(ins.get('obstacle', '')).split('/')[-1]} near assembly XYZ {_xyz(ins['xyz_mm'])} mm"
                   + (f" ({ins['how']})" if ins.get("how") else ""))
    out += [x for x in rest if not x.startswith("change:")]
    out += ["Next: " + x for x in sm.get("next_steps") or []]
    return out


def usb_card(v):
    u = v.get("usb")
    if not u:
        return ""
    ap, seat = u.get("approach") or {}, u.get("seat") or {}
    rows = [f'<tr><th>receptacle</th><td>{_esc(", ".join(u.get("receptacle") or []))}</td></tr>',
            f'<tr><th>approach</th><td>starts at STEP offset {ap.get("start")} mm; '
            + ("plug outside every part\'s box" if ap.get("outside") else
               "<b>starts inside</b> the box of " + _esc(", ".join(ap.get("inside_boxes_of") or []))) + '</td></tr>',
            f'<tr><th>seat</th><td>seated_at {u.get("seated_at")} mm: '
            + ("reached (" + _esc(", ".join(f"{a.split('/')[-1]} on {b.split('/')[-1]}" for a, b, _ in seat.get("touching") or []))
               + " touching)" if seat.get("reached") else "<b>not reached</b>"
               + (f", {seat['short_by_mm']} mm short" if seat.get("short_by_mm") is not None else "")) + '</td></tr>']
    mrows = []
    for p in v["pairs"]:
        m = p.get("mating")
        if not m:
            continue
        mrows.append(f'<tr><td>{_esc(p["moving"])}</td><td>{p["status"]}</td><td>{_esc(m.get("certificate") or "none")}</td>'
                     f'<td>{_f(m.get("engagement_mm"), 3)}</td><td>{_f(m.get("lateral_fit_mm"), 3)}</td>'
                     f'<td>{_esc(m.get("sliding_contact") or "")}</td>'
                     f'<td>{_f(m.get("first_interference_stroke_mm"), 3)}</td></tr>')
    return ('<div class="card"><h2>USB mating</h2><table>' + "".join(rows) + '</table>'
            '<table><tr><th>plug solid</th><th>status</th><th>certificate</th><th>engagement, mm</th>'
            '<th>lateral fit, mm</th><th>sliding contact, stroke mm</th><th>first interference, stroke mm</th></tr>'
            + "".join(mrows) + '</table><p class="muted">Contact with the receptacle is allowed and interference '
            'never is. The clearance floor does not apply to the receptacle. A pair is clear only when proven: '
            '"separated" means the plug solid never reaches the receptacle\'s extent; "sections" means exact '
            'cross-sections along the axis show zero common volume over the whole stroke.</p></div>')


def render_html(v, bbox_of=lambda name: None):
    lim = v["limiting"]
    chart, legend = chart_svg(v)
    side = side_view_svg(v, bbox_of)
    ax = axis_label(v["direction"])[0]
    lead = summary_lines(v) or headline(v)
    dim = (v.get("summary") or {}).get("dimension")
    H = [f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{_esc(v["name"])}: {v["verdict"]}</title>'
         f'<style>{CSS}</style></head><body><div class="viz-root">',
         f'<div class="card"><h1><span class="badge {v["verdict"]}">{v["verdict"]}</span>{_esc(v["name"])}</h1>',
         "".join(f"<p>{_esc(s)}</p>" for s in lead),
         (f'<table><tr><th>what to change</th><td>{_esc(dim.get("part"))}: {_esc(dim.get("direction") or "see text")}, '
          f'{_f(dim.get("change_mm"), 3)} mm (overlap {_f(dim.get("overlap_mm"), 3)} mm, requirement '
          f'{dim.get("requirement_mm")} mm): this reaches the minimum alone, see the line "change" above</td></tr></table>' if dim else ""),
         f'<p class="muted">Motion {ax}, stroke {v["stroke"]:g} mm (STEP offset {v["s_lo"]:g} to {v["s_hi"]:g} mm along '
         f'the direction). Floor {v["floor"]} mm'
         + (f' ({_esc(v["basis"])})' if v.get("basis") else "")
         + f'; results within ±{v["band"]} mm of it are INCONCLUSIVE.</p></div>', usb_card(v),
         '<div class="card"><h2>Clearance along the stroke</h2>', chart,
         f'<div class="legend">{legend}</div><div class="legend muted">'
         '<span>solid + dots: the geometry kernel\'s distance at evaluated poses (sampled)</span>'
         + ('' if v.get("open") else '<span>dashed: proven lower bound between poses (clearance changes ≤ 1 mm per mm), never above what is proven</span>') + '</div>'
         '<div class="legend muted"><span><i class="box" style="background:var(--warn)"></i>below floor</span>'
         '<span><i class="box" style="background:var(--serious)"></i>touching</span>'
         '<span><i class="box" style="background:var(--crit)"></i>interference (overlap volume)</span>'
         '<span><i class="box" style="background:var(--win)"></i>end-of-travel window (allowed stop)</span>'
         '<span><i class="box" style="background:var(--unp)"></i>not proven</span></div></div>']
    if lim and lim["closest"]:
        c = lim["closest"]
        H.append('<div class="card"><h2>Witness at the worst pose</h2><table>'
                 f'<tr><th>pair</th><td>{_esc(lim["moving"])} / {_esc(lim["obstacle"])}</td></tr>'
                 f'<tr><th>stroke from start</th><td>{_f(c["stroke"])} mm (STEP offset {_f(c["travel"])} mm, '
                 f'translation {_xyz(c["translation"])})</td></tr>'
                 f'<tr><th>sampled distance</th><td>{_f(c["distance"])} mm'
                 + (f', overlap {_f(c["overlap"], 4)} mm³' if c["overlap"] else "") + '</td></tr>'
                 + (f'<tr><th>proven lower bound</th><td>{_low(lim["lower_bound"])} mm over the judged stroke</td></tr>' if not v.get("open") else "") +
                 f'<tr><th>point on {_esc(lim["obstacle"])}</th><td>{_xyz(c["p_obstacle"])} mm</td></tr>'
                 f'<tr><th>point on {_esc(lim["moving"])}</th><td>{_xyz(c["p_moving"])} mm (at the worst pose)</td></tr>'
                 '</table>')
        if side:
            H.append('<p class="muted">Side view: dashed outline = mover at motion start, filled = at the worst pose, '
                     'grey = obstacle bounding box, red dot = witness on the obstacle.</p>' + side)
        else:
            H.append('<p class="muted">No side view: part bounding boxes not available.</p>')
        H.append('</div>')
    rows = []
    for p in v["pairs"]:
        if p["pruned_bound"] is not None:
            rows.append(f'<tr><td>{_esc(p["obstacle"])}</td><td>{p["status"]}</td><td>not sampled: ≥ '
                        f'{_low(p["pruned_bound"])} mm by bounding box</td><td></td></tr>')
            continue
        cd = p["closest"]["distance"] if p["closest"] else None
        if p.get("mating"):
            m = p["mating"]
            rows.append(f'<tr><td>{_esc(p["obstacle"])} (receptacle, mating; {_esc(p["moving"])})</td>'
                        f'<td>{p["status"]}</td><td>fit {_f(m.get("lateral_fit_mm"), 3)} · engagement '
                        f'{_f(m.get("engagement_mm"), 3)}</td><td>{_esc(p["reason"])}</td></tr>')
            continue
        rows.append(f'<tr><td>{_esc(p["obstacle"])}{" (stop)" if p["allowed_contact"] else ""}</td><td>{p["status"]}</td>'
                    f'<td>sampled min {_f(cd)} · proven ≥ {_f(p["lower_bound"])}</td><td>{_esc(p["reason"])}</td></tr>')
    cv = v["coverage"]
    H.append('<div class="card"><h2>All pairs</h2><table><tr><th>obstacle</th><th>status</th><th>clearance, mm</th>'
             '<th>checker reason (STEP offsets)</th></tr>' + "".join(rows) + '</table>'
             f'<p class="muted">{cv.get("poses_evaluated")} poses over {cv.get("pairs_evaluated")} pair(s); '
             f'{cv.get("pairs_pruned")} pruned; {cv.get("unproven_intervals")} unproven interval(s). '
             f'{_esc(cv.get("method") or "")}</p>'
             f'<p class="muted">Rule {_esc(v["rule_file"])}<br>Assembly {_esc(v["assembly"])}</p></div>'
             '</div></body></html>')
    return "\n".join(H)


def step_bboxes(result):
    """bbox lookup by part path, read from the STEP files named in the result (via mc_init's
    loader adapter). Returns a function name -> bbox or None; never raises."""
    asm = result.get("assembly") or {}
    files = [f.get("file") for f in asm.get("files") or []] or [
        x.strip() for x in (asm.get("file") or "").split(" + ") if x.strip()]
    files = [f for f in files if f and os.path.exists(f)]
    try:
        from .init import inventory
        by = {}
        for p in inventory(files) if files else []:
            by.setdefault(p["path"], p["bbox"])
        return by.get
    except Exception as e:   # the side view is optional
        print(f"motioncheck report: no side view ({e})", file=sys.stderr)
        return lambda name: None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="motioncheck report", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("result")
    ap.add_argument("--no-geometry", action="store_true", help="skip reading the STEP files (no side view)")
    ap.add_argument("--out", required=True)
    o = ap.parse_args(argv)
    with open(o.result) as fh:
        res = json.load(fh)
    if res.get("kind") in ("motioncheck.project_result", "motioncheck.comparison"):
        from .project_report import render_any          # phase-3 project results and comparisons
        res = words.of_comparison(res) if res["kind"] == "motioncheck.comparison" else words.of_file(res)
        page = render_any(res)
        with open(o.out, "w") as fh:
            fh.write(words.out(words.page(page, words.doubtful(res)) if res["kind"] == "motioncheck.comparison" else page, res))
        print(words.fixes(((transitions.plain(res) if res["kind"] == "motioncheck.comparison" else res).get("summary") or {}).get("headline") or res["kind"]))
        print(f"wrote {o.out}")
        return 0
    res = words.of_file(res)
    v, names = normalize(res), words.doubtful(res)
    v["open"] = bool(names)                              # curved parts: there is no proven line to draw
    with open(o.out, "w") as fh:
        fh.write(words.out(words.page(render_html(v, (lambda n: None) if o.no_geometry else step_bboxes(res)), names), res))
    print("\n".join(([words.note(names)] if names else []) + words.lines((summary_lines(v) or headline(v))[:5], names)))
    print(f"wrote {o.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
