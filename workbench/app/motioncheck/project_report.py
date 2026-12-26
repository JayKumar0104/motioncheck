"""Console text and offline HTML for phase-3 project results and revision comparisons.

    render_project(result)      -> the engineering page for a `motioncheck project check` result
                                   (phase4/SPEC.md 3.2: blocks, field spans, section figures)
    render_comparison(cmp)      -> HTML page for a `motioncheck compare` result (SPEC 5, 7)
    render_any(json_dict)       -> dispatches on `kind`
    format_project_text(result, brief=False) -> console text (`--brief` per SPEC 6)

One self-contained page: no scripts, fonts, images or links to fetch. The style follows
motioncheck/report.py and motioncheck/holes/report.py (same CSS variables, light and dark).
Nothing here changes a verdict or a number: it reads the JSON and says it plainly. Every field is
optional as far as rendering goes: a missing value prints as "n/a", never as a guess.
"""
from __future__ import annotations

import argparse
import copy
import html
import json
import math
import os
import sys

from . import bounds, enough, overlaps, private, scope, statements, transitions, words

PROJECT_KIND = "motioncheck.project_result"
COMPARISON_KIND = "motioncheck.comparison"
VERDICTS = ("PASS", "INCONCLUSIVE", "FAIL")

# ---------------------------------------------------------------- change vocabulary (SPEC 5)

CHANGE_LABEL = {
    "new_failure": "new failure",
    "still_failing": "still failing",
    "failure_now_inconclusive": "failure now inconclusive (not resolved: no proof)",
    "new_inconclusive": "new inconclusive",
    "reduced_margin": "reduced margin",
    "fail_before_pass_after": "FAIL before, PASS after",
    "now_passing": "PASS after, undecided before",
    "other_check": "not counted (not the same check on both sides)",
    "increased_margin": "increased margin",
    "unchanged": "unchanged",
    "added": "added",
    "removed": "removed",
    "appeared": "appeared",
    "disappeared": "disappeared",
}
# chip colour per change: bad, warn, serious (orange), good, info, plain
CHANGE_CLASS = {
    "new_failure": "c-bad", "still_failing": "c-bad", "failure_now_inconclusive": "c-warn",
    "new_inconclusive": "c-warn", "reduced_margin": "c-serious", "fail_before_pass_after": "c-info",
    "now_passing": "c-info", "other_check": "c-plain", "increased_margin": "c-good", "unchanged": "c-plain", "added": "c-info",
    "removed": "c-info", "appeared": "c-info", "disappeared": "c-info",
}


# ---------------------------------------------------------------- small formatters (text and HTML)

def num(x):
    """A finite float, or None (bools, strings, NaN and inf are not numbers here)."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def fmt_mm(x, n=4, sign=True):
    v = num(x)
    if v is None:
        return "n/a"
    while v and n < 9 and float(f"{v:.{n}f}") == 0:                        # never "-0.0000" of a number below zero: as many decimals as it takes
        n += 1
    v = v if float(f"{v:.{n}f}") else 0.0
    return f"{v:+.{n}f}" if sign else f"{v:.{n}f}"


def fmt_said(x):
    """A proven bound beside the words "proved >=", with the four decimals that the pinned modules print, too: words.low knows what they can hide, and lowers it when it is printed."""
    v = num(x)
    return "n/a" if v is None else f"{v:+.4f}"


def fmt_bound(x, n=4, sign=True):
    """A proven lower bound by itself, in a cell: no higher than what was proven (bounds.lower_text). Beside the words "proven >=": fmt_said."""
    v = num(x)
    return "n/a" if v is None else bounds.lower_text(v, n, sign)


def fmt_xyz(p):
    if not isinstance(p, (list, tuple)) or len(p) != 3 or any(num(c) is None for c in p):
        return "n/a"
    return "(" + ", ".join(f"{float(c):.2f}" for c in p) + ")"


def unit_of(key):
    k = str(key)
    return " mm" if k.endswith("_mm") else "°" if k.endswith("_deg") else " mm³" if k.endswith("_mm3") else ""


def plain_key(key):
    k = str(key)
    for suf in ("_mm3", "_mm", "_deg"):
        if k.endswith(suf):
            k = k[: -len(suf)]
    return k.replace("_", " ")


def value_text(key, v):
    """A definition value with its unit, e.g. min_clearance_mm 0.25 -> '0.25 mm'."""
    u = unit_of(key)
    if isinstance(v, bool) or v is None:
        return str(v).lower() if isinstance(v, bool) else "n/a"
    if isinstance(v, (int, float)):
        return f"{v:g}{u}"
    if isinstance(v, (list, tuple)):
        if v and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
            return "[" + ", ".join(f"{x:g}" for x in v) + "]" + u
        return ", ".join(value_text("", x) for x in v) if v else "none"
    if isinstance(v, dict):
        return "; ".join(f"{plain_key(k)} {value_text(k, x)}" for k, x in v.items())
    return str(v)


FIRST = "first too close here, the smallest gap can be elsewhere"


def _is_first(w):
    """The checker names, for a lift, a slide and a swing that fails, the place of the first violation and beside it the smallest gap of the whole way: two rows (B1)."""
    return w.get("note") == "first violating pose" or w.get("kind") in ("below_minimum", "interference", "contact", "undeclared_contact")


def where_text(w, partname=None):
    """'XYZ (61.29, -67.34, 17.80) mm; section plane Y = -66.88; 33.600 mm into the stroke'."""
    if not isinstance(w, dict) or not w:
        return None
    out = [FIRST] if _is_first(w) else []
    if fmt_xyz(w.get("xyz_mm")) != "n/a":
        out.append(f"XYZ {fmt_xyz(w['xyz_mm'])} mm" + (f" on {partname}" if partname else ""))
    if fmt_xyz(w.get("mover_xyz_mm")) != "n/a":
        out.append(f"mover point {fmt_xyz(w['mover_xyz_mm'])} mm")
    if w.get("plane"):
        pl = str(w["plane"])
        out.append(pl if "plane" in pl.lower() else f"section plane {pl}")
    if num(w.get("at_stroke_mm")) is not None:
        out.append(f"{w['at_stroke_mm']:.3f} mm into the stroke")
    if num(w.get("at_deg")) is not None:
        out.append(f"at {w['at_deg']:.3f} deg")
    for k in ("how", "text"):
        if isinstance(w.get(k), str) and w[k]:
            out.append(w[k])
    return "; ".join(out) or None


def scenario_text(s):
    """{'liner_position': {'x_mm': 0.2, 'z_mm': 0.2}, 'cable_overmold': {'offset_mm': 0.15}} ->
    'liner_position x +0.200 mm, z +0.200 mm; cable_overmold offset +0.150 mm'. Zero components are
    left out; a tolerance whose every component is zero reads 'nominal'."""
    if not isinstance(s, dict) or not s:
        return "nominal" if isinstance(s, dict) else "n/a"
    parts = []
    for tid, val in s.items():
        if isinstance(val, dict):
            comps = [f"{plain_key(k)} {fmt_mm(v, 3)}{unit_of(k)}" if num(v) is not None else f"{plain_key(k)} {value_text(k, v)}"
                     for k, v in val.items() if not (num(v) is not None and abs(num(v)) < 5e-7)]
            parts.append(f"{tid} " + (", ".join(comps) if comps else "nominal"))
        elif num(val) is not None:
            parts.append(f"{tid} {fmt_mm(val, 3)}")
        else:
            parts.append(f"{tid} {value_text('', val)}")
    return "; ".join(parts)


def range_text(r):
    """{'x_mm': [-0.2, 0.2], 'z_mm': [-0.1, 0.3]} -> 'x ±0.2 mm, z -0.1..+0.3 mm'."""
    if not isinstance(r, dict) or not r:
        return value_text("", r) if r else "n/a"
    out = []
    for k, v in r.items():
        if isinstance(v, (list, tuple)) and len(v) == 2 and num(v[0]) is not None and num(v[1]) is not None:
            lo, hi = float(v[0]), float(v[1])
            txt = f"±{hi:g}" if abs(lo + hi) < 1e-12 else f"{lo:+g}..{hi:+g}"
            out.append(f"{plain_key(k)} {txt}{unit_of(k)}")
        else:
            out.append(f"{plain_key(k)} {value_text(k, v)}")
    return ", ".join(out)


def reasons_text(reasons, limit=None):
    out = []
    for r in reasons or []:
        if isinstance(r, dict):
            code, msg = r.get("code") if isinstance(r.get("code"), str) else None, statements.reason(r)
            item = r.get("item")
            out.append(": ".join(str(x) for x in (code, item, msg) if x))
        elif r is not None:
            out.append(str(r))
    return out[:limit] if limit else out


def short_label(item):
    """A readable name for an item: its label, else the key."""
    if not isinstance(item, dict):
        return str(item)
    return item.get("label") or item.get("key") or "?"


def _items(req):
    its = req.get("items") if isinstance(req, dict) else None
    return [i for i in its if isinstance(i, dict)] if isinstance(its, list) else []


def _find_item(req, key):
    for it in _items(req):
        if it.get("key") == key:
            return it
    return None


def _tol_item(tol, key):
    for it in (tol or {}).get("items") or []:
        if isinstance(it, dict) and it.get("key") == key:
            return it
    return None


def _dict(x):
    return x if isinstance(x, dict) else {}


def tolerance_none_text(req):
    """Why a requirement has `tolerance: null` (SPEC 4.5): not evaluated, or no tolerance applies."""
    d = _dict(req.get("definition"))
    codes = [str(_dict(r).get("code")) for r in req.get("reasons") or []]
    if any(c.startswith("part_") for c in codes) or (not _items(req) and req.get("result") is None
                                                     and req.get("verdict") != "PASS"):
        return "not evaluated (the nominal check could not run)"
    if d.get("tolerances") or d.get("tolerances_applied"):
        return "not evaluated, although tolerances are declared for it"
    return "none applies"


def _verdict(x):
    return x if x in VERDICTS else ("n/a" if x is None else str(x))


# ---------------------------------------------------------------- project result: console

def _required_lines(req):
    """What was required, explicit values with units, and the basis."""
    d = _dict(req.get("definition"))
    d = _dict(d.get("requirement")) or d        # project.py nests the requirement's own keys (lead, phase 3)
    skip = {"id", "kind", "basis", "tolerances", "tolerances_applied", "parts"}
    vals = [f"{plain_key(k)} {value_text(k, v)}" for k, v in d.items() if k not in skip]
    basis = req.get("basis") or d.get("basis")
    return vals, basis


def _limiting(req):
    m = _dict(req.get("margin"))
    key = m.get("item")
    it = _find_item(req, key) if key else None
    s, k = statements.hole(req)                                       # of a board: the hole that decides, which is not always the one with the smallest reserve
    if k is not None and k < len(_items(req)):
        it = _items(req)[k]
        key = it.get("key")
    return m, key, it


def project_headline(result):
    v = _dict(result.get("verdict"))
    name = _dict(result.get("project")).get("name") or _dict(result.get("project")).get("file") or "project"
    tol = v.get("tolerance")
    own = f"not proven; the checker's own word: {_verdict(v['checker_verdict'])}; " if v.get("checker_verdict") else ""
    if tol:                                                           # (PASS and FAIL are words for the whole: statements.HALF)
        return f"{name}: {_verdict(v.get('overall'))} ({own}{statements.both(v.get('nominal'), tol)})"
    return f"{name}: {_verdict(v.get('overall'))} ({own}nominal {_verdict(v.get('nominal'))}, tolerance none applied)"


def _tolerance_lines(tol, brief):
    """Plain sentences for a SPEC 4.5 block."""
    if not isinstance(tol, dict):
        return []
    out = []
    we, pr = _dict(tol.get("worst_evaluated")), _dict(tol.get("proved"))
    if we:
        out.append(f"worst checked scenario: margin {fmt_mm(we.get('margin_mm'))} mm at {we.get('item') or 'n/a'}"
                   + (f", {we['at_stroke_mm']:.3f} mm into the stroke" if num(we.get("at_stroke_mm")) is not None else "")
                   + f"; {scenario_text(we.get('scenario'))}")
    if pr:
        lb = pr.get("margin_lower_bound_mm")
        comp = pr.get("complete")
        out.append("no margin is proven for the whole range of the tolerances" if num(lb) is None else f"proved: margin >= {fmt_said(lb)} mm "
                   + ("over " + (pr.get("holds_for") or "every combination of the applied tolerances")
                      if comp else "but NOT complete: some combinations are not covered, so it is no bound for the whole range")
                   + (f" ({pr['method']})" if pr.get("method") and not brief else ""))
    un = _dict(we.get("lower_margin_not_affected_by_tolerances")) if we else {}
    if un:
        out.append(f"lowest margin overall: {fmt_mm(un.get('margin_mm'))} mm at {un.get('item')}, which no applied "
                   "tolerance changes (it holds in every scenario)")
    if we and pr and pr.get("complete") and num(we.get("margin_mm")) is not None and num(lb := pr.get("margin_lower_bound_mm")) is not None:
        out.append(f"so {'of the parts with a tolerance ' if un else ''}the true worst margin lies between {' and '.join(ends(lb, we['margin_mm'], touching=meeting(we)))} mm "
                   "(checked scenarios give the upper end, the proof the lower end)")
    if not brief:
        ns = _dict(tol.get("naive_sweeps"))
        if ns:
            out.append(f"for information only (never used for a verdict): one tolerance at a time "
                       f"{fmt_mm(ns.get('one_at_a_time_margin_mm'))} mm, every corner {fmt_mm(ns.get('corners_margin_mm'))} mm")
        if tol.get("scenarios_evaluated") is not None:
            out.append(f"{tol['scenarios_evaluated']} scenario(s) evaluated")
        for a in tol.get("applied") or []:
            if isinstance(a, dict):
                out.append(f"applied {a.get('id')} ({a.get('kind')}"
                           + (f", parts {', '.join(map(str, a['parts']))}" if a.get("parts") else "")
                           + (f", of {a['of']}" if a.get("of") else "")
                           + f"): {range_text(a.get('range'))}" + (f" [{a['basis']}]" if a.get("basis") else ""))
        for s in tol.get("assumptions") or []:
            out.append(f"assumption: {s}")
        for r in reasons_text(tol.get("reasons")):
            out.append(f"reason: {r}")
    return out


def _tolerance_correction(tol):
    if not isinstance(tol, dict):
        return None, None
    we = _dict(tol.get("worst_evaluated"))
    it = _tol_item(tol, we.get("item")) or {}
    return we.get("where") or it.get("where"), we.get("correction") or it.get("correction")


def _summary_lines(result, names):
    """The checker's own lines about the project: first its verdict, then the lines of each requirement in their order, then the rest."""
    lines = [str(x) for x in _dict(result.get("summary")).get("lines") or []]
    at = 1
    for req in result.get("requirements") or []:
        n = len(_dict(_dict(req).get("summary")).get("lines") or [])
        if names and words.doubtful(result, _dict(req)):
            lines[at:at + n] = words.lines(lines[at:at + n], names)
        lines[at:at + n] = statements.lines(_dict(req), lines[at:at + n])
        at += n
    return lines


def fmt_up(v, digits=4):
    """An upper end, rounded up: "-0.0400" for -0.03996 said less than was found (review of rc4, W8)."""
    from decimal import ROUND_CEILING, Decimal
    return f"{Decimal(repr(float(v))).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_CEILING) + 0:.{digits}f}"


def meeting(we):
    """What a checked worst case can lie above its record: the checker takes parts that are closer than 0.0001 mm (contact_tol) for parts that touch. 0 where the recorded points are apart."""
    w = _dict(we.get("where"))
    a, b = w.get("xyz_mm"), w.get("mover_xyz_mm")
    if all(isinstance(p, list) and len(p) == 3 and all(num(c) is not None for c in p) for p in (a, b)) and math.dist(a, b) > 3e-4:
        return 0.0
    return 1e-4


def ends(low, high, digits=4, touching=0.0):
    """(lower end, upper end) of an interval that a true value lies in, as texts: the two recorded numbers as far apart as their own rounding allows, and each rounded outward (1.0004 and 1.0004 of a record
    is not "between 1.000 and 1.000"). `touching`: see meeting()."""
    return bounds.lower_text(low, digits, True), bounds.upper_text(round(high + touching, 6), digits, True)


def readable(result, render):
    """(what `render` makes of a result, [what could not be read]). A file can hold anything in the place of a value: what cannot be read is left out, a check at a time, and named; the rest is
    told as it is recorded. (A list in the place of a word ended the program: review before publication, 20.)"""
    try:
        return render(result), []
    except Exception:  # noqa: BLE001 - whatever it is, it is looked for below
        pass

    def good(x):
        try:
            render(x)
            return True
        except Exception:  # noqa: BLE001 - as above
            return False
    lost, bare = [], {k: v for k, v in result.items() if k in ("kind", "schema")}
    for k, v in result.items():
        if k in bare or k in ("requirements", "procedures"):
            continue
        if good({**bare, k: v}):
            bare[k] = v
        else:
            lost.append(f"`{k}`")
    for k, one in (("requirements", "a check"), ("procedures", "a procedure")):
        some = result.get(k)
        if some is not None and not isinstance(some, list):
            lost.append(f"`{k}`")
        kept = []
        for x in some if isinstance(some, list) else []:
            if good({**bare, k: [x]}):
                kept.append(x)
            else:
                name = x.get("id") if isinstance(x, dict) else None
                lost.append(f"{one}, {name}" if isinstance(name, str) else one)
        if kept and good({**bare, k: kept}):
            bare[k] = kept
        elif kept:
            lost.append(f"`{k}`")
    try:
        return render(bare), lost
    except Exception:  # noqa: BLE001 - nothing of it can be read
        return None, lost or ["all of it"]


DAMAGED = "This file is damaged. What could not be read, and about which nothing is said here: "


def format_project_text(result, brief=False):
    """The console text of a project result (_project_text); a damaged file does not end it."""
    if not isinstance(result, dict):
        return "not a project result"
    text, lost = readable(result, lambda x: _project_text(x, brief))
    return "\n".join(x for x in (DAMAGED + ", ".join(lost) + "." if lost else None, text) if x)


