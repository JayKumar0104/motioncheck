"""Offline engineering page from a result JSON: verdicts, registration evidence, coverage, an SVG top view of the board
(outline, holes, parts by evidence class, findings), every finding with its numbers and the information classes.
Every number shown comes from the JSON; nothing is recomputed here."""
from __future__ import annotations

import html
import json
import os
import re

COL = {"PASS": "#1b7f3b", "FAIL": "#b3261e", "INCONCLUSIVE": "#9a6700", "NOT_APPLICABLE": "#666", "ERROR": "#6a1b9a"}
EVC = {"exact": "#3d7ea6", "envelope": "#8fb8d0", "courtyard": "#d9b44a", "none": "#bbbbbb", "missing": "#d9534f"}


def e(x):
    return html.escape(str(x))


# Where a path begins: /, ~/, ../, ./, ${NAME}/, $NAME/, C:\\ or C:/, \\\\server. Not inside a word (shell/lid is a part of an assembly, mm/s a unit).
_BEGIN = r"(?:(?:\$\{[^}/\\\n]*\}|\$\w+|~\w*|\.\.?|[A-Za-z]:)[/\\]|/(?=[^\s/])|\\\\(?=\w))"
_START = r"(?<![\w.)\]}/\\:])" + _BEGIN
_FILE = r"\.(?:step|stp|iges|igs|brep|brp|stl|obj|3mf|wrl|x3d|glb|gltf|kicad_\w+|toml|json|html?|md|txt|csv|log|py|pdf|zip|dxf|svg|png)(?![\w/\\]|\.\w)"
_PATH = re.compile(rf"{_START}(?:(?:(?!\s{_BEGIN})(?:[^\n'\"<>]|(?<=\w)'(?=\w)))*?{_FILE}|[^\s'\"<>,]*)", re.I)


def _name(p):
    return re.split(r"[/\\]", p.rstrip("/\\"))[-1]


def without_folders(res):
    """The result with file names in place of paths, wherever they stand (inputs, models, messages): a page is made to be sent, and a folder names its owner. Of a message only the path itself gets shorter.
    A path ends at the first known file ending, so its folders can hold spaces and dots; one without such an ending ends at the next space."""
    whole = set()

    def look(o, key=""):
        if isinstance(o, dict):
            for k, v in o.items():
                look(v, k)
        elif isinstance(o, (list, tuple)):
            for v in o:
                look(v, key)
        elif isinstance(o, str) and key in ("path", "file") and re.match(_START, o):
            whole.add(o)
    look(res)
    folders = sorted({os.path.dirname(p) + "/" for p in whole if p.startswith("/") and len(os.path.dirname(p)) > 1}, key=len, reverse=True)

    def text(s):
        if s in whole:
            return _name(s)
        for p in sorted(whole, key=len, reverse=True):
            s = s.replace(p, _name(p))
        for p in folders:
            s = s.replace(p, "/")
        return _PATH.sub(lambda m: _name(m[0]), s)

    def go(o):
        if isinstance(o, dict):
            return {k: go(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [go(v) for v in o]
        return text(o) if isinstance(o, str) else o
    return go(res)


def _svg(res) -> str:
    b = res.get("board", {})
    o = b.get("outline", {})
    if not o.get("outer"):
        return "<p>(no usable outline)</p>"
    bb = o["bbox"]
    pad = 4.0
    W = bb[2] - bb[0] + 2 * pad
    H = bb[3] - bb[1] + 2 * pad
    sc = 900.0 / max(W, H)

    def P(x, y):
        return (x - bb[0] + pad) * sc, (bb[3] - y + pad) * sc
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W * sc:.0f}" height="{H * sc:.0f}" '
             f'style="background:#fafafa;border:1px solid #ccc">']

    def poly(pts, **kw):
        s = " ".join(f"{P(x, y)[0]:.2f},{P(x, y)[1]:.2f}" for x, y in pts)
        attrs = " ".join(f'{k.replace("_", "-")}="{v}"' for k, v in kw.items())
        return f'<polygon points="{s}" {attrs}/>'
    parts.append(poly(o["outer"]["display_polyline"], fill="#e8f0e8", stroke="#2d5a2d", stroke_width=1.5))
    for c in o.get("cutouts", []):
        parts.append(poly(c["display_polyline"], fill="#fafafa", stroke="#2d5a2d", stroke_width=1))
    for comp in res.get("components", []):
        ev = comp["evidence"]
        for body in comp.get("bodies", []):
            x0, y0, _, x1, y1, _ = body["bbox_board_frame"]
            a, b2 = P(x0, y1), P(x1, y0)
            parts.append(f'<rect x="{a[0]:.2f}" y="{a[1]:.2f}" width="{b2[0] - a[0]:.2f}" height="{b2[1] - a[1]:.2f}" '
                         f'fill="{EVC[body["evidence"]]}" fill-opacity="0.45" stroke="{EVC[body["evidence"]]}"><title>'
                         f'{e(comp["ref"])} {e(body["evidence"])}: {e(body["source"])}</title></rect>')
        if ev == "missing":
            fp = next((f for f in res.get("footprints_brief", []) if f["ref"] == comp["ref"]), None)
            if fp and fp.get("region"):
                parts.append(poly(fp["region"], fill=EVC["missing"], fill_opacity=0.35, stroke=EVC["missing"],
                                  stroke_dasharray="4,3"))
    for h in res.get("holes_brief", []):
        x, y = P(h["xy"][0], h["xy"][1])
        col = "#111" if h["kind"] == "mounting" else "#777"
        parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{h["diameter_mm"] / 2 * sc:.2f}" fill="white" stroke="{col}">'
                     f'<title>{e(h["name"])} Ø{h["diameter_mm"]} {e(h["kind"])}</title></circle>')
    for fp in res.get("footprints_brief", []):
        x, y = P(fp["xy"][0], fp["xy"][1])
        parts.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="10" fill="#222">{e(fp["ref"])}</text>')
    for c in res.get("checks", []):
        for f in c["findings"]:
            if f["verdict"] == "PASS":
                continue
            pb = (f.get("location") or {}).get("board_xy_frame")
            if pb:
                x, y = P(pb[0], pb[1])
                parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="7" fill="none" stroke="{COL[f["verdict"]]}" '
                             f'stroke-width="2.5"><title>{e(f["title"])}</title></circle>')
    parts.append("</svg>")
    return "".join(parts)


