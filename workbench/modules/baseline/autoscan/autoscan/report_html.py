"""Offline HTML page for a scan result (no network, no external assets). Every value is copied from the result JSON;
the page decides nothing. A partial scan carries a red banner at the top."""
from __future__ import annotations

import html
import json

from .findings import PRIORITY_TEXT

CSS = """
body{font:14px/1.45 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;margin:0;color:#1b1f24;background:#f6f7f9}
header{background:#1f2a37;color:#fff;padding:14px 22px}header h1{font-size:18px;margin:0 0 4px}
main{padding:16px 22px;max-width:1280px}
.banner{padding:10px 14px;border-radius:6px;margin:10px 0;font-weight:600}
.complete{background:#e7f3ec;color:#14532d;border:1px solid #9bd1ae}.partial{background:#fde8e8;color:#7f1d1d;border:1px solid #f5a3a3}
.card{background:#fff;border:1px solid #dde1e6;border-radius:6px;padding:12px 14px;margin:10px 0}
table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #e6e9ed;padding:5px 7px;text-align:left;vertical-align:top}
th{background:#f0f2f5;font-weight:600}.p1{color:#b42318;font-weight:700}.p2{color:#b54708;font-weight:700}
.p3{color:#175cd3}.p4{color:#667085}code,pre{font:12px/1.4 ui-monospace,Menlo,monospace}
pre{background:#f3f4f6;padding:8px;overflow:auto;border-radius:4px}details{margin:4px 0}
.chips button{margin:2px;padding:3px 9px;border:1px solid #c5cbd3;border-radius:12px;background:#fff;cursor:pointer}
.chips button.on{background:#1f2a37;color:#fff}.muted{color:#667085}.tag{font-size:11px;padding:1px 6px;border-radius:8px;background:#eef1f5}
"""

JS = """
function flt(){const p=[...document.querySelectorAll('[data-pf].on')].map(b=>b.dataset.pf);
const c=[...document.querySelectorAll('[data-cf].on')].map(b=>b.dataset.cf);
document.querySelectorAll('tr.g').forEach(r=>{const okp=!p.length||p.includes(r.dataset.p);
const okc=!c.length||c.includes(r.dataset.c);r.style.display=(okp&&okc)?'':'none';});}
document.querySelectorAll('.chips button').forEach(b=>b.addEventListener('click',()=>{b.classList.toggle('on');flt();}));
"""


def e(x):
    return html.escape(str(x), quote=True)


def _val(m):
    v = m.get("value")
    if isinstance(v, float):
        return f"{v:.6g} {m.get('unit', '')}"
    return f"{v} {m.get('unit', '')}"


def _names_only(page, inputs):
    """The page is made to be passed on: wherever a scanned file stands with its folder (the drafts are TOML, so quoted there), its name stands alone. The result file keeps the path."""
    for path in sorted({i["path"] for i in inputs}, key=len, reverse=True):
        name = path.rsplit("/", 1)[-1]
        for long, short in ((json.dumps(path)[1:-1], json.dumps(name)[1:-1]), (path, name)):
            page = page.replace(e(long), e(short))
    return page


