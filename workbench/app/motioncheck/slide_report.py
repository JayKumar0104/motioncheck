"""The slide card (phase9/SPEC.md 5): an HTML fragment with data-mc-panel="slide".

    render_slide(op_json) -> str

`op_json` is a procedure operation's JSON (with "requirement"), the per-requirement output (with "result"), or the
slide result itself (kind "slide"). Everything shown is escaped; the fragment uses the page's existing classes (blk,
badge, st, muted, neg) and adds none of its own. Phase-9 development feature.
"""
from __future__ import annotations

from .seat_report import _badge, _d, _e, _iv, _l, _low, _mm, _st


def _result_of(op_json):
    j = _d(op_json)
    if j.get("kind") == "slide" and "guide" in j:
        return j, None
    q = _d(j.get("requirement")) if "requirement" in j else j
    return _d(q.get("result")), q


def _face(f):
    f = _d(f)
    if not f.get("solid"):
        return "n/a"
    extra = "".join(f" {k} {f[k]}" for k in ("cell", "prism", "member") if f.get(k))
    return f"{f.get('solid')} face {f.get('face_index')}{extra}"


def render_slide(op_json) -> str:
    r, q = _result_of(op_json)
    if not r:
        why = "the operation was not evaluated"
        if q and _l(q.get("reasons")):
            why += ": " + "; ".join(str(_d(x).get("code")) for x in _l(q.get("reasons"))[:3])
        return f'<div class="blk" data-mc-panel="slide"><h3>Slide</h3><p class="muted">{_e(why)}.</p></div>'
    path, req, g = _d(r.get("path")), _d(r.get("requirement")), _d(r.get("guide"))
    H = ['<div class="blk" data-mc-panel="slide">',
         f"<h3>Slide {_badge(r.get('verdict'))} <span class=\"muted\">(phase-9 development feature)</span></h3>",
         f"<p>Straight slide along u = {_e(path.get('direction'))} from t = 0 (the CAD pose) to t = "
         f"{_e(path.get('to_mm'))} mm on guide {_e(g.get('id'))} ({_e(g.get('moving'))} on {_e(g.get('base'))}); floor "
         f"{_e(_mm(req.get('min_clearance_mm'), 3))}, band {_e(_mm(req.get('band_mm'), 3))}, contact tolerance "
         f"{_e(req.get('contact_floor_mm'))} mm. <span class=\"muted\">{_e(path.get('frame'))}</span></p>",
         f"<p>Allowance: {_e(g.get('allowance'))}"
         + (f" (withheld because {_e(', '.join(_l(g.get('withheld_because'))))})" if g.get("withheld_because") else "")
         + "</p>", "<table><tr><th>pair</th><th>plane</th><th>status</th><th>moving face</th><th>base face</th>"
                   "<th>gap</th><th>area t=0 / t=T</th><th>contact possible t</th></tr>"]
    for p in _l(g.get("pairs")):
        p = _d(p)
        H.append(f"<tr><td>{_e(p.get('name'))}</td><td>{_e(p.get('plane'))}</td><td>{_e(p.get('status'))}</td>"
                 f"<td>{_e(_face(p.get('moving_face')))}</td><td>{_e(_face(p.get('base_face')))}</td>"
                 f"<td>{_e(_mm(p.get('gap_mm'), 6))}</td><td>{_e(p.get('area_start_mm2'))} / {_e(p.get('area_end_mm2'))}"
                 f" mm²</td><td>{_e(_iv(p.get('contact_possible_t_mm')))}</td></tr>")
    H.append("</table>")
    st = _d(r.get("start"))
    H.append(f"<p><b>Start pose</b>: common volume {_e(st.get('common_volume_mm3'))} mm³; touching face pairs "
             f"{_e(st.get('contact_classes'))} (information).</p>")
    for k, title in (("traces", "Guide traces (c1-c3)"), ("non_separated", "Non-separated cell pairs (d)"),
                     ("others", "Other obstacles (e)")):
        rows = _l(r.get(k))
        if not rows:
            continue
        H.append(f"<p><b>{title}</b></p><table><tr><th>pair</th><th>search</th><th>status</th><th>proved</th>"
                 "<th>closest</th></tr>")
        for x in rows[:40]:
            x = _d(x)
            cl = _d(x.get("closest"))
            who = (f"{x.get('moving_cell')} / {x.get('base_cell')}" if k != "others" else
                   f"{x.get('moving')} / {x.get('obstacle')}")
            H.append(f"<tr><td>{_e(who)}</td><td>{_e(x.get('search') or '')}</td><td>{_st(x.get('status'))}</td>"
                     f"<td>{_e(_low(x.get('certified_lower_bound_mm')))}</td><td>"
                     + (f"{_e(_mm(cl.get('distance_mm')))} at t = {_e(cl.get('t_mm'))}" if cl else "") + "</td></tr>")
        H.append("</table>")
    ff, fu, lim = _d(r.get("first_failure")), _d(r.get("first_unproved")), _d(r.get("limiting"))
    if ff:
        fc = _d(ff.get("faces"))
        H.append(f"<p class=\"neg\"><b>First failure</b>: {_e(ff.get('kind'))} at t = {_e(ff.get('t_mm'))} mm "
                 f"(stretch {_e(_iv(ff.get('interval_mm')))}), {_e(_face(fc.get('moving')))} against "
                 f"{_e(_face(fc.get('base') or fc.get('obstacle')))}, {_e(_mm(ff.get('distance_mm'), 6))}</p>")
    elif fu:
        H.append(f"<p><b>First unproved</b>: {_e(fu.get('code'))} over t = {_e(_iv(fu.get('interval_mm')))} mm</p>")
    if lim:
        fc = _d(lim.get("faces"))
        H.append(f"<p><b>Limiting</b> ({_e(lim.get('criterion'))}, {_e(lim.get('search'))}): "
                 f"{_e(_face(fc.get('moving')))} against {_e(_face(fc.get('base') or fc.get('obstacle')))}, "
                 f"{_e(_mm(lim.get('worst_observed_mm'), 6))} at t = {_e(lim.get('at_t_mm'))} mm, proved ≥ "
                 f"{_e(_mm(lim.get('proved_bound_mm'), 6))}</p>")
    rv = _d(r.get("reverse"))
    H.append(f"<p><b>Reverse</b> ({_e(rv.get('status'))}): {_e(rv.get('claim'))}</p>")
    for c in _l(r.get("claims")):
        H.append(f"<p><b>Claim</b>: {_e(c)}</p>")
    H.append("<p class=\"muted\">Not claimed: " + _e("; ".join(str(x) for x in _l(r.get("not_claimed")))) + "</p>")
    H.append("</div>")
    return "".join(H)


__all__ = ["render_slide"]