def _project_text(result, brief=False):
    """Console text for a project result. brief: per requirement the nominal and tolerance verdicts,
    the limiting item and margin, the worst tolerance scenario, where and the correction (SPEC 6)."""
    if not isinstance(result, dict):
        return "not a project result"
    marked = enough.Marked(result)                                    # (every correction by its own check and pair: two can have the same sentence)
    result = scope.apart(marked.result)
    names = words.doubtful(result)
    out = [project_headline(result)] + ([f"  {words.note(names)}"] if names else [])
    if result.get("design_revision"):
        out.append(f"  design revision {result['design_revision']}")
    sm = _dict(result.get("summary"))
    if sm.get("headline") and not brief:
        out.append("  " + str(sm["headline"]))
    for req in result.get("requirements") or []:
        if not isinstance(req, dict):
            continue
        tol = req.get("tolerance")
        tv = _dict(tol).get("verdict") if isinstance(tol, dict) else None
        mine, first = words.doubtful(result, req) if names else [], len(out)
        if isinstance(tol, dict):
            out.append(f"{req.get('id')} ({req.get('kind')}): {_verdict(req.get('overall') or statements.worst(req.get('verdict'), tv))}"
                       + (f" (not proven; the checker's own word: {_verdict(req['checker_overall'])})" if req.get("checker_overall") else "") + f"; {statements.both(req.get('verdict'), tv)}")
        else:
            out.append(f"{req.get('id')} ({req.get('kind')}): nominal {_verdict(req.get('verdict'))}, tolerance " + tolerance_none_text(req)
                   + (f", overall {_verdict(req['overall'])}" + (f" (not proven; the checker's own word: {_verdict(req['checker_overall'])})" if req.get("checker_overall") else "") if req.get("overall") else ""))
        rec = _dict(req.get("record"))
        for b in _dict(rec.get("gate")).get("blocking") or []:
            b = _dict(b)
            cr = _dict(b.get("candidate_rebind"))
            out.append(f"  blocking: {b.get('code')} ({b.get('alias') or b.get('datum') or ''}"
                       + (f", tolerance {b['tolerance']}" if b.get("tolerance") else "") + f"): {b.get('message') or ''}"
                       + (f"; candidate: {cr['command']}" if cr.get("command") else ""))
        pf = _dict(rec.get("proof"))
        if pf and not brief and not mine:
            out.append(f"  proof: required {pf.get('required')}, obtained {pf.get('obtained')}, complete {pf.get('complete')}")
        vals, basis = _required_lines(req)
        if vals or basis:
            out.append("  required: " + "; ".join(vals) + (f" ({basis})" if basis else ""))
        what = scope.of(req, None, result)
        if not brief or scope.left(what):
            out.append("  " + scope.line(what, most=12 if brief else None))
        rs = reasons_text(req.get("reasons"), None if not brief else 3)
        if req.get("verdict") != "PASS" and rs:
            out += [f"  reason: {r}" for r in rs]
        m, key, it = _limiting(req)
        own = statements.own(req)
        if own:
            out.append(f"  limiting: {statements.words(own)}" + (f" (proved >= {fmt_said(m['margin_proved_mm'])} mm)" if num(m.get("margin_proved_mm")) is not None else ""))
        elif key or num(m.get("margin_mm")) is not None:
            out.append(f"  limiting: {short_label(it) if it else key}, margin {fmt_mm(m.get('margin_mm'))} mm"
                       + (f" (proved >= {fmt_said(m.get('margin_proved_mm'))} mm)" if num(m.get("margin_proved_mm")) is not None
                          else " (not proven)")
                       + (f" against {m['requirement_mm']:g} mm" if num(m.get("requirement_mm")) is not None else ""))
        if it and (req.get("verdict") != "PASS" or not brief):
            w = where_text(statements.place(req, it)[0])
            if w:
                out.append(f"  where: {w}")
            if it.get("correction"):
                out.append(f"  change: {it['correction']}")
            also = [short_label(x) for x in _items(req) if x is not it and x.get("status") == "FAIL"]
            if also and brief:                               # (the full text lists every pair, each with its own change)
                out.append(f"  also failing, each needs a change of its own: {', '.join(also[:4])}" + (f" and {len(also) - 4} more" if len(also) > 4 else ""))
        if not brief:
            for x in _items(req):
                if x is it:
                    continue
                own = statements.own(req, x)
                out.append(f"  - {short_label(x)}: {_verdict(x.get('status'))}, " + (statements.words({**own, "between": None, "of": None}) if own else f"margin {fmt_mm(x.get('margin_mm'))} mm")
                           + (f" (proved >= {fmt_said(x.get('margin_proved_mm'))})" if num(x.get("margin_proved_mm")) is not None else "")
                           + (f"; change: {x['correction']}" if x.get("correction") else ""))
        if isinstance(tol, dict):
            out += ["  tolerance: " + ln for ln in _tolerance_lines(tol, brief)]
            if tv != "PASS":
                w, c = _tolerance_correction(tol)
                if where_text(w):
                    out.append(f"  tolerance where: {where_text(w)}")
                if c:
                    out.append(f"  tolerance change: {c}")
        out[first:] = words.lines(out[first:], mine)
    bad = [p for p in result.get("parts") or [] if isinstance(p, dict)
           and (p.get("status") != "matched" or p.get("identity") in ("match_changed", "count_changed", "moved", "changed"))]
    for p in bad:
        out.append(f"part {p.get('alias')}: {p.get('status')}, identity {p.get('identity')}"
                   + (f": {p['message']}" if p.get("message") else "")
                   + (f"; candidates: {', '.join(str(_dict(c).get('selector') or c) for c in p['candidates'][:4])}"
                      if p.get("candidates") else ""))
    if any(isinstance(p, dict) and p.get("identity") == "not_pinned" for p in result.get("parts") or []):
        out.append("parts not pinned: run `motioncheck project pin PROJECT.toml` to detect moved or renamed parts in later revisions")
    if not brief:
        out += [f"  {ln}" for ln in _summary_lines(result, names)]
        for i in result.get("inputs") or []:
            if isinstance(i, dict):
                out.append(f"input {i.get('role')} (@{i.get('slot')}): {i.get('file')} sha256 {str(i.get('sha256') or 'n/a')[:16]}")
    for pr in result.get("procedures") or []:
        pr = _dict(pr)
        lines = _dict(pr.get("summary")).get("lines")
        if lines and names and any(words.doubtful(result, _dict(_dict(o).get("requirement"))) for o in pr.get("operations") or []):
            lines = words.lines(map(str, lines), names)
        if lines:
            out += [str(ln) if k == 0 else f"  {ln}" for k, ln in enumerate(lines)]
        else:
            out.append(f"procedure {pr.get('id')}: {_verdict(pr.get('verdict'))}")
            fb = _dict(pr.get("first_blocked"))
            if fb:
                out.append(f"  first blocked: {fb.get('operation')} ({fb.get('kind')}, state {fb.get('state')}), margin "
                           f"{fmt_mm(fb.get('margin_mm'))} mm; dependents: {', '.join(map(str, fb.get('dependents') or [])) or 'none'}")
        for o in pr.get("operations") or []:                              # what each step was checked against, and what was there and was not (scope.py)
            what = scope.of(_dict(_dict(o).get("requirement")))
            if not brief or scope.left(what):
                out.append(f"  {_dict(o).get('id')} {scope.line(what, most=12 if brief else None)}")
    cmp = transitions.plain(result.get("comparison"))
    if isinstance(cmp, dict):
        csm = _dict(cmp.get("summary"))
        out.append(f"against baseline: {csm.get('headline') or 'not compared'}")
        out.append(f"  {transitions.NOTE}")
        if cmp.get("same_project") is not True:
            out.append(f"  The baseline is a result of another project, or does not say of which: nothing is counted as resolved. {transitions.ONE}")
        out += [f"  {words.fixes(str(ln))}" for ln in (csm.get("lines") or [])[: 5 if brief else None]]
    return marked.text(statements.halves(statements.measured(private.runs("\n".join(out)))))      # the checker's amounts reach the minimum: what a PASS takes, or that it is not known


# ---------------------------------------------------------------- HTML

CSS = """
.viz-root{--surface:#fff;--page:#f9f9f9;--ink:#191919;--ink2:#666;--grid:#e7e7e7;
--crit:#dc3c3d;--warn:#fbb315;--serious:#f18a59;--good:#0aac23;--info:#257de0;color-scheme:light}
@media (prefers-color-scheme:dark){.viz-root{--surface:#191919;--page:#0b0b0b;--ink:#efefef;--ink2:#9c9c9c;
--grid:#303030;color-scheme:dark}}
body{margin:0;background:var(--page)}
.viz-root{font:14px/1.45 -apple-system,system-ui,sans-serif;color:var(--ink);background:var(--page);padding:20px;max-width:980px;margin:auto}
.card{background:var(--surface);border:1px solid rgba(128,128,128,.2);border-radius:8px;padding:14px 16px;margin:12px 0}
h1{font-size:20px;margin:0 0 6px} h2{font-size:15px;margin:0 0 8px} h3{font-size:13px;margin:12px 0 4px}
.badge{display:inline-block;padding:2px 10px;border-radius:6px;font-weight:700;color:#fff;margin-right:8px}
.st{display:inline-block;padding:0 6px;border-radius:4px;font-weight:600;font-size:11px;color:#fff}
.PASS{background:var(--good)} .FAIL{background:var(--crit)} .INCONCLUSIVE{background:var(--warn);color:#0b0b0b}
.NA{background:var(--ink2)}
.chip{display:inline-block;padding:0 6px;border-radius:4px;font-weight:600;font-size:11px;white-space:nowrap}
.c-bad{background:var(--crit);color:#fff} .c-warn{background:var(--warn);color:#0b0b0b} .c-serious{background:var(--serious);color:#0b0b0b}
.c-good{background:var(--good);color:#fff} .c-info{background:var(--info);color:#fff} .c-plain{border:1px solid var(--grid);color:var(--ink2)}
.muted{color:var(--ink2);font-size:12px}
.warnbox{border-left:4px solid var(--warn);padding:4px 10px;margin:6px 0}
.badbox{border-left:4px solid var(--crit);padding:4px 10px;margin:6px 0}
table{border-collapse:collapse;width:100%;font-size:12px} td,th{text-align:left;padding:4px 6px;border-bottom:1px solid var(--grid);vertical-align:top}
td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.neg{color:var(--crit);font-weight:600}
code{font-size:12px;word-break:break-all}
details summary{cursor:pointer;color:var(--ink2);font-size:12px}
.blk{border:1px solid var(--grid);border-radius:6px;padding:8px 12px;margin:10px 0}
.blk h3{margin:0 0 6px}
.blk-worst{border-left:5px solid var(--serious)} .blk-proved{border-left:5px solid var(--info)}
.blk-change{border-left:5px solid var(--crit)} .blk-fix{border-left:5px solid var(--info)}
.okbox{border-left:4px solid var(--good);padding:4px 10px;margin:6px 0} .blk-record{border-left:5px solid var(--ink2)}
.blk-q{border-left:5px solid var(--info)} h4{font-size:12px;margin:10px 0 4px}
.lbl{font-weight:600;margin:0 0 6px}
table.kv{width:auto} table.kv th{width:12em;color:var(--ink2);font-weight:500}
.demochip,.warnchip{display:inline-block;padding:0 6px;border-radius:4px;font-size:11px;font-weight:600;
background:var(--warn);color:#0b0b0b;white-space:nowrap}
.figs{display:grid;grid-template-columns:repeat(auto-fill,minmax(420px,1fr));gap:10px}
figure.blk{margin:0} figcaption{font-size:12px;margin-top:6px}
svg.sec{width:100%;height:auto;max-height:440px;display:block}
svg.sec .bg{fill:var(--surface);stroke:var(--grid);vector-effect:non-scaling-stroke}
svg.sec .fill-mover{fill:var(--info);fill-opacity:.28} svg.sec .fill-obstacle{fill:var(--ink2);fill-opacity:.28}
svg.sec polygon{fill:none;stroke-width:1.3;vector-effect:non-scaling-stroke;stroke-linejoin:round}
svg.sec .ln-mover{stroke:var(--info)} svg.sec .ln-obstacle{stroke:var(--ink)}
svg.sec .pt-mover{fill:var(--info)} svg.sec .pt-obstacle{fill:var(--ink)}
svg.sec line.gap{stroke:var(--good);stroke-width:2;vector-effect:non-scaling-stroke} svg.sec line.gap.bad{stroke:var(--crit)}
svg.sec line.scale{stroke:var(--ink2);stroke-width:2;vector-effect:non-scaling-stroke} svg.sec text.scale{fill:var(--ink2)}
.key-m{color:var(--info);font-weight:600} .key-o{font-weight:600}
"""


def _e(s):
    return html.escape("" if s is None else str(s), quote=True)


def _badge(v, prefix=""):
    cls = v if v in VERDICTS else "NA"
    return f'<span class="badge {cls}">{_e(prefix)}{_e(v if v else "n/a")}</span>'


def _st(v):
    cls = v if v in VERDICTS else "NA"
    return f'<span class="st {cls}">{_e(v if v else "not evaluated")}</span>'


def _chip(change):
    return f'<span class="chip {CHANGE_CLASS.get(change, "c-plain")}">{_e(CHANGE_LABEL.get(change, change or "n/a"))}</span>'


def _mmcell(x, n=4, sign=True):
    v = num(x)
    return f'<td class="n{" neg" if v is not None and v < 0 else ""}">{_e(fmt_mm(x, n, sign))}</td>'


def _page(title, body):
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'<title>{_e(title)}</title><style>{CSS}</style></head><body><div class="viz-root">'
            + body + '<p class="muted">motioncheck: generated offline from the result JSON. No scripts, no network.</p>'
            '</div></body></html>')


def _where_cell(w):
    t = where_text(w)
    return _e(t) if t else '<span class="muted">n/a</span>'


def _part_changes_text(ch):
    if not isinstance(ch, dict) or not ch:
        return ""
    out = []
    for k, v in ch.items():
        if isinstance(v, (list, tuple)) and v and all(num(x) is not None for x in v):
            out.append(f"{plain_key(k)} [" + ", ".join(f"{float(x):+.3f}" for x in v) + "]" + unit_of(k))
        elif num(v) is not None:
            out.append(f"{plain_key(k)} {float(v):+.4g}{unit_of(k)}")
        else:
            out.append(f"{plain_key(k)} {value_text(k, v)}")
    return "; ".join(out)


def _parts_html(parts):
    parts = [p for p in parts or [] if isinstance(p, dict)]
    if not parts:
        return ""
    rows = []
    for p in parts:
        cands = [c for c in p.get("candidates") or []]
        ctext = "; ".join((f'{_dict(c).get("selector") or _dict(c).get("path")} ({_dict(c).get("reason") or ""})'
                           if isinstance(c, dict) else str(c)) for c in cands)
        bad = p.get("status") != "matched" or p.get("identity") in ("match_changed", "count_changed")
        rows.append(f'<tr><td><b>{_e(p.get("alias"))}</b></td><td>{_e(p.get("input"))}</td>'
                    f'<td><code>{_e(", ".join(map(str, p.get("select") or [])))}</code>{" (many)" if p.get("many") else ""}</td>'
                    f'<td{" class=neg" if bad else ""}>{_e(p.get("status"))}</td><td>{_e(p.get("identity"))}</td>'
                    f'<td>{_e(_part_changes_text(p.get("changes")))}'
                    + (f'<br><span class="muted">{_e(p.get("message"))}</span>' if p.get("message") else "")
                    + f'</td><td>{_e(ctext)}</td></tr>')
    note = ""
    if any(p.get("identity") == "not_pinned" for p in parts):
        note = ('<p class="muted">Some parts are not pinned: run <code>motioncheck project pin PROJECT.toml</code> so later '
                'revisions report moved, changed or re-matched parts.</p>')
    if any(p.get("identity") == "unchanged" for p in parts):                       # (the review of rc4, N1: equal sums are no equal part)
        note += ('<p class="muted">Identity compares volume, size and centre with the pin: "unchanged" does not show that no feature moved.</p>')
    return ('<div class="card"><h2>Parts</h2><table><tr><th>alias</th><th>input</th><th>selector</th><th>status</th>'
            '<th>identity</th><th>changes against the pin</th><th>candidates</th></tr>' + "".join(rows) + '</table>' + note + '</div>')


def _inputs_html(result):
    pj = _dict(result.get("project"))
    rows = [f'<tr><th>project</th><td><code>{_e(pj.get("file"))}</code><br><span class="muted">sha256 {_e(pj.get("sha256"))}</span></td></tr>']
    for i in result.get("inputs") or []:
        if not isinstance(i, dict):
            continue
        units = ", ".join(f'{_dict(u).get("unit")}' for u in i.get("units_in_file") or [])
        rows.append(f'<tr><th>{_e(i.get("role"))} (@{_e(i.get("slot"))})</th><td><code>{_e(i.get("file"))}</code><br>'
                    f'<span class="muted">sha256 {_e(i.get("sha256"))}; {_e(i.get("solids"))} solid(s); placement check '
                    f'{_e(i.get("placement_check_ok"))}' + (f'; units {_e(units)}' if units else "") + '</span></td></tr>')
    lock = _dict(result.get("lock"))
    if lock:
        rows.append(f'<tr><th>lock</th><td><code>{_e(lock.get("file"))}</code> '
                    f'{"present" if lock.get("present") else "<b>not present</b>"}</td></tr>')
    if result.get("seconds") is not None:
        rows.append(f'<tr><th>time</th><td>{_e(result.get("seconds"))} s</td></tr>')
    return '<div class="card"><h2>Inputs</h2><table>' + "".join(rows) + '</table></div>'


# ---------------------------------------------------------------- engineering page (phase4/SPEC.md 3.2)
#
# Every number or verdict shown from the result is a field span (SPEC 3.2):
#     <span data-mc-field="PATH" data-mc-value="RAW-JSON">text</span>
# PATH: requirements are selected by id (`requirements[usb_insertion]`), every other list by index
# (`.sections[1]`, `comparison.requirements[0]`), keys with `.key`. text = fmt_field(PATH, value).
# Blocks are elements with data-mc-block (verdicts, limiting, worst-checked, proved-bound,
# suggested-change, transition, section), present exactly when the SPEC 3.2 table says.

WORST_LABEL = "worst checked scenario"
WORST_SUB = "a real combination of tolerance values inside their ranges; an upper bound on the true worst (the number shown is rounded to nearest)"
PROVED_LABEL = "proved full-range bound"
PROVED_SUB = "holds for every combination of the applied tolerances within their ranges"


def _last_key(path):
    k = str(path).rsplit(".", 1)[-1]
    return k.split("[", 1)[0]


def _is_margin(path):
    last = _last_key(path)
    return ("margin" in last or "lower_bound" in last
            or (".margin." in str(path) and last in ("before", "after", "delta")))


def _is_bound(path):
    """Does this field hold what the checker calls proven? The file has it rounded to nearest; a page shows it lower (bounds.lower), beside the value of the file in the tag."""
    keys = str(path).rsplit(".", 2)
    last = _last_key(path)
    return "proved" in last or "lower_bound" in last or "proven" in last or last == "bound_mm" or (last in ("before", "after") and len(keys) > 2 and "proved" in keys[-2])


