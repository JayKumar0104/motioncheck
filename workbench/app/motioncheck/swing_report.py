"""The swing card (phase10/SPEC.md 5): an HTML fragment with data-mc-panel="swing".

    render_swing(op_json) -> str

`op_json` is a procedure operation's JSON (with "requirement"), the per-requirement output (with "result"), or the
swing result itself (kind "swing"). Everything shown is escaped; the fragment uses the page's existing classes (blk,
badge, st, muted, neg) and adds none of its own. Phase-10 development feature.
"""
from __future__ import annotations

from .seat_report import _badge, _d, _e, _iv, _l, _low, _mm, _st


def _result_of(op_json):
    j = _d(op_json)
    if j.get("kind") == "swing" and "hinge" in j:
        return j, None
    q = _d(j.get("requirement")) if "requirement" in j else j
    return _d(q.get("result")), q


def _face(f):
    f = _d(f)
    if not f.get("solid"):
        return "n/a"
    extra = "".join(f" {k} {f[k]}" for k in ("cell", "region", "member") if f.get(k))
    return f"{f.get('solid')} face {f.get('face_index')}{extra}"


def _deg(x):
    return "n/a" if not isinstance(x, (int, float)) else f"{x:.4f}°"


def render_swing(op_json) -> str:
    r, q = _result_of(op_json)
    if not r:
        why = "the operation was not evaluated"
        if q and _l(q.get("reasons")):
            why += ": " + "; ".join(str(_d(x).get("code")) for x in _l(q.get("reasons"))[:3])
        return f'<div class="blk" data-mc-panel="swing"><h3>Swing</h3><p class="muted">{_e(why)}.</p></div>'
    path, req, h = _d(r.get("path")), _d(r.get("requirement")), _d(r.get("hinge"))
    ax = _d(h.get("axis"))
    H = ['<div class="blk" data-mc-panel="swing">',
         f"<h3>Swing {_badge(r.get('verdict'))} <span class=\"muted\">(phase-10 development feature)</span></h3>",
         f"<p>Rotation about hinge {_e(h.get('id'))} ({_e(h.get('moving'))} on {_e(h.get('base'))}) from "
         f"{_e(_deg(path.get('from_deg')))} to {_e(_deg(path.get('to_deg')))}; axis through {_e(ax.get('point_mm'))} along "
         f"{_e(ax.get('direction'))} ({_e(ax.get('source'))}); floor {_e(_mm(req.get('min_clearance_mm'), 3))}, band "
         f"{_e(_mm(req.get('band_mm'), 3))}, contact tolerance {_e(req.get('contact_floor_mm'))} mm. "
         f"<span class=\"muted\">{_e(path.get('frame'))}</span></p>",
         f"<p>Allowance: {_e(h.get('allowance'))}"
         + (f" (withheld because {_e(', '.join(_l(h.get('withheld_because'))))})" if h.get("withheld_because") else "")
         + "</p>", "<table><tr><th>interface</th><th>kind</th><th>status</th><th>moving face</th><th>base face</th>"
                   "<th>radius / offset</th><th>gap</th><th>area at start</th><th>contact possible</th></tr>"]
    for i in _l(h.get("interfaces")):
        i = _d(i)
        ro = i.get("radius_mm") if i.get("kind") == "cylinder" else i.get("offset_mm")
        H.append(f"<tr><td>{_e(i.get('name'))}</td><td>{_e(i.get('kind'))}</td><td>{_e(i.get('status'))}</td>"
                 f"<td>{_e(_face(i.get('moving_face')))}</td><td>{_e(_face(i.get('base_face')))}</td>"
                 f"<td>{_e(_mm(ro, 6))}</td><td>{_e(_mm(i.get('gap_mm'), 6))}</td>"
                 f"<td>{_e(i.get('area_start_mm2'))} mm²</td><td>{_e(_iv(i.get('contact_possible_deg')))}</td></tr>")
    H.append("</table>")
    seps = _l(h.get("separators"))
    if seps:
        H.append("<p><b>Separators</b>: " + _e("; ".join(
            f"{_d(s).get('index')}: {_d(s).get('kind')} "
            f"{_d(s).get('radius_mm') if _d(s).get('kind') == 'cylinder' else _d(s).get('offset_mm')} mm, moving "
            f"{_d(s).get('moving_side')}, exact {_d(s).get('exact')}" for s in seps)) + "</p>")
    st = _d(r.get("start"))
    H.append(f"<p><b>Start pose</b> ({_e(_deg(st.get('angle_deg')))}): common volume {_e(st.get('common_volume_mm3'))} "
             f"mm³; touching face pairs {_e(st.get('contact_classes'))} (information).</p>")
    for k, title in (("traces", "Interface traces (c1-c3)"), ("non_separated", "Non-separated cell pairs (d)"),
                     ("others", "Other obstacles (e)")):
        rows = _l(r.get(k))
        if not rows:
            continue
        H.append(f"<p><b>{title}</b></p><table><tr><th>pair</th><th>search</th><th>status</th><th>proved</th>"
                 "<th>angles / queries</th><th>closest</th></tr>")
        for x in rows[:40]:
            x = _d(x)
            cl = _d(x.get("closest"))
            ss = _d(x.get("search_stats"))
            who = (f"{x.get('moving_cell')} / {x.get('base_cell')}" if k != "others" else
                   f"{x.get('moving')} / {x.get('obstacle')}")
            H.append(f"<tr><td>{_e(who)}</td><td>{_e(x.get('search') or '')}</td><td>{_st(x.get('status'))}</td>"
                     f"<td>{_e(_low(x.get('certified_lower_bound_mm')))}</td>"
                     f"<td>{_e(ss.get('poses', x.get('poses')))} / {_e(ss.get('distance_queries'))}</td><td>"
                     + (f"{_e(_mm(cl.get('distance_mm')))} at {_e(_deg(cl.get('angle_deg')))}" if cl else "")
                     + "</td></tr>")
        H.append("</table>")
    ff, fu, lim = _d(r.get("first_failure")), _d(r.get("first_unproved")), _d(r.get("limiting"))
    if ff:
        fc = _d(ff.get("faces"))
        H.append(f"<p class=\"neg\"><b>First failure</b>: {_e(ff.get('kind'))} at {_e(_deg(ff.get('angle_deg')))} "
                 f"(stretch {_e(_iv(ff.get('interval_deg')))} deg), {_e(_face(fc.get('moving')))} against "
                 f"{_e(_face(fc.get('base') or fc.get('obstacle')))}, {_e(_mm(ff.get('distance_mm'), 6))}</p>")
    elif fu:
        H.append(f"<p><b>First unproved</b>: {_e(fu.get('code'))} over {_e(_iv(fu.get('interval_deg')))} deg</p>")
    if lim:
        fc = _d(lim.get("faces"))
        H.append(f"<p><b>Limiting</b> ({_e(lim.get('criterion'))}, {_e(lim.get('search'))}): "
                 f"{_e(_face(fc.get('moving')))} against {_e(_face(fc.get('base') or fc.get('obstacle')))}, "
                 f"{_e(_mm(lim.get('worst_observed_mm'), 6))} at {_e(_deg(lim.get('at_deg')))}, proved ≥ "
                 f"{_e(_mm(lim.get('proved_bound_mm'), 6))}</p>")
    tb = _l(r.get("travel_bounds"))
    if tb:
        H.append(f"<p class=\"muted\">Travel bounds: {len(tb)} evaluated channel(s); the largest bound used "
                 f"{_e(max((_d(t).get('lipschitz_used_mm_per_rad') or 0) for t in tb))} mm/rad (rows in the result "
                 "JSON).</p>")
    rv = _d(r.get("reverse"))
    H.append(f"<p><b>Reverse</b> ({_e(rv.get('status'))}): {_e(rv.get('claim'))}</p>")
    for c in _l(r.get("claims")):
        H.append(f"<p><b>Claim</b>: {_e(c)}</p>")
    H.append("<p class=\"muted\">Not claimed: " + _e("; ".join(str(x) for x in _l(r.get("not_claimed")))) + "</p>")
    H.append("</div>")
    return "".join(H)


__all__ = ["render_swing"]