def render(res):
    run, cov, prof, sm = res["run"], res["coverage"], res["profile"], res["summary"]
    names = ", ".join(i["path"].rsplit("/", 1)[-1] for i in res["inputs"])
    out = [f"<!doctype html><html><head><meta charset='utf-8'><title>AutoScan: {e(names)}</title>",
           f"<style>{CSS}</style></head><body>",
           f"<header><h1>MotionCheck AutoScan {e(res['tool']['version'])}: {e(names)}</h1>"
           f"<div>{e(res['inventory']['counts']['solids'])} solids, {e(res['inventory']['counts']['components'])} "
           f"components; {e(run['seconds'])} s; profile <b>{e(prof['name'])}</b>. Findings and proposals, never "
           "verdicts: a scan never issues PASS.</div></header><main>"]
    if run["complete"]:
        out.append(f"<div class='banner complete'>COMPLETE scan: every planned unit evaluated "
                   f"({cov['evaluated_units']}/{cov['planned_units']}; {cov['unresolved_units']} unresolved, listed "
                   "as coverage findings).</div>")
    else:
        out.append(f"<div class='banner partial'>PARTIAL SCAN ({e(run.get('stopped_because') or 'a stage did not '
                   'finish')}): {cov['evaluated_fraction']:.0%} of {cov['planned_units']} planned units evaluated. "
                   "The findings are INCOMPLETE; absence of a finding means nothing here.</div>")
    pv = prof["values"]
    out.append("<div class='card'><b>Profile assumptions</b> (screening values, not requirements):<ul>"
               + "".join(f"<li>{e(a)}</li>" for a in prof.get("assumptions", [])) + "</ul></div>")
    bp = sm["by_priority"]
    out.append(f"<div class='card'><b>{sm['findings']} findings in {sm['groups']} groups</b>: "
               + ", ".join(f"<span class='p{k[1]}'>{k} {v}</span>" for k, v in bp.items())
               + f"; {sm['needs_user_input']} need your input.<br><span class='muted'>"
               + "; ".join(e(t) for t in PRIORITY_TEXT.values()) + "</span></div>")
    checks = sorted({g["check"] for g in res["groups"]})
    out.append("<div class='card chips'>Filter: "
               + "".join(f"<button data-pf='{p}'>P{p}</button>" for p in (1, 2, 3, 4))
               + " &nbsp; " + "".join(f"<button data-cf='{c}'>{c}</button>" for c in checks) + "</div>")
    byid = {f["id"]: f for f in res["findings"]}
    out.append("<div class='card'><table><tr><th>P</th><th>check</th><th>class</th><th>group</th><th>n</th>"
               "<th>evidence</th></tr>")
    for g in res["groups"]:
        rep = byid[g["representative"]]
        body = []
        for fid in g["members"][:50]:
            f = byid[fid]
            body.append(_finding(f))
        out.append(f"<tr class='g' data-p='{g['priority']}' data-c='{g['check']}'><td class='p{g['priority']}'>"
                   f"P{g['priority']}</td><td>{e(g['check'])} <span class='muted'>{e(g['check_name'])}</span></td>"
                   f"<td><code>{e(g['classification'])}</code></td><td><details><summary>{e(g['title'])}</summary>"
                   + "".join(body) + ("<p class='muted'>... more members in the JSON</p>" if g["count"] > 50 else "")
                   + f"</details></td><td>{g['count']}</td><td><span class='tag'>{e(rep['evidence'])}</span> "
                     f"<span class='tag'>{e(rep['confidence'])}</span></td></tr>")
    out.append("</table></div>")
    props = res.get("proposals", [])
    if props:
        out.append(f"<div class='card'><b>Proposals ({len(props)})</b>: drafts only. Nothing here is a requirement "
                   "until confirmed with <code>autoscan confirm SCAN.json --accept ID --reason ...</code>. A draft names the STEP file without its folder here; the confirmed project says "
                   "where the file is.<table>"
                   "<tr><th>id</th><th>kind</th><th>title</th><th>validated</th></tr>")
        for p in props:
            v = (p.get("validation") or {}).get("validated")
            out.append(f"<tr><td><code>{e(p['id'])}</code></td><td>{e(p['kind'])}</td><td><details><summary>"
                       f"{e(p['title'])}</summary><p>{e(p['rationale'])}</p><p>Inferred: {e('; '.join(p['inferred']))}"
                       f"</p><pre>{e(p.get('toml') or '')}</pre></details></td><td>{e(v)}</td></tr>")
        out.append("</table></div>")
    out.append("<div class='card'><b>Coverage by stage</b><table><tr><th>stage</th><th>status</th><th>planned</th>"
               "<th>done</th><th>unresolved</th><th>not evaluated</th><th>s</th><th>notes</th></tr>")
    for s in cov["stages"]:
        out.append(f"<tr><td>{e(s['stage'])}</td><td>{e(s['status'])}</td><td>{s['planned']}</td><td>{s['done']}</td>"
                   f"<td>{s['unresolved']}</td><td>{s['skipped']}</td><td>{s['seconds']}</td>"
                   f"<td class='muted'>{e('; '.join(s['notes'][:2]))}</td></tr>")
    out.append("</table></div>")
    mo = res.get("motion")
    if mo:
        seq = ", ".join(f"{s['step']}. {s['unit'].split(':', 1)[-1]} {s['direction']}" for s in mo["sequence"][:60])
        out.append(f"<div class='card'><b>Restricted removal sequence</b> ({e(mo['method'])}):<p>{e(seq)}</p>"
                   f"<p>Not removed: {e(', '.join(mo['not_removed']) or 'none')}</p></div>")
    out.append("<div class='card'><b>Never covered</b><ul>" + "".join(f"<li>{e(x)}</li>" for x in
                                                                       res.get("never_covered", [])) + "</ul></div>")
    out.append(f"<div class='card muted'>Inputs: " + "; ".join(f"{e(i['path'].rsplit('/', 1)[-1])} (sha256 {e(i['sha256'][:16])}...)"
                                                           for i in res["inputs"])
               + f"<br>Tool source sha256 {e(res['tool']['source_sha256'])}</div>")
    out.append(f"</main><script>{JS}</script></body></html>")
    return _names_only("\n".join(out), res["inputs"])