def render(res) -> str:
    res = without_folders(res)
    v = res.get("verdict", "?")
    reg = res.get("registration") or {}
    cov = res.get("coverage") or {}
    out = [f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{e(res.get('project', {}).get('name', 'mcecad'))}</title>",
           "<style>body{font:14px -apple-system,Helvetica,Arial,sans-serif;margin:24px;max-width:1200px}"
           "table{border-collapse:collapse;margin:8px 0}td,th{border:1px solid #ddd;padding:4px 6px;vertical-align:top;"
           "text-align:left}th{background:#f3f3f3}.v{font-weight:600}.small{color:#555;font-size:12px}"
           "code{background:#f4f4f4;padding:1px 3px}h2{margin-top:28px}</style></head><body>"]
    out.append(f"<h1>{e(res.get('project', {}).get('name', ''))}: <span class='v' style='color:{COL.get(v, '#000')}'>{e(v)}</span></h1>")
    out.append(f"<p class='small'>{e(res['versions']['tool'])} {e(res['versions']['tool_version'])}, {e(res.get('created_utc'))}, "
               f"{e(res.get('seconds'))} s. Design revision: {e(res.get('project', {}).get('design_revision'))}. "
               f"PASS only with proof; FAIL only with a demonstrated violation; everything else INCONCLUSIVE.</p>")
    if res.get("status") != "ok":
        out.append(f"<p style='color:#b3261e'><b>{e(res.get('status'))}</b>: {e(res.get('setup_error') or res.get('internal_error'))}</p>")
    if res.get("blocked"):
        out.append(f"<p style='color:#9a6700'><b>{e(res['blocked']['code'])}</b>: {e(res['blocked']['message'])}</p>")
    out.append("<h2>Inputs</h2><table><tr><th>role</th><th>file</th><th>sha256</th></tr>")
    for i in res.get("inputs", []):
        out.append(f"<tr><td>{e(i['role'])}</td><td>{e(i['path'])}</td><td><code>{e(i['sha256'][:16])}…</code></td></tr>")
    out.append("</table>")
    bi = (res.get("board") or {}).get("identity", {})
    if bi:
        out.append(f"<p>Board: {e(bi.get('title'))} rev {e(bi.get('revision'))}, KiCad {e(bi.get('kicad_series'))} "
                   f"(format {e(bi.get('kicad_format_version'))}), mechanical fingerprint <code>{e(bi.get('mechanical_fingerprint', '')[:16])}</code>; "
                   f"thickness {e(res['board'].get('thickness_mm'))} mm ({e(res['board'].get('thickness_basis'))}). "
                   f"Compatibility: {e((res.get('compatibility') or {}).get('status'))}.</p>")
    out.append("<h2>Registration</h2>")
    out.append(f"<p>{e(reg.get('method'))} <b>{e(reg.get('status'))}</b>; rms {e(reg.get('rms_mm'))} mm, max {e(reg.get('max_residual_mm'))} mm, "
               f"uncertainty {e(reg.get('uncertainty_mm'))} mm; information: {e(reg.get('information'))}.</p>")
    if reg.get("transform_board_to_assembly"):
        out.append("<table>" + "".join("<tr>" + "".join(f"<td>{x:.6f}</td>" for x in row) + "</tr>"
                                         for row in reg["transform_board_to_assembly"]) + "</table>")
    for ev in reg.get("evidence", []):
        out.append(f"<div class='small'>evidence: {e(ev)}</div>")
    for p in reg.get("problems", []):
        out.append(f"<div style='color:#b3261e'>{e(p['code'])}: {e(p['message'])}</div>")
    for c in reg.get("cross_checks", []):
        out.append(f"<div class='small'>cross-check: {e(json.dumps(c))}</div>")
    if cov:
        out.append("<h2>Model coverage</h2><p>" + ", ".join(f"<span style='color:{EVC[k]}'>■</span> {e(k)} {n}"
                                                          for k, n in cov["by_evidence"].items()) + "</p>")
        if cov.get("missing"):
            out.append("<table><tr><th>missing</th><th>footprint</th><th>reason</th></tr>" + "".join(
                f"<tr><td>{e(m['ref'])}</td><td>{e(m['footprint'])}</td><td>{e(m['reason'])}</td></tr>" for m in cov["missing"]) + "</table>")
    out.append("<h2>Top view</h2>" + _svg(res))
    out.append("<h2>Checks</h2><table><tr><th>check</th><th>verdict</th><th>pass</th><th>fail</th><th>inconclusive</th><th>requirement</th></tr>")
    for c in res.get("checks", []):
        cnt = c["counts"]
        out.append(f"<tr><td><a href='#{e(c['check'])}'>{e(c['check'])}</a></td><td style='color:{COL[c['verdict']]}'><b>{e(c['verdict'])}</b></td>"
                   f"<td>{cnt['PASS']}</td><td>{cnt['FAIL']}</td><td>{cnt['INCONCLUSIVE']}</td><td class='small'>{e(json.dumps(c.get('requirement')))}</td></tr>")
    out.append("</table>")
    for c in res.get("checks", []):
        out.append(f"<h3 id='{e(c['check'])}'>{e(c['title'])} — <span style='color:{COL[c['verdict']]}'>{e(c['verdict'])}</span></h3>")
        for n in c.get("notes", []):
            out.append(f"<div class='small'>note: {e(n)}</div>")
        rows = sorted(c["findings"], key=lambda f: {"FAIL": 0, "INCONCLUSIVE": 1, "PASS": 2}[f["verdict"]])
        out.append("<table><tr><th>verdict</th><th>finding</th><th>numbers</th><th>reasons</th><th>change</th><th>information</th></tr>")
        for f in rows:
            info = "; ".join(f"<b>{k.replace('_', ' ')}</b>: " + e(", ".join(v)) for k, v in f["information"].items() if v)
            nums = e(json.dumps(f.get("measured")))[:600]
            if f.get("tolerance"):
                nums += "<br><span class='small'>tolerance: " + e(json.dumps(f["tolerance"]))[:400] + "</span>"
            out.append(f"<tr><td style='color:{COL[f['verdict']]}'><b>{e(f['verdict'])}</b></td><td>{e(f['title'])}<br>"
                       f"<span class='small'>{e(f['id'])}</span></td><td class='small'>{nums}</td><td class='small'>"
                       + "<br>".join(f"{e(r['code'])}: {e(r['message'])}" for r in f["reasons"])
                       + f"</td><td class='small'>{e(f.get('action', ''))}</td><td class='small'>{info}</td></tr>")
        out.append("</table>")
    isum = res.get("information_summary") or {}
    out.append("<h2>What this result rests on</h2>")
    for k in ("measured", "declared", "inferred", "missing", *(["not_checked"] if isum.get("not_checked") else [])):
        items = isum.get(k, [])
        out.append(f"<h4>{k.replace('_', ' ')} ({len(items)})</h4><ul class='small'>" + "".join(f"<li>{e(x)}</li>" for x in items[:200]) + "</ul>")
    out.append("<h2>Assembly roles</h2><table class='small'><tr><th>solid</th><th>role</th><th>basis</th></tr>"
               + "".join(f"<tr><td>{e(r['path'])}</td><td>{e(r['role'])}</td><td>{e(r['basis'])}</td></tr>" for r in res.get("roles", []))
               + "</table>")
    out.append("</body></html>")
    return "".join(out)


def write_report(res, path):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(render(res))
