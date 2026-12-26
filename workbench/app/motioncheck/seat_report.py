"""The lift-off card (phase6/SPEC.md 2.5): an HTML fragment with data-mc-panel="lift-off".

    render_lift_off(op_json) -> str

`op_json` is a procedure operation's JSON (with "requirement"), the per-requirement output (with "result"), or the
lift-off result itself (kind "lift_off"). Everything shown is escaped. The fragment uses the page's existing classes
(blk, badge, st, muted, neg, n, kv) and adds none of its own.
"""
from __future__ import annotations

import html
import math

from . import bounds, overlaps

VERDICTS = ("PASS", "FAIL", "INCONCLUSIVE")


def _e(s):
    return html.escape("" if s is None else str(s), quote=True)


def _d(x):
    return x if isinstance(x, dict) else {}


def _l(x):
    return x if isinstance(x, list) else []


def _num(x):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def _mm(x, n=4):
    v = _num(x)
    return "n/a" if v is None else f"{v:.{n}f} mm"


def _low(x, n=4):
    """A proven lower bound in a cell of its own (bounds.lower_text). In a sentence with "proven" before it the number is `_mm`'s: words.low reads the sentence."""
    v = _num(x)
    return "n/a" if v is None else f"{bounds.lower_text(v, n)} mm"


def _st(v):
    cls = v if v in VERDICTS else "NA"
    return f'<span class="st {cls}">{_e(v if v else "not evaluated")}</span>'


def _badge(v):
    cls = v if v in VERDICTS else "NA"
    return f'<span class="badge {cls}">{_e(v if v else "n/a")}</span>'


def _face(f):
    f = _d(f)
    if not f.get("solid"):
        return "n/a"
    return f"{f.get('solid')} face {f.get('face_index')}"


def _outward(iv, way=None):
    """A bracket as wide as the rounding of its two stations allows: the place that it is about lies in it."""
    return list(overlaps.outward(*iv, digits=4, way=way)) if len(_l(iv)) == 2 and None not in map(_num, iv) else iv


def _iv(iv):
    iv = _l(iv)
    if len(iv) != 2:
        return "n/a"
    a, b = (_num(x) for x in iv)
    if a is None or b is None:
        return _e(iv)
    return f"t = {a:.4f} .. {b:.4f} mm"


def _xyz(p):
    p = _l(p)
    if len(p) != 3 or any(_num(c) is None for c in p):
        return "n/a"
    return "(" + ", ".join(f"{float(c):.3f}" for c in p) + ")"


def _result_of(op_json):
    j = _d(op_json)
    if j.get("kind") == "lift_off" and "seat" in j:
        return j, None
    q = _d(j.get("requirement")) or j
    return _d(q.get("result")), q