def _finding(f):
    rows = [f"<div class='card'><b class='p{f['priority']}'>P{f['priority']}</b> <code>{e(f['id'])}</code> "
            f"<span class='tag'>{e(f['kind'])}</span> {e(f['title'])}<p>{e(f['explanation'])}</p>",
            "<table>"]
    rows.append("<tr><th>components</th><td>" + ", ".join(f"<code>{e(c['key'])}</code> ({e(c.get('role'))})"
                                                           for c in f["components"]) + "</td></tr>")
    if f["faces"]:
        rows.append("<tr><th>faces</th><td>" + ", ".join(f"{e(x['solid'])} #{x['face_index']} {e(x['surface'])}"
                                                         for x in f["faces"]) + "</td></tr>")
    if f["location_mm"]:
        rows.append("<tr><th>location</th><td>(" + ", ".join(f"{v:.4f}" for v in f["location_mm"]) + ") mm</td></tr>")
    for m in f["measured"]:
        rows.append(f"<tr><th>measured</th><td>{e(m['name'])} = {e(_val(m))}</td></tr>")
    for t in f["thresholds"]:
        rows.append(f"<tr><th>threshold</th><td>{e(t['name'])} = {e(t['value'])} (profile {e(t['profile'])}: "
                    f"{e(t['basis'])})</td></tr>")
    for a in f["assumptions"]:
        rows.append(f"<tr><th>assumption</th><td>{e(a)}</td></tr>")
    rows.append(f"<tr><th>evidence</th><td>{e(f['evidence'])}, confidence {e(f['confidence'])}</td></tr>")
    rows.append(f"<tr><th>action</th><td>{e(f['action'])}</td></tr>")
    if f["needs_user_input"]:
        rows.append(f"<tr><th>needs your input</th><td>{e(f['user_input'])}</td></tr>")
    if f.get("acknowledged"):
        rows.append(f"<tr><th>acknowledged</th><td>{e(json.dumps(f['acknowledged']))}</td></tr>")
    if f["witness"]:
        rows.append(f"<tr><th>witness</th><td><pre>{e(json.dumps(f['witness'], indent=1)[:1500])}</pre></td></tr>")
    rows.append("</table></div>")
    return "".join(rows)