def fmt_field(path, value):
    """The text of a field span: verdicts and other strings verbatim; mm values 3 decimals, with a
    sign for margins (+0.275), and down for what is proven; degrees 3 decimals; booleans true/false; other numbers as written."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        last = _last_key(path)
        if _is_bound(path):
            return fmt_bound(value, 3)
        if _is_margin(path):
            return fmt_mm(value, 3)
        if last.endswith(("_mm", "_uv", "_deg")):
            return f"{value if abs(value) >= 5e-4 else 0.0:.3f}"
        if isinstance(value, int):
            return str(value)
        return f"{value:g}"
    return json.dumps(value)


def _pathable(*keys):
    return all(isinstance(k, (str, int)) and not (isinstance(k, str) and any(c in k for c in ".[]\"")) for k in keys)


def F(path, value, missing="n/a"):
    """A field span; `missing` (unwrapped) for null or non-scalar values, or a path that cannot be written."""
    if value is None or isinstance(value, (dict, list)) or path is None:
        return f'<span class="muted">{_e(missing)}</span>' if missing else ""
    if isinstance(value, float) and not math.isfinite(value):
        return _e(str(value))
    return (f'<span data-mc-field="{_e(path)}" data-mc-value="{_e(json.dumps(value))}">'
            f'{_e(fmt_field(path, value))}</span>')


def _sub(path, *keys):
    """path + .key / [n]; None if the prefix is None or a key cannot be written in the path syntax."""
    if path is None or not _pathable(*keys):
        return None
    for k in keys:
        path += f"[{k}]" if isinstance(k, int) else f".{k}"
    return path


_UNIQUE_IDS = {"ids": None}     # requirement ids that occur exactly once in the result being rendered


def _req_path(req):
    """`requirements[<id>]`, or None (no field spans) when the id cannot select it unambiguously."""
    rid = req.get("id")
    ok = isinstance(rid, str) and rid and _pathable(rid) and not rid.isdigit()
    if ok and _UNIQUE_IDS["ids"] is not None and rid not in _UNIQUE_IDS["ids"]:
        ok = False
    return f"requirements[{rid}]" if ok else None


def _badge_f(v, path, prefix=""):
    cls = v if v in VERDICTS else "NA"
    return f'<span class="badge {cls}">{_e(prefix)}{F(path, v, "n/a")}</span>'


def _half_f(v, path):
    """The verdict of a half of a check, in words (statements.HALF); the field and its recorded value stay with it."""
    if v is None or path is None:
        return _e(statements.half(v))
    return f'<span data-mc-field="{_e(path)}" data-mc-value="{_e(json.dumps(v))}">{_e(statements.half(v))}</span>'


def _part_status(req, v, path, half="as drawn"):
    """The status of one pair or hole. In a check with tolerances it is one of a half of the check, and is said in words (statements.HALF)."""
    return f'<span class="muted">{half}:</span> {_half_f(v, path)}' if isinstance(_dict(req).get("tolerance"), dict) else _st_f(v, path)


def _st_f(v, path):
    cls = v if v in VERDICTS else "NA"
    return f'<span class="st {cls}">{F(path, v, "not evaluated")}</span>'


def _mm_f(path, v, unit=" mm", at_most=False):
    """A length of the result. `at_most`: the page calls it an upper bound ("&le;"), so it is shown no lower than it is (bounds.upper_text); a proven one no higher (fmt_field)."""
    if num(v) is None:
        return '<span class="muted">n/a</span>'
    if at_most and path is not None:
        return (f'<span data-mc-field="{_e(path)}" data-mc-value="{_e(json.dumps(v))}"{" class=neg" if v < 0 else ""}>{_e(bounds.upper_text(v, 3, _is_margin(path)))}</span>') + unit
    neg = _is_margin(path) and v < 0
    return (f'<span class="neg">{F(path, v)}</span>' if neg else F(path, v)) + unit


def _xyz_f(path, p):
    if not isinstance(p, (list, tuple)) or len(p) != 3 or any(num(c) is None for c in p):
        return '<span class="muted">n/a</span>'
    return "(" + ", ".join(F(_sub(path, i), p[i]) for i in range(3)) + ") mm"


def _item_where_f(req, rp, ip, it):
    """The place of an item (statements.place), its stroke a field of the row that it is from."""
    w, k = statements.place(req, it)
    return _where_f(_sub(ip, "where"), w, None if k is None else _sub(rp, "result", "pairs", k, "dimension", "measured_at_stroke_mm"))


def _where_f(path, w, stroke=None):
    """Where, with every value a field: XYZ, mover point, plane, stroke."""
    if not isinstance(w, dict) or not w:
        return '<span class="muted">n/a</span>'
    out = [f"<b>{FIRST}</b>"] if _is_first(w) else []
    if _xyz(w.get("xyz_mm")):
        out.append("XYZ " + _xyz_f(_sub(path, "xyz_mm"), w["xyz_mm"]))
    if _xyz(w.get("mover_xyz_mm")):
        out.append("mover point " + _xyz_f(_sub(path, "mover_xyz_mm"), w["mover_xyz_mm"]))
    if w.get("plane"):
        out.append("section plane " + F(_sub(path, "plane"), w["plane"]))
    if num(w.get("at_stroke_mm")) is not None:
        out.append(F(stroke or _sub(path, "at_stroke_mm"), w["at_stroke_mm"]) + " mm into the stroke")
    if num(w.get("at_deg")) is not None:
        out.append("at " + F(_sub(path, "at_deg"), w["at_deg"]) + " deg")
    for k in ("how", "text"):
        if isinstance(w.get(k), str) and w[k]:
            out.append(F(_sub(path, k), w[k]))
    return "; ".join(out) or '<span class="muted">n/a</span>'


def _xyz(p):
    return isinstance(p, (list, tuple)) and len(p) == 3 and all(num(c) is not None for c in p)


def _scenario_f(path, s):
    """Every tolerance value of a scenario, each a field (zero values included)."""
    if not isinstance(s, dict):
        return '<span class="muted">n/a</span>'
    if not s:
        return "nominal (every tolerance at zero)"
    parts = []
    for tid, val in s.items():
        tp = _sub(path, tid)
        if isinstance(val, dict):
            comps = []
            for k, v in val.items():
                if num(v) is not None or isinstance(v, (str, bool)):
                    comps.append(f"{_e(plain_key(k))} {F(_sub(tp, k), v)}{_e(unit_of(k))}")
                else:
                    comps.append(f"{_e(plain_key(k))} {_e(value_text(k, v))}")
            parts.append(f"<b>{_e(tid)}</b> " + (", ".join(comps) if comps else "nominal"))
        else:
            parts.append(f"<b>{_e(tid)}</b> {F(tp, val) if num(val) is not None else _e(value_text('', val))}")
    return "; ".join(parts)


def _range_f(path, r):
    if not isinstance(r, dict) or not r:
        return _e(value_text("", r)) if r else '<span class="muted">n/a</span>'
    out = []
    for k, v in r.items():
        if isinstance(v, (list, tuple)) and len(v) == 2 and num(v[0]) is not None and num(v[1]) is not None:
            out.append(f"{_e(plain_key(k))} {F(_sub(path, k, 0), v[0])} to {F(_sub(path, k, 1), v[1])}{_e(unit_of(k))}")
        elif num(v) is not None:
            out.append(f"{_e(plain_key(k))} {F(_sub(path, k), v)}{_e(unit_of(k))}")
        else:
            out.append(f"{_e(plain_key(k))} {_e(value_text(k, v))}")
    return ", ".join(out)


def _basis_f(path, text):
    if not isinstance(text, str) or not text.strip():
        return '<span class="warnchip">no basis stated: treat the value as unverified</span>'
    demo = "demo" in text.lower() or "assum" in text.lower()
    return (F(path, text) + (' <span class="demochip">demo assumption, not a measured requirement</span>' if demo else ""))


def _halves_f(v):
    """Two cells of a side of a comparison: the parts as drawn, and with the tolerances."""
    if v.get("tolerance"):
        return f'<td>{_e(statements.half(v.get("nominal")))}</td><td>{_e(statements.half(v["tolerance"]))}</td>'
    return f'<td>{_st(v.get("nominal"))}</td><td>{_st(v.get("tolerance"))}</td>'


def _verdicts_block(req, rp):
    tol = req.get("tolerance")
    tp = _sub(rp, "tolerance")
    H = ['<div class="blk" data-mc-block="verdicts"><h3>Verdicts</h3><p>'
         + ((_badge_f(req.get("overall"), _sub(rp, "overall"), "") if req.get("overall") else _st(statements.worst(req.get("verdict"), tol.get("verdict"))))
            + f' as drawn: {_half_f(req.get("verdict"), _sub(rp, "verdict"))}; with tolerances: {_half_f(tol.get("verdict"), _sub(tp, "verdict"))}' if isinstance(tol, dict) else                    # one verdict; its halves in words
            _badge_f(req.get("verdict"), _sub(rp, "verdict"), "nominal ")
            + f'<span class="muted">within tolerance: {_e(tolerance_none_text(req))}</span>'
            + (_badge_f(req.get("overall"), _sub(rp, "overall"), "overall ") if req.get("overall") else "")) + '</p>']
    sm = _dict(req.get("summary"))
    if sm.get("headline"):
        said = statements.halves(sm["headline"])
        H.append(f'<p>{F(_sub(rp, "summary", "headline"), said) if said == sm["headline"] else _e(said)}</p>')
    d = _dict(req.get("definition"))
    inner = _dict(d.get("requirement"))
    dp = _sub(rp, "definition", "requirement") if inner else _sub(rp, "definition")
    inner = inner or d
    skip = {"id", "kind", "basis", "tolerances", "tolerances_applied", "parts"}
    rows = []
    for k, v in inner.items():
        if k in skip:
            continue
        if num(v) is not None:
            cell = F(_sub(dp, k), v) + _e(unit_of(k))
        elif isinstance(v, list) and v and all(num(x) is not None for x in v):
            cell = "[" + ", ".join(F(_sub(dp, k, i), x) for i, x in enumerate(v)) + "]" + _e(unit_of(k))
        else:
            cell = _e(value_text(k, v))
        rows.append(f'<tr><th>{_e(plain_key(k))}</th><td>{cell}</td></tr>')
    basis = req.get("basis")
    bpath = _sub(rp, "basis")
    if not basis and inner.get("basis"):
        basis, bpath = inner.get("basis"), _sub(dp, "basis")
    rows.append(f'<tr><th>basis</th><td>{_basis_f(bpath, basis)}</td></tr>')
    H.append('<table class="kv">' + "".join(rows) + '</table>')
    rs = reasons_text(req.get("reasons"))
    if rs and req.get("verdict") != "PASS":
        H.append("<ul>" + "".join(f"<li>{_e(r)}</li>" for r in rs) + "</ul>")
    if isinstance(tol, dict):
        applied = [(k, a) for k, a in enumerate(tol.get("applied") or []) if isinstance(a, dict)]
        if applied:
            H.append('<table><tr><th>applied tolerance</th><th>kind</th><th>parts</th><th>range</th><th>basis</th></tr>'
                     + "".join(f'<tr><td><b>{_e(a.get("id"))}</b></td><td>{_e(a.get("kind"))}</td>'
                               f'<td>{_e(", ".join(map(str, a.get("parts") or [])) or a.get("of") or "")}</td>'
                               f'<td>{_range_f(_sub(tp, "applied", k, "range"), a.get("range"))}</td>'
                               f'<td>{_basis_f(_sub(tp, "applied", k, "basis"), a.get("basis"))}</td></tr>' for k, a in applied)
                     + '</table>')
        rs = reasons_text(tol.get("reasons"))
        if rs:
            H.append('<p class="muted">Tolerance reasons:</p><ul>' + "".join(f"<li>{_e(r)}</li>" for r in rs) + "</ul>")
    H.append('</div>')
    return "".join(H)


def _item_index(req, key):
    for k, i in enumerate(req.get("items") or []):
        if isinstance(i, dict) and i.get("key") == key:
            return k, i
    return None, None


def _limiting_block(req, rp):
    if not any(num(i.get("margin_mm")) is not None for i in _items(req)):
        return ""
    m = _dict(req.get("margin"))
    mp = _sub(rp, "margin")
    k, it = _item_index(req, m.get("item"))
    if it is None:          # defensive: the item with the smallest margin
        cands = [(n, i) for n, i in enumerate(req.get("items") or []) if isinstance(i, dict) and num(i.get("margin_mm")) is not None]
        k, it = min(cands, key=lambda t: t[1]["margin_mm"])
    ip = _sub(rp, "items", k)
    at_most, own, closest = it.get("margin_kind") == "at_most", statements.own(req), None
    if _is_first(_dict(it.get("where"))):                                       # the value of the row is of another place than its `where`: that place stands beside it, from its own row
        s = next((s for s in statements.of(req) if s["role"] == "deciding" and s["at"] and set(s["between"] or []) == set(it.get("parts") or [])), None)
        if s:
            closest = ("overlap" if s["overlap"] else "smallest gap", f"{'beginning ' if s['begins'] else ''}at {s['at']['param']} = {s['at']['value']:.3f} {s['at']['unit']}" +
                       (f", beside XYZ {fmt_xyz(s['point_mm'])} mm" if s["point_mm"] else ""))
    if own:
        return (f'<div class="blk" data-mc-block="limiting"><h3>Limiting item</h3><p><b>{_e(own["of"] or own["says"])}</b> {_st_f(own["status"], None)}</p><p>{_e(statements.words(own))}</p>'
                '<p class="muted">The room of the screw in its hole is another limit of this check: it stands with each hole.</p></div>')
    H = ['<div class="blk" data-mc-block="limiting"><h3>Limiting item</h3>'
         f'<p><b>{_e(short_label(it))}</b> <code class="muted">{F(_sub(ip, "key"), it.get("key"))}</code> '
         f'{_part_status(req, it.get("status"), _sub(ip, "status"))}</p><table class="kv">'
         + "".join(f"<tr><th>{k}</th><td>{_e(fmt_mm(x, sign=False))} mm</td></tr>" for k, x in zip(("value", "requirement"), statements.seat_row(it) or ())) +
         ("" if statements.seat_row(it) else f'<tr><th>value</th><td>{_mm_f(_sub(ip, "value_mm"), it.get("value_mm"))}</td></tr>'
          f'<tr><th>requirement</th><td>{_mm_f(_sub(ip, "requirement_mm"), it.get("requirement_mm"))}</td></tr>') +
         f'<tr><th>margin</th><td>{"&le; " if at_most else ""}{_mm_f(_sub(mp, "margin_mm"), m.get("margin_mm")) if m.get("item") == it.get("key") and not at_most else _mm_f(_sub(ip, "margin_mm"), it.get("margin_mm"), at_most=at_most)}'
         + (' <span class="muted">(at most: a failure without a measured dimension)</span>' if at_most else "") + '</td></tr>'
         '<tr><th>proved margin</th><td>'
         + (f'&ge; {_mm_f(_sub(mp, "margin_proved_mm"), m.get("margin_proved_mm"))} <span class="muted">(requirement, over every item)</span>'
            if num(m.get("margin_proved_mm")) is not None else '<span class="muted">not proven</span>') + '</td></tr>'
         + (f'<tr><th>{_e(closest[0])}</th><td>{_e(closest[1])}</td></tr>' if closest else "")
         + f'<tr><th>where</th><td>{_item_where_f(req, rp, ip, it)}</td></tr></table></div>']
    return "".join(H)


def _worst_block(tol, tp):
    we = tol.get("worst_evaluated")
    if we is None:
        return ""
    we = _dict(we)
    wp = _sub(tp, "worst_evaluated")
    return ('<div class="blk blk-worst" data-mc-block="worst-checked">'
            f'<h3>{_e(WORST_LABEL.capitalize())}</h3><p class="lbl">{_e(WORST_LABEL)}: {_e(WORST_SUB)}.</p>'
            '<table class="kv">'
            f'<tr><th>margin</th><td>{_mm_f(_sub(wp, "margin_mm"), we.get("margin_mm"))}</td></tr>'
            f'<tr><th>item</th><td><code>{F(_sub(wp, "item"), we.get("item"))}</code></td></tr>'
            f'<tr><th>tolerance values</th><td>{_scenario_f(_sub(wp, "scenario"), we.get("scenario"))}</td></tr>'
            f'<tr><th>stroke</th><td>{_mm_f(_sub(wp, "at_stroke_mm"), we.get("at_stroke_mm")) if num(we.get("at_stroke_mm")) is not None else "<span class=muted>static (no stroke)</span>"}</td></tr>'
            f'<tr><th>where</th><td>{_where_f(_sub(wp, "where"), we.get("where"))}'
            + (f'<br><span class="muted">{_e(_dict(we.get("where")).get("frame"))}</span>' if _dict(we.get("where")).get("frame") else "")
            + '</td></tr></table>'
            '<p class="muted">This is a realized scenario: the parts really can be built this way inside the tolerances, so '
            'the true worst margin is this one or a smaller one: an upper bound, shown rounded to nearest.</p></div>')


def _proved_block(tol, tp):
    pr = tol.get("proved")
    if pr is None:
        return ""
    pr = _dict(pr)
    pp = _sub(tp, "proved")
    comp = pr.get("complete")
    unres = pr.get("unresolved") or []
    return ('<div class="blk blk-proved" data-mc-block="proved-bound">'
            f'<h3>{_e(PROVED_LABEL.capitalize())}</h3><p class="lbl">{_e(PROVED_LABEL)}: '
            + (_e(PROVED_SUB) + "." if comp else
               '<b>INCOMPLETE</b>: some combinations are not covered, so this is not a bound for the whole range.') + '</p>'
            '<table class="kv">'
            f'<tr><th>lower bound on the margin</th><td>&ge; {_mm_f(_sub(pp, "margin_lower_bound_mm"), pr.get("margin_lower_bound_mm"))}</td></tr>'
            f'<tr><th>complete</th><td>{F(_sub(pp, "complete"), comp)}</td></tr>'
            f'<tr><th>method</th><td>{F(_sub(pp, "method"), pr.get("method"))}</td></tr>'
            f'<tr><th>holds for</th><td>{F(_sub(pp, "holds_for"), pr.get("holds_for"))}</td></tr>'
            + (f'<tr><th>unresolved</th><td>{_e(value_text("", unres))}</td></tr>' if unres else "")
            + '</table><p class="muted">A proof over the whole range: no combination of the applied tolerances goes below this '
            'bound. It is a lower bound, not a scenario.</p></div>')


def _between(tol, tp):
    we, pr = _dict(tol.get("worst_evaluated")), _dict(tol.get("proved"))
    lb, wm = num(pr.get("margin_lower_bound_mm")), num(we.get("margin_mm"))
    if pr.get("complete") and lb is not None and wm is not None:
        low, high = ends(lb, wm, 3, meeting(we))
        of = " of the parts with a tolerance" if we.get("lower_margin_not_affected_by_tolerances") else ""
        return (f'<p>Checked scenarios versus the proved bound: the checker found a combination with margin '
                f'{F(_sub(tp, "worst_evaluated", "margin_mm"), wm)} mm and proved that no combination goes below '
                f'{F(_sub(tp, "proved", "margin_lower_bound_mm"), lb)} mm. With the rounding of these numbers the true worst margin{of} is somewhere from {_e(low)} to {_e(high)} mm.</p>')
    if wm is not None:
        return (f'<p>Checked scenarios versus the proved bound: the worst checked combination has margin '
                f'{F(_sub(tp, "worst_evaluated", "margin_mm"), wm)} mm; there is no complete proof over the whole range, '
                'so the true worst may be lower.</p>')
    return ""


def _axial_failure_note(req, rp):
    """When a failing pair's gap is axial at its pose (a longitudinal section exists), say that an axial
    position (seat height, stop, end of travel) is a candidate too: the generic correction text is written
    for an opening across the motion (phase4/SOL_REVIEW.md P2)."""
    out = []
    for n, s in enumerate(req.get("sections") or []):
        if isinstance(s, dict) and s.get("cut") == "longitudinal" and s.get("role") in ("nominal_failure", "tolerance_worst") \
                and num(s.get("margin_mm")) is not None and s["margin_mm"] < 0:
            gv = _dict(s.get("gap_vector"))
            sp = _sub(rp, "sections", n)
            out.append(f'<p class="muted">At the pose of section <code>{G(_sub(sp, "id"), s.get("id"))}</code> the gap is axial '
                       f'(along the motion {G(_sub(sp, "gap_vector", "along_motion_mm"), gv.get("along_motion_mm"))} mm, across '
                       f'{G(_sub(sp, "gap_vector", "transverse_mm"), gv.get("transverse_mm"))} mm): the parts meet end-on, so '
                       'an axial position (seat height, stop, end of travel) is a candidate correction as well as the text '
                       'above. Only a rerun of the same requirement verifies either.</p>')
            break
    return "".join(out)


def _advice_html(path, said, final):
    """The checker's own correction where it holds, and what a PASS takes; or the sentence that stands in its place (enough.py)."""
    entry = final["entry"]
    if entry:
        aside = enough.aside(said, entry)
        return (F(path, said) + f"<br>{_e(aside)} " if aside else "") + f'<b>{_e(entry["text"])}.</b>'
    for limit in (enough.ALONE, enough.DRAWN, enough.DEEPER):
        if final["text"] == said + limit:
            return F(path, said) + f"<b>{_e(limit)}</b>"
    return F(path, said) if final["text"] == said else _e(final["text"])


def _table_advice(path, said, final):
    text = enough.shown(final) if final else said
    return F(path, said, "") if text == said else _e(text)


def _short_of(final):
    """Is a sentence in a table one whose amount reaches the minimum alone?"""
    return bool(final) and (bool(final["entry"]) and enough.shown(final) == final["fit"] or any(x in final["text"] for x in (enough.ALONE, enough.DRAWN)))


def _suggested_block(req, rp, result=None, opening=None):
    tol = req.get("tolerance")
    fails = [(k, i) for k, i in enumerate(req.get("items") or []) if isinstance(i, dict) and i.get("status") == "FAIL"]
    witness = isinstance(tol, dict) and tol.get("verdict") == "FAIL"
    if not fails and not witness:
        return ""
    H = ['<div class="blk blk-change" data-mc-block="suggested-change"><h3>Candidate correction</h3>'
         '<p class="muted">Corrections are candidates: '
         'none is tried until the check runs again on the changed design.</p>']
    finals = {x["at"]: x for x in enough._finals(req, opening=opening)}
    for k, it in fails:
        ip = _sub(rp, "items", k)
        H.append(f'<p><b>Candidate for the nominal geometry</b> (scenario: nominal, no tolerance applied), item '
                 f'<b>{_e(short_label(it))}</b>: '
                 + (_advice_html(_sub(ip, "correction"), it["correction"], finals[("items", k)]) if ("items", k) in finals else
                    '<span class="muted">the result gives no correction text for this item</span>')
                 + f'<br><span class="muted">where: {_item_where_f(req, rp, ip, it)}</span></p>')
    if witness:
        tp = _sub(rp, "tolerance")
        we = _dict(tol.get("worst_evaluated"))
        corr, cpath, final = we.get("correction"), _sub(tp, "worst_evaluated", "correction"), finals.get(("worst",))
        if not corr:
            for n, ti in enumerate(tol.get("items") or []):
                if isinstance(ti, dict) and ti.get("key") == we.get("item") and ti.get("correction"):
                    corr, cpath, final = ti["correction"], _sub(tp, "items", n, "correction"), finals.get(("cases", n))
        H.append(f'<p><b>Candidate for the worst scenario</b> ({_scenario_f(_sub(tp, "worst_evaluated", "scenario"), we.get("scenario"))}), '
                 f'item <code>{F(_sub(tp, "worst_evaluated", "item"), we.get("item"))}</code>: '
                 + (_advice_html(cpath, corr, final) if corr and final else '<span class="muted">the result gives no correction text for the worst scenario</span>')
                 + '</p><p class="muted">A tolerance tightening is not proven sufficient until the requirement is rerun.</p>')
    H.append(_axial_failure_note(req, rp))
    H.append('</div>')
    return "".join(H)


def _cmp_row(cmp, rid):
    for n, r in enumerate(cmp.get("requirements") or []):
        if isinstance(r, dict) and r.get("id") == rid:
            return n, r
    return None, None


def _after_inputs(cmp):
    """The after inputs that changed against before (all after inputs if none is marked changed)."""
    b = {(_dict(i).get("role")): _dict(i) for i in _dict(cmp.get("before")).get("inputs") or []}
    out = []
    for n, i in enumerate(_dict(cmp.get("after")).get("inputs") or []):
        i = _dict(i)
        bi = b.get(i.get("role"))
        if bi is None or bi.get("sha256") != i.get("sha256") or bi.get("file") != i.get("file"):
            out.append((n, i))
    return out or list(enumerate(_dict(i) for i in _dict(cmp.get("after")).get("inputs") or []))


def _transition_html(t, tag="div"):
    """What was recorded before and after, and what is not established (transitions.py): no box of it is green."""
    if not t:
        return ""
    return (f'<{tag} class="warnbox"><b>Recorded as {_e(t.get("before"))} before and as {_e(t.get("after"))} after. '
            + ("" if t.get("counted") else "Not the same check on both sides: not counted as resolved. ") + 'Not established:</b><ul>'
            + "".join(f'<li>{_e(_dict(x).get("text"))}</li>' for x in t.get("not_established") or []) + f'</ul></{tag}>')