def _seat_html(seat):
    rows = []
    for p in _l(seat.get("pairs")):
        p = _d(p)
        mf, bf = _d(p.get("moving_face")), _d(p.get("base_face"))
        rows.append(
            f"<tr><td>{_e(p.get('name'))}</td><td>{_e(p.get('status'))}</td>"
            f"<td>{_e(_face(mf))} ({_e(mf.get('status'))}, {_e(mf.get('surface') or 'n/a')}, "
            f"{_e(_mm(mf.get('area_mm2'), 3))}&sup2;)</td>"
            f"<td>{_e(_face(bf))} ({_e(bf.get('status'))}, {_e(bf.get('surface') or 'n/a')}, "
            f"{_e(_mm(bf.get('area_mm2'), 3))}&sup2;)</td>"
            f"<td class=\"n\">{_e(_mm(p.get('contact_area_mm2'), 4))}&sup2;</td>"
            f"<td class=\"n\">{_e(_mm(p.get('offset_mm'), 6))}</td>"
            f"<td class=\"muted\">{_e(p.get('message'))}</td></tr>")
    allow = seat.get("allowance")
    why = ", ".join(_l(seat.get("withheld_because")))
    lv = [_d(x) for x in _l(seat.get("levels"))]          # phase8/SPEC.md 1.2: declared levels
    lvh = ""
    if lv:
        lvh = ("<table><tr><th>level</th><th>declared offset</th><th>gap</th><th>measured moving / base offset</th>"
               "<th>pairs</th><th>status</th></tr>" + "".join(
                   f"<tr><td>{_e(x.get('name'))}</td><td class=\"n\">{_e(_mm(x.get('offset_mm'), 6))}</td>"
                   f"<td class=\"n\">{_e(_mm(x.get('gap_mm'), 6))}</td>"
                   f"<td class=\"n\">{_e(_mm(x.get('measured_moving_offset_mm'), 6))} / "
                   f"{_e(_mm(x.get('measured_base_offset_mm'), 6))}</td>"
                   f"<td>{_e(', '.join(map(str, _l(x.get('pairs')))))}</td>"
                   f"<td class=\"{'' if x.get('status') == 'seated' else 'neg'}\">{_e(x.get('status'))}</td></tr>"
                   for x in lv) + "</table>")
    return (f"<p>Seat <b>{_e(seat.get('id'))}</b>: {_e(seat.get('moving'))} on {_e(seat.get('base'))}, normal "
            f"{_e(_xyz(seat.get('normal')))}, seat plane x&middot;n = {_e(_mm(seat.get('plane_offset_mm'), 6))}. "
            f"Allowance for intended contact: <b class=\"{'' if allow == 'granted' else 'neg'}\">{_e(allow)}</b>"
            + (f" ({_e(why)})" if why else "") + "</p>"
            + lvh +
            "<table><tr><th>pair</th><th>status</th><th>moving face</th><th>base face</th><th>overlap</th>"
            "<th>offset</th><th>measured</th></tr>" + "".join(rows) + "</table>")


def _seated_html(st, way=None):
    st = _d(st)
    contacts = _l(st.get("contacts"))
    cls = {}
    for c in contacts:
        cls[_d(c).get("class")] = cls.get(_d(c).get("class"), 0) + 1
    shown = [c for c in contacts if _d(c).get("class") != "patch_boundary"][:12]
    rows = "".join(
        f"<tr><td>{_e(_face(c.get('moving_face')))}</td><td>{_e(_face(c.get('base_face')))}</td>"
        f"<td class=\"{'neg' if c.get('class') in ('undeclared', 'penetration') else ''}\">{_e(c.get('class'))}"
        f"{' (sliding)' if c.get('sliding') else ''}</td><td>{_e(_xyz(c.get('witness_mm')))}</td>"
        f"<td class=\"n\">{_e(_mm(c.get('area_mm2'), 4)) if c.get('area_mm2') is not None else ''}</td></tr>"
        for c in (_d(x) for x in shown))
    pen = _d(st.get("penetration"))
    lim = _d(st.get("limiting_local_pair"))
    out = [f"<p><b>Seated pose (t = 0)</b> {_st(st.get('status'))}: common volume "
           f"{_e(_mm(st.get('common_volume_mm3'), 6))}&sup3; (Boolean {'ok' if st.get('boolean_ok') else 'failed'}); "
           f"{len(contacts)} touching face pair(s): " + _e(", ".join(f"{k} {v}" for k, v in cls.items()) or "none")
           + "</p>"]
    if pen:
        out.append(f"<p class=\"neg\">Penetration: {_e(_mm(pen.get('common_volume_mm3'), 6))}&sup3; at t = 0, "
                   f"overlapping stretch {_e(_iv(pen.get('interval_mm')))} (end between "
                   f"{_e(_iv(_outward(pen.get('end_bracket_mm'), way)))}); {len(_l(_d(pen.get('faces')).get('pairs')))} face pair(s) "
                   "bound the overlap</p>")
    if rows:
        out.append("<table><tr><th>moving face</th><th>base face</th><th>class</th><th>witness</th><th>area</th></tr>"
                   + rows + "</table>")
    if lim:
        out.append(f"<p>Nearest other face pair at the seated pose: {_e(_face(lim.get('moving_face')))} / "
                   f"{_e(_face(lim.get('base_face')))}, {_e(_mm(lim.get('distance_mm'), 6))} at "
                   f"{_e(_xyz(lim.get('base_xyz_mm')))}"
                   + (" (separated by the seat plane: it only opens during the lift)" if lim.get("separated") else "")
                   + "</p>")
    elif st.get("note"):
        out.append(f"<p class=\"muted\">{_e(st.get('note'))}</p>")
    return "".join(out)


