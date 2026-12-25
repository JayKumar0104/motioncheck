"""One offline HTML page for a `motioncheck holes check` result.

    motioncheck holes report RESULT.json --out REPORT.html

No network: no scripts, fonts, images or links to fetch; the page is self-contained. The style
follows motioncheck/report.py (same CSS variables, light and dark). Exit 0 = written, 2 = the input
is not a holes result.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys

from .. import words
from .advice import mm

CSS = """
.viz-root{--surface:#fff;--page:#f9f9f9;--ink:#191919;--ink2:#666;--grid:#e7e7e7;
--crit:#dc3c3d;--warn:#fbb315;--good:#0aac23;color-scheme:light}
@media (prefers-color-scheme:dark){.viz-root{--surface:#191919;--page:#0b0b0b;--ink:#efefef;--ink2:#9c9c9c;
--grid:#303030;color-scheme:dark}}
body{margin:0;background:var(--page)}
.viz-root{font:14px/1.45 -apple-system,system-ui,sans-serif;color:var(--ink);background:var(--page);padding:20px;max-width:980px;margin:auto}
.card{background:var(--surface);border:1px solid rgba(128,128,128,.2);border-radius:8px;padding:14px 16px;margin:12px 0}
h1{font-size:20px;margin:0 0 6px} h2{font-size:15px;margin:0 0 8px}
.badge{display:inline-block;padding:2px 10px;border-radius:6px;font-weight:700;color:#fff;margin-right:8px}
.PASS{background:var(--good)} .FAIL{background:var(--crit)} .INCONCLUSIVE{background:var(--warn);color:#0b0b0b}
.st{display:inline-block;padding:0 6px;border-radius:4px;font-weight:600;font-size:11px;color:#fff}
.muted{color:var(--ink2);font-size:12px}
table{border-collapse:collapse;width:100%;font-size:12px} td,th{text-align:left;padding:4px 6px;border-bottom:1px solid var(--grid);vertical-align:top}
td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.bad{color:var(--crit);font-weight:600}
code{font-size:12px}
"""


def _e(s):
    return html.escape("" if s is None else str(s))


def _hole_row(h, p):
    o = h.get("offset_in_plane")
    t = h.get("tests") or {}
    adv = h.get("advice") or {}
    cls = lambda k: ' class="n bad"' if t.get(k) in ("violation", "indeterminate") else ' class="n"'  # noqa: E731
    if o:
        v = o["vector_mm"]
        off = f"{mm(h['offset_mm'])} <span class=muted>({o['axes'][0]} {v[0]:+.3f}, {o['axes'][1]} {v[1]:+.3f})</span>"
        clr = mm(h["clearance_mm"])
        gap = "-" if (h.get("seating") or {}).get("gap_mm") is None else mm(h["seating"]["gap_mm"])
        ang = f"{h['angle_deg']:.3f}"
    else:
        off = clr = gap = ang = "-"
    change = adv.get("change") or ("" if h["status"] == "PASS" else "; ".join(adv.get("problems", [])))
    more = [c for c in adv.get("changes", [])[1:]]
    where = (adv.get("inspect") or {}).get("how")
    return (f'<tr><td><b>{_e(h["name"])}</b>' + (f'<br><span class=muted>id {_e(h["id"])}</span>' if h["id"] != h["name"] else "")
            + f'</td><td><span class="st {h["status"]}">{h["status"]}</span>'
            + (f'<br><span class=muted>{_e(", ".join(h.get("reasons", [])))}</span>' if h.get("reasons") else "")
            + f'</td><td{cls("offset")}>{off}</td><td{cls("clearance")}>{clr}</td><td{cls("angle")}>{ang}</td>'
            f'<td{cls("seating_gap")}>{gap}</td>'
            f'<td>{_e(change)}' + "".join(f'<br><span class=muted>{_e(c)}</span>' for c in more)
            + (f'<br><span class=muted>where: {_e(where)}</span>' if where and h["status"] != "PASS" else "")
            + '</td></tr>')


def render(res):
    sm = res.get("summary") or {}
    if not isinstance(sm, dict):
        sm = {"headline": str(sm), "lines": [str(sm)]}
    p = res.get("parameters") or {}
    name = (res.get("rule") or {}).get("name") or (res.get("rule") or {}).get("file") or "holes check"
    v = res.get("verdict", "INCONCLUSIVE")
    H = ['<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
         f'<title>{_e(name)}: {v}</title><style>{CSS}</style></head><body><div class="viz-root">',
         f'<div class="card"><h1><span class="badge {v}">{v}</span>{_e(name)}</h1>',
         f'<p>{_e(sm.get("headline"))}</p>']
    hl = set(sm.get("hole_lines", []))
    rest = [ln for ln in sm.get("lines", [])[1:] if ln not in hl]
    if rest:
        H.append("<ul>" + "".join(f"<li>{_e(ln)}</li>" for ln in rest) + "</ul>")
    dim = sm.get("dimension")
    if dim:
        H.append(f'<p><b>Change:</b> {_e(dim["text"])}</p>')
    ins = sm.get("inspect")
    if ins and ins.get("how"):
        H.append(f'<p><b>Where:</b> {_e(ins["how"])}</p>')
    steps = [s for s in sm.get("next_steps", []) if not (dim and s == dim["text"])]
    if steps:
        H.append("<p><b>Next:</b></p><ol>" + "".join(f"<li>{_e(s)}</li>" for s in steps) + "</ol>")
    H.append("</div>")
    if res.get("holes"):
        lim = (f'limits: offset ≤ {p.get("max_offset_mm")} mm, clearance ≥ {p.get("min_radial_clearance_mm")} mm, '
               f'angle ≤ {p.get("max_angle_deg")}°, seating gap ≤ {p.get("max_seating_gap_mm")} mm; band '
               f'±{p.get("band_mm")} mm / ±{p.get("angle_band_deg")}° (results inside the band are INCONCLUSIVE); '
               f'screw d {p.get("screw_diameter_mm")} mm')
        H.append('<div class="card"><h2>Holes</h2><table><tr><th>hole</th><th>status</th>'
                 '<th>offset mm (in-plane d)</th><th>clearance mm</th><th>angle °</th><th>seat gap mm</th>'
                 '<th>change to make</th></tr>' + "".join(_hole_row(h, p) for h in res["holes"]) + "</table>"
                 f'<p class="muted">{_e(lim)}. Offset vector = mount axis minus board-hole axis at the seating '
                 'plane. Clearance c = r_b - max(r_s, r_p) - e (lanes/pcbfit/SPEC.md section 4).</p></div>')
    ign = res.get("ignored_openings") or []
    asm = res.get("assembly") or {}
    rule = res.get("rule") or {}
    by = {}
    for o in ign:
        by[(o["shape"], o["size_mm"])] = by.get((o["shape"], o["size_mm"]), 0) + 1
    H.append('<div class="card"><h2>Run</h2><table>'
             f'<tr><th>rule</th><td><code>{_e(rule.get("path") or rule.get("file"))}</code>'
             + (f'<br><span class=muted>sha256 {_e(rule.get("sha256"))}</span>' if rule.get("sha256") else "") + '</td></tr>'
             f'<tr><th>assembly</th><td><code>{_e(asm.get("source"))}</code>'
             + (f'<br><span class=muted>sha256 {_e(asm.get("sha256"))}; placement check '
                f'{_e((asm.get("load_check") or {}).get("ok"))}</span>' if asm else "") + '</td></tr>'
             f'<tr><th>board</th><td>{_e(", ".join(res.get("board_parts", [])))}</td></tr>'
             f'<tr><th>mating parts</th><td>{_e(", ".join(res.get("mating_parts", [])))}</td></tr>'
             f'<tr><th>ignored openings</th><td>'
             + (_e(", ".join(f"{k} x {sh} {sz} mm" for (sh, sz), k in sorted(by.items(), key=lambda x: -x[0][1])))
                + f' (outside hole_diameter_range {_e(p.get("hole_diameter_range_mm"))})' if by else "none")
             + f'</td></tr><tr><th>reasons</th><td>{_e(", ".join(map(str, res.get("reasons", []))) or "-")}</td></tr>'
             f'<tr><th>time</th><td>{_e(res.get("seconds"))} s</td></tr></table></div>')
    H.append('<p class="muted">motioncheck holes: generated offline from the result JSON.</p></div></body></html>')
    return "\n".join(H)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="motioncheck holes report", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("result")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        with open(a.result) as fh:
            res = json.load(fh)
    except (OSError, json.JSONDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if not isinstance(res, dict) or "verdict" not in res or "holes" not in res:
        print("error: not a `motioncheck holes check` result (needs verdict and holes)", file=sys.stderr)
        return 2
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as fh:
        fh.write(words.out(render(res), res))
    print(a.out)
    return 0