def _fix_block(req, result, owner=None):
    """What a run with a baseline records of a failure of this requirement: the two verdicts, their margins, and what is not established."""
    cmp = transitions.plain(result.get("comparison"))
    if not isinstance(cmp, dict):
        return ""
    n, row = _cmp_row(cmp, req.get("id"))
    if row is None and owner:
        n, row = _cmp_row(cmp, owner)
    t = _dict(row.get("transition")) if row else {}
    if not t:
        return _not_verified(row, "p")
    ins = _after_inputs(cmp)
    inputs = ", ".join(f'{_e(i.get("role"))} = <code>{_e(i.get("file"))}</code>' for _k, i in ins) or "not listed in the comparison"
    H = ['<div class="blk blk-fix" data-mc-block="transition"><h3>Against the baseline</h3>', _transition_html(t), f'<p class="muted">Later inputs: {inputs}</p>',
         '<table class="kv"><tr><th></th><th>before (baseline)</th><th>after</th></tr>']
    mg = _dict(row.get("margin"))
    for a, mk in (("nominal", "nominal"), ("tolerance", "tolerance_worst")):
        r, m = _dict(row.get(a)), _dict(mg.get(mk))
        if r.get("before") or r.get("after"):
            H.append(f'<tr><th>{_e(a)}</th><td>{_st(r.get("before"))} margin {_e(fmt_mm(m.get("before")))} mm</td>'
                     f'<td>{_st(r.get("after"))} margin {_e(fmt_mm(m.get("after")))} mm</td></tr>')
    H.append('</table>')
    H.append(_definition_changes_html(row, _sub("comparison", "requirements", n)))
    H.append('</div>')
    return "".join(H)


def _not_verified(row, tag):
    if not row:
        return f'<{tag} class="muted" data-mc-note="no-row">This requirement has no row in the comparison with the baseline.</{tag}>'
    bits = [f'{_e(a)} {_e(_dict(row.get(a)).get("before") or "n/a")} &rarr; {_e(_dict(row.get(a)).get("after") or "n/a")}'
            for a in ("nominal", "tolerance") if _dict(row.get(a)).get("change")]
    return f'<{tag} class="muted" data-mc-note="against-baseline">Against the baseline: ' + ("; ".join(bits) or "nothing recorded") + f'.</{tag}>'


ROLE_TEXT = {"nominal_limiting": "limiting item at nominal", "tolerance_worst": "worst checked scenario",
             "nominal_failure": "failure at nominal, first violating pose"}


def _axis_name(a):
    if isinstance(a, (list, tuple)) and len(a) == 3 and all(num(c) is not None for c in a):
        for i in range(3):
            if abs(abs(a[i]) - 1.0) < 1e-9:
                return ("" if a[i] > 0 else "-") + "XYZ"[i]
        return "(" + ", ".join(f"{c:.3f}" for c in a) + ")"
    return "?"


def _n(x):
    """A JSON number written for SVG (repr keeps every digit, so cx equals the JSON value)."""
    x = float(x)
    return repr(0.0 if x == 0 else x)


def _svg(sec):
    win = sec.get("window_mm")
    if not (isinstance(win, list) and len(win) == 4 and all(num(c) is not None for c in win)) or win[2] <= win[0] or win[3] <= win[1]:
        return '<p class="muted">No drawing: the section has no window.</p>'
    umin, vmin, umax, vmax = (float(c) for c in win)
    w, h = umax - umin, vmax - vmin
    out = [f'<svg class="sec" viewBox="{_n(umin)} {_n(-vmax)} {_n(w)} {_n(h)}" preserveAspectRatio="xMidYMid meet" '
           f'role="img" aria-label="{_e(sec.get("id"))}">',
           f'<rect class="bg" x="{_n(umin)}" y="{_n(-vmax)}" width="{_n(w)}" height="{_n(h)}"/>']
    for part in ("obstacle", "mover"):
        loops = [lp for lp in _dict(sec.get(part)).get("loops") or [] if isinstance(lp, list)]
        good = [lp for lp in loops if all(isinstance(q, list) and len(q) == 2 and num(q[0]) is not None and num(q[1]) is not None for q in lp)]
        if good:
            d = " ".join("M" + " L".join(f"{_n(q[0])},{_n(-q[1])}" for q in lp) + " Z" for lp in good)
            out.append(f'<path class="fill-{part}" fill-rule="evenodd" d="{d}"/>')
        for lp in loops:
            pts = " ".join(f"{_n(q[0])},{_n(-q[1])}" for q in lp if isinstance(q, list) and len(q) == 2
                           and num(q[0]) is not None and num(q[1]) is not None)
            out.append(f'<polygon data-mc-part="{part}" class="ln-{part}" points="{pts}"/>')
    pts = _dict(sec.get("points"))
    mu, ou = pts.get("mover_uv"), pts.get("obstacle_uv")
    ok = lambda p: isinstance(p, list) and len(p) == 2 and all(num(c) is not None for c in p)   # noqa: E731
    r = max(w, h) * 0.008
    if ok(mu) and ok(ou):
        bad = num(sec.get("margin_mm")) is not None and sec["margin_mm"] < 0
        out.append(f'<line class="gap{" bad" if bad else ""}" x1="{_n(ou[0])}" y1="{_n(-ou[1])}" x2="{_n(mu[0])}" y2="{_n(-mu[1])}"/>')
    for name, p in (("obstacle", ou), ("mover", mu)):
        if ok(p):
            out.append(f'<circle data-mc-point="{name}" class="pt-{name}" cx="{_n(p[0])}" cy="{_n(-p[1])}" r="{_n(r)}"/>')
    # scale bar: 1, 2, 5 or 10 mm, about a fifth of the width
    bar = next((b for b in (0.5, 1, 2, 5, 10, 20, 50) if b >= w / 8), 50)
    x0, y0 = umin + w * 0.04, -vmin - h * 0.05
    out.append(f'<line class="scale" x1="{_n(x0)}" y1="{_n(y0)}" x2="{_n(x0 + bar)}" y2="{_n(y0)}"/>'
               f'<text class="scale" x="{_n(x0)}" y="{_n(y0 - h * 0.02)}" font-size="{_n(h * 0.04)}">{bar:g} mm</text>')
    out.append('</svg>')
    return "".join(out)


CUT_TEXT = {"longitudinal": "longitudinal cut: the plane contains the motion direction and the obstacle's closest point",
            "transverse": "transverse cut: the plane is normal to the motion"}


def _section_figure(sec, n, rp, req=None, attr="data-mc-section"):
    sp = _sub(rp, "sections", n)
    pl = _dict(sec.get("plane"))
    pose = _dict(sec.get("pose"))
    role = sec.get("role")
    H = [f'<figure class="blk" data-mc-block="section" {attr}="{_e(sec.get("id"))}">']
    H.append(_svg(sec) if not sec.get("error") or _dict(sec.get("mover")).get("loops") else
             f'<p class="badbox">No drawing: {F(_sub(sp, "error"), sec.get("error"))}</p>')
    u, v = _axis_name(pl.get("u_axis")), _axis_name(pl.get("v_axis"))
    cap = [f'<b>Section {n + 1}: {_e(ROLE_TEXT.get(role, role or "section"))}</b> '
           f'<code class="muted">{F(_sub(sp, "id"), sec.get("id"))}</code>']
    if pl:
        cap.append(f'plane {F(_sub(sp, "plane", "label"), pl.get("label"))}; drawn axes u = {_e(u)} (right), v = {_e(v)} (up), '
                   'assembly coordinates in mm')
    cap.append(f'item <code>{F(_sub(sp, "item"), sec.get("item"))}</code>: '
               f'<span class="key-m">mover</span> {_e(_dict(sec.get("mover")).get("part") or "n/a")}, '
               f'<span class="key-o">obstacle</span> {_e(_dict(sec.get("obstacle")).get("part") or "n/a")}')
    if num(sec.get("gap_mm")) is not None or num(sec.get("margin_mm")) is not None:
        cap.append(f'gap {_mm_f(_sub(sp, "gap_mm"), sec.get("gap_mm"))} (nominal outlines), profiles '
                   f'{_mm_f(_sub(sp, "profile_mm"), sec.get("profile_mm"))} (not drawn), requirement '
                   f'{_mm_f(_sub(sp, "requirement_mm"), sec.get("requirement_mm"))}, margin at this pose '
                   f'{_mm_f(_sub(sp, "margin_mm"), sec.get("margin_mm"))}'
                   + (f'; the result reports {_mm_f(_sub(sp, "reported_margin_mm"), sec.get("reported_margin_mm"))} for this item '
                      'at the pose of its reported value' if num(sec.get("reported_margin_mm")) is not None else ""))
    pz = [f'stroke {_mm_f(_sub(sp, "pose", "stroke_mm"), pose.get("stroke_mm"))} (travel '
          f'{_mm_f(_sub(sp, "pose", "travel_mm"), pose.get("travel_mm"))} from the drawn position)'
          if num(pose.get("stroke_mm")) is not None else "static (no stroke)"]
    pz.append("scenario: " + (_scenario_f(_sub(sp, "pose", "scenario"), pose.get("scenario"))
                              if isinstance(pose.get("scenario"), dict) else "nominal (no tolerance applied)"))
    pd = _dict(sec.get("pose_detail"))
    pdp = _sub(sp, "pose_detail")
    if isinstance(pd.get("tip_xyz_mm"), list):
        pz.append(f'tip of {G(_sub(pdp, "envelope"), pd.get("envelope"), "the envelope")} at {_vec_f(_sub(pdp, "tip_xyz_mm"), pd["tip_xyz_mm"])}')
    if isinstance(pd.get("mover_translation_mm"), list):
        pz.append(f'mover translation {_vec_f(_sub(pdp, "mover_translation_mm"), pd["mover_translation_mm"])}')
    if pd.get("frame"):
        pz.append(G(_sub(pdp, "frame"), pd["frame"]))
    cap.append("pose: " + "; ".join(pz))
    if sec.get("cut"):
        cap.append(f'<b>{F(_sub(sp, "cut"), sec.get("cut"))}</b> <span class="muted">({_e(CUT_TEXT.get(sec.get("cut"), ""))})</span>')
        gv = _dict(sec.get("gap_vector"))
        if gv:
            gp = _sub(sp, "gap_vector")
            cap.append(f'gap vector (mover &rarr; obstacle) {_vec_f(_sub(gp, "vector_mm"), gv.get("vector_mm"))}: along the motion '
                       f'{_mm_f(_sub(gp, "along_motion_mm"), gv.get("along_motion_mm"))}, across '
                       f'{_mm_f(_sub(gp, "transverse_mm"), gv.get("transverse_mm"))}; axial: {F(_sub(gp, "axial"), gv.get("axial"))}')
    lp = _dict(sec.get("limiting_pose"))
    if lp:
        lpp = _sub(sp, "limiting_pose")
        if lp.get("same_pose"):
            cap.append('<span class="muted">same pose as the limiting item</span>')
        else:
            cap.append(f'<span class="warnchip">pose differs from the limiting item\'s</span> this section: margin '
                       f'{_mm_f(_sub(sp, "margin_mm"), sec.get("margin_mm"))} at '
                       + (f'stroke {_mm_f(_sub(sp, "pose", "stroke_mm"), pose.get("stroke_mm"))}' if num(pose.get("stroke_mm")) is not None else "its pose")
                       + (" (tolerance scenario above)" if isinstance(pose.get("scenario"), dict) and pose.get("scenario") else "")
                       + f'; limiting item <code>{F(_sub(lpp, "item"), lp.get("item"))}</code>: margin '
                       f'{_mm_f(_sub(lpp, "margin_mm"), lp.get("margin_mm"), at_most=lp.get("margin_kind") == "at_most")}'
                       + (' (at most)' if lp.get("margin_kind") == "at_most" else "")
                       + (f' at stroke {_mm_f(_sub(lpp, "stroke_mm"), lp.get("stroke_mm"))}' if num(lp.get("stroke_mm")) is not None else "")
                       + ', nominal')
    if sec.get("error"):
        cap.append(f'<span class="neg">section error: {F(_sub(sp, "error"), sec["error"])}</span>')
    for k, nt in enumerate(sec.get("notes") or []):
        cap.append(f'<span class="muted">{F(_sub(sp, "notes", k), nt)}</span>')
    H.append('<figcaption>' + "<br>".join(cap) + '</figcaption></figure>')
    return "".join(H)


def _details_html(req, rp):
    """Every item, then the tolerance detail (naive sweeps, per-item worst, assumptions, scenarios)."""
    H = []
    its = [(k, i) for k, i in enumerate(req.get("items") or []) if isinstance(i, dict)]
    finals = {x["at"]: x for x in enough._finals(req)}
    if its:
        rows = []
        for k, i in its:
            ip = _sub(rp, "items", k)
            mg = (("&le; " if i.get("margin_kind") == "at_most" else "") + _mm_f(_sub(ip, "margin_mm"), i.get("margin_mm"), "", at_most=i.get("margin_kind") == "at_most"))
            rows.append(f'<tr><td>{_e(short_label(i))}<br><code class="muted">{F(_sub(ip, "key"), i.get("key"))}</code></td>'
                        f'<td>{_part_status(req, i.get("status"), _sub(ip, "status"))}</td>'
                        + "".join(f'<td class="n">{_e(fmt_mm(x, sign=False))}</td>' for x in statements.seat_row(i) or ()) +
                        ("" if statements.seat_row(i) else f'<td class="n">{_mm_f(_sub(ip, "value_mm"), i.get("value_mm"), "")}</td>'
                         f'<td class="n">{_mm_f(_sub(ip, "requirement_mm"), i.get("requirement_mm"), "")}</td>') +
                        f'<td class="n">{mg}</td><td class="n">{_mm_f(_sub(ip, "margin_proved_mm"), i.get("margin_proved_mm"), "")}</td>'
                        f'<td>{_item_where_f(req, rp, ip, i)}</td>'
                        f'<td>{_table_advice(_sub(ip, "correction"), i.get("correction"), finals.get(("items", k)))}</td></tr>')
        H.append('<h3>Items</h3><table><tr><th>item</th><th>status</th><th>value, mm</th><th>required, mm</th>'
                 '<th>margin, mm</th><th>proved, mm</th><th>where</th><th>correction</th></tr>' + "".join(rows) + '</table>'
                 + ('<p class="muted">The corrections in this table reach the minimum alone. What a PASS takes is under "Candidate correction".</p>'
                    if any(_short_of(finals.get(("items", k))) for k, _i in its) else ""))
    elif req.get("verdict") != "PASS":
        H.append('<p class="muted">No items: the requirement was not evaluated (see the reasons).</p>')
    tol = req.get("tolerance")
    if not isinstance(tol, dict):
        return "".join(H)
    tp = _sub(rp, "tolerance")
    rows = [f'<tr><th>nominal margin</th><td class="n">{_mm_f(_sub(tp, "nominal_margin_mm"), tol.get("nominal_margin_mm"))}</td>'
            '<td>at the nominal geometry</td></tr>']
    ns = _dict(tol.get("naive_sweeps"))
    if ns:
        rows.append(f'<tr><th>one tolerance at a time</th><td class="n">{_mm_f(_sub(tp, "naive_sweeps", "one_at_a_time_margin_mm"), ns.get("one_at_a_time_margin_mm"))}</td>'
                    '<td class="muted">each tolerance alone at each end of its range; information only, never a verdict</td></tr>'
                    f'<tr><th>every corner</th><td class="n">{_mm_f(_sub(tp, "naive_sweeps", "corners_margin_mm"), ns.get("corners_margin_mm"))}</td>'
                    '<td class="muted">every combination of range ends; information only, never a verdict</td></tr>')
    H.append('<h3>Within tolerance: detail</h3><table>' + "".join(rows) + '</table>')
    titems = [(k, i) for k, i in enumerate(tol.get("items") or []) if isinstance(i, dict)]
    finals = {x["at"]: x for x in enough._finals(req)}
    if titems:
        H.append('<table><tr><th>item</th><th>status</th><th>worst, mm</th><th>proved, mm</th><th>scenario</th><th>correction</th></tr>'
                 + "".join(f'<tr><td><code>{F(_sub(tp, "items", k, "key"), i.get("key"))}</code></td>'
                           f'<td>{_part_status(req, i.get("status"), _sub(tp, "items", k, "status"), "with tolerances")}</td>'
                           f'<td class="n">{_mm_f(_sub(tp, "items", k, "worst_margin_mm"), i.get("worst_margin_mm"), "")}</td>'
                           f'<td class="n">{_mm_f(_sub(tp, "items", k, "proved_margin_mm"), i.get("proved_margin_mm"), "")}</td>'
                           f'<td>{_scenario_f(_sub(tp, "items", k, "scenario"), i.get("scenario"))}</td>'
                           f'<td>{_table_advice(_sub(tp, "items", k, "correction"), i.get("correction"), finals.get(("cases", k)))}</td></tr>' for k, i in titems)
                 + '</table>' + ('<p class="muted">The corrections in this table reach the minimum alone. A PASS takes more, and how much is not known here.</p>'
                                 if any(_short_of(finals.get(("cases", k))) for k, _i in titems) else ""))
    if tol.get("assumptions"):
        H.append('<p class="muted">Assumptions:</p><ul class="muted">'
                 + "".join(f"<li>{_e(a)}</li>" for a in tol["assumptions"]) + '</ul>')
    sc = [(k, s) for k, s in enumerate(tol.get("scenarios") or []) if isinstance(s, dict)]
    if sc or tol.get("scenarios_evaluated") is not None:
        cnt = F(_sub(tp, "scenarios_evaluated"), tol["scenarios_evaluated"]) if tol.get("scenarios_evaluated") is not None else _e(len(sc))
        H.append(f'<details><summary>{cnt} scenario(s) evaluated</summary><table>'
                 '<tr><th>item</th><th>scenario</th><th>margin, mm</th><th>status</th></tr>'
                 + "".join(f'<tr><td><code>{_e(s.get("item"))}</code></td>'
                           f'<td>{_scenario_f(_sub(tp, "scenarios", k, "scenario"), s.get("scenario"))}</td>'
                           f'<td class="n">{_mm_f(_sub(tp, "scenarios", k, "margin_mm"), s.get("margin_mm"), "")}</td>'
                           f'<td>{_e(s.get("status"))}</td></tr>' for k, s in sc)
                 + '</table></details>')
    return "".join(H)


# ---------------------------------------------------------------- phase 5 (phase5/SPEC.md 1.7, 1.8, 2.5, 4)
#
# New panels carry data-mc-panel, not data-mc-block (the phase-4 grader accepts only its seven block
# names): design-revision, quantities, record, witnesses, operation, first-blocked, first-unresolved,
# states, operations, procedure. Every value shown from the result is a field span, as in phase 4.
# Operation section figures carry OP_SECTION_ATTR instead of data-mc-section: the phase-4 grader counts
# data-mc-section figures against requirements[].sections only.

OP_SECTION_ATTR = "data-mc-op-section"
PROOF_TEXT = {"tolerance_proved": "tolerance verdict PASS with a complete lower bound",
              "nominal_proved": "the parts as drawn meet the limit (certified lower bound for motion pairs, exact distance for static pairs)",
              "nominal_only": "the parts as drawn meet the limit, with the tolerances skipped (--no-tolerance)",
              "none": "no proof", "tolerance": "a proof over every applicable tolerance",
              "nominal": "a nominal proof (no tolerance applies)"}


def G(path, value, missing="n/a"):
    """F, but a scalar whose path cannot be written in the path syntax is shown as plain text."""
    if path is None and value is not None and not isinstance(value, (dict, list)):
        return _e(fmt_field("", value))
    return F(path, value, missing)


def _vec_f(path, v, unit=" mm"):
    if not isinstance(v, (list, tuple)) or not v or any(num(c) is None for c in v):
        return '<span class="muted">n/a</span>'
    return "(" + ", ".join(G(_sub(path, i), c) for i, c in enumerate(v)) + ")" + _e(unit)


def _strs_f(path, v, code=False, empty="none"):
    if not isinstance(v, (list, tuple)) or not v:
        return f'<span class="muted">{_e(empty)}</span>'
    out = []
    for i, x in enumerate(v):
        if isinstance(x, (dict, list)):
            out.append(_generic_f(_sub(path, i), x))
        else:
            out.append((f"<code>{G(_sub(path, i), x)}</code>" if code else G(_sub(path, i), x)))
    return ", ".join(out)


def _generic_f(path, x, depth=0):
    """Any JSON value, every scalar a field span: dicts as key/value tables, lists of scalars inline."""
    if isinstance(x, dict):
        if not x:
            return '<span class="muted">none</span>'
        if depth > 3:
            return _e(json.dumps(x)[:200])
        rows = "".join(f'<tr><th>{_e(plain_key(k))}</th><td>{_generic_f(_sub(path, k), v, depth + 1)}'
                       f'{_e(unit_of(k)) if num(v) is not None else ""}</td></tr>' for k, v in x.items())
        return f'<table class="kv">{rows}</table>'
    if isinstance(x, list):
        if not x:
            return '<span class="muted">none</span>'
        if all(not isinstance(c, (dict, list)) for c in x):
            if all(num(c) is not None for c in x) and len(x) == 3:
                return _vec_f(path, x, "")
            return ", ".join(G(_sub(path, i), c) for i, c in enumerate(x))
        return "<ol>" + "".join(f"<li>{_generic_f(_sub(path, i), c, depth + 1)}</li>" for i, c in enumerate(x)) + "</ol>"
    if x is None:
        return '<span class="muted">none</span>'
    return G(path, x)