def _stage_row(name, blk, floor_key="floor_mm"):
    blk = _d(blk)
    c = _d(blk.get("closest"))
    near = ""
    if c:
        near = (f"{_mm(c.get('distance_mm'))} at t = {_e(c.get('t_mm'))} mm"
                + (f" ({_face(_d(c.get('faces')).get('moving'))} / "
                   f"{_face(_d(c.get('faces')).get('base') or _d(c.get('faces')).get('obstacle'))})"
                   if c.get("faces") else ""))
    return (f"<tr><td>{_e(name)}</td><td>{_e(_iv(blk.get('interval_mm')))}</td>"
            f"<td class=\"n\">{_e(_mm(blk.get(floor_key)))}</td><td>{_st(blk.get('status'))}</td>"
            f"<td class=\"n\">{_e(_low(blk.get('certified_lower_bound_mm')))}</td><td>{_e(near)}</td></tr>")


def render_lift_off(op_json) -> str:
    """The lift-off card: seat pairs, allowance, seated-pose contacts and local gaps, the near-seat, clear-segment and
    other-obstacle proofs, the first failure or first unproved interval in the lift direction, the limiting pair,
    the reverse claim and the witnesses."""
    r, q = _result_of(op_json)
    if not r:
        why = "the operation was not evaluated"
        if q and _l(q.get("reasons")):
            why += ": " + "; ".join(str(_d(x).get("code")) for x in _l(q.get("reasons"))[:3])
        return f'<div class="blk" data-mc-panel="lift-off"><h3>Lift-off</h3><p class="muted">{_e(why)}.</p></div>'
    path, req = _d(r.get("path")), _d(r.get("requirement"))
    H = ['<div class="blk" data-mc-panel="lift-off">',
         f"<h3>Lift-off {_badge(r.get('verdict'))}</h3>",
         f"<p>Straight lift along the seat normal {_e(_xyz(path.get('direction')))} from t = 0 (the CAD-seated pose) "
         f"to t = {_e(path.get('to_mm'))} mm; near-seat interval [0, {_e(path.get('near_seat_mm'))}] mm with local "
         f"floor {_e(_mm(req.get('near_seat_floor_mm'), 3))}, floor {_e(_mm(req.get('min_clearance_mm'), 3))} beyond "
         f"it and to every other solid that this check was made against (band {_e(_mm(req.get('band_mm'), 3))}). "
         f"<span class=\"muted\">{_e(path.get('frame'))}</span></p>"]
    if path.get("requested_direction") is not None:
        H.append(f"<p>requested direction: {_e(_xyz(path.get('requested_direction')))}</p>")
    if r.get("variation"):                  # phase7/SPEC.md 2.5: the verdict comes from the variation proof
        H.append(render_variation(r.get("variation")))
        nom = _d(r.get("nominal"))
        H.append(f"<p class=\"muted\"><b>Nominal configuration</b> (phase-6 certificate, verdict "
                 f"{_e(nom.get('verdict'))}): {_e(nom.get('note'))}. The blocks below describe it.</p>")
    H.append(_seat_html(_d(r.get("seat"))))
    H.append(_seated_html(r.get("seated"), (path.get("from_mm") or 0.0, path.get("to_mm"))))
    sep = _d(r.get("separation"))
    if sep.get("claim"):
        H.append(f"<p><b>Seat-plane separation</b>: {_e(sep.get('claim'))}</p>")
    split = [_d(x) for x in _l(sep.get("solids_split"))]
    pp = [_d(x) for x in _l(sep.get("piece_pairs"))]       # phase8/SPEC.md 1.3: slab pieces of a multi-level seat
    if pp:
        H.append("<table><tr><th>moving piece</th><th>base piece</th><th>s (min_p - max_q)</th><th>separated</th></tr>"
                 + "".join(f"<tr><td>{_e(' slab '.join(map(str, _l(x.get('moving')))))}</td>"
                           f"<td>{_e(' slab '.join(map(str, _l(x.get('base')))))}</td>"
                           f"<td class=\"n\">{_e(_mm(x.get('s_mm'), 6))}</td>"
                           f"<td>{'yes' if x.get('separated') else 'no (searched)'}</td></tr>" for x in pp)
                 + "</table>")
        split = []
    if split:
        H.append("<table><tr><th>solid split at the seat plane</th><th>role</th><th>above</th><th>below</th>"
                 "<th>verified</th></tr>" + "".join(
                     f"<tr><td>{_e(x.get('solid'))}</td><td>{_e(x.get('role'))}</td>"
                     f"<td class=\"n\">{_e(_mm(x.get('above_mm3'), 3))}&sup3;</td>"
                     f"<td class=\"n\">{_e(_mm(x.get('below_mm3'), 3))}&sup3;</td>"
                     f"<td class=\"{'' if x.get('ok') else 'neg'}\">{'yes' if x.get('ok') else _e('; '.join(map(str, _l(x.get('problems')))))}</td></tr>"
                     for x in split) + "</table>")
    rows = [_stage_row("near-seat (non-separated face pairs)", r.get("near_seat")),
            _stage_row("clear segment (base)", r.get("clear_segment"))]
    span = _iv([path.get("from_mm"), path.get("to_mm")])
    pruned = []
    for o in _l(r.get("others")):
        o = _d(o)
        if o.get("pruned_bound_mm") is not None and not o.get("closest"):
            pruned.append(o)
            continue
        c = _d(o.get("closest"))
        near = (f"{_mm(c.get('distance_mm'))} at t = {c.get('t_mm')} mm" if c else _e(o.get("note") or ""))
        rows.append(f"<tr><td>other: {_e(o.get('obstacle'))}</td><td>{_e(span)}</td>"
                    f"<td class=\"n\">{_e(_mm(req.get('min_clearance_mm')))}</td><td>{_st(o.get('status'))}</td>"
                    f"<td class=\"n\">{_e(_low(o.get('certified_lower_bound_mm')))}</td><td>{_e(near)}</td></tr>")
    if pruned:
        b = min(_num(o.get("pruned_bound_mm")) for o in pruned)
        rows.append(f"<tr><td>{len(pruned)} other solid(s), clear by the bounding box of the swept path</td>"
                    f"<td>{_e(span)}</td><td class=\"n\">{_e(_mm(req.get('min_clearance_mm')))}</td><td>{_st('PASS')}</td>"
                    f"<td class=\"n\">{_e(_low(b))}</td><td class=\"muted\">"
                    f"{_e(', '.join(str(o.get('obstacle')) for o in pruned[:8]))}"
                    f"{' ...' if len(pruned) > 8 else ''}</td></tr>")
    H.append("<table><tr><th>proof</th><th>interval</th><th>floor</th><th>status</th><th>proven &ge;</th>"
             "<th>closest evaluated</th></tr>" + "".join(rows) + "</table>")
    ns = _d(r.get("near_seat"))
    if _l(ns.get("excluded_pairs")):
        H.append(f"<p class=\"muted\">{len(_l(ns.get('excluded_pairs')))} touching non-separated face pair(s) are left "
                 "out of the near-seat search (sliding contact or an unclassified contact; not certified)</p>")
    ff, fu, lim = _d(r.get("first_failure")), _d(r.get("first_unproved")), _d(r.get("limiting"))
    if ff:
        H.append(f"<p class=\"neg\"><b>First failure in the lift direction</b>: {_e(ff.get('kind'))} at t = "
                 f"{_e(ff.get('t_mm'))} mm ({_e(ff.get('stage'))}), stretch {_e(_iv(ff.get('interval_mm')))}, bracket "
                 f"{_e(_iv(_outward(ff.get('bracket_mm'), (path.get('from_mm') or 0.0, path.get('to_mm')))))}, pair {_e(' | '.join(_l(ff.get('pair'))))}"
                 + (f", distance {_e(_mm(ff.get('distance_mm'), 6))}" if ff.get("distance_mm") is not None else "")
                 + (f", common volume {_e(_mm(ff.get('common_volume_mm3'), 6))}&sup3;"
                    if ff.get("common_volume_mm3") is not None else "")
                 + (f"; witness {_e(ff.get('witness_id'))}" if ff.get("witness_id") else "") + "</p>")
    if fu:
        H.append(f"<p><b>First unproved interval</b>: {_e(_iv(fu.get('interval_mm')))} ({_e(fu.get('code'))}, "
                 f"{_e(fu.get('stage'))}" + (f", pair {_e(' | '.join(_l(fu.get('pair'))))}" if fu.get("pair") else "")
                 + ")</p>")
    if lim:
        H.append(f"<p><b>Limiting</b> ({_e(lim.get('criterion'))}): {_e(' | '.join(_l(lim.get('pair'))))}, "
                 f"{_e(_mm(lim.get('worst_observed_mm'), 6))} at t = {_e(lim.get('at_t_mm'))} mm"
                 + (f", proven &ge; {_e(_mm(lim.get('proved_bound_mm'), 6))}" if lim.get("proved_bound_mm") is not None
                    else "") + "</p>")
    rv = _d(r.get("reverse"))
    if rv:
        H.append(f"<p><b>Reverse</b> {_st(rv.get('status'))}: {_e(rv.get('claim'))}</p>")
    reasons = [_d(x) for x in _l(r.get("reasons"))]
    if reasons:
        H.append("<ul>" + "".join(
            f"<li class=\"{'neg' if x.get('status') == 'FAIL' else ''}\">{_e(x.get('status'))} {_e(x.get('code'))}: "
            f"{_e(x.get('message'))}</li>" for x in reasons[:12]) + "</ul>")
    for c in _l(r.get("claims")):
        H.append(f"<p>Claim: {_e(c)}</p>")
    if _l(r.get("not_claimed")):
        H.append(f"<p class=\"muted\">Not claimed: {_e('; '.join(map(str, _l(r.get('not_claimed')))))}</p>")
    ws = _l((q or {}).get("witnesses")) if q else []
    if ws:
        H.append("<p>Witnesses (<code>motioncheck replay RESULT.json --witness ID</code>):</p><ul>" + "".join(
            f"<li>{_e(_d(w).get('id'))}: {_e(_d(w).get('kind'))} at t = {_e(_d(_d(w).get('pose')).get('t_mm'))} mm, "
            f"distance {_e(_mm(_d(_d(w).get('expected')).get('distance_mm'), 6))}"
            + (f", common volume {_e(_mm(_d(_d(w).get('expected')).get('common_volume_mm3'), 6))}&sup3;"
               if _d(_d(w).get("expected")).get("common_volume_mm3") is not None else "")
            + (f", claim {_e(_d(_d(w).get('expected')).get('claim'))}" if _d(_d(w).get("expected")).get("claim") else "")
            + (f" <span class=\"neg\">error: {_e(_d(w).get('error'))}</span>" if _d(w).get("error") else "")
            + "</li>" for w in ws) + "</ul>")
    elif _l(r.get("witnesses")):
        H.append(f"<p>Witnesses: {_e(', '.join(map(str, _l(r.get('witnesses')))))}</p>")
    H.append("</div>")
    return "".join(H)