def _field_list_rows(path, rows, cols):
    """A table: one row per dict in `rows`, one column per (key, header, kind) of `cols`."""
    if not rows:
        return ""
    head = "".join(f"<th>{_e(h)}</th>" for _, h, _ in cols)
    body = []
    for k, r in rows:
        rp = _sub(path, k)
        cells = []
        for key, _, kind in cols:
            v = r.get(key)
            if kind == "vec":
                cells.append(_vec_f(_sub(rp, key), v, ""))
            elif kind == "code":
                cells.append(f"<code>{G(_sub(rp, key), v, '')}</code>" if v is not None else "")
            elif kind == "list":
                cells.append(_strs_f(_sub(rp, key), v))
            elif isinstance(v, (dict, list)):
                cells.append(_generic_f(_sub(rp, key), v))
            else:
                cells.append(G(_sub(rp, key), v, ""))
        body.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    return f'<table><tr>{head}</tr>' + "".join(body) + '</table>'


def _indexed(x):
    return [(k, r) for k, r in enumerate(x or []) if isinstance(r, dict)]


# ---- the three quantities

def _quantities_panel(req, rp):
    """First failure, worst observed margin, proved bound: three separately labelled quantities."""
    res = _dict(req.get("result"))
    items = _items(req)
    tol = req.get("tolerance") if isinstance(req.get("tolerance"), dict) else None
    if not items and not res and not tol:
        # not evaluated (setup reason, unresolved datum or dependency): the panel still states all three
        why = "; ".join(str(_dict(r).get("code")) for r in req.get("reasons") or [] if _dict(r).get("code")) or "not evaluated"
        none = f'<p class="muted">none: not evaluated ({_e(why)})</p>'
        return ('<div class="blk blk-q" data-mc-panel="quantities"><h3>Three quantities, kept apart</h3>'
                '<div data-mc-quantity="first-failure"><p class="lbl">First failure</p>' + none + '</div>'
                '<div data-mc-quantity="worst-observed"><p class="lbl">Worst observed margin</p>' + none + '</div>'
                '<div data-mc-quantity="proved-bound"><p class="lbl">Proved bound</p>' + none + '</div></div>')
    resp = _sub(rp, "result")
    H = ['<div class="blk blk-q" data-mc-panel="quantities"><h3>Three quantities, kept apart</h3>']
    # first failure
    fv = _dict(res.get("first_violation"))
    fp = _sub(resp, "first_violation")
    static = req.get("kind") == "clearance"
    if fv:
        br = fv.get("bracket_mm") if isinstance(fv.get("bracket_mm"), list) else None
        txt = (f'stroke {_mm_f(_sub(fp, "stroke_mm"), fv.get("stroke_mm"))} (travel '
               f'{_mm_f(_sub(fp, "travel_mm"), fv.get("travel_mm"))} from the drawn position), pair '
               f'<code>{G(_sub(fp, "moving"), fv.get("moving"))}</code> / <code>{G(_sub(fp, "obstacle"), fv.get("obstacle"))}</code>: '
               f'{G(_sub(fp, "kind"), fv.get("kind"))}'
               + (f'; the boundary lies in travel [{", ".join(f"{x:.6f}" for x in overlaps.outward(*br, way=[_dict(res.get("stroke")).get(k) for k in ("start_travel_mm", "end_travel_mm")]))}] mm (the recorded stations, as wide as their rounding allows)'
                  if br and len(br) == 2 and all(num(x) is not None for x in br) else ""))
    elif static and any(i.get("status") == "FAIL" for i in items):
        fails = [(k, i) for k, i in enumerate(req.get("items") or []) if isinstance(i, dict) and i.get("status") == "FAIL"]
        txt = ("static check (no stroke): each failing pair fails at its only pose: "
               + ", ".join(f'<code>{G(_sub(rp, "items", k, "key"), i.get("key"))}</code>' for k, i in fails))
    elif req.get("verdict") == "FAIL":
        txt = '<span class="muted">the result names no first stroke position for this failure</span>'
    else:
        txt = '<span class="muted">none: no definite violation at nominal' + ("" if static else " over the stroke") + '</span>'
    H.append(f'<div data-mc-quantity="first-failure"><p class="lbl">First failure <span class="muted">(the first stroke '
             f'position with a definite violation, nominal geometry)</span></p><p>{txt}</p></div>')
    # worst observed margin
    m = _dict(req.get("margin"))
    mp = _sub(rp, "margin")
    k, it = _item_index(req, m.get("item"))
    rows = []
    if num(m.get("margin_mm")) is not None:
        w = _dict(_dict(it).get("where"))
        ip = _sub(rp, "items", k) if k is not None else None
        rows.append(f'<li>nominal: {_mm_f(_sub(mp, "margin_mm"), m.get("margin_mm"), at_most=_dict(it).get("margin_kind") == "at_most")}'
                    + (' <span class="muted">(at most: measured from the overlap depth)</span>' if _dict(it).get("margin_kind") == "at_most" else "")
                    + f' at <code>{G(_sub(mp, "item"), m.get("item"))}</code>'
                    + (f', stroke {_mm_f(_sub(ip, "where", "at_stroke_mm"), w.get("at_stroke_mm"))}' if num(w.get("at_stroke_mm")) is not None
                       else ", static pose" if static else "")
                    + '</li>')
    we = _dict(_dict(tol).get("worst_evaluated"))
    if we:
        wp = _sub(rp, "tolerance", "worst_evaluated")
        rows.append(f'<li>within tolerance (worst checked scenario): {_mm_f(_sub(wp, "margin_mm"), we.get("margin_mm"))} at '
                    f'<code>{G(_sub(wp, "item"), we.get("item"))}</code>'
                    + (f', stroke {_mm_f(_sub(wp, "at_stroke_mm"), we.get("at_stroke_mm"))}' if num(we.get("at_stroke_mm")) is not None else "")
                    + f'; scenario {_scenario_f(_sub(wp, "scenario"), we.get("scenario"))}</li>')
    H.append('<div data-mc-quantity="worst-observed"><p class="lbl">Worst observed margin <span class="muted">(the minimum '
             'evaluated, with its pose, rounded to nearest; the true minimum is this one or a smaller one)</span></p>'
             + ("<ul>" + "".join(rows) + "</ul>" if rows else '<p class="muted">none evaluated</p>') + '</div>')
    # proved bound
    rows = []
    if num(m.get("margin_proved_mm")) is not None:
        rows.append(f'<li>nominal: margin &ge; {_mm_f(_sub(mp, "margin_proved_mm"), m.get("margin_proved_mm"))}'
                    f' {_e(scope.holds(req) or "over the whole stroke")} (certified lower bound)</li>')
    elif m:
        rows.append('<li>nominal: none (no certified lower bound)</li>')
    pr = _dict(_dict(tol).get("proved"))
    if pr:
        pp = _sub(rp, "tolerance", "proved")
        rows.append(f'<li>within tolerance: margin &ge; {_mm_f(_sub(pp, "margin_lower_bound_mm"), pr.get("margin_lower_bound_mm"))}, '
                    f'complete {G(_sub(pp, "complete"), pr.get("complete"))}'
                    + ('' if pr.get("complete") else ' <span class="warnchip">incomplete: not a bound over the whole range</span>')
                    + '</li>')
    elif tol is not None:
        rows.append('<li>within tolerance: none</li>')
    H.append('<div data-mc-quantity="proved-bound"><p class="lbl">Proved bound <span class="muted">(certified lower bound '
             'on the margin, or none)</span></p>' + ("<ul>" + "".join(rows) + "</ul>" if rows else '<p class="muted">none</p>')
             + '</div></div>')
    return "".join(H)


# ---- the record (SPEC 1.8)

RECORD_KNOWN = {"schema", "rule", "frame", "occurrences", "dependencies", "tolerances", "binding", "proof", "gate",
                "semantic_sha256", "binding_sha256", "definition_sha256"}


def _reason_html(r, path):
    """One blocking reason: code, alias or datum, the affected rule, tolerance, message, next step, candidate."""
    bits = [f'<b>{G(_sub(path, "code"), r.get("code"))}</b>']
    if r.get("status"):
        bits.append(G(_sub(path, "status"), r.get("status")))
    for k, lab in (("alias", "alias"), ("datum", "datum"), ("part", "part"), ("rule", "rule"), ("tolerance", "tolerance")):
        if r.get(k) is not None and not isinstance(r.get(k), (dict, list)):
            bits.append(f'{lab} <code>{G(_sub(path, k), r.get(k))}</code>')
    H = ["; ".join(bits)]
    if r.get("message"):
        H.append(f': {G(_sub(path, "message"), r.get("message"))}')
    if r.get("next_step"):
        H.append(f'<br><span class="muted">next step:</span> {G(_sub(path, "next_step"), private.runs(r.get("next_step")))}')
    cr = r.get("candidate_rebind")
    if isinstance(cr, dict) and cr:
        H.append("<br>" + _candidate_html(cr, _sub(path, "candidate_rebind")))
    return "".join(H)


def _candidate_html(cr, path):
    out = (f'<span class="muted">candidate rebind:</span> alias <code>{G(_sub(path, "alias"), cr.get("alias"))}</code> &rarr; '
           f'<code>{G(_sub(path, "selector"), cr.get("selector"))}</code>'
           + (f' (solid <code>{G(_sub(path, "solid"), cr.get("solid"))}</code>)' if cr.get("solid") else "")
           + (f'; {G(_sub(path, "reason"), cr.get("reason"))}' if cr.get("reason") else "")
           + (f'; same fingerprint: {G(_sub(path, "fingerprint_match"), cr.get("fingerprint_match"))}'
              if cr.get("fingerprint_match") is not None else ""))
    if cr.get("command"):
        out += (f'<br><span class="muted">confirm it with:</span> <code>{G(_sub(path, "command"), cr.get("command"))}</code> '
                '<span class="muted">(a candidate: nothing is rebound until it is confirmed)</span>')
    return out


def _record_panel(req, rp):
    rec = req.get("record")
    if not isinstance(rec, dict) or not rec:
        return ""
    P = _sub(rp, "record")
    H = ['<div class="blk blk-record" data-mc-panel="record"><h3>Record: what this verdict rests on</h3>'
         f'<p class="muted">rule <code>{G(_sub(P, "rule"), rec.get("rule"))}</code>, record schema '
         f'{G(_sub(P, "schema"), rec.get("schema"))}</p>']
    # proof
    pr = _dict(rec.get("proof"))
    pp = _sub(P, "proof")
    if pr:
        H.append(f'<h4>Proof</h4><p>required: <b>{G(_sub(pp, "required"), pr.get("required"))}</b> '
                 f'<span class="muted">({_e(PROOF_TEXT.get(pr.get("required"), ""))})</span>; obtained: '
                 f'<b>{G(_sub(pp, "obtained"), pr.get("obtained"))}</b> <span class="muted">({_e(PROOF_TEXT.get(pr.get("obtained"), ""))})</span>; '
                 f'complete: {G(_sub(pp, "complete"), pr.get("complete"))}'
                 + (' <span class="warnchip">required proof not obtained: PASS is not allowed</span>' if pr.get("complete") is False else "")
                 + '</p>')
    # gate
    g = _dict(rec.get("gate"))
    gp = _sub(P, "gate")
    if g:
        blk = _indexed(g.get("blocking"))
        H.append(f'<h4>Gate</h4><p>PASS allowed: {G(_sub(gp, "pass_allowed"), g.get("pass_allowed"))}'
                 + (f'; verified failure: {G(_sub(gp, "verified_failure"), g.get("verified_failure"))}'
                    if g.get("verified_failure") is not None else "") + '</p>')
        if blk:
            H.append('<p>Blocking reasons (each prevents PASS):</p><ul>'
                     + "".join(f'<li>{_reason_html(r, _sub(gp, "blocking", k))}</li>' for k, r in blk) + '</ul>')
        uf = g.get("unverified_failure")
        if isinstance(uf, dict) and uf:
            H.append('<div class="warnbox"><b>Unverified failure</b>: a failure found on the usable part that may depend on '
                     'what the unresolved dependency turns out to be; kept as evidence, not as the verdict.'
                     + _generic_f(_sub(gp, "unverified_failure"), uf) + '</div>')
    # occurrences
    occ = _indexed(rec.get("occurrences"))
    if occ:
        rows = []
        for k, o in occ:
            op_ = _sub(P, "occurrences", k)
            sol = o.get("solids") if isinstance(o.get("solids"), list) else []
            rows.append(f'<tr><td>{G(_sub(op_, "role"), o.get("role"))}</td><td>{G(_sub(op_, "selection"), o.get("selection"))}</td>'
                        f'<td>{_strs_f(_sub(op_, "aliases"), o.get("aliases"), code=True)}</td>'
                        f'<td class="n">{G(_sub(op_, "count"), o.get("count"))}</td>'
                        f'<td><details><summary>{_e(len(sol))} solid key(s)</summary>{_strs_f(_sub(op_, "solids"), sol, code=True)}</details></td>'
                        f'<td><code class="muted">{G(_sub(op_, "membership_sha256"), o.get("membership_sha256"))}</code></td></tr>')
        H.append('<h4>Resolved occurrences</h4><table><tr><th>role</th><th>selection</th><th>aliases</th><th>solids</th>'
                 '<th>solid keys</th><th>membership sha256</th></tr>' + "".join(rows) + '</table>')
    # frame
    fr = _dict(rec.get("frame"))
    fp = _sub(P, "frame")
    if fr:
        H.append(f'<h4>Frame</h4><p>units {G(_sub(fp, "units"), fr.get("units"))}; every coordinate in the assembly frame of '
                 'input slot 1</p>')
        H.append(_field_list_rows(_sub(fp, "inputs"), _indexed(fr.get("inputs")),
                                  [("role", "input", ""), ("slot", "slot", ""), ("file", "file", "code"), ("sha256", "sha256", "code")]))
        dat = _indexed(fr.get("datums"))
        if dat:
            H.append('<p>Datums:</p>' + _field_list_rows(_sub(fp, "datums"), dat, [
                ("id", "datum", ""), ("kind", "kind", ""), ("source", "source", ""), ("status", "status", ""),
                ("point_mm", "point, mm", "vec"), ("direction", "direction", "vec"), ("normal", "normal", "vec"),
                ("measured_on", "measured on", ""), ("message", "message", "")]))
        env = _indexed(fr.get("envelopes"))
        if env:
            H.append('<p>Envelopes (modeled bodies, not in the STEP):</p>' + _field_list_rows(_sub(fp, "envelopes"), env, [
                ("name", "envelope", ""), ("kind", "kind", ""), ("diameter_mm", "diameter, mm", ""), ("length_mm", "length, mm", ""),
                ("tip_mm", "tip, mm", "vec"), ("direction", "direction", "vec"), ("basis", "basis", "")]))
        st = fr.get("state")
        if isinstance(st, dict) and st:
            H.append('<p>State:</p>' + _generic_f(_sub(fp, "state"), st))
        rest = {k: v for k, v in fr.items() if k not in ("units", "inputs", "datums", "envelopes", "state")}
        for k, v in rest.items():
            H.append(f'<p class="muted">{_e(plain_key(k))}: {_generic_f(_sub(fp, k), v)}</p>')
    # dependencies
    dep = _indexed(rec.get("dependencies"))
    if dep:
        rows = []
        for k, d in dep:
            dp = _sub(P, "dependencies", k)
            bad = d.get("required") and d.get("usable") is False
            rows.append(f'<tr{" class=neg" if bad else ""}><td><code>{G(_sub(dp, "alias"), d.get("alias"))}</code></td>'
                        f'<td>{_strs_f(_sub(dp, "roles"), d.get("roles"))}</td><td>{_strs_f(_sub(dp, "via"), d.get("via"))}</td>'
                        f'<td>{G(_sub(dp, "required"), d.get("required"))}</td><td>{G(_sub(dp, "status"), d.get("status"))}</td>'
                        f'<td>{G(_sub(dp, "identity"), d.get("identity"))}</td><td>{G(_sub(dp, "usable"), d.get("usable"))}</td>'
                        f'<td>{G(_sub(dp, "irrelevant_because"), d.get("irrelevant_because"), "")}</td>'
                        f'<td>{_candidate_html(d["candidate_rebind"], _sub(dp, "candidate_rebind")) if isinstance(d.get("candidate_rebind"), dict) and d["candidate_rebind"] else ""}</td></tr>')
        H.append('<h4>Dependencies</h4><table><tr><th>alias</th><th>roles</th><th>via</th><th>required</th><th>status</th>'
                 '<th>identity</th><th>usable</th><th>irrelevant because</th><th>candidate rebind</th></tr>' + "".join(rows) + '</table>')
    # tolerances
    t = _dict(rec.get("tolerances"))
    tp = _sub(P, "tolerances")
    if t:
        H.append('<h4>Tolerances</h4><table class="kv">'
                 f'<tr><th>declared</th><td>{_strs_f(_sub(tp, "declared"), t.get("declared"))}</td></tr>'
                 f'<tr><th>applicable</th><td>{_strs_f(_sub(tp, "applicable"), t.get("applicable"))}</td></tr>'
                 f'<tr><th>applied</th><td>{_strs_f(_sub(tp, "applied"), t.get("applied"))}</td></tr></table>')
        na = _indexed(t.get("not_applied"))
        if na:
            cols = [("id", "tolerance", ""), ("reason", "reason", ""), ("alias", "alias", "code"), ("aliases", "aliases", "list"),
                    ("because", "because", ""), ("message", "message", "")]
            cols = [c for c in cols if c[0] in ("id", "reason") or any(r.get(c[0]) is not None for _, r in na)]
            H.append('<p>Not applied, with the reason:</p>' + _field_list_rows(_sub(tp, "not_applied"), na, cols))
        oos = _indexed(t.get("out_of_scope"))
        if oos:
            H.append('<p class="muted">Out of scope (listed, not dependencies):</p>' + _field_list_rows(
                _sub(tp, "out_of_scope"), oos, [("id", "tolerance", ""), ("reason", "reason", "")]))
    # binding
    b = _dict(rec.get("binding"))
    bp = _sub(P, "binding")
    if b:
        H.append(f'<h4>Binding</h4><p>pinned: {G(_sub(bp, "pinned"), b.get("pinned"))}'
                 + ('' if b.get("pinned") is not False else ' <span class="muted">(no pinned binding: narrowing cannot be '
                                                             'detected; run <code>motioncheck project pin</code>)</span>')
                 + (f'; sha256 <code class="muted">{G(_sub(bp, "sha256"), b.get("sha256"))}</code>' if b.get("sha256") else "")
                 + (f'; pinned sha256 <code class="muted">{G(_sub(bp, "pinned_sha256"), b.get("pinned_sha256"))}</code>'
                    if b.get("pinned_sha256") else "") + '</p>')
        if b.get("accepted"):
            H.append(f'<p>Accepted bindings: {_strs_f(_sub(bp, "accepted"), b.get("accepted"))}</p>')
        if isinstance(b.get("current"), (dict, list)) and b.get("current"):
            H.append(f'<details><summary>current binding (what is pinned)</summary>{_generic_f(_sub(bp, "current"), b["current"])}</details>')
        ch = _indexed(b.get("changes"))
        if ch:
            H.append('<p>Changes against the pinned binding:</p><ul>' + "".join(
                f'<li><b>{G(_sub(bp, "changes", k, "kind"), c.get("kind"))}</b> '
                + _generic_f(_sub(bp, "changes", k), {x: y for x, y in c.items() if x != "kind"}) + '</li>' for k, c in ch) + '</ul>')
        rb = b.get("rebinds")
        if rb:
            H.append(f'<p>Confirmed rebinds used: {_generic_f(_sub(bp, "rebinds"), rb)}</p>')
    # hashes
    H.append('<details><summary>hashes</summary><table class="kv">' + "".join(
        f'<tr><th>{_e(k)}</th><td><code>{G(_sub(P, k), rec.get(k), "")}</code></td></tr>'
        for k in ("definition_sha256", "semantic_sha256", "binding_sha256") if rec.get(k)) + '</table></details>')
    rest = {k: v for k, v in rec.items() if k not in RECORD_KNOWN}
    if rest:
        H.append('<details><summary>other record fields</summary>' + _generic_f(P, rest) + '</details>')
    H.append('</div>')
    return "".join(H)


# ---- witnesses (SPEC 4.2)

def _witnesses_panel(req, rp):
    ws = _indexed(req.get("witnesses"))
    if not ws:
        if not isinstance(req.get("witnesses"), list) or not req.get("evaluated"):
            return ""
        m = _dict(req.get("margin"))
        why = ("every pair was proven clear by its bounding box: no pose was evaluated, so there is nothing to replay"
               if m.get("label") == "every pair, by bounding box" else
               "hole checks have no pair witness" if req.get("kind") == "pcb_mounting" else
               "the result names no failing, limiting or worst-scenario pair pose")
        return f'<div class="blk" data-mc-panel="witnesses"><h3>Witnesses</h3><p class="muted">None: {_e(why)}.</p></div>'

    rows = []
    for k, w in ws:
        wp = _sub(rp, "witnesses", k)
        if w.get("error"):
            rows.append(f'<tr><td><code>{G(_sub(wp, "id"), w.get("id"))}</code></td><td>{G(_sub(wp, "kind"), w.get("kind"), "")}</td>'
                        f'<td colspan="4" class="neg">not exported: {G(_sub(wp, "error"), w.get("error"))}</td></tr>')
            continue
        mv, ob, pose, ex = _dict(w.get("mover")), _dict(w.get("obstacle")), _dict(w.get("pose")), _dict(w.get("expected"))
        pp, ep = _sub(wp, "pose"), _sub(wp, "expected")
        env = mv.get("envelope")
        if isinstance(env, dict) and env:
            evp = _sub(wp, "mover", "envelope")
            mover = (f'envelope <b>{G(_sub(evp, "name"), env.get("name"))}</b> {G(_sub(evp, "kind"), env.get("kind"))} '
                     f'&empty;{G(_sub(evp, "diameter_mm"), env.get("diameter_mm"))} &times; {G(_sub(evp, "length_mm"), env.get("length_mm"))} mm, '
                     f'tip {_vec_f(_sub(evp, "tip_mm"), env.get("tip_mm"))}')
        else:
            mover = _strs_f(_sub(wp, "mover", "solids"), mv.get("solids"), code=True)
        pz = []
        if num(pose.get("stroke_mm")) is not None:
            pz.append(f'stroke {_mm_f(_sub(pp, "stroke_mm"), pose.get("stroke_mm"))}, mover translation '
                      f'{_vec_f(_sub(pp, "mover_translation_mm"), pose.get("mover_translation_mm"))}')
        else:
            pz.append("static pose")
        if isinstance(pose.get("tip_xyz_mm"), list):
            pz.append(f'tip at {_vec_f(_sub(pp, "tip_xyz_mm"), pose.get("tip_xyz_mm"))}')
        for key, off in _dict(pose.get("solid_offsets_mm")).items():
            pz.append(f'<code>{_e(key)}</code> offset {_vec_f(_sub(pp, "solid_offsets_mm", key), off)}')
        for j, r in _indexed(pose.get("rotations")):
            rpp = _sub(pp, "rotations", j)
            pz.append(f'rotation {G(_sub(rpp, "tolerance"), r.get("tolerance"), "")} {G(_sub(rpp, "angle_deg"), r.get("angle_deg"))}&deg; '
                      f'about {_vec_f(_sub(rpp, "axis"), r.get("axis"), "")} through {_vec_f(_sub(rpp, "point_mm"), r.get("point_mm"))}')
        if pose.get("frame"):
            pz.append(f'<span class="muted">{G(_sub(pp, "frame"), pose.get("frame"))}</span>')
        prof = sum(num(v) or 0.0 for v in _dict(w.get("profile_mm")).values())
        exp = (f'distance {_mm_f(_sub(ep, "distance_mm"), ex.get("distance_mm"))}, common volume '
               f'{G(_sub(ep, "overlap_mm3"), ex.get("overlap_mm3"))} mm&sup3;, requirement {_mm_f(_sub(ep, "requirement_mm"), ex.get("requirement_mm"))}'
               + (f', profiles {_mm_f(_sub(ep, "profile_total_mm"), ex.get("profile_total_mm"))}' if prof else "")
               + f', margin {_mm_f(_sub(ep, "margin_mm"), ex.get("margin_mm"))}')
        rep = _dict(w.get("reported"))
        if num(rep.get("difference_mm")) is not None:
            exp += (f'<br><span class="muted">against the engine\'s own number for this pose: difference '
                    f'{G(_sub(wp, "reported", "difference_mm"), rep.get("difference_mm"))} mm</span>')
        ins = "".join(f'<br><span class="muted">@{G(_sub(wp, "inputs", j, "slot"), i.get("slot"))} sha256 '
                      f'<code>{G(_sub(wp, "inputs", j, "sha256"), i.get("sha256"))}</code></span>' for j, i in _indexed(w.get("inputs")))
        rows.append(f'<tr><td><code>{G(_sub(wp, "id"), w.get("id"))}</code><br>{G(_sub(wp, "kind"), w.get("kind"))}'
                    f'<br><span class="muted">from {G(_sub(wp, "source"), w.get("source"), "")}</span></td>'
                    f'<td>{mover}</td><td>{_strs_f(_sub(wp, "obstacle", "solids"), ob.get("solids"), code=True)}</td>'
                    f'<td>{"<br>".join(pz)}</td><td>{exp}{ins}</td></tr>')
    return ('<div class="blk" data-mc-panel="witnesses"><h3>Witnesses</h3><p class="muted">Each witness is self-contained: the '
            'input files with their sha256, the solids (or the modeled envelope), the pose (rotations first, then solid offsets, '
            'then the mover translation, in the assembly frame of input slot 1) and the expected numbers. Recompute any of them '
            'from the files with <code>motioncheck replay RESULT.json --witness ID</code>.</p>'
            '<table><tr><th>witness</th><th>mover</th><th>obstacle</th><th>pose</th><th>expected</th></tr>'
            + "".join(rows) + '</table></div>')


# ---- the definition of a requirement, before and after

def _diff_lines(diff):
    """'travel_mm 0.8 mm → 0.2 mm' per changed key (nested dicts are compared key by key)."""
    out = []
    for d in diff:
        d = _dict(d)
        b, a = d.get("before"), d.get("after")
        if isinstance(b, dict) and isinstance(a, dict):
            out += _diff_lines([{"key": k, "before": b.get(k), "after": a.get(k)} for k in list(b) + [k for k in a if k not in b]
                                if b.get(k) != a.get(k)])
        else:
            out.append(f'{d.get("key")} {value_text(d.get("key"), b)} → {value_text(d.get("key"), a)}')
    return out


def _definition_changes_html(row, cp):
    out = []
    dc = _indexed(row.get("definition_changes"))
    if dc:
        out.append('<p>Definition changes:</p><ul>' + "".join(
            f'<li><code>{G(_sub(cp, "definition_changes", k, "field"), c.get("field"))}</code>: '
            f'{_generic_f(_sub(cp, "definition_changes", k, "before"), c.get("before"))} &rarr; '
            f'{_generic_f(_sub(cp, "definition_changes", k, "after"), c.get("after"))}</li>' for k, c in dc) + '</ul>')
    bc = _indexed(row.get("binding_changes"))
    if bc:
        out.append('<p>Binding changes:</p><ul>' + "".join(
            f'<li><b>{G(_sub(cp, "binding_changes", k, "kind"), c.get("kind"))}</b> '
            + _generic_f(_sub(cp, "binding_changes", k), {x: y for x, y in c.items() if x != "kind"}) + '</li>' for k, c in bc) + '</ul>')
    if row.get("semantic_changed") is not None:
        out.append(f'<p class="muted">semantic definition changed: {G(_sub(cp, "semantic_changed"), row.get("semantic_changed"))}'
                   + (f'; matched by {G(_sub(cp, "matched_by"), row.get("matched_by"))}' if row.get("matched_by") else "") + '</p>')
    return "".join(out)


# ---- procedures (SPEC 2.5)

def _sel(path, key, ident):
    """path.key[ident]: a list element selected by its id (the path syntax of phase4/SPEC.md 3.2)."""
    if path is None or not _pathable(key, ident):
        return None
    return f"{path}.{key}[{ident}]"


def _pathable_unique(xs, x):
    return isinstance(x, str) and x and _pathable(x) and not x.isdigit() and sum(1 for y in xs if y == x) == 1


def _op_verdict(op):
    q = _dict(op.get("requirement"))
    if q.get("overall"):
        return q["overall"], "overall"
    tv = _dict(q.get("tolerance")).get("verdict") if isinstance(q.get("tolerance"), dict) else None
    from_ = [v for v in (q.get("verdict"), tv) if v in VERDICTS]
    if not from_:
        return None, None
    return max(from_, key=VERDICTS.index), None


WHERE_STD = {"xyz_mm", "mover_xyz_mm", "plane", "at_stroke_mm", "how", "text"}


def _effective_required(op):
    """phase5/SPEC.md P5-E1: effective_required when the result carries it, else the declared `required`."""
    if "effective_required" in op:
        return op.get("effective_required") is not False
    return op.get("required") is not False


def _required_cell(op, opp):
    if "effective_required" not in op:
        return f'<td>{G(_sub(opp, "required"), op.get("required"))}</td>'
    out = f'<td>{G(_sub(opp, "effective_required"), op.get("effective_required"))}'
    if op.get("required") != op.get("effective_required"):
        out += f' <span class="muted">(declared {G(_sub(opp, "required"), op.get("required"))})</span>'
    return out + '</td>'


def _informational_panel(pr, pp):
    """phase5/SPEC.md P5-E2: failures of operations that are not effectively required; never the first blocked."""
    inf = _indexed(pr.get("informational_failures"))
    if not inf:
        return ""
    rows = []
    for k, f in inf:
        fp = _sub(pp, "informational_failures", k)
        pose = _dict(f.get("pose"))
        pop = _sub(fp, "pose")
        pair = f.get("pair") if isinstance(f.get("pair"), list) else []
        pz = []
        if num(pose.get("stroke_mm")) is not None:
            pz.append(f's = {_mm_f(_sub(pop, "stroke_mm"), pose.get("stroke_mm"))}')
        if isinstance(pose.get("tip_xyz_mm"), list):
            pz.append(f'tip at {_vec_f(_sub(pop, "tip_xyz_mm"), pose["tip_xyz_mm"])}')
        if isinstance(pose.get("translation_mm"), list):
            pz.append(f'translation {_vec_f(_sub(pop, "translation_mm"), pose["translation_mm"])}')
        pair_td = (f'<td><code>{G(_sub(fp, "pair", 0), pair[0])}</code> / <code>{G(_sub(fp, "pair", 1), pair[1])}</code></td>'
                   if len(pair) == 2 else '<td><span class="muted">n/a</span></td>')
        rows.append(f'<tr><td><b>{G(_sub(fp, "operation"), f.get("operation"))}</b></td>'
                    f'<td>{G(_sub(fp, "kind"), f.get("kind"), "")} {G(_sub(fp, "state"), f.get("state"), "")}</td>'
                    + pair_td + f'<td>{"; ".join(pz) or "<span class=muted>n/a</span>"}</td>'
                    f'<td class="n">{_mm_f(_sub(fp, "margin_mm"), f.get("margin_mm"))}</td></tr>')
    return ('<div class="blk" data-mc-panel="informational-failures"><h3>Informational failures (not required)</h3>'
            '<p class="muted">These operations failed, but no required operation needs them: they never change the procedure '
            'verdict and are never the first blocked operation.</p><table><tr><th>operation</th><th>kind, state</th>'
            '<th>pair</th><th>pose</th><th>margin</th></tr>' + "".join(rows) + '</table></div>')


def _blocked_panel(fb, path, label, panel):
    if not isinstance(fb, dict) or not fb:
        return ""
    pose = _dict(fb.get("pose"))
    pp = _sub(path, "pose")
    pair = fb.get("pair") if isinstance(fb.get("pair"), list) else []
    pz = []
    if num(pose.get("stroke_mm")) is not None:
        pz.append(f's = {_mm_f(_sub(pp, "stroke_mm"), pose.get("stroke_mm"))} <span class="muted">('
                  + ("tip position along the axis from the target" if fb.get("kind") == "tool_approach" else
                     "offset along the direction from the CAD pose") + ')</span>')
    if num(pose.get("from_start_mm")) is not None:
        pz.append(f'{_mm_f(_sub(pp, "from_start_mm"), pose.get("from_start_mm"))} from the start of the path')
    if isinstance(pose.get("tip_xyz_mm"), list):
        pz.append(f'tip at {_vec_f(_sub(pp, "tip_xyz_mm"), pose.get("tip_xyz_mm"))}')
    if isinstance(pose.get("translation_mm"), list):
        pz.append(f'translation {_vec_f(_sub(pp, "translation_mm"), pose.get("translation_mm"))}')
    if isinstance(pose.get("tolerance_scenario"), dict):
        pz.append("scenario " + _scenario_f(_sub(pp, "tolerance_scenario"), pose["tolerance_scenario"]))
    if isinstance(pose.get("relative_offset_mm"), list):
        pz.append(f'relative offset {_vec_f(_sub(pp, "relative_offset_mm"), pose["relative_offset_mm"])}')
    if pose.get("frame"):
        pz.append(G(_sub(pp, "frame"), pose.get("frame")))
    w = fb.get("where")
    wp = _sub(path, "where")
    if isinstance(w, dict):
        where = _where_f(wp, w)
        extra = {k: v for k, v in w.items() if k not in WHERE_STD}
        if extra:
            where += "<br>" + "; ".join(f'{_e(plain_key(k))} {_generic_f(_sub(wp, k), v)}{_e(unit_of(k)) if num(v) is not None else ""}'
                                        for k, v in extra.items())
    else:
        where = G(wp, w)
    return (f'<div class="blk blk-change" data-mc-panel="{panel}"><h3>{_e(label)}</h3>'
            f'<p><b>{G(_sub(path, "operation"), fb.get("operation"))}</b> ({G(_sub(path, "kind"), fb.get("kind"))}) in state '
            f'<b>{G(_sub(path, "state"), fb.get("state"))}</b>'
            + (f'; aspect {G(_sub(path, "aspect"), fb.get("aspect"))}' if fb.get("aspect") else "")
            + (f'; from the {G(_sub(path, "source"), fb.get("source"))}' if fb.get("source") else "")
            + (f'; reasons {_strs_f(_sub(path, "reasons"), fb.get("reasons"))}' if fb.get("reasons") else "")
            + '</p><table class="kv">'
            + (f'<tr><th>pair</th><td>mover <code>{G(_sub(path, "pair", 0), pair[0])}</code>, obstacle '
               f'<code>{G(_sub(path, "pair", 1), pair[1])}</code></td></tr>' if len(pair) == 2 else "")
            + f'<tr><th>pose</th><td>{"; ".join(pz) or "<span class=muted>n/a</span>"}</td></tr>'
            f'<tr><th>where</th><td>{where}</td></tr>'
            f'<tr><th>margin</th><td>{_mm_f(_sub(path, "margin_mm"), fb.get("margin_mm"))}</td></tr>'
            f'<tr><th>dependents</th><td>{_strs_f(_sub(path, "dependents"), fb.get("dependents"), empty="none: no later operation depends on it")}'
            '<br><span class="muted">operations that depend on it, transitively, in file order: their own results are '
            'conditional on this step</span></td></tr></table></div>')


def _states_panel(pr, pp):
    sts = _indexed(pr.get("states"))
    if not sts:
        return ""
    rows = []
    for k, s in sts:
        sp = _sub(pp, "states", k)
        rem = []
        for j, r in _indexed(s.get("removed")):
            rjp = _sub(sp, "removed", j)
            how = r.get("how")
            nsol = len(r["solids"]) if isinstance(r.get("solids"), list) else None
            rem.append(f'<code>{G(_sub(rjp, "alias"), r.get("alias"))}</code>' + (f' ({_e(nsol)} solid(s))' if nsol is not None else "")
                       + f': <b>{G(_sub(rjp, "how"), how)}</b> '
                       + (f'by operation {G(_sub(rjp, "by"), r.get("by"))}' + _chain_cleared_f(r, rjp) if how == "checked" else
                          f'<span class="warnchip">assumed, not checked</span> {G(_sub(rjp, "reason"), r.get("reason"), "")}'
                          if how == "assumed" else _generic_f(rjp, {x: y for x, y in r.items() if x not in ("alias", "solids", "how")})))
        add = []
        for j, r in _indexed(s.get("added")):
            rjp = _sub(sp, "added", j)
            add.append(f'<code>{G(_sub(rjp, "alias"), r.get("alias"))}</code>: {G(_sub(rjp, "how"), r.get("how"), "")} '
                       + G(_sub(rjp, "by"), r.get("by"), "") + (_chain_cleared_f(r, rjp) if r.get("how") == "checked" else "")
                       + G(_sub(rjp, "reason"), r.get("reason"), ""))
        rows.append(f'<tr><td><b>{G(_sub(sp, "id"), s.get("id"))}</b></td><td>{G(_sub(sp, "from"), s.get("from"), "")}</td>'
                    f'<td class="n">{G(_sub(sp, "present_solids"), s.get("present_solids"))}</td>'
                    f'<td>{"<br>".join(rem) or "<span class=muted>none</span>"}</td>'
                    f'<td>{"<br>".join(add) or "<span class=muted>none</span>"}</td>'
                    f'<td>{_strs_f(_sub(sp, "after"), s.get("after"))}'
                    + (f'<br><span class="neg">unresolved: {_generic_f(_sub(sp, "unresolved"), s.get("unresolved"))}</span>'
                       if s.get("unresolved") else "")
                    + (f'<br><span class="warnchip">actions, assumed, not checked</span> {_strs_f(_sub(sp, "actions"), s.get("actions"))}'
                       if s.get("actions") else "") + '</td></tr>')
    return ('<div class="blk" data-mc-panel="states"><h3>States</h3><table><tr><th>state</th><th>from</th><th>solids present</th>'
            '<th>removed (checked or assumed)</th><th>added</th><th>after (and assumed actions)</th></tr>' + "".join(rows) + '</table></div>')


def _chain_cleared_f(r, rjp):
    """phase6/SPEC.md 1.2: a checked change's chain (when longer than one) and its cleared condition."""
    out = ""
    ch = r.get("chain")
    if isinstance(ch, list) and len(ch) > 1:
        out += f' (chain {" then ".join(G(_sub(rjp, "chain", i), x) for i, x in enumerate(ch))})'
    cl = r.get("cleared")
    if isinstance(cl, dict) and cl.get("condition"):
        out += (f'; cleared condition {G(_sub(rjp, "cleared", "condition"), cl.get("condition"))}'
                + (f' {_vec_f(_sub(rjp, "cleared", "translation_mm"), cl.get("translation_mm"))}'
                   if isinstance(cl.get("translation_mm"), list) else "")
                + ("" if cl.get("declared") else ' <span class="muted">(default)</span>'))
    return out


TRANSITION_CODE_TEXT = {
    "transition_initial_pose_uncovered": "the installed pose is not covered",
    "transition_gap": "a gap between two segments",
    "transition_segment_failed": "a segment fails",
    "transition_segment_unresolved": "a segment is unresolved",
    "transition_segment_state_mismatch": "a segment runs without solids of the source state",
    "transition_segment_obstacles_partial": "a segment does not check every solid of the source state",
    "transition_destination_unreached": "the cleared condition is not reached",
}


def _credit_chip(credit, path):
    cls = {"granted": "PASS", "assumed": "NA", "failed": "FAIL"}.get(credit, "INCONCLUSIVE")
    return f'<span class="st {cls}">{F(path, credit, "n/a")}</span>'