def _num_txt(x):
    v = _num(x)
    return "n/a" if v is None else f"{v:g}"


def _cfg(c):
    c = _d(c)
    if not c:
        return "n/a"
    return "&sigma; " + _e(_num_txt(c.get("shared_mm"))) + "".join(
        f", e<sub>{_e(k)}</sub> {_e(_num_txt(v))}" for k, v in _d(c.get("pairs")).items())


def _piv(iv, coord):
    iv = _l(iv)
    if len(iv) != 2 or any(_num(x) is None for x in iv):
        return "n/a"
    return f"{coord} = {float(iv[0]):.4f} .. {float(iv[1]):.4f} mm"


def render_variation(v) -> str:
    """The height-variation panel (phase7/SPEC.md 2.5): the test-value label, the seating table (which support can
    establish the start, gap ranges, requirement status), the split, the proofs (supports over u, the rest of the base
    and the other solids over s) and the first failure or first unproved stretch."""
    v = _d(v)
    H = [f'<div class="blk" data-mc-panel="lift-off-variation"><h3>Height variation {_badge(v.get("verdict"))}</h3>']
    lab = v.get("label")
    H.append(f"<p><b class=\"{'neg' if v.get('source') == 'test_value' else ''}\">{_e(lab)}</b>. Model: "
             f"{_e(v.get('model'))}; start <b>{_e(v.get('start'))}</b>; shared &sigma; in {_e(_l(v.get('shared_mm')))} mm; "
             f"{_e(v.get('box_corners'))} corner(s). Basis: {_e(v.get('basis'))}</p>")
    st = _d(v.get("seating"))
    if st:
        rows = "".join(
            f"<tr><td>{_e(p.get('name'))}</td><td>{_e(p.get('contact'))}</td>"
            f"<td class=\"n\">{_e(_l(p.get('delta_range_mm')))}</td>"
            f"<td>{'yes' if p.get('can_establish') else 'no'}</td>"
            f"<td class=\"n\">{_e(_l(p.get('gap_range_mm')))}</td>"
            f"<td class=\"{'neg' if p.get('requirement_met') is False else ''}\">"
            f"{_e('met' if p.get('requirement_met') else 'unmet' if p.get('requirement_met') is False else 'not checked')}"
            f"</td><td>{_cfg(_d(p.get('worst')).get('configuration'))}, s0 {_e(_d(p.get('worst')).get('s0_mm'))} mm, "
            f"established by {_e(', '.join(_l(_d(p.get('worst')).get('established_by'))) or 'none')}</td></tr>"
            for p in (_d(x) for x in _l(st.get("pairs"))))
        H.append(f"<p><b>Seating</b> ({_e(st.get('start'))}): requirement: required supports within "
                 f"{_e(_mm(st.get('requirement_mm'), 3))} at the determined pose; status "
                 f"<b class=\"{'neg' if st.get('status') != 'met' else ''}\">{_e(st.get('status'))}</b>; s0 in "
                 f"{_e(_l(st.get('s0_range_mm')))} mm. <span class=\"muted\">{_e(st.get('arithmetic'))}</span></p>"
                 "<table><tr><th>support</th><th>contact</th><th>&delta; range (mm)</th><th>can establish</th>"
                 "<th>gap range (mm)</th><th>requirement</th><th>worst configuration</th></tr>" + rows + "</table>")
        cs = [_d(c) for c in _l(st.get("corners"))]
        if cs:
            H.append(f"<table><tr><th>corner ({_e(st.get('corners_listed'))})</th><th>s0</th><th>established by</th>"
                     "<th>gaps (mm)</th><th>requirement</th></tr>" + "".join(
                         f"<tr><td>{_cfg(c.get('configuration'))}</td><td class=\"n\">{_e(c.get('s0_mm'))}</td>"
                         f"<td>{_e(', '.join(_l(c.get('established_by'))) or 'none')}</td>"
                         f"<td>{_e(', '.join(f'{k} {g:g}' for k, g in _d(c.get('gaps_mm')).items() if _num(g) is not None))}</td>"
                         f"<td>{'met' if c.get('requirement_met') else '<span class=\"neg\">unmet</span>'}</td></tr>"
                         for c in cs[:32]) + "</table>")
    sp = _d(v.get("split"))
    if sp:
        H.append(f"<p><b>Rigid-column split</b> ({'verified' if sp.get('verified') else 'not verified'}): base "
                 f"{_e(_mm(sp.get('base_volume_mm3'), 3))}&sup3; = rest {_e(_mm(sp.get('rest_volume_mm3'), 3))}&sup3; + "
                 + _e(", ".join(f"{_d(c).get('pair')} {_mm(_d(c).get('volume_mm3'), 3)}^3" for c in _l(sp.get("columns"))))
                 + f"; prisms {_e(_mm(sp.get('prism_depth_mm'), 3))} deep</p>")
    P = _d(v.get("proofs"))
    rows = []
    for e in (_d(x) for x in _l(P.get("supports"))):
        c = _d(e.get("closest"))
        rows.append(f"<tr><td>{_e(e.get('piece'))}</td><td>{_e(_piv(e.get('u_range_mm'), 'u'))}</td>"
                    f"<td>{_st(e.get('status'))}</td><td class=\"n\">{_e(_low(e.get('certified_lower_bound_mm')))}</td>"
                    f"<td>{_e(_mm(c.get('distance_mm')) + ' at u = ' + str(c.get('u_mm')) + ' mm' if c else '')}"
                    + (" (can establish)" if e.get("can_establish") else " (never establishes)") + "</td></tr>")
    br = _d(P.get("base_rest"))
    if br:
        c = _d(br.get("closest"))
        rows.append(f"<tr><td>base_rest</td><td>{_e(_piv(br.get('s_range_mm'), 's'))}</td><td>{_st(br.get('status'))}</td>"
                    f"<td class=\"n\">{_e(_low(br.get('certified_lower_bound_mm')))}</td>"
                    f"<td>{_e(_mm(c.get('distance_mm')) + ' at s = ' + str(c.get('s_mm')) + ' mm' if c else '')}</td></tr>")
    for e in (_d(x) for x in _l(P.get("others"))):
        c = _d(e.get("closest"))
        rows.append(f"<tr><td>{_e(e.get('piece'))}</td><td>{_e(_piv(e.get('s_range_mm'), 's'))}</td>"
                    f"<td>{_st(e.get('status'))}</td><td class=\"n\">{_e(_low(e.get('certified_lower_bound_mm')))}</td>"
                    f"<td>{_e(_mm(c.get('distance_mm')) + ' at s = ' + str(c.get('s_mm')) + ' mm' if c else e.get('note') or '')}"
                    "</td></tr>")
    if rows:
        fl = _d(v.get("floors"))
        H.append(f"<p><b>Proofs</b> over the whole box (near-seat floor {_e(_mm(fl.get('near_seat_floor_mm'), 3))} for t "
                 f"&lt; {_e(fl.get('near_seat_mm'))} mm, floor {_e(_mm(fl.get('min_clearance_mm'), 3))} beyond and to "
                 "the other solids that this check was made against):</p><table><tr><th>piece</th><th>interval</th><th>status</th><th>proven &ge;</th>"
                 "<th>closest evaluated</th></tr>" + "".join(rows) + "</table>")
    ff, fu = _d(v.get("first_failure")), _d(v.get("first_unproved"))
    if ff:
        H.append(f"<p class=\"neg\"><b>First failure</b>: {_e(ff.get('kind'))} on {_e(ff.get('piece'))} at "
                 + _e(f"u = {ff['u_mm']} mm" if ff.get("u_mm") is not None else f"s = {ff.get('s_mm')} mm")
                 + f", configuration {_cfg(ff.get('configuration'))}, s0 {_e(ff.get('s0_mm'))} mm, t {_e(ff.get('t_mm'))} mm"
                 + (f", distance {_e(_mm(ff.get('distance_mm'), 6))}" if ff.get("distance_mm") is not None else "")
                 + (f", common volume {_e(_mm(ff.get('common_volume_mm3'), 6))}&sup3;"
                    if (_num(ff.get("common_volume_mm3")) or 0) > 0 else "")
                 + (f"; witness {_e(ff.get('witness_id'))}" if ff.get("witness_id") else "") + "</p>"
                 + (f"<p class=\"muted\">{_e(ff.get('message'))}</p>" if ff.get("message") else ""))
    elif fu:
        H.append(f"<p><b>First unproved</b>: {_e(fu.get('code'))} on {_e(fu.get('piece'))}"
                 + (f", {_e(_piv(fu.get('interval_mm'), 'u' if fu.get('coord') == 'u' else 's'))}"
                    if fu.get("interval_mm") else "")
                 + (f", configuration {_cfg(fu.get('configuration'))}" if fu.get("configuration") else "") + "</p>")
    reasons = [_d(x) for x in _l(v.get("reasons"))]
    if reasons:
        H.append("<ul>" + "".join(
            f"<li class=\"{'neg' if x.get('status') == 'FAIL' else ''}\">{_e(x.get('status'))} {_e(x.get('code'))}: "
            f"{_e(x.get('message'))}</li>" for x in reasons[:10]) + "</ul>")
    for c in _l(v.get("claims")):
        H.append(f"<p>Claim: {_e(c)}</p>")
    if _l(v.get("not_claimed")):
        H.append(f"<p class=\"muted\">Not claimed: {_e('; '.join(map(str, _l(v.get('not_claimed')))))}</p>")
    H.append("</div>")
    return "".join(H)


__all__ = ["render_lift_off", "render_variation"]