def _transitions_panel(pr, pp):
    """phase6/SPEC.md 1.2: one row per removed or added alias, with its evidence and credit."""
    ts = _indexed(pr.get("transitions"))
    if not ts:
        return ""
    rows = []
    for k, t in ts:
        tp = _sub(pp, "transitions", k)
        chk = _dict(t.get("checks"))
        ini, dest = _dict(chk.get("initial_pose")), _dict(chk.get("destination"))
        unc = _dict(ini.get("uncovered"))
        up = _sub(tp, "checks", "initial_pose", "uncovered")
        if t.get("how") == "assumed":
            chain = f'<span class="warnchip">assumed, not checked</span> {G(_sub(tp, "reason"), t.get("reason"), "")}'
        else:
            chain = " then ".join(f'<code>{G(_sub(tp, "chain", i), x)}</code>' for i, x in enumerate(t.get("chain") or []))
        gaps = [(j, x) for j, x in _indexed(_dict(chk.get("continuity")).get("joints")) if not x.get("ok")]
        unc_txt = []
        if unc:
            unc_txt.append(f'{G(_sub(up, "kind"), unc.get("kind"), "")} {_vec_f(_sub(up, "from_translation_mm"), unc.get("from_translation_mm"), "")} '
                           f'to {_vec_f(_sub(up, "to_translation_mm"), unc.get("to_translation_mm"))} '
                           f'({_mm_f(_sub(up, "length_mm"), unc.get("length_mm"))})')
        for j, x in gaps:
            jp = _sub(tp, "checks", "continuity", "joints", j)
            unc_txt.append(f'gap {_mm_f(_sub(jp, "gap_mm"), x.get("gap_mm"))} between {G(_sub(jp, "after"), x.get("after"))} '
                           f'and {G(_sub(jp, "before"), x.get("before"))}')
        dp = _sub(tp, "checks", "destination")
        dest_txt = ""
        if dest:
            dest_txt = (f'{G(_sub(dp, "condition"), dest.get("condition"))} at {_vec_f(_sub(dp, "end_translation_mm"), dest.get("end_translation_mm"))}'
                        + (f', margin {_mm_f(_sub(dp, "margin_mm"), dest.get("margin_mm"))}' if num(dest.get("margin_mm")) is not None else "")
                        + f': {"reached" if dest.get("ok") else "<span class=neg>not reached</span>"}')
        codes = t.get("codes") or []
        rows.append(f'<tr><td><b>{G(_sub(tp, "key"), t.get("key"))}</b><br>{G(_sub(tp, "alias"), t.get("alias"))} '
                    f'{G(_sub(tp, "change"), t.get("change"))} <span class="muted">(from {G(_sub(tp, "from"), t.get("from"), "")})</span></td>'
                    f'<td>{chain or "<span class=muted>none</span>"}</td>'
                    f'<td>{_credit_chip(t.get("credit"), _sub(tp, "credit"))}</td>'
                    f'<td>{_strs_f(_sub(tp, "codes"), codes, code=True)}'
                    + ("".join(f'<br><span class="muted">{_e(TRANSITION_CODE_TEXT.get(c, ""))}</span>' for c in codes if c in TRANSITION_CODE_TEXT)) + '</td>'
                    f'<td>{"<br>".join(unc_txt) or "<span class=muted>none</span>"}</td>'
                    f'<td>{dest_txt or "<span class=muted>n/a</span>"}</td>'
                    f'<td>{G(_sub(tp, "evidence"), t.get("evidence"))}</td></tr>')
    return ('<div class="blk" data-mc-panel="transitions"><h3>Transitions (removals and additions)</h3>'
            '<p class="muted">A checked change earns credit only when its checked_by chain runs from the installed pose '
            '(translation 0 in the source state) without gaps, every segment PASSes with every solid of the source state '
            'present and checked, and the far end reaches the cleared condition (escape, or a declared cleared pose). '
            'An assumed change is listed as assumed. Operations whose state chain needs a change without credit are not '
            'PASS-eligible (phase6/SPEC.md 1.2, 1.3).</p>'
            '<table><tr><th>transition</th><th>checked by (installed pose outward)</th><th>credit</th><th>codes</th>'
            '<th>uncovered</th><th>destination</th><th>evidence</th></tr>' + "".join(rows) + '</table></div>')


def _transition_unresolved_panel(fu, path):
    """phase6/SPEC.md 1.3: first_unresolved naming a transition (no operation is unresolved)."""
    unc = _dict(fu.get("uncovered"))
    up = _sub(path, "uncovered")
    return (f'<div class="blk blk-change" data-mc-panel="first-unresolved"><h3>First unresolved transition</h3>'
            f'<p>Transition <b>{G(_sub(path, "transition"), fu.get("transition"))}</b> in state '
            f'<b>{G(_sub(path, "state"), fu.get("state"))}</b>: credit {_credit_chip(fu.get("credit"), _sub(path, "credit"))}; '
            f'codes {_strs_f(_sub(path, "codes"), fu.get("codes"), code=True)}</p><table class="kv">'
            + (f'<tr><th>uncovered</th><td>{G(_sub(up, "kind"), unc.get("kind"), "")} '
               f'{_vec_f(_sub(up, "from_translation_mm"), unc.get("from_translation_mm"), "")} to '
               f'{_vec_f(_sub(up, "to_translation_mm"), unc.get("to_translation_mm"))} '
               f'({_mm_f(_sub(up, "length_mm"), unc.get("length_mm"))})</td></tr>' if unc else "")
            + (f'<tr><th>evidence</th><td>{G(_sub(path, "evidence"), fu.get("evidence"))}</td></tr>' if fu.get("evidence") else "")
            + f'<tr><th>dependents</th><td>{_strs_f(_sub(path, "dependents"), fu.get("dependents"), empty="none")}'
            '<br><span class="muted">operations whose state chain contains this transition: their results are conditional '
            'on it</span></td></tr></table></div>')


def _prerequisites_panel(op, op_path):
    """phase6/SPEC.md 1.3: an operation's prerequisites (transitions, after operations, assumed actions)."""
    pre = _indexed(op.get("prerequisites"))
    if not pre and "prerequisite_status" not in op:
        return ""
    st = op.get("prerequisite_status")
    cls = {"met": "PASS", "blocked": "FAIL"}.get(st, "INCONCLUSIVE")
    rows = []
    for k, x in pre:
        xp = _sub(op_path, "prerequisites", k)
        kind = x.get("kind")
        if kind == "transition":
            what = (f'{G(_sub(xp, "key"), x.get("key"))} <span class="muted">({G(_sub(xp, "change"), x.get("change"))}, '
                    f'{G(_sub(xp, "how"), x.get("how"))})</span>')
            res = _credit_chip(x.get("credit"), _sub(xp, "credit"))
        elif kind == "after":
            what = f'after {G(_sub(xp, "operation"), x.get("operation"))}'
            res = _st_f(x.get("overall"), _sub(xp, "overall"))
        else:
            what = f'action: {G(_sub(xp, "text"), x.get("text"))}'
            res = f'<span class="warnchip">{G(_sub(xp, "status"), x.get("status"))}</span>'
        rows.append(f'<tr><td>{G(_sub(xp, "state"), x.get("state"))}</td><td>{G(_sub(xp, "kind"), kind)}</td>'
                    f'<td>{what}</td><td>{res}</td></tr>')
    bt = op.get("blocked_by_transitions")
    return (f'<div class="blk" data-mc-panel="prerequisites"><h3>Prerequisites</h3>'
            f'<p>status <span class="st {cls}">{F(_sub(op_path, "prerequisite_status"), st, "n/a")}</span>'
            + (' <span class="muted">(the operation\'s own result below is conditional on its prerequisites)</span>'
               if st not in ("met", None) else "")
            + (f'; transitions without credit {_strs_f(_sub(op_path, "blocked_by_transitions"), bt, code=True)}' if bt else "")
            + '</p>'
            + ('<table><tr><th>state</th><th>kind</th><th>prerequisite</th><th>result / credit</th></tr>' + "".join(rows) + '</table>'
               if rows else '<p class="muted">none: the operation runs in a root state without after or actions</p>')
            + '</div>')


def _slide_html(op):
    """phase9/SPEC.md 5: the slide card fragment (slide_report), guarded like the lift-off card."""
    try:
        from . import slide_report
        return slide_report.render_slide(op)
    except Exception as e:  # noqa: BLE001 - a rendering failure is shown, never hidden
        return (f'<div class="blk" data-mc-panel="slide"><p class="neg">slide panel could not be rendered: '
                f'{_e(type(e).__name__)}: {_e(e)}</p></div>')


def _swing_html(op):
    """phase10/SPEC.md 5: the swing card fragment (swing_report), guarded like the slide card."""
    try:
        from . import swing_report
        return swing_report.render_swing(op)
    except Exception as e:  # noqa: BLE001 - a rendering failure is shown, never hidden
        return (f'<div class="blk" data-mc-panel="swing"><p class="neg">swing panel could not be rendered: '
                f'{_e(type(e).__name__)}: {_e(e)}</p></div>')


def _lift_off_html(op):
    """phase6/SPEC.md 2.5: the lift-off card fragment, by the seat lane's renderer (guarded)."""
    try:
        from . import seat_report
    except ImportError as e:
        return (f'<div class="blk" data-mc-panel="lift-off"><p class="muted">lift-off details are not rendered in this '
                f'build ({_e(e)})</p></div>')
    try:
        return seat_report.render_lift_off(op)
    except Exception as e:  # noqa: BLE001 - a rendering failure is shown, never hidden
        return (f'<div class="blk" data-mc-panel="lift-off"><p class="neg">lift-off panel could not be rendered: '
                f'{_e(type(e).__name__)}: {_e(e)}</p></div>')


def _op_fields_html(op, op_path):
    """kind, state, required, dependencies, mover, frame, path, condition, claims, not claimed."""
    mv, fr, pa, co = _dict(op.get("mover")), _dict(op.get("frame")), _dict(op.get("path")), _dict(op.get("condition"))
    rows = [f'<tr><th>kind</th><td>{G(_sub(op_path, "kind"), op.get("kind"))}</td></tr>',
            f'<tr><th>state</th><td>{G(_sub(op_path, "state"), op.get("state"))}</td></tr>',
            f'<tr><th>required</th><td>declared {G(_sub(op_path, "required"), op.get("required"))}'
            + (f'; effectively required {G(_sub(op_path, "effective_required"), op.get("effective_required"))}'
               if "effective_required" in op else "")
            + (f' <span class="muted">(needed by</span> {_strs_f(_sub(op_path, "required_by"), op.get("required_by"))}'
               '<span class="muted">: a state those operations use names it in after or checked_by)</span>'
               if op.get("required_by") else "")
            + ('' if _effective_required(op) else ' <span class="muted">(informational: reported, never changes the '
                                                    'procedure verdict)</span>')
            + '</td></tr>',
            f'<tr><th>depends on</th><td>{_strs_f(_sub(op_path, "depends_on"), op.get("depends_on"))}</td></tr>']
    if op.get("blocked_by"):
        rows.append(f'<tr><th>blocked by</th><td class="neg">{_strs_f(_sub(op_path, "blocked_by"), op.get("blocked_by"))} '
                    '<span class="muted">(its own result below is conditional on that step)</span></td></tr>')
    if mv:
        rows.append(f'<tr><th>mover</th><td>{_generic_f(_sub(op_path, "mover"), mv)}</td></tr>')
    if fr:
        rows.append(f'<tr><th>frame</th><td>axis {G(_sub(op_path, "frame", "axis"), fr.get("axis"), "none")}, target '
                    f'{G(_sub(op_path, "frame", "target"), fr.get("target"), "none")}, origin '
                    f'{_vec_f(_sub(op_path, "frame", "origin_mm"), fr.get("origin_mm"))}, direction '
                    f'{_vec_f(_sub(op_path, "frame", "direction"), fr.get("direction"), "")}</td></tr>')
    if pa:
        rows.append(f'<tr><th>path</th><td>from {_mm_f(_sub(op_path, "path", "from_mm"), pa.get("from_mm"))} to '
                    f'{_mm_f(_sub(op_path, "path", "to_mm"), pa.get("to_mm"))} along '
                    f'{_vec_f(_sub(op_path, "path", "direction"), pa.get("direction"), "")}</td></tr>')
    if co:
        rows.append(f'<tr><th>condition</th><td>clearance &ge; {_mm_f(_sub(op_path, "condition", "min_clearance_mm"), co.get("min_clearance_mm"))}'
                    + (f'; seating stop {_generic_f(_sub(op_path, "condition", "stop"), co.get("stop"))}' if co.get("stop") else "")
                    + (f'; seat {G(_sub(op_path, "condition", "seat"), co.get("seat"))}, near-seat floor '
                       f'{_mm_f(_sub(op_path, "condition", "near_seat_floor_mm"), co.get("near_seat_floor_mm"))} over [0, '
                       f'{_mm_f(_sub(op_path, "condition", "near_seat_mm"), co.get("near_seat_mm"))}]' if co.get("seat") else "")
                    + '</td></tr>')
    dts = _indexed(op.get("datums"))
    if dts:
        rows.append('<tr><th>datums</th><td>' + _field_list_rows(_sub(op_path, "datums"), dts, [
            ("id", "datum", ""), ("role", "role", ""), ("kind", "kind", ""), ("source", "source", ""), ("status", "status", ""),
            ("point_mm", "point, mm", "vec"), ("direction", "direction", "vec"), ("normal", "normal", "vec"),
            ("message", "measured", "")]) + '</td></tr>')
    rows.append(f'<tr><th>claims</th><td>{_strs_f(_sub(op_path, "claims"), op.get("claims"), empty="none")}'
                + (f'<br><span class="muted">conditional on</span> {_strs_f(_sub(op_path, "claims_conditional_on"), op.get("claims_conditional_on"))}'
                   if op.get("claims_conditional_on") else "") + '</td></tr>')
    rows.append(f'<tr><th>not claimed</th><td>{_strs_f(_sub(op_path, "not_claimed"), op.get("not_claimed"), empty="none")}</td></tr>')
    if op.get("basis"):
        rows.append(f'<tr><th>basis</th><td>{_basis_f(_sub(op_path, "basis"), op.get("basis"))}</td></tr>')
    return '<div class="blk" data-mc-panel="operation"><table class="kv">' + "".join(rows) + '</table></div>'


def _assumption_f(a, path):
    if not isinstance(a, dict):
        return _generic_f(path, a)
    if a.get("kind") == "action":           # phase6/SPEC.md 1.4
        return (f'state {G(_sub(path, "state"), a.get("state"))}: <span class="warnchip">action, assumed, not checked</span> '
                f'{G(_sub(path, "text"), a.get("text"))}')
    if a.get("text"):
        return G(_sub(path, "text"), a["text"])
    return _generic_f(path, a)


def _procedures_html(result):
    procs = [(k, p) for k, p in enumerate(result.get("procedures") or []) if isinstance(p, dict)]
    if not procs:
        return ""
    ids = [p.get("id") for _, p in procs]
    H = []
    for k, pr in procs:
        pid = pr.get("id")
        pp = f"procedures[{pid}]" if _pathable_unique(ids, pid) else f"procedures[{k}]"
        ops = [(j, o) for j, o in enumerate(pr.get("operations") or []) if isinstance(o, dict)]
        oids = [o.get("id") for _, o in ops]
        H.append(f'<div class="card" data-mc-panel="procedure"><h2>{_badge_f(pr.get("verdict"), _sub(pp, "verdict"))}'
                 f'Procedure {_e(pid)}</h2><p>basis: {_basis_f(_sub(pp, "basis"), pr.get("basis"))}</p>'
                 + (f'<p>{G(_sub(pp, "summary", "headline"), _dict(pr.get("summary")).get("headline"))}</p>'
                    if _dict(pr.get("summary")).get("headline") else "")
                 + '<p class="muted">The procedure verdict is FAIL if any effectively required operation fails (overall), else '
                 'INCONCLUSIVE if any effectively required operation is inconclusive or not evaluated, else PASS (an operation that '
                 'a required operation\'s state needs is effectively required, whatever its own key says). Every operation is evaluated whatever the earlier '
                 'results; an operation that depends on a failed or unresolved one is marked blocked and its result is conditional.'
                 + (' A removal or addition in the state chain of an effectively required operation must also have credit (granted, '
                    'or assumed and listed below): otherwise the procedure is not PASS.' if "transitions" in pr else "") + '</p>')
        H.append(_blocked_panel(pr.get("first_blocked"), _sub(pp, "first_blocked"), "First blocked operation", "first-blocked"))
        fu = pr.get("first_unresolved")
        if isinstance(fu, dict) and fu.get("kind") == "transition":
            H.append(_transition_unresolved_panel(fu, _sub(pp, "first_unresolved")))
        else:
            H.append(_blocked_panel(fu, _sub(pp, "first_unresolved"), "First unresolved operation", "first-unresolved"))
        H.append(_informational_panel(pr, pp))
        H.append(_states_panel(pr, pp))
        H.append(_transitions_panel(pr, pp))
        rows = []
        has_pre = any("prerequisite_status" in op for _, op in ops)
        for n, (j, op) in enumerate(ops, 1):
            oid = op.get("id")
            opp = _sel(pp, "operations", oid) if _pathable_unique(oids, oid) else _sub(pp, "operations", j)
            q = _dict(op.get("requirement"))
            qp = _sub(opp, "requirement")
            v, vk = _op_verdict(op)
            vpath = _sub(opp, "overall") if op.get("overall") in VERDICTS else (_sub(qp, "overall") if vk else None)
            if op.get("overall") in VERDICTS:
                v = op["overall"]
            mg = _dict(q.get("margin"))
            rows.append(f'<tr><td class="n">{n}</td><td><b>{G(_sub(opp, "id"), oid)}</b></td><td>{G(_sub(opp, "kind"), op.get("kind"))}</td>'
                        f'<td>{G(_sub(opp, "state"), op.get("state"))}</td>{_required_cell(op, opp)}'
                        f'<td>{_strs_f(_sub(opp, "blocked_by"), op.get("blocked_by"), empty="")}</td>'
                        + (f'<td>{G(_sub(opp, "prerequisite_status"), op.get("prerequisite_status"), "")}'
                           + (f'<br>{_strs_f(_sub(opp, "blocked_by_transitions"), op.get("blocked_by_transitions"), code=True)}'
                              if op.get("blocked_by_transitions") else "") + '</td>' if has_pre else "")
                        + f'<td>{_st_f(v, vpath) if v else _st(None)}</td>'
                        f'<td class="n">{_mm_f(_sub(qp, "margin", "margin_mm"), mg.get("margin_mm"), "")}</td></tr>')
        H.append('<div class="blk" data-mc-panel="operations"><h3>Operations, in order</h3><table><tr><th>#</th><th>operation</th>'
                 '<th>kind</th><th>state</th><th>required (effective)</th><th>blocked by</th>'
                 + ('<th>prerequisites</th>' if has_pre else '') + '<th>verdict</th><th>margin, mm</th></tr>'
                 + "".join(rows) + '</table></div>')
        if pr.get("assumptions"):
            H.append('<div data-mc-panel="assumptions"><p>Assumptions (not checked):</p><ul>' + "".join(
                f'<li>{_assumption_f(a, _sub(pp, "assumptions", j))}</li>' for j, a in enumerate(pr["assumptions"]))
                + '</ul></div>')
        H.append('</div>')
        for j, op in ops:
            oid = op.get("id")
            opp = _sel(pp, "operations", oid) if _pathable_unique(oids, oid) else _sub(pp, "operations", j)
            q = op.get("requirement")
            head = (f'<h2>{_e(pid)} / {_e(oid)} <span class="muted">(operation, {_e(op.get("kind"))}, state '
                    f'{_e(op.get("state"))})</span></h2>' + _op_fields_html(op, opp) + _prerequisites_panel(op, opp)
                    + (_lift_off_html(op) if op.get("kind") == "lift_off" else "")
                    + (_slide_html(op) if op.get("kind") == "slide" else "")
                    + (_swing_html(op) if op.get("kind") == "swing" else ""))
            if isinstance(q, dict):
                H.append(_requirement_html(q, result, rp=_sub(opp, "requirement"), owner=f"{pid}/{oid}", head=head))
            else:
                H.append(f'<div class="card" data-mc-requirement="{_e(pid)}/{_e(oid)}">{head}'
                         '<p class="muted">Not evaluated: the result carries no requirement output for this operation.</p></div>')
    return "".join(H)


def _step_kind(req, result):
    return next((o.get("kind") for p in result.get("procedures") or [] if isinstance(p, dict) for o in p.get("operations") or [] if isinstance(o, dict) and o.get("requirement") is req), None)


def _requirement_html(req, result, rp=None, owner=None, head=None):
    """_requirement_card; of a check with curved parts it calls nothing proven (words.py)."""
    card = _requirement_card(req, result, rp, owner, head)
    wrong = enough.on_page(req, _step_kind(req, result) if owner else None)
    if wrong:                                                         # (a sentence that changes is no longer the field of the result that its span names: words.html)
        card = words.html(card, lambda t: enough.replaced(t, wrong))
    return words.html(card) if words.doubtful(result, req) else card


def _requirement_card(req, result, rp=None, owner=None, head=None):
    """One requirement card; also one procedure operation's card (rp = its requirement path, owner =
    PROC/OP for data-mc-requirement, head = the operation's own fields)."""
    op = owner is not None
    rp = rp if op else _req_path(req)
    tol = req.get("tolerance")
    H = [f'<div class="card" data-mc-requirement="{_e(owner if op else req.get("id"))}">']
    H.append(head if head is not None else
             f'<h2>{_e(req.get("id"))} <span class="muted">({_e(req.get("kind"))})</span></h2>')
    H.append(_verdicts_block(req, rp))
    what = scope.of(req, None, result)
    H.append(f'<p data-mc-note="scope"><b>Checked against:</b> {_e(scope.against(what, most=None))}.' + (f' <b>Not checked:</b> {_e(scope.left(what, most=None))}.' if scope.left(what) else "") + '</p>')
    H.append(_quantities_panel(req, rp))
    H.append(_limiting_block(req, rp))
    if isinstance(tol, dict):
        tp = _sub(rp, "tolerance")
        H.append(_worst_block(tol, tp))
        H.append(_proved_block(tol, tp))
        H.append(_between(tol, tp))
    H.append(_suggested_block(req, rp, result))
    H.append(_fix_block(req, result, owner))
    secs = req.get("sections")
    if isinstance(secs, list) and secs:
        attr = OP_SECTION_ATTR if op else "data-mc-section"
        H.append('<h3>Sections</h3><div class="figs">'
                 + "".join(_section_figure(s, n, rp, req, attr) for n, s in enumerate(secs) if isinstance(s, dict)) + '</div>')
    H.append(_witnesses_panel(req, rp))
    H.append(_record_panel(req, rp))
    H.append(_details_html(req, rp))
    H.append('</div>')
    return "".join(H)


def _design_revision_html(result):
    """phase5/SPEC.md 4.4: the design revision in the header (or that none was stated)."""
    if "design_revision" not in result:
        return ""
    dr = result.get("design_revision")
    return ('<p data-mc-panel="design-revision">design revision: '
            + (f'<b>{F("design_revision", dr)}</b>' if dr else
               '<span class="warnchip">not stated</span> <span class="muted">(set [project] design_revision or '
               '--design-revision to tie this result to a released revision)</span>') + '</p>')


def _two_projects_html(cmp):
    if cmp.get("same_project") is True:
        return ""
    b, a = _dict(cmp.get("before")), _dict(cmp.get("after"))
    if cmp.get("same_project") is None:
        return f'<p class="warnbox"><b>It is not recorded whether both results are of one project</b>: nothing is counted as resolved. {transitions.ONE}</p>'
    return (f'<p class="warnbox"><b>Two projects</b>: before {_e(b.get("project") or "no name")} (<code>{_e(b.get("project_file") or "no file")}</code>), after '
            f'{_e(a.get("project") or "no name")} (<code>{_e(a.get("project_file") or "no file")}</code>): nothing is counted as resolved. {transitions.ONE}</p>')


def render_project(result):
    """The engineering page for a project result (phase4/SPEC.md 3.2): one offline HTML page. A damaged file does not end it."""
    page, lost = readable(result, _whole_page)
    if not lost:
        return page
    note = f'<div class="card"><p class="warnbox"><b>{_e(DAMAGED + ", ".join(lost) + ".")}</b></p></div>'
    if page is None:
        return _page("result", note)
    head, tag, rest = page.partition('<div class="card">')
    return head + note + tag + rest


def _whole_page(result):
    from collections import Counter
    result = scope.apart(enough.tell(scope.tell(copy.deepcopy(result))))
    ids = Counter(r.get("id") for r in result.get("requirements") or [] if isinstance(r, dict))
    _UNIQUE_IDS["ids"] = {k for k, c in ids.items() if c == 1}
    try:
        page = _render_project(result)
        if words.nothing_proven(result):
            head, end, body = page.partition("</head>")
            page = head + end + words.html(body)
        return page
    finally:
        _UNIQUE_IDS["ids"] = None


def _render_project(result):
    v = _dict(result.get("verdict"))
    pj = _dict(result.get("project"))
    name = pj.get("name") or pj.get("file") or "project"
    sm = _dict(result.get("summary"))
    H = [f'<div class="card"><h1>{_badge_f(v.get("overall"), "verdict.overall")}{_e(name)}</h1>'
         + _design_revision_html(result)
         + '<p>' + (f'as drawn: {_half_f(v.get("nominal"), "verdict.nominal")}; with tolerances: {_half_f(v["tolerance"], "verdict.tolerance")} ' if v.get("tolerance") else _badge_f(v.get("nominal"), "verdict.nominal", "nominal ")
                    if v.get("nominal") is not None or not result.get("procedures") else
                    '<span class="muted">no [[requirement]]: the verdict is over procedures only</span> ')
         + ("" if v.get("tolerance")
            else '<span class="muted">no tolerance verdict</span> ')
         + (_badge_f(v.get("procedures"), "verdict.procedures", "procedures ") if v.get("procedures") else "")
         + '</p><p class="muted">Overall = the worst of every requirement\'s nominal and tolerance verdicts'
         + (' and every procedure verdict' if v.get("procedures") or result.get("procedures") else "") + '. '
         'FAIL needs a witness, PASS needs a proof; anything else is INCONCLUSIVE. Thresholds and tolerances are only as '
         'good as their basis, shown with each requirement.</p>']
    names = words.doubtful(result)
    if names:
        H.append(f'<p><b>{_e(words.note(names))}</b></p>')
    if sm.get("headline"):
        said = statements.halves(sm["headline"])
        H.append(f'<p>{F("summary.headline", said) if said == sm["headline"] else _e(said)}</p>')
    if sm.get("lines"):
        own = list(sm["lines"])
        sm = {**sm, "lines": enough.summary_lines(result, enough.on_page)}
        result["summary"] = sm
        shown = [statements.halves(x) for x in _summary_lines(result, names)]
        H.append("<ul>" + "".join(f"<li>{F(_sub('summary', 'lines', k), x) if shown[k] == x == own[k] else _e(shown[k]) if x != own[k] else _e(shown[k]) if 'limiting: ' in x and 'margin' in x and 'margin' not in shown[k] or statements.halves(x) != x else words.html(F(_sub('summary', 'lines', k), x))}</li>"
                                  for k, x in enumerate(sm["lines"])) + "</ul>")
        if any(str(x).strip().startswith("change: ") for x in sm["lines"]) and any(str(a) != str(b) for a, b in zip(own, enough.summary_lines({**result, "summary": {**sm, "lines": own}}))):
            H.append('<p class="muted">An amount after "change:" is the checker\'s own and reaches the minimum alone. What a PASS takes stands with the requirement, under "Candidate '
                     'correction", where it is known.</p>')
    H.append('<table><tr><th>requirement</th><th>as drawn</th><th>with tolerances</th><th>overall</th><th>margin, mm</th>'
             '<th>limiting item</th></tr>')
    for req in result.get("requirements") or []:
        if not isinstance(req, dict):
            continue
        rp = _req_path(req)
        (m, key, it), own = _limiting(req), statements.own(req)
        tol = req.get("tolerance")
        H.append(f'<tr><td><b>{_e(req.get("id"))}</b></td><td>{_half_f(req.get("verdict"), _sub(rp, "verdict")) if isinstance(tol, dict) else _st_f(req.get("verdict"), _sub(rp, "verdict"))}</td>'
                 f'<td>{_half_f(tol.get("verdict"), _sub(rp, "tolerance", "verdict")) if isinstance(tol, dict) else "<span class=muted>none</span>"}</td>'
                 f'<td>{_st_f(req.get("overall"), _sub(rp, "overall")) if req.get("overall") else "<span class=muted>n/a</span>"}</td>'
                 + (f'<td class="n">see beside</td><td>{_e(statements.words(own))}</td></tr>' if own else
                    f'<td class="n">{_mm_f(_sub(rp, "margin", "margin_mm"), m.get("margin_mm"), "")}</td>'
                    f'<td>{_e(short_label(it) if it else key or "")}</td></tr>'))
    H.append('</table></div>')
    cmp = transitions.plain(result.get("comparison"))
    if isinstance(cmp, dict):
        csm = _dict(cmp.get("summary"))
        H.append('<div class="card"><h2>Against the baseline</h2>'
                 f'<p>Baseline: <code>{_e(_dict(cmp.get("before")).get("file") or "n/a")}</code>. {_e(csm.get("headline") or "not compared")}. '
                 f'{transitions.NOTE} Render the comparison JSON for the full page.</p>' + _two_projects_html(cmp)
                 + "<ul>" + "".join(f"<li>{_e(x)}</li>" for x in (csm.get("lines") or [])[:12]) + "</ul></div>")
    for req in result.get("requirements") or []:
        if isinstance(req, dict):
            H.append(_requirement_html(req, result))
    H.append(_procedures_html(result))
    H.append(_parts_html(result.get("parts")))
    H.append(_inputs_html(result))
    return _page(f"{name}: {v.get('overall') or 'n/a'}", "".join(H))


# ---------------------------------------------------------------- comparison HTML

def _side_v(side_row, which):
    """'PASS' or 'not evaluated' / 'absent' for a comparison aspect row."""
    v = side_row.get(which)
    st = side_row.get(f"{which}_state")
    if v:
        return v
    return {"not_evaluated": "not evaluated", "none": "none", "absent": "absent"}.get(st, "n/a")


def _cmp_item_html(r, two=False):
    """`two`: of a check with tolerances: the status of a pair is one of a half of it, and is said in words."""
    b, a = _dict(r.get("before")), _dict(r.get("after"))
    st = (lambda v: _e(statements.half(v))) if two else _st
    key = r.get("key")
    renamed = (f'<br><span class="muted">before: <code>{_e(r["before_key"])}</code> (matched by '
               f'{_e(str(r.get("matched_by") or "").replace("_", " "))})</span>' if r.get("before_key") else "")
    notes = "".join(f'<br><span class="muted">{_e(n)}</span>' for n in r.get("notes") or [])
    return (f'<tr><td>{_chip(r.get("change"))}'
            + (f'<br><span class="muted">{_e(CHANGE_LABEL.get(r.get("status_change"), r.get("status_change")))}</span>'
               if r.get("status_change") and r.get("status_change") != r.get("change") else "")
            + f'</td><td>{_e({"nominal": "as drawn", "tolerance": "with tolerances"}.get(r.get("aspect"), r.get("aspect")) if two else r.get("aspect"))}</td><td>{_e(r.get("label") or key)}<br><code class="muted">{_e(key)}</code>{renamed}'
            + (f'<br><span class="muted">parts: {_e(", ".join(map(str, r.get("parts") or [])))}</span>' if r.get("parts") else "")
            + f'</td><td>{st(b.get("status")) if r.get("before") else "<span class=muted>absent</span>"}</td>'
            f'{_mmcell(b.get("margin_mm"))}'
            f'<td>{st(a.get("status")) if r.get("after") else "<span class=muted>absent</span>"}</td>'
            f'{_mmcell(a.get("margin_mm"))}{_mmcell(r.get("delta_mm"))}'
            f'<td>{_where_cell(r.get("where"))}'
            + (f'<br><span class="muted">(from {_e(r.get("where_from"))})</span>' if r.get("where") else "")
            + (f'<br>{_cmp_change(r)}' if r.get("correction") else "")
            + notes + '</td></tr>')


def _cmp_change(row):
    """The correction of a comparison's row; with the amount that is enough for a PASS where the comparison has it."""
    more, aside = row.get("correction_for_pass"), row.get("correction_reaches", "This reaches the minimum alone.")
    if more:
        return f'<b>Change:</b> {_e(row["correction"])}<br>{_e(aside)} <b>{_e(more)}.</b>' if aside else f'<b>Change:</b> <b>{_e(more)}.</b>'
    return f'<b>Change:</b> {_e(enough.with_limits(row["correction"], row.get("correction_kind")))}'


IMPORTANT = ("new_failure", "still_failing", "failure_now_inconclusive", "new_inconclusive", "reduced_margin",
             "fail_before_pass_after", "now_passing", "increased_margin", "appeared", "disappeared", "added", "removed")


def _cmp_requirement_html(r):
    H = [f'<div class="card"><h2>{_e(r.get("id"))} <span class="muted">({_e(r.get("kind"))})</span></h2>']
    pres = r.get("presence")
    if pres == "added":
        H.append('<p class="warnbox">Requirement present only in AFTER (added).</p>')
    elif pres == "removed":
        H.append('<p class="warnbox">Requirement present only in BEFORE (removed): AFTER says nothing about it.</p>')
    if r.get("definition_changed"):
        diff = r.get("definition_diff") or []
        H.append('<div class="warnbox"><b>Definition changed: not like-for-like.</b> '
                 + (_e("; ".join(f'{plain_key(d.get("key"))}: {value_text(d.get("key"), d.get("before"))} → '
                                 f'{value_text(d.get("key"), d.get("after"))}' for d in diff)) if diff else
                    "The definition hashes differ (for example the applied tolerances).") + '</div>')
    elif r.get("definition_changed") is None and pres == "both":
        H.append('<p class="muted">Could not confirm the definition is the same (no definition or hash on one side).</p>')
    for n in r.get("notes") or []:
        H.append(f'<p class="muted">{_e(n)}</p>')
    H.append(_transition_html(_dict(r.get("transition"))))
    dc = [d for d in r.get("definition_changes") or [] if isinstance(d, dict)]
    if dc:
        H.append('<p>Definition changes: ' + "; ".join(f'{_e(d.get("field"))} {_e(value_text(d.get("field"), d.get("before")))} &rarr; '
                                                       f'{_e(value_text(d.get("field"), d.get("after")))}' for d in dc) + '</p>')
    bc = [d for d in r.get("binding_changes") or [] if isinstance(d, dict)]
    if bc:
        H.append('<p>Binding changes: ' + "; ".join(_e(d.get("kind")) + " " + _e(", ".join(f"{k} {v}" for k, v in d.items() if k != "kind"))
                                                    for d in bc) + '</p>')
    mg = _dict(r.get("margin"))
    rows = []
    for asp, mkey, label in (("nominal", "nominal", "margin"), ("tolerance", "tolerance_worst", "worst checked margin")):
        row = _dict(r.get(asp))
        m = _dict(mg.get(mkey))
        two = any(_dict(r.get("tolerance")).get(k) for k in ("before", "after"))
        cells = [_e(statements.half(row[k])) if two and row.get(k) else _badge(_side_v(row, k)) for k in ("before", "after")]
        rows.append(f'<tr><th>{({"nominal": "as drawn", "tolerance": "with tolerances"}[asp] if two else asp)}</th><td>{cells[0]}</td><td>{cells[1]}</td>'
                    f'<td>{_chip(row.get("change"))}'
                    + (f' {_chip(m.get("change"))}' if m.get("change") else "") + '</td>'
                    f'<td>{_e(label)}</td>{_mmcell(m.get("before"))}{_mmcell(m.get("after"))}{_mmcell(m.get("delta"))}'
                    '</tr>')                                  # (what either result proves is on its own page)
    H.append('<table><tr><th>aspect</th><th>before</th><th>after</th><th>change</th><th></th><th>before, mm</th>'
             '<th>after, mm</th><th>delta, mm</th></tr>' + "".join(rows) + '</table>')
    for asp in ("nominal", "tolerance"):
        row = _dict(r.get(asp))
        if row.get("change") in ("new_failure", "fail_before_pass_after", "still_failing", "failure_now_inconclusive", "new_inconclusive") \
                or _dict(mg.get("nominal" if asp == "nominal" else "tolerance_worst")).get("change") == "reduced_margin":
            box = "badbox" if row.get("change") in ("new_failure", "still_failing") else "warnbox"
            bits = []
            if row.get("label") or row.get("item"):
                bits.append(f'<b>{_e(asp)}:</b> {_e(row.get("label") or row.get("item"))}')
            if row.get("scenario") is not None:
                bits.append(f'scenario: {_e(scenario_text(row.get("scenario")))}')
            if where_text(row.get("where")):
                bits.append(f'<b>Where</b> ({_e(row.get("where_from"))}): {_where_cell(row.get("where"))}')
            if row.get("correction"):
                bits.append(_cmp_change(row))
            if row.get("why"):
                bits.append(_e(row["why"]))
            if bits:
                H.append(f'<div class="{box}">' + "<br>".join(bits) + '</div>')
    items = [i for i in r.get("items") or [] if isinstance(i, dict)]
    shown = [i for i in items if i.get("change") != "unchanged" or i.get("matched_by") == "hole_centre"]
    same = [i for i in items if i not in shown]
    if shown:
        H.append('<table><tr><th>change</th><th>aspect</th><th>item</th><th>before</th><th>margin, mm</th><th>after</th>'
                 '<th>margin, mm</th><th>delta, mm</th><th>where / correction</th></tr>'
                 + "".join(_cmp_item_html(i, two) for i in shown) + '</table>')
    if same:
        H.append(f'<details><summary>{len(same)} unchanged item(s)</summary><table>'
                 + "".join(_cmp_item_html(i, two) for i in same) + '</table></details>')
    H.append('</div>')
    return "".join(H)


def render_comparison(cmp):
    """One offline HTML page for a comparison (SPEC 5, 7)."""
    from .compare import left_out_lines, part_says
    cmp = transitions.plain(cmp)
    sm = _dict(cmp.get("summary"))
    b, a = _dict(cmp.get("before")), _dict(cmp.get("after"))
    vb, va = _dict(b.get("verdict")), _dict(a.get("verdict"))
    st = _dict(cmp.get("settings"))
    name = a.get("project") or b.get("project") or "project"
    nf = sm.get("new_failures", 0)
    H = [f'<div class="card"><h1><span class="badge {"FAIL" if nf else "NA"}">'
         f'{_e(nf)} new failure{"s" if nf != 1 else ""}</span>{_e(name)}: revision comparison</h1>'
         f'<p>{_e(words.fixes(sm.get("headline") or ""))}</p><p>{transitions.NOTE}</p>{_two_projects_html(cmp)}'
         + "".join(f'<p data-mc-note="scope">{_e(x)}.</p>' for x in left_out_lines(cmp)) +
         f'<table><tr><th></th><th>overall</th><th>as drawn</th><th>with tolerances</th><th>result file</th></tr>'
         f'<tr><th>before</th><td>{_st(vb.get("overall"))}</td>{_halves_f(vb)}'
         f'<td><code>{_e(b.get("file") or "")}</code></td></tr>'
         f'<tr><th>after</th><td>{_st(va.get("overall"))}</td>{_halves_f(va)}'
         f'<td><code>{_e(a.get("file") or "")}</code></td></tr></table>'
         + f'<p>{_e(nf)} new failure(s), {_e(sm.get("fail_before_pass_after_count", 0))} FAIL before and PASS after, '
         f'{_e(sm.get("reduced_margins", 0))} reduced margin(s). A margin counts as reduced when the status is the same '
         f'and the margin dropped by more than {_e(st.get("reduced_margin_mm"))} mm ({_e(st.get("reduced_margin_source"))}).</p>']
    if sm.get("lines"):
        H.append('<h3>Worst first</h3><ul>' + "".join(f"<li>{_e(words.fixes(str(x)))}</li>" for x in sm["lines"]) + '</ul>')
    if sm.get("not_compared"):
        H.append('<h3>Could not be compared</h3><ul class="muted">' + "".join(f"<li>{_e(x)}</li>" for x in sm["not_compared"]) + '</ul>')
    H.append('</div>')
    for r in cmp.get("requirements") or []:
        if isinstance(r, dict):
            H.append(_cmp_requirement_html(r))
    parts = [p for p in cmp.get("parts") or [] if isinstance(p, dict)]
    if parts:
        rows = []
        for p in parts:
            pb, pa = _dict(p.get("before")), _dict(p.get("after"))
            rows.append(f'<tr><td><b>{_e(p.get("alias"))}</b>'
                        + (f'<br><span class="muted">used by {_e(", ".join(p["used_by"]))}</span>' if p.get("used_by") else "")
                        + f'</td><td>{_e(part_says(p))}</td>'
                        f'<td>{_e(pb.get("status") or "absent")}<br><span class="muted">{_e(pb.get("identity") or "")}</span></td>'
                        f'<td>{_e(pa.get("status") or "absent")}<br><span class="muted">{_e(pa.get("identity") or "")}</span></td>'
                        f'<td>{_e(fmt_xyz(p.get("moved_mm")) if p.get("moved_mm") else "")}</td>'
                        f'<td>{_e("; ".join(p.get("notes") or []))}</td></tr>')
        H.append('<div class="card"><h2>Parts</h2><table><tr><th>alias</th><th>change</th><th>before</th><th>after</th>'
                 '<th>centroid moved, mm</th><th>details</th></tr>' + "".join(rows) + '</table>'
                 '<p class="muted">Changes are measured between the two results\' fingerprints (volume, box extents, centroid): equal values do not show that no feature moved. '
                 'Before and after also give each result against its own lock file, by the same values.</p></div>')
    irows = []
    for i in cmp.get("inputs") or []:
        if isinstance(i, dict):
            irows.append(f'<tr><td>{_e(i.get("role"))}</td><td><code>{_e(i.get("before_file") or "absent")}</code><br>'
                         f'<span class="muted">{_e(i.get("before_sha256") or "")}</span></td><td><code>{_e(i.get("after_file") or "absent")}</code>'
                         f'<br><span class="muted">{_e(i.get("after_sha256") or "")}</span></td><td>{_e(i.get("change"))}</td></tr>')
    H.append('<div class="card"><h2>Inputs</h2><table><tr><th>role</th><th>before</th><th>after</th><th></th></tr>'
             + "".join(irows) + '</table>'
             f'<p class="muted">Project before: {_e(b.get("project_file"))} (sha256 {_e(b.get("project_sha256"))})<br>'
             f'Project after: {_e(a.get("project_file"))} (sha256 {_e(a.get("project_sha256"))})</p></div>')
    return _page(f"{name}: comparison, {nf} new failure(s)", "".join(H))


def render_any(d):
    """HTML for a project result or a comparison, chosen by `kind`. ValueError otherwise."""
    kind = d.get("kind") if isinstance(d, dict) else None
    if kind == PROJECT_KIND:
        return render_project(d)
    if kind == COMPARISON_KIND:
        return render_comparison(d)
    raise ValueError(f"not a project result or a comparison (kind = {kind!r}); single-rule results use "
                     "`motioncheck report` and holes results `motioncheck holes report`")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="motioncheck report", description="Render a project result or a comparison as one offline HTML page.")
    ap.add_argument("result")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        with open(a.result) as fh:
            d = json.load(fh)
        page = render_any(d)
    except (OSError, json.JSONDecodeError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as fh:
        fh.write(words.out(page, d))
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
