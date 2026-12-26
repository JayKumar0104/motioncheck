"""Engineering report export (phase12/SPEC.md 7, primary acceptance step 13). Lead-owned.

One self-contained offline HTML page for a project: the project and inputs with SHA-256, every MotionCheck requirement
and operation with its verdict and engineering margin, the revision comparison, the DFMA fastener joints with their
cross-sections (mcdfma's own SVG renderer) and checks, manufacturing advisories on their own axis, staleness, the
evidence file list and what is not claimed.

Every verdict and number is copied from an engine result file, with its JSON path. Nothing here computes a verdict or
a margin. Sampled worst cases are labelled as samples, proved bounds as proved, suggested corrections as untested.

Phase 17 (contract R1-R3): an export observes, judges, renders and publishes, in this order (build()). Every file is
read once, into one custody.Snapshot keyed by the paths as declared; the claim, the findings, the comparison and the
evidence table are computed from it; while the page is rendered nothing can be read; and the page is published only
while the disk still matches the snapshot.

And only if it matched all the time (review rc1, W2): from just before each path is looked at for the first time, the
kernel reports what happens to it and to every folder and link on its way (watch.py). The page and its record are held in
the same watch as soon as they are written. The one moment of publication is the last look at all of that (_publish): what
was changed before it refuses the export, also when it was put back; what happens after it is another day's news.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import html
import json
import os
import re as _re
import sys
import threading
from pathlib import Path

from . import bounds as _bounds
from . import checker, custody, plainpage
from . import evidence as _evidence
from . import provenance as _provenance
from .jobs import staleness
from .watch import UNTOLD, Watch

REPO = Path(__file__).resolve().parents[2]
CSS = """
body{font:13px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,system-ui,sans-serif;color:#1d2228;margin:0;
background:#fff}main{max-width:1060px;margin:0 auto;padding:28px 32px 60px}h1{font-size:22px;margin:0 0 4px}
h2{font-size:16px;margin:28px 0 8px;padding-bottom:4px;border-bottom:1px solid #d8dde3}h3{font-size:14px;margin:18px 0 6px}
.muted{color:#5d6670}.mono{font-family:"JetBrains Mono",ui-monospace,Menlo,monospace;font-size:12px}
table{border-collapse:collapse;width:100%;margin:6px 0 10px}th,td{border-bottom:1px solid #e6e9ed;padding:4px 6px;
text-align:left;vertical-align:top}th{font-weight:600;font-size:12px;color:#3a424b;background:#f5f7f9}
td.mono{overflow-wrap:anywhere}td.n{text-align:right;font-family:"JetBrains Mono",ui-monospace,Menlo,monospace;font-size:12px;white-space:nowrap}
.v{display:inline-block;padding:0 6px;border-radius:3px;font-weight:600;font-size:11px;letter-spacing:.02em}
.PASS{background:#dff3e8;color:#17663f}.FAIL{background:#fde3e2;color:#a3221d}.INCONCLUSIVE{background:#fcefd6;color:#8a5a00}
.ERROR{background:#f1e2fb;color:#6d2a96}.NOT_RUN{background:#eceff2;color:#5d6670}.neg{color:#a3221d}
.box{border:1px solid #d8dde3;border-radius:6px;padding:10px 12px;margin:10px 0;background:#fafbfc}
.stale{border-color:#e3a33b;background:#fff7e8}.v.UNC{background:#eceff1;color:#455a64;border:1px dashed #90a4ae}.adv{border-style:dashed;border-color:#4fc3d9;background:#f3fbfd}
.exp{border-style:dashed;border-color:#c06cf0}.tag{font-size:11px;padding:0 5px;border:1px solid #c9cfd6;border-radius:3px;
color:#5d6670}.grid{display:grid;grid-template-columns:330px 1fr;gap:14px;align-items:start}svg{max-width:100%}
.small{font-size:12px}@media print{main{padding:0}h2{break-after:avoid}.grid,table{break-inside:avoid}}
""" + plainpage.CSS


def _e(x):
    return html.escape("" if x is None else str(x))


def _v(v):
    v = v if v in ("PASS", "FAIL", "INCONCLUSIVE", "ERROR") else "NOT_RUN"
    return f'<span class="v {v}">{_e(v)}</span>'


def _u(engine_verdict):
    """A quarantined engine's word (P12-E4): a neutral chip, never a verdict colour."""
    w = engine_verdict if engine_verdict in ("PASS", "FAIL", "INCONCLUSIVE", "ERROR") else "none"
    return f'<span class="v UNC">UNCERTIFIED · engine {_e(w)}</span>'


def _num(x):
    try:
        return float(str(x).lstrip("~"))
    except (TypeError, ValueError):
        return None


def _dp(x):
    """Decimals that print x exactly: 3 at least (the historical format), at most 12."""
    f = _num(x)
    if f is None:
        return 3
    for d in range(3, 13):
        if float(f"{f:.{d}f}") == f:
            return d
    return 12


def _row_dp(*xs):
    """Phase 15 (review rc1 W4): one precision for every number compared in a row (values and signed difference)."""
    return max([_dp(x) for x in xs if x not in (None, "")] or [3])


def _mm(x, signed=False, dp=None):
    if x is None or x == "":
        return "—"
    f = _num(x)
    if f is None:
        return _e(x)
    d = _dp(f) if dp is None else max(dp, 3)
    x = _bounds.dec(f)                                         # (12 decimals of a float itself can be above the number it was read from)
    s = f"{x:+.{d}f}" if signed else f"{x:.{d}f}"
    if float(s) != f:
        s = (("+" if signed and f >= 0 else "") + repr(f))   # never rounded (no upward-rounded certified minimum)
    if f == 0:
        s = s.lstrip("-")                                     # never a negative zero
        if signed and not s.startswith("+"):
            s = "+" + s
    return f'<span class="neg">{s}</span>' if signed and f < 0 else s


_mail = _evidence.by_text("private")                          # motioncheck/private.py: a page is made to be mailed
_rel, _paths_in, _private = _mail.rel, _mail.paths_in, _mail.private


def public_claim(claim, base):
    """The claim as the page itself carries it. The signed record beside the page, which stays on this computer, keeps the full paths (live_status)."""
    return {k: _rel(v, base) if k in ("project", "result") and isinstance(v, str) else v for k, v in claim.items()}


def _file_name(raw, printed, at):
    """"GW-77_assy_2026-11 FAIL 2026-12-24 0655": what was checked, the answer, when it was exported. Nobody can tell two reports apart by a time stamp and a code."""
    files = plainpage.files_of(raw or {})
    design = " and ".join(os.path.splitext(f)[0] for f in files[:2]) + (f" and {len(files) - 2} more" if len(files) > 2 else "") if files else "MotionCheck"
    overall = plainpage.overall_of(raw)
    answer = {"PASS": "PASS", "FAIL": "FAIL", "INCONCLUSIVE": "not decided"}.get(overall, "not decided") if printed else "no result" if not raw else "no verdict"
    clean = _re.sub(r'[\x00-\x1f<>:"/\\|?*]+', "_", design).strip(". ") or "MotionCheck"
    while len(clean.encode("utf-8")) > 120:
        clean = clean[:-1]
    return f"{clean} {answer} {at.strftime('%Y-%m-%d %H%M')}"


_NAMES, _NAMES_LOCK = set(), threading.Lock()


def _names_in(folder):
    """What lies in results/ when an export begins: it chooses its name from this, because it looks at nothing between its snapshot and its publication."""
    try:
        return set(os.listdir(folder))
    except OSError:
        return set()


def _free_name(stem, there):
    """Two exports of one minute: "... 0655.html", "... 0655 (2).html". A name is given to one export of this server: another one that began at the same moment gets the next."""
    n = 1
    with _NAMES_LOCK:
        while (out := f"{stem}{f' ({n})' if n > 1 else ''}.html") in _NAMES or not there.isdisjoint((os.path.basename(out), os.path.basename(out) + _provenance.FILE_SUFFIX)):
            n += 1
        _NAMES.add(out)
    return out


def _open_points(some):
    """What a comparison leaves open, as recorded. A damaged file can hold anything there: that is said, and is no internal error."""
    if some is None or some == []:
        return ""
    if not isinstance(some, list) or not all(isinstance(x, dict) and isinstance(x.get("text"), str) for x in some):
        return "<li>what is not established cannot be read in this file: it is damaged</li>"
    return "".join(f"<li>{_e(x['text'])}</li>" for x in some)


def build(project, results=(), dfma_results=(), out=None, title=None, runtime=None, expect_sha256=None,
          historical=False, snapshot=None):
    """Write the report; returns {"path", "sha256", "claim"}. `results`: the MotionCheck result the caller selected (the
    first one is the report's; it is exported or the export is refused, never replaced by another). Without one, the
    newest owned run that is this project's current verification is selected, or the page states that there is none.
    `dfma_results`: mcdfma results (the first one is drawn; None: the newest in results/). `snapshot`: the observations
    this request already made.

    1. observe: every file the page speaks about is read once, into one snapshot, and watched from just before that;
    2. judge: the ownership claim and every row of the evidence table come from that snapshot, which is then frozen;
    3. render: the page is written from the frozen snapshot (a read here is an error, not a second opinion);
    4. publish: only if the disk matches the snapshot and matched it all the time (_publish)."""
    # ---- 1. observe, 2. judge --------------------------------------------------------------------------------------
    from . import ownership as _own
    historical = historical is True      # recheck N02: only a literal True opts into a labelled historical export
    ids = snapshot if snapshot is not None else _Identities()
    project = ids.resolve(custody.absolute(project))
    base = os.path.dirname(project)
    heading, declared = _project_facts(project, ids)         # the one read of the project
    asked = [str(r) for r in results if r]
    main, raw, cl, of = asked[0] if asked else _newest_current(project, runtime, ids), {}, None, None
    if main:
        data, err = _own.read_snapshot(main, ids)
        if asked:
            _must_be_requested(main, data, err, expect_sha256)
        # Phase 14 P1 (rc6 W2/W3): one claim of one byte snapshot decides what the MotionCheck section may say
        cl = _own.claim(main, project=project, expect_sha256=expect_sha256, runtime=runtime, snapshot=ids, _data=data)
        raw, perr = _own.parse(data)
        if perr and historical:
            raise ValueError(f"{os.path.basename(main)}: {perr['message']}")
        raw = raw or {}
        if raw.get("kind") == "motioncheck.comparison":
            raise ReportRefused("comparison_not_a_result", f"{os.path.basename(main)} is a comparison of two results, and a report is about one result: export the report of the later or of "
                                                           "the earlier result; a later run with a baseline shows the comparison in its report. Nothing was written")
        of = _subject(raw, project, cl, ids)                 # whose requirements they are, by the result itself
    # What the page says about a project is about the one of its result (independent review of rc2, W3). Of another project that it was asked for in, it names the file, and says so.
    own = of is None or of["own"]
    who = "this project" if own else "the project this report was asked for"
    evid, dfma_project = [("project (MotionCheck)" if own else "project this report was asked for", project, None)], None
    if own:
        sidecar = os.path.splitext(project)[0] + ".dfma.toml"
        dfma_project = sidecar if ids.file(sidecar, True).state == "file" else None
        evid += [("project (DFMA)", dfma_project, None)] if dfma_project else []
        evid += [(f"input {role} declared by the project", f, None) for role, f in declared.items()]
    if main:
        _recorded_rows(evid, raw, project, main, cl, ids, own)     # shown even when the verdicts are withheld
        if not cl["current"] and not (asked and historical):
            evid[-1] = ("MotionCheck result (verdicts withheld)",) + evid[-1][1:]
    drawn = [] if not own else _newest_dfma(project, ids) if dfma_results is None else [str(r) for r in dfma_results if r]
    dfma = _observe_dfma(drawn, ids)
    evid.extend(("DFMA result", r, None) for r in dfma["files"])
    evidence = [(role, p, recorded, ids.digest(p)) for role, p, recorded in evid]
    ids.agrees_with(cl, evidence)
    there = _names_in(os.path.join(base, "results")) if out is None else set()
    ids.freeze()
    # every observation was made before this moment and is compared with the disk after it: the date of the snapshot
    now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")

    # ---- 3. render ---------------------------------------------------------------------------------------------------
    # Phase 19 (cold user): the file that was checked comes first in the title, and a page for a reader who does not know the program before the record
    name = plainpage.title(raw, of["title"] if of else heading or os.path.basename(project), title)
    parts = [f"<!doctype html><html><head><meta charset='utf-8'><title>{_e(name)}"
             f"</title><style>{CSS}</style></head><body><main>"]
    parts.append(f"<h1>{_e(name)}</h1>")
    parts.append(_PLAIN_SLOT)
    parts.append("<h2>Complete record</h2>")
    parts.append(f"<div class='muted'>Engineering report generated {now} by the MotionCheck Workbench (local). Every "
                 "verdict and measured number below is copied from an engine result file; its JSON path is given. A certified "
                 "margin holds for the whole way: between two measured positions the gap could be smaller than at both, by up to half "
                 "of the way between them, and this is taken off, with what rounding can hide. Sampled worst "
                 "cases are samples, proved bounds are proved, and suggested corrections are untested until a revised "
                 "CAD is checked.</div>")
    parts.append(_SNAPSHOT_SLOT)            # Phase 16 W2: the dated snapshot line, filled in once the claim is known
    main_doc = None
    claim_stamp = {"schema": _own.SCHEMA, "result": None, "result_project": None, "sha256": None, "status": "none", "current": False,
                   "credit": False, "comparison_owned": False, "project": project}
    if main:
        claim_stamp.update(result=main, result_project=of["file"], sha256=cl["sha256"], status=cl["status"])
        picked_by = ("historical export (explicitly requested)" if asked and historical else "selected result" if asked
                     else "selected automatically: the newest owned run that was this project's current verification "
                          f"when this snapshot was written, {now}")
    if main and not cl["current"] and not (asked and historical):
        # audit A05 / recheck N03: the snapshot this report prints must be this project's current verification, whether
        # it was selected explicitly or automatically, unless an explicitly selected result is exported as a labelled
        # historical record
        lead = ("The selected result " if asked else "The result selected as this project's current verification ")
        parts.append("<h2>Geometric verification (MotionCheck)</h2><div class='box stale'><strong>NOT THE CURRENT "
                     "VERIFICATION (at the time of writing).</strong> " + lead +
                     _e(os.path.basename(main)) + " was " +
                     _e(cl["status"]) + " in the bytes read for this report: " +
                     "; ".join(_e(r["message"]) for r in cl["reasons"]) +
                     ". Its verdicts are not printed." + (" Export it explicitly as a historical record to see its "
                                                          "recorded values." if asked else " Run the check again.") +
                     "</div>")
        claim_stamp["withheld"] = True
    elif main:
        main_doc = _evidence.build_evidence(_files_unnamed(raw), main, sha256=cl["sha256"], origin=cl["origin"],
                                            proof=cl.get("proof"), current=True if cl["current"] else cl["status"])
        tool = raw["tool"] if isinstance(raw.get("tool"), dict) else {}
        cur = bool(cl["current"])
        if cur:
            _findings_state(main_doc, raw)
        if historical and asked:
            parts.append("<div class='box stale'><strong>HISTORICAL EXPORT (explicitly requested).</strong> This "
                         "report prints the selected result as recorded. The box below says whether it was the "
                         f"current verification of {who} when this snapshot was written; it is never a statement about "
                         "any later time.</div>")
        parts.append("<h2>Geometric verification (MotionCheck)</h2>")
        ov = plainpage.overall_of(raw)
        parts.append(f"<div class='small'>Result <span class='mono'>{_e(_rel(main, base))}</span> ({_e(picked_by)}) · "
                     f"sha256 <span class='mono'>{_e(cl['sha256'])}</span> · checker {_e(tool.get('version'))} "
                     f"({_e(tool.get('kernel'))}) · overall {_v(ov) if cur else _e(ov) + ' (as recorded)'} "
                     f"<span class='muted'>($.verdict.overall)</span></div>")
        names = {"current": "CURRENT", "stale": "STALE", "revision": "TRIAL WITH ANOTHER FILE", "imported": "IMPORTED",
                 "altered": "ALTERED", "malformed": "MALFORMED", "foreign_project": "OTHER PROJECT",
                 "unbound": "NOT BOUND TO THIS PROJECT", "changed_on_disk": "CHANGED ON DISK",
                 "unavailable": "UNAVAILABLE"}
        seen = {r.get("status") for r in cl["reasons"]}
        if of["moved"]:
            names["foreign_project"] = "SAME PROJECT FILE, IN ANOTHER PLACE"
        label = " · ".join(names.get(s_, s_.upper()) for s_ in _own.ORDER if s_ in seen) or \
            names.get(cl["status"], str(cl["status"]).upper())
        if cur:
            # Phase 16 W2: written bytes never make a present-tense claim; this was true when the page was written
            parts.append("<div class='box'><strong>WAS CURRENT WHEN WRITTEN.</strong> At the time of writing (the "
                         "snapshot date above) this was an owned run of this project on the files as they were then "
                         "(project, inputs, requirements and checker unchanged" + (
                             "; this Workbench is a development tree, compared with no release" if checker.unreleased()
                             else "") + "). This page does not re-check itself: "
                         "not re-verified since then. Open the project in the Workbench for its present state.</div>")
        elif plainpage.is_trial(cl):
            own = ", ".join(sorted(os.path.basename(p) for p in declared.values() if p)) or "no STEP file"
            parts.append(f"<div class='box stale'><strong>{label} (at the time of writing).</strong> This is a complete, fresh run of the project's requirements on "
                         f"{_e(', '.join(plainpage.files_of(raw)))}, made while the project held {_e(own)}: its verdicts are about that file, are printed as recorded, and were not the "
                         "current verification of this project when this snapshot was written; that is why no margin is certified here.</div>")
        else:
            parts.append(f"<div class='box stale'><strong>{label} (at the time of writing).</strong> "
                         + "; ".join(_e(r["message"]) for r in cl["reasons"])
                         + ". The verdicts below are printed as recorded: they were not the current verification of "
                           f"{who} when this snapshot was written.</div>")
        parts.append("<table><tr><th>check</th><th>verdict</th><th>required</th><th>measured</th><th>remaining</th>"
                     f"<th>{'certified margin ≥' if cur else 'certified margin'}</th><th>band</th><th>limiting</th></tr>")
        solid = _solid_names(main_doc, raw)
        for name, verdict, where, m, top, f in _rows(main_doc["findings"]):              # what is said stands in ONE row of the result; the certified margin is that of the same geometry
            sampled = m.get("kind") == "worst_checked_scenario"
            vd = f"<span class='small'>{_e(verdict)}</span>" if verdict not in plainpage.VERDICTS else _v(verdict) if cur else f"{_e(verdict)} <span class='tag'>as recorded</span>"
            left = None if top["difference"] is None else top["difference"] if top["side"] == "spare" else -top["difference"]
            dp = _row_dp(top["limit"], top["value"], left, m.get('proved_mm'))
            unit = {"mm": "", "deg": "°", "count": ""}[top["unit"]]
            way = "" if top["quantity"] == "gap" else "≥ " if top["sense"] == "min" else "≤ "
            limit = top["limit"] if top["limit"] is not None else f.get("floor_mm")
            parts.append(
                f"<tr><td><span class='mono'>{_e(name)}</span><div class='muted small'>{_e(f.get('kind'))}</div></td>"
                f"<td>{vd}<div class='muted small mono'>{_e(where)}</div></td>"
                f"<td class='n'>{way if limit is not None else ''}{_mm(limit, dp=dp)}{unit if limit is not None else ''}</td>"
                f"<td class='n'>{'≤ ' if top['at_most'] else ''}{_mm(top['value'], dp=dp)}{unit if top['value'] is not None else ''}"
                f"{' <span class=tag>sampled</span>' if sampled else ''}{_zero(top)}</td>"
                f"<td class='n'>{'' if left is None else '< ' if top['difference_at_least'] else '≤ ' if top['at_most'] or m.get('searched') else '≥ ' if top.get('bound') else ''}"
                f"{_mm(left, True, dp=dp)}{unit if left is not None else ''}</td>"
                f"<td class='n'>{'withheld' if m.get('proved_withheld') else _mm(m.get('proved_mm'), dp=dp)}"
                f"{'<div class=small>' + _e(m['proved_where']) + '</div>' if m.get('proved_where') else ''}</td>"
                f"<td class='n'>{('±' + _mm(f.get('band_mm'))) if f.get('band_mm') is not None else '—'}</td>"
                f"<td class='small'>{_e(_limiting(top, f, solid))}</td></tr>")
        parts.append("</table>")
        withheld = [(f.get("requirement_id"), f["margin"]["proved_withheld"]) for f in main_doc["findings"]
                    if (f.get("margin") or {}).get("proved_withheld")]
        if withheld:
            one = {why for _, why in withheld}                     # the same for all of them: said once
            parts.append("<div class='box stale'><strong>Certified margins withheld.</strong> The result states them, but " + (
                _e(*one) + "." if len(one) == 1 and str(*one).startswith(("this file", "this result")) else "they are not supported:<ul>" + "".join(
                    f"<li><span class='mono'>{_e(i)}</span>: {_e(why)}</li>" for i, why in withheld) + "</ul>") + "</div>")
        noted = [(f.get("requirement_id"), m["searched_note"]) for f in main_doc["findings"] for m in [f.get("margin") or {}]
                 if m.get("searched_note") and not m.get("proved_withheld")]
        if noted:                                                  # of a PASS that is said above (lane reh: of a FAIL nobody said it)
            parts.append("<div class='box'><strong>Measured values that are upper bounds (≤).</strong><ul>" + "".join(
                f"<li><span class='mono'>{_e(i)}</span>: {_e(why)}</li>" for i, why in noted) + "</ul></div>")
        open_ = [f for f in main_doc["findings"] if f.get("verdict") in ("INCONCLUSIVE", "ERROR") and f.get("reasons") and
                 f.get("aspect") != "procedure"]
        if open_:                                                  # why there is no answer (lane reh, F10)
            parts.append("<h3>Not decided</h3><ul>" + "".join(
                f"<li><span class='mono'>{_e(f['requirement_id'])}</span>: " + _e("; ".join(
                    str(r.get("message") or r.get("code")) for r in f["reasons"][:4])) + "</li>" for f in open_) + "</ul>")
        parts.append(f"<div class='muted small'>{_e(main_doc['precision']['note'])}</div>")
        looked = [(f.get("requirement_id"), plainpage.scope_of(f)) for f in main_doc["findings"] if f.get("aspect") not in ("procedure", "tolerance")]
        parts.append("<h3>What each check was made against</h3><ul>" + "".join(f"<li><span class='mono'>{_e(i)}</span>: {_e(plainpage._scope.line(c, solid, None))}</li>" for i, c in looked) + "</ul>")
        parts.append("<div class='muted small'>remaining: measured less required, of the quantity in the last column (where the limit is a largest value, required less measured); of an overlap "
                     "minus the required gap and the depth, and \"&lt;\" where the check gives no depth.</div>")
        fixes = [f for f in main_doc["findings"] if f.get("verdict") == "FAIL" and any(c.get("text") for c in f.get("changes") or [])]
        if fixes:
            parts.append("<h3>Suggested corrections (untested)</h3><ul>")
            for f in fixes:
                # every pair that fails, each with its own correction, and how these relate (evidence.add_changes)
                def told(c, kind=f.get("kind")):
                    if not c["text"]:
                        return "the checker gives no correction"
                    if c.get("contains"):                       # the amount that is enough for a PASS (motioncheck/enough.py), beside the checker's own sentence
                        return f"{c['text'].rstrip('.')}. The checker's own words, which reach the minimum alone: {c['checker_text']}"
                    return c["text"] + ("" if c.get("checker_mm") is None or kind == "pcb_mounting" else f". {plainpage.MINIMUM}")
                parts.append(f"<li><span class='mono'>{_e(f['requirement_id'])}</span><ul>" + "".join(
                    f"<li>{_e(c['label'])}{_e(_way(c))}: {_e(told(c))} "
                    f"<span class='muted'>({_e(c.get('json_path'))})</span></li>" for c in f["changes"]) + "</ul>"
                    + (f"<div>{_e(f['changes_note'])}</div>" if f.get("changes_note") else "") + "</li>")
            parts.append("</ul><div class='muted small'>Nobody has tried these suggestions. After a change the check has to run again, on the revised "
                         "CAD and against the same requirement.</div>")
        cmp = main_doc.get("comparison")
        if cmp:
            parts.append("<h3>Revision comparison</h3>")
            owned = bool(cl["comparison_owned"])
            cc = cl.get("comparison") or {}
            for par in cc.get("parents") or []:
                if par.get("origin_now") in ("imported", "altered") or par.get("origin_at_run") in ("imported", "altered"):
                    st_ = par.get("origin_now") if par.get("origin_now") in ("imported", "altered") else \
                        par.get("origin_at_run")
                    parts.append(f"<div class='box stale'><strong>Baseline {st_.upper()} (at the time of writing, "
                                 f"{now}).</strong> {_e(os.path.basename(str(par.get('file'))))}: "
                                 f"{_e(par.get('then') or 'it was not an owned, unchanged run of this Workbench')}. The comparison below is printed as recorded.</div>")
                elif par.get("origin_now") == "run" and not par.get("unchanged"):
                    parts.append(f"<div class='box stale'><strong>Baseline CHANGED (at the time of writing, {now})."
                                 f"</strong> {_e(os.path.basename(str(par.get('file'))))} was no longer the bytes this "
                                 "run compared against.</div>")
            if not owned:
                parts.append(f"<div class='box stale'><strong>As recorded (at the time of writing, {now}).</strong> " + _e(_comparison_reason(cl, cc, who)) + "</div>")
            parts.append(f"<div class='box'>{_e(cmp.get('note') or '')}" +
                         ({True: "", False: " The two results are of two projects: nothing is counted as resolved."}.get(
                             cmp.get("same_project"), " It was not recorded whether both results are of one project: nothing is counted as resolved.")) + "</div>")
            rows = cmp.get("rows") or []
            if rows:
                parts.append("<table><tr><th>requirement</th><th>before</th><th>after</th><th>not established</th>"
                             "<th>Δ margin</th></tr>")
                for r in rows:
                    ov2, moved = r.get("overall") or r.get("nominal") or {}, r.get("transition") or {}
                    vb, va = ((_v(ov2.get('before')), _v(ov2.get('after'))) if cur else
                              (_e(ov2.get('before')), _e(ov2.get('after'))))      # no verdict chips unless current
                    open_ = _open_points(moved.get("not_established"))
                    parts.append(f"<tr><td class='mono'>{_e(r.get('id') or r.get('key'))}</td>"
                                 f"<td>{vb}</td><td>{va}</td>"
                                 f"<td>{f'<ul>{open_}</ul>' if open_ else ''}</td>"
                                 f"<td class='n'>{_mm(r.get('margin_delta_mm'), True) if cmp.get('same_project') is True and not r.get('definition_changed') else ''}</td></tr>")
                parts.append("</table>")
        nc = sorted({x for f in main_doc["findings"] for x in (f.get("not_claimed") or []) if isinstance(x, str)})
        if nc:
            parts.append("<h3>Not claimed by these checks</h3><ul class='small'>" +
                         "".join(f"<li>{_e(x)}</li>" for x in nc[:30]) + "</ul>")
        claim_stamp.update(current=cl["current"], credit=cl["credit"], comparison_owned=cl["comparison_owned"],
                           selection="automatic" if not asked else ("historical" if historical else "explicit"))
    else:
        parts.append("<h2>Geometric verification (MotionCheck)</h2><div class='box stale'><strong>No current "
                     "verification (at the time of writing).</strong> No owned run of this project matched the "
                     "files as they were when this snapshot was written (or none was selected). This report states no "
                     "MotionCheck verdict: run the verification.</div>")
    if dfma["files"]:                                          # ---- DFMA (quarantined) ----
        _dfma_section(parts, dfma, base)
    left = [os.path.basename(str(r)) for r in dfma_results or [] if r] if not own else []
    if left:
        parts.append(f"<div class='box'>Not taken in: {_e(', '.join(left))}, named with the project this report was asked for. It says nothing about the project of this result.</div>")
    # ---- evidence -------------------------------------------------------------------------------------------------
    parts.append(_evidence_table(evidence, base, now, ids.leads_to))      # the rows the claim was held against, nothing read again
    parts.append("</table><div class='muted small'>" + (
        "Every file above was watched from before it was read until this page was published: none of them, and no link or "
        "folder on its path, was changed meanwhile, not even for a moment." if not ids.unwatched else
        f"These files could not be watched while this page was written ({_e(ids.unwatched)}): they were compared before and "
        "after it.") + "</div>")
    from . import dfma
    parts.append("<div class='muted small'>" + _again(of or {"command": _line(os.path.basename(project)), "files": [], "toml": os.path.basename(project)}, cl, own) +
                 ((f" and <span class='mono'>bin/mcdfma check {_e(os.path.basename(dfma_project))}</span>" if dfma.SNAPSHOT.is_dir() else
                   f"; nothing in this package runs {_e(os.path.basename(dfma_project))} (its engine is quarantined and not included)")
                  if dfma_project else "") + ". Units: mm and degrees throughout.</div>")
    parts.append("</main></body></html>")
    cur_ = bool(cl and cl["current"])
    parts[parts.index(_PLAIN_SLOT)] = plainpage.render(
        main_doc, raw if main else None, cl or {}, _solid_names(main_doc, raw) if main_doc else _short, declared, bool(main) and not asked,
        lambda f: _v(f.get("verdict")) if cur_ else "no verdict that can be read" if f.get("verdict") == "ERROR" and not isinstance(f.get("verdict_raw"), str) else _e(f.get("verdict")) + ("" if plainpage.is_trial(cl) else " as recorded"),
        lambda v: _v(v) if cur_ else f"<strong>{_e(v)}{' for this file' if plainpage.is_trial(cl) else ' as recorded'}.</strong>",
        _dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M (UTC%z)"), of, heading or os.path.basename(project))
    claim_stamp = dict(claim_stamp, written_at=now, wording=WORDING)
    parts[parts.index(_SNAPSHOT_SLOT)] = _snapshot_line(now, claim_stamp, raw if main_doc else None, base, who)
    text = "".join(parts)
    stamp = html.escape(json.dumps(public_claim(claim_stamp, base), separators=(",", ":"), sort_keys=True), quote=True)
    text = text.replace("<meta charset='utf-8'>", f"<meta charset='utf-8'><meta name='motioncheck-claim' "
                                                  f"content=\"{stamp}\">", 1)
    known = [project, base, main, dfma_project, sys.executable, sys.prefix, *declared.values(), *(row[1] for row in evidence), *_paths_in(raw), *_paths_in(cl)]
    text = _private(text, known, base, ids.leads_to)
    page = text.encode("utf-8")              # Phase 16 W1: B, the one byte string this export publishes and records

    # ---- 4. publish --------------------------------------------------------------------------------------------------
    if out is None:
        stem = _file_name(raw if main else None, main_doc is not None, _dt.datetime.now())
        if _results_folder(os.path.join(base, "results")):
            ids.watch.ours.add(base)                         # this was the export itself
        out = _free_name(os.path.join(base, "results", stem), there)
        try:
            _publish(out, page, claim_stamp, ids)            # a file that somebody else has put there since is not touched: "exists", and nothing is written
        except BaseException:
            if not os.path.lexists(out) and not os.path.lexists(out + _provenance.FILE_SUFFIX):
                with _NAMES_LOCK:
                    _NAMES.discard(out)                      # nothing of this export is left there
            raise
    else:
        _publish(out, page, claim_stamp, ids)
    return {"path": out, "sha256": hashlib.sha256(page).hexdigest(), "claim": claim_stamp}


ANOTHER = " (another file of this name)"
WORDING = "snapshot/1"          # Phase 16 W2: the page is a dated snapshot (no present-tense claim in written bytes)
_SNAPSHOT_SLOT = "\x00snapshot-line\x00"
_PLAIN_SLOT = "\x00plain-page\x00"


def _snapshot_line(now, st, raw, base, who="this project"):
    """Phase 16 W2: 'Snapshot written <UTC>: result <file> sha256 <digest>, verdict <X>; at the time of writing ...'."""
    if not st.get("result"):
        what = ("no MotionCheck result is printed (no current verification of this project at the time of "
                "writing)")
    else:
        ov = plainpage.overall_of(raw)
        verdict = ("withheld" if st.get("withheld") or ov is None else
                   f"{ov}" + ("" if st.get("current") else " (as recorded)"))
        when = (f"it was the current verification of {who}" if st.get("current") else
                f"it was not the current verification of {who} ({st.get('status')})")
        what = (f"result <span class='mono'>{_e(_rel(st['result'], base))}</span> sha256 <span class='mono'>"
                f"{_e(st.get('sha256'))}</span>, verdict {_e(verdict)}; at the time of writing {when}")
    return (f"<div class='box snap' data-snapshot-written='{_e(now)}'><strong>Snapshot written {_e(now)}:</strong> "
            f"{what}. This page is a historical snapshot: it does not re-check itself and says nothing about the files "
            "at any later time. For the present state open the project in the MotionCheck Workbench.</div>")


def _subject(raw, project, cl, ids):
    """Whose requirements a result answers, and how it is made again: from the record of the result, never from the project that the report was asked for (independent review of
    rc2, W3). "moved": the project file is the same, byte for byte, in another place. {"title": the project's name, or what is known of it; "own": is it the project of this report; "command": the words after "project check", or None; "why": why not}."""
    from . import ownership as _own
    pj = raw.get("project") if isinstance(raw.get("project"), dict) else {}
    f, name = (pj[k] if isinstance(pj.get(k), str) and pj[k].strip() else None for k in ("file", "name"))
    place = _own.whose(raw, project, ids) if not cl.get("project") else cl["project"]["place"]     # the claim says it; one that ended before that asks the same question
    out = {"title": name or (os.path.basename(f) if f else None), "own": place is not None, "moved": place == "moved", "command": None, "why": None, "files": [], "file": os.path.basename(f) if f else None}
    if f is None:
        return dict(out, why="the result does not name its project file")
    if out["own"]:
        toml = os.path.basename(project)                                                         # (moved or renamed since: this file has the same bytes)
    elif ids.file(f).state == "file":
        toml = os.path.basename(f)
    else:
        return dict(out, why=f"its project file {os.path.basename(f)} is no longer where it was")
    folder = os.path.dirname(project if out["own"] else f)
    ran, given, files = (cl.get("run") or {}).get("argv"), [], []

    def step(role, path):
        """A STEP file in the words of a command: in the folder of the project by its way from there, any other one as a file that the reader has to name."""
        rel = os.path.relpath(path, folder) if os.path.isabs(path) else path
        if rel.split(os.sep)[0] != os.pardir:
            return f" --input {role}={_quoted('$FOLDER/', rel)}"
        files.append((f"FILE{len(files) + 1}", os.path.basename(path)))
        return f' --input {role}="${files[-1][0]}"'
    if isinstance(ran, list):                                                                     # a run of this Workbench: as it was started (lane reh, F8)
        for i, x in enumerate(ran):
            if x == "--input" and i + 1 < len(ran):
                role, _, path = str(ran[i + 1]).partition("=")
                given.append(step(role, path))
            elif x == "--no-tolerance":
                given.append(" --no-tolerance")
    else:                                                                                         # of any other file: with the inputs that it names
        given = [step(i["role"], i["file"]) for i in plainpage.objects(raw, "inputs") if isinstance(i.get("role"), str) and _re.fullmatch(r"[\w-]+", i["role"]) and isinstance(i.get("file"), str)]
    return dict(out, command=_line(toml, *given), files=files, toml=toml)


def _quoted(lead, name):
    """`lead` (shell text) and a file name between double quotes, so that the shell reads the name letter by letter."""
    return f'"{lead}' + _re.sub(r'([\\"$`])', r"\\\1", name) + '"'


def _line(toml, *given):
    """The command that checks a project, as it runs in the folder `app` of the Workbench once FOLDER is set (the page names no folder of this computer)."""
    return f"bin/motioncheck project check {_quoted('$FOLDER/', toml)}{''.join(given)}"


def _again(of, cl, own):
    """The command under a report. It repeats the check only when the result is a run on the files as they are, the project's own or a trial with another one; else it is a new check of
    the files as they are now, which can answer otherwise, and the page says so (audit of rc3, 6: under an old FAIL stood, as "Re-run", the line that gives the new PASS)."""
    if not of.get("command"):
        return f"No command to repeat this result is printed: {_e(of['why'])}"
    toml = of.get("toml") or "the project"
    how = (f"in the folder <span class='mono'>app</span> of the Workbench, with FOLDER set to the folder of {_e(toml)}" + "".join(f" and {n} to the file {_e(f)}" for n, f in of["files"]) +
           f": <span class='mono'>{_e(of['command'])}</span>")
    bare = ". Without the Workbench a check that rests on curved parts ends INCONCLUSIVE, because the second run, which proves it, is missing"
    if not cl:
        return f"To check this project: {how}{bare}"
    if cl.get("current") or plainpage.is_trial(cl):
        return f"To repeat this check, run it in the Workbench again, or on the command line {how}{bare}"
    return (f"No command repeats this result: {_e('; '.join(plainpage.reasons(cl)) or 'it is not a current one')}. A new check, of {'the project' if own else 'its project'} as it is by then, which can answer "
            f"otherwise, is made {how}{bare}")


def _results_folder(folder):
    """Make sure of results/ beside the project (never of the project's folder itself: it may have been moved away). True
    when it was not there."""
    try:
        os.mkdir(folder)
        return True
    except FileExistsError:
        return False
    except OSError as e:
        raise ReportRefused("report_not_written", f"the results folder cannot be created ({e.strerror or e}): nothing "
                                                  "was written")


def _publish(out, page, claim_stamp, ids=None):
    """Phase 16 (review rc3 W1): publish the rendered byte string `page` (B) at `out` and record exactly B; any
    difference refuses (ReportRefused) and withdraws this export: no record vouches for bytes other than B.
    Boundaries (each covered by injections in tests/test_phase16_report.py and test_phase17_custody*.py):
      evidence      the disk matches the snapshot the page was made from, and did so all the time, or nothing is written
      destination   an existing name or a planted link at `out` -> FileExistsError (HTTP 409 exists), never written
      write         B written through the exclusive descriptor of a file that nobody else can open before it is complete
                    and dated (provenance.create_file); fsync
      re-read       a new O_NOFOLLOW descriptor must reach the same inode and read exactly B (an in-place edit or a
                    rename-replacement between the write and this point refuses; no record exists yet)
      record        sign_bytes(): sha256(B) from B, created exclusively (an existing record refuses)
      confirm       page and record are watched from here on: the record (exactly the record written, verifying for B),
                    the file (same inode, exactly B), the evidence against the snapshot once more
      publication   last, one look at what the kernel has reported about all of them (_Identities.check): nothing
                    since the first look at each. Else the export is withdrawn and refused
    The API answers only after this returns; the file route serves a page only when its record verifies for exactly
    the bytes it read and serves. The open descriptor pins the inode (no inode reuse while it is open). Phase 17: the
    page, its record and their withdrawal all happen in one folder held open, whatever its path leads to meanwhile, and
    a page that is not published is emptied through that descriptor: a refused export leaves no page that says
    anything."""
    from . import provenance
    ids = ids if ids is not None else _Identities()
    ids.watch.ours.add(os.path.realpath(os.path.dirname(custody.absolute(out))))
    ids.check("while this report was prepared")
    name, rec = os.path.basename(out), None
    try:
        folder = provenance.open_folder(os.path.dirname(custody.absolute(out)))
    except OSError as e:
        raise ReportRefused("report_not_written", f"the folder of {name} cannot be opened ({e.strerror or e}): nothing "
                                                  "was written")
    try:
        try:
            fd = provenance.create_file(name, folder)
        except FileExistsError:
            raise FileExistsError(f"{name} already exists: it was not touched, and no report was written") from None
        except OSError as e:
            raise ReportRefused("report_not_written", f"{name} cannot be created ({e.strerror or e}): nothing was "
                                                      "written")
        try:
            mine = provenance.write_all(fd, page)
            ids.hold(out)
            _confirm(out, page, mine, "after it was written")
            try:
                rp, rec = provenance.sign_bytes(out, page, schema=REPORT_SCHEMA, extra={"claim": claim_stamp},
                                                dir_fd=folder)
            except FileExistsError:
                raise ReportRefused("report_record_exists", f"{name} already had a record: not published")
            ids.hold(rp)
            if _record_now(rp) != rec or not provenance.check_file(out, page, schema=REPORT_SCHEMA):
                raise ReportRefused("report_record_changed", f"the record of {name} changed while it was published: "
                                                             "the report is not published")
            _confirm(out, page, mine, "after its record was written")
            ids.check("while this report was published")                    # its last look is the publication
        except BaseException as e:
            _withdraw(name, rec, folder)
            _void(fd, e)
            if isinstance(e, OSError):                                     # e.g. a full disk: a refusal with its reason
                raise ReportRefused("report_not_written", f"{name} could not be written ({e.strerror or e}): the "
                                                          "report is not published") from e
            raise
        finally:
            os.close(fd)
    finally:
        os.close(folder)
        ids.close()


def _record_now(rp):
    try:
        return _read_nofollow(rp)[0]
    except OSError:
        return None


def _read_nofollow(path):
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))
    try:
        st = os.fstat(fd)
        chunks = []
        while True:
            b = os.read(fd, 1 << 20)
            if not b:
                break
            chunks.append(b)
        return b"".join(chunks), st
    finally:
        os.close(fd)


def _confirm(out, page, mine, when):
    """The file at `out` is still the inode this export created, holds exactly `page`, and nobody has written to it since this export
    did (it is watched only after that: a change put back before is told by its date); else ReportRefused."""
    try:
        data, st = _read_nofollow(out)
    except OSError as e:
        raise ReportRefused("report_publication_mismatch", f"{os.path.basename(out)} cannot be re-read {when} ({e}): "
                            "the report is not published")
    if (st.st_dev, st.st_ino, st.st_mtime_ns) != mine or data != page:
        what = "another file" if (st.st_dev, st.st_ino) != mine[:2] else "other bytes" if data != page else \
            "changed and put back, or given another date,"
        raise ReportRefused("report_publication_mismatch", f"{os.path.basename(out)} is not the page this export "
                            f"wrote ({what} {when}): the report is not published and no record vouches for it")


def _withdraw(name, rec, folder):
    """Remove the record this export created, in the folder it was created in, if it is still exactly that record."""
    from . import provenance
    rname = name + provenance.FILE_SUFFIX
    try:
        fd = os.open(rname, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0), dir_fd=folder)
        with os.fdopen(fd, "rb") as fh:
            if rec is not None and fh.read() == rec:
                os.unlink(rname, dir_fd=folder)
    except OSError:
        pass


def _void(fd, why):
    """Empty the page of an export that was refused or interrupted, through the descriptor that wrote it (so never
    another writer's file at its name), and say so in its place."""
    note = ("<!doctype html><html><head><meta charset='utf-8'><title>Report not published</title></head><body><p>This "
            "report was not published. It holds no result" +
            (f": {_e(why)}" if isinstance(why, ReportRefused) else "") + "</p></body></html>").encode("utf-8")
    from . import provenance
    try:
        os.ftruncate(fd, 0)
        os.pwrite(fd, note, 0)
        provenance.open_up(fd)                                             # (it may have been stopped before it was complete)
        os.fsync(fd)
    except OSError:
        pass


class ReportRefused(Exception):
    """Phase 16 (review rc3 W1): the export is refused. Nothing that vouches for other bytes is left behind."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


# ---- Phase 17 (contract R1-R3): the observations of one export -------------------------------------------------------


def _str_or_none(x):
    return x if isinstance(x, str) and x else None


class _Identities(custody.Snapshot):
    """The snapshot of one export: every path the page names or its claim rests on, as declared (project, inputs,
    result, run record, baseline and its record, DFMA files; and the listing of results/ when the result was selected
    there). Each of them is watched from just before it is looked at; `close()` ends that."""

    def __init__(self):
        super().__init__()
        self.watch = Watch().open()
        self.unwatched = None                   # why the page has to say that its files could not be watched
        self.written = []                       # the page and its record, once they are there

    def attend(self, declared):
        if os.path.isabs(declared):
            self.watch.add(declared)

    def disregard(self, declared):
        self.watch.drop(declared)

    def leads_to(self, declared):
        """Where this snapshot found that a path leads; a path that it did not look at is as it is written. Nothing is looked at."""
        return self._names.get(declared) or declared

    def hold(self, path):
        """Watch the page, or its record, like the evidence."""
        self.written.append(custody.absolute(path))
        self.watch.add(self.written[-1])

    def close(self):
        self.watch.close()

    def freeze(self):
        super().freeze()
        self.unwatched = self.watch.why

    def agrees_with(self, cl, rows):
        """Contract R3, before anything is rendered: a page that calls its result current prints only evidence rows that
        say so too. By construction it does (claim and rows are answers of this one snapshot); a page whose rows
        nevertheless disagree with its claim is not written."""
        if not cl or not cl.get("current"):
            return
        if self.watch.why:                      # nobody could say that they stay what they are until it is published
            raise ReportRefused("files_not_watched", f"the files of this report cannot be watched while it is written "
                                                     f"({self.watch.why}): a report that calls its result current is "
                                                     "not published without that")
        bad = [os.path.basename(p) for _, p, recorded, disk in rows
               if disk is None or (recorded is not None and recorded != disk)]
        bad += [os.path.basename(str(i.get("file"))) for i in cl.get("inputs") or []
                if not i.get("now") or i["now"] != i.get("recorded") or i["now"] != self.digest(i.get("file"))]
        if bad or not any(p == cl.get("path") for _, p, _, _ in rows):
            raise ReportRefused("report_inconsistent", "the evidence of this report does not agree with its claim (" +
                                ", ".join(sorted(set(bad)) or ["the result is not among its rows"]) + "): nothing was "
                                "written")

    def check(self, when):
        """The disk must still match, every declared path leads to the same file with the same bytes; and it must have done
        so since each path was first looked at. The last thing done here is one look at everything the kernel has
        reported: when nothing is there, that is a moment at which all of it holds."""
        bad = self.differences()
        if not bad:
            moved = self.watch.changes()
            if list(moved.values()) == [UNTOLD]:
                raise ReportRefused("files_not_watched", f"{UNTOLD}. The report is not published. Export again")
            bad = sorted(f"{os.path.basename(f)}: {what}" for f, what in moved.items() if f not in self.written)
            if moved and not bad:
                raise ReportRefused("report_publication_mismatch", "; ".join(
                    f"{os.path.basename(f)}: {what}" for f, what in moved.items()) + f" {when}: the report is not "
                    "published and no record vouches for it")
            if not bad and self.watch.why and not self.unwatched:
                raise ReportRefused("files_not_watched", f"the files of this report could not be watched to the end "
                                                         f"({self.watch.why}): it is not published. Export again")
        if bad:
            raise ReportRefused("inputs_changed", f"{'; '.join(bad[:6])} {when}. The report would describe other files "
                                                  "than the ones that are there now: it is not published. Export again")


def new_snapshot():
    """The snapshot of one export request: the server resolves the request's own paths in it, too (app.py)."""
    return _Identities()


def _project_facts(project, ids):
    """(project name or None, [inputs] as role -> path) from the project's bytes, read once (Phase 17: literally: the
    title, the declarations, the claim and the digest on the page are all of these bytes)."""
    from . import ownership as _own
    f = ids.file(project, True)
    if f.data is None:
        raise ReportRefused("inputs_changed", f"{os.path.basename(project)} cannot be read ({f.error}): nothing was "
                                              "written")
    f.data.decode("utf-8")                                    # not text: refused (ValueError), as it always was
    pj = _own._toml(f.data).get("project")
    return (pj.get("name") if isinstance(pj, dict) else None), _own.declared_inputs_from(project, f.data)


def _must_be_requested(main, data, err, expect_sha256):
    """Phase 16 (review rc3 W1): an explicitly selected result is exported only from the exact bytes the caller named,
    and never replaced by another selection. The read before this is the only read; a missing file, a digest that is not
    a SHA-256 or other bytes refuse the export (nothing is written)."""
    got = hashlib.sha256(data).hexdigest() if data is not None else None
    if got is not None and (expect_sha256 is None or got == expect_sha256):
        return
    why = ("it cannot be read: " + err["message"] if err else "the requested digest is not a SHA-256"
           if not (isinstance(expect_sha256, str) and len(expect_sha256) == 64) else
           "its bytes changed since it was opened")
    raise ReportRefused("result_changed", f"{os.path.basename(main)} is not the version requested for this report "
                                          f"({why}): nothing was written; reopen the result and export again")


def _newest_current(project, runtime, ids):
    """The newest owned run that is this project's current verification, or None. Every file looked at on the way stays
    in the snapshot, and a run that appears in results/ meanwhile is a difference: the page says "newest"."""
    from . import ownership

    def is_run(path):
        return _is_project_result(custody.observe(os.path.realpath(path), True, ownership.MAX_RESULT_BYTES).data)
    for f in _newest_first(ids.listing("results/", lambda: _result_files(project), is_run)):
        data, _ = ownership.read_snapshot(f, ids)
        if _is_project_result(data) and ownership.claim(f, project=project, runtime=runtime, snapshot=ids)["current"]:
            return f
        if not _is_dfma_result(data):                 # _newest_dfma may still want it
            ids.release(f)
    return None


def _files_unnamed(raw):
    """The result as the evidence adapter may see it here: without the file names of the compared results. The adapter
    would open them for part bindings, which this page does not print; so rendering reads nothing."""
    def side(x):
        return {k: v for k, v in x.items() if k != "file"} if isinstance(x, dict) else x

    def unnamed(c):
        return dict(c, **{k: side(c[k]) for k in ("before", "after") if k in c}) if isinstance(c, dict) else c
    if raw.get("kind") == "motioncheck.comparison":
        return unnamed(raw)
    return dict(raw, comparison=unnamed(raw["comparison"])) if raw.get("comparison") else raw


def _findings_state(doc, raw):
    """A current page prints the findings of the whole result: an adapter that could not read all of it, or reads
    another overall verdict in it, writes no page (contract R3)."""
    odd = [u.get("code") for u in doc.get("unsupported") or []
           if u.get("code") in ("adapter_error", "verdict_unreadable")]
    if odd or (doc.get("verdict") or {}).get("overall") != raw["verdict"]["overall"]:
        raise ReportRefused("report_inconsistent", "the findings of this result could not be read completely (" +
                            ", ".join(str(x) for x in odd or ["overall verdict"]) + "): nothing was written")


def _recorded_rows(evid, raw, project, main, cl, ids, own=True):
    """Phase 16 rc3 (QA R2-W1-01): what the run recorded, from the result bytes read once, whether or not its
    verdicts are printed: each input it used, the project digest (when it names this project file), its own digest."""
    for i in plainpage.objects(raw, "inputs"):
        if isinstance(i.get("file"), str) and i.get("file"):
            evid.append((f"input {i.get('role')} used by the result", i["file"], _str_or_none(i.get("sha256"))))
    pj = raw.get("project") if isinstance(raw.get("project"), dict) else {}
    if own:
        evid[0] = (evid[0][0], project, _str_or_none(pj.get("sha256")))      # the project as the run recorded it
    elif isinstance(pj.get("file"), str) and pj["file"]:
        evid.append(("project of the result", pj["file"], _str_or_none(pj.get("sha256"))))
    lock = cl.get("lock") or {}
    if lock.get("recorded") or lock.get("now"):                              # Phase 17: pinned part bindings, if any
        evid.append(("lock file of the project" if own else "lock file of the result's project", lock["file"], lock.get("recorded")))
    evid.append(("MotionCheck result (this report's main result)", main, cl["sha256"]))


def _rows(findings):
    """[(name, verdict or words, where it is recorded, margin block, statement, finding)] of the table of the record. PASS and FAIL are of a check as it is stated: one with tolerances has a
    row with its verdict and the row of the result that decides it, and below it its two halves in words, each with its own numbers."""
    some = {}
    for f in findings:
        if f.get("aspect") != "procedure":
            some.setdefault(f.get("requirement_id"), []).append(f)
    out, st = [], plainpage._statements
    for rid, fs in some.items():
        main, tol = next((f for f in fs if f.get("aspect") != "tolerance"), None), next((f for f in fs if f.get("aspect") == "tolerance"), None)
        if not main or not tol or tol.get("verdict") == "NOT_RUN" or len(fs) != 2:
            out += [(rid + (f" ({f['aspect']})" if f.get("aspect") in ("nominal", "tolerance") else ""), f.get("verdict"), f.get("verdict_path"), f.get("margin") or {}, plainpage.deciding(f), f) for f in fs]
            continue
        own = [x for x in main.get("statements") or [] if not x["scenario"]] or [plainpage.deciding(main)]
        cases = tol.get("statements") or [plainpage.deciding(tol)]
        top = st.together(own, cases)[0]
        drawn = main.get("margin") if (main.get("margin") or {}).get("kind") != "worst_checked_scenario" else {}
        half = (main.get("verdicts") or {}).get("nominal") or main.get("verdict")
        out.append((rid, plainpage.whole_verdict(main, tol), (main.get("overall") or {}).get("json_path") if isinstance(main.get("overall"), dict) else main.get("verdict_path"),
                    (tol if top["scenario"] or top is cases[0] else main).get("margin") or {}, top, main))
        out.append((rid, f"as drawn: {st.half(half)}", (main.get("verdicts") or {}).get("nominal_path") or main.get("verdict_path"), drawn or {}, own[0], main))
        out.append((rid, f"with tolerances: {st.half(tol.get('verdict'))}", tol.get("verdict_path"), tol.get("margin") or {}, cases[0], tol))
    return out


def _solid_names(doc, raw):
    """How this page names a solid (its key is "@SLOT:path"): by the last part of its path; by the whole path where two
    solids of this result end alike; and with its input where two inputs hold the same path."""
    keys = {k for m in doc.get("motions") or [] for k in [*(m.get("moving") or []), *(
        x for r in m.get("pairs") or [] for x in r.get("pair") or [])]}
    keys |= {k for f in doc.get("findings") or [] for k in [*(f.get("parts") or []), *(
        (f.get("margin") or {}).get("pair") or [])]}
    keys = {k for k in keys if isinstance(k, str) and k.startswith("@") and ":" in k}
    roles = {str(i.get("slot")): i.get("role") for i in plainpage.objects(raw, "inputs")}
    ends = [_short(k) for k in keys]
    paths = [k.split(":", 1)[1] for k in keys]

    def name(key):
        if key not in keys or ends.count(_short(key)) == 1:
            return _short(key)
        slot, path = key[1:].split(":", 1)
        return path if paths.count(path) == 1 else \
            f"{path} ({'envelope' if slot == 'env' else f'input {roles.get(slot) or slot}'})"
    return name


def _short(key):
    return str(key).split(":")[-1].rsplit("/", 1)[-1]


def _way(change):
    """Where on the way a pair of a check is too near: ' (s: below 0.300 mm from about 1.776 to 8.224 mm; found below 0.295 mm from 1.784 to 8.215 mm)'. The
    checker calls a position too near when the gap is below the requirement less its band; that range is a little shorter than the other."""
    def of(x):
        found = (f"found below {x['below_mm']:.3f} mm " if x.get("below_mm") is not None else "too near ") + f"from {x['from']:.3f} to {x['to']:.3f} {x['unit']}"
        at, need = x.get("about"), change.get("requirement_mm")
        return (f"below {need:.3f} mm from about {at['from']:.3f} to {at['to']:.3f} {x['unit']}; " if at and need is not None else "") + found
    some = change.get("stretches") or []
    return f" ({some[0]['param']}: " + "; ".join(of(x) for x in some[:3]) + (f"; and {len(some) - 3} more" if len(some) > 3 else "") + ")" if some else ""


def _zero(m):
    """Under a measured 0: what it is, by the record. A distance has no sign, so a 0 alone tells nobody whether the parts overlap, and how far (audit of rc3, 5)."""
    if m["quantity"] != "gap" or m["value"] is None or m["value"] > 0:
        return ""
    return f"<div class='small'>{_e('the parts ' + plainpage.zero(m))}{'' if not m['overlap'] or m.get('overlap_mm') else ' (how far is not recorded)'}</div>"


def _limiting(top, f, solid):
    """The limiting column: what the numbers of the row belong to (statements.py): the two solids, with what the checker's label says beyond their names where it speaks of the same
    two: "door / hinge_pin (hinge h1)"; or the quantity and its hole."""
    m, pair = f.get("margin") or {}, top["between"]
    if top["quantity"] != "gap":
        return ", ".join(x for x in (top["says"], " / ".join(map(solid, pair)) if pair else None, top["of"]) if x)
    label = m.get("label") if set(m.get("pair") or []) == set(pair or []) else None
    if not pair:
        return label or " / ".join(p.split(":")[-1] for p in (f.get("parts") or [])[:2])
    text, names = " / ".join(map(solid, pair)), str(label or "").split(" (")[0]
    if " / " in names:                                        # "A / B (...)": of the pair, or of the group it is in
        return text + str(label)[len(names):]
    return f"{text}, {label}" if label else text


def _comparison_reason(cl, cc, who="this project"):
    """Phase 16 rc3 (review rc2 W2): why the comparison is printed as recorded, as ONE complete past-tense sentence: of the claim's comparison (`then`), or that the result was
    not the current one."""
    s = (cc.get("then") if cl.get("current") else None) or (f"this result was not the current verification of {who}" if not cl.get("current") else
                                                            f"a compared result was not an owned, unchanged run of {who}")
    return f"At the time of writing, {s}; its comparison is printed as recorded, and it verified no repair."


def _evidence_table(rows, base, now, leads_to=lambda p: p):
    """Two digests per row: the one the run recorded (from the result's own record) and the one observed on disk for
    this snapshot (compared with the disk again until the export is done). A page names no folder outside the project's: where two
    files are called the same (the project's part.step, and that of another project's result), the second one is said to be another."""
    first = {}
    out = [f"<h2>Evidence files</h2><table><tr><th>role</th><th>file</th><th>SHA-256 recorded by the run</th>"
           f"<th>SHA-256 on disk when written ({_e(now)})</th></tr>"]
    for role, p, recorded, disk in rows:
        note = "" if recorded is None or recorded == disk else " <span class='tag'>differs</span>"
        name = _rel(p, base)
        other = first.setdefault(name, leads_to(p)) != leads_to(p)
        out.append(f"<tr><td>{_e(role)}</td><td class='mono small'>{_e(name)}{ANOTHER if other else ''}</td>"
                   f"<td class='mono small'>{_e(recorded or '—')}</td>"
                   f"<td class='mono small'>{_e(disk or 'missing')}{note}</td></tr>")
    return "".join(out)                                        # the caller closes the table


def _observe_dfma(files, ids):
    """The mcdfma results of this report (Phase 17: read once with every file they name): {"files", "view", "stale"}."""
    from . import dfma as _dfma
    out = {"files": files, "view": None, "stale": None}
    try:
        for f in files:
            if ids.file(f, True).data is None:
                raise custody.Changed(f"{os.path.basename(f)} cannot be read ({ids.file(f).error})")
        if files:
            out["view"], out["stale"] = _dfma.load_result(files[0], ids), staleness(files[0], snapshot=ids)
    except custody.Changed as e:
        raise ReportRefused("inputs_changed", f"{e}: nothing was written; export again")
    except (ValueError, TypeError, AttributeError) as e:                  # DfmaError is a ValueError
        raise ReportRefused("dfma_result_unreadable", f"{os.path.basename(files[0])} is not a readable mcdfma result "
                                                      f"({e}): nothing was written")
    return out


def _dfma_section(parts, dfma, base):
    """The quarantined DFMA section (unchanged content; Phase 16 moved it out of build() as is)."""
    from . import dfma as _dfma
    view, st = dfma["view"], dfma["stale"]
    parts.append("<h2>Fastener diagnostics (DFMA engine: QUARANTINED, uncertified)</h2>")
    parts.append("<div class='box stale'><strong>QUARANTINED.</strong> " + _e(view['status']['audit']) +
                 " These results issue no overall engineering PASS, no verified fix, no hardware purchasing "
                 "recommendation and no manufacturing approval. Engineering verdicts in this report come only "
                 "from the MotionCheck section above.</div>")
    parts.append(f"<div class='small'>Result <span class='mono'>{_e(_rel(dfma['files'][0], base))}</span> · "
                 f"{_e(view['status']['engine'])} · {_u(view.get('engine_verdict'))} "
                 f"<span class='muted'>($.verdict, the engine's word)</span></div>")
    if st.get("stale"):
        parts.append("<div class='box stale'><strong>STALE.</strong> " + "; ".join(_e(x) for x in st["reasons"]) +
                     "</div>")
    if view.get("selection"):
        parts.append("<div class='box stale'><strong>Hardware comparison quarantined.</strong> " +
                     _e(view["selection"].get("note")) + "</div>")
    for j in view["joints"]:
        parts.append(f"<h3>Joint <span class='mono'>{_e(j['id'])}</span> · {_e(j.get('fastener'))} · "
                     f"{_u(j.get('engine_verdict'))}</h3>")
        for u in j.get("unevaluated_requirements") or []:
            parts.append(f"<div class='box stale'><strong>Requested, not evaluated.</strong> {_e(u['note'])}</div>")
        parts.append("<div class='grid'><div>")
        try:
            sec = None
            if j.get("section"):
                sec = dict(j["section"])
                lim0 = dict(sec.get("limiting") or {})
                if lim0:
                    lim0["verdict"] = f"UNCERTIFIED (engine {lim0.get('engine_verdict')})"
                    sec["limiting"] = lim0
            if sec and str(_dfma.SNAPSHOT) not in sys.path:
                sys.path.append(str(_dfma.SNAPSHOT))
            from mcdfma.report import section_svg             # absent from a release (the engine is quarantined)
            svg = section_svg(sec, f"{j['id']} ({j.get('fastener')})") if sec else None
        except Exception as e:  # noqa: BLE001 - a drawing problem never hides the table
            svg = f"<div class='muted'>section not drawn: {_e(e)}</div>"
        parts.append(svg or "<div class='muted'>no section data</div>")
        parts.append("<div class='muted small'>Nominal geometry from the result's section data (mcdfma renderer); "
                     "a diagnostic drawing, not evidence.</div></div><div><table><tr><th>check</th>"
                     "<th>engine (uncertified)</th><th>nominal</th><th>worst</th><th>requirement</th>"
                     "<th>source</th></tr>")
        for c in j["checks"]:
            req = c.get("requirement") or {}
            sdp = _row_dp(c.get('nominal_margin_mm'), c.get('worst_margin_mm'), req.get('limit_mm'))
            cap = (f" <span class='tag'>audit {_e(c.get('capability_audit'))}: {_e(c.get('capability'))}</span>"
                   if c.get("capability") else " <span class='tag'>uncertified</span>")
            parts.append(f"<tr><td>{_e(c.get('label') or c.get('family'))}{cap}<div class='muted small mono'>"
                         f"{_e(c.get('json_path'))}</div></td><td>{_u(c.get('engine_verdict'))}</td>"
                         f"<td class='n'>{_mm(c.get('nominal_margin_mm'), True, dp=sdp)}</td>"
                         f"<td class='n'>{_mm(c.get('worst_margin_mm'), True, dp=sdp)}</td>"
                         f"<td class='n'>{_e(req.get('relation'))} {_mm(req.get('limit_mm'), dp=sdp)}</td>"
                         f"<td class='small'>{_e((req.get('source') or {}).get('kind'))}</td></tr>")
        parts.append("</table>")
        lim = j.get("limiting") or {}
        dc = lim.get("dominant_contributions") or []
        if dc:
            parts.append("<div class='small'><strong>Dominant contributions</strong> (engine's worst case of "
                         f"{_e(str(lim.get('check')).split('/')[-1])}; uncertified): " +
                         "; ".join(f"{_e(d.get('variable'))} {_e(d.get('contribution_mm'))} mm" for d in dc[:6]) +
                         "</div>")
        for c in j["corrections"]:
            parts.append(f"<div class='small'>Uncertified engine suggestion: <span class='mono'>{_e(c.get('field'))}"
                         f"</span> {_mm(c.get('delta_mm'), True)} mm (engine re-evaluation only; "
                         f"{_e(c.get('basis'))}). <span class='muted'>Not a fix, not a purchase or manufacturing "
                         "instruction.</span></div>")
        parts.append("</div></div>")
    adv, seen = [], set()
    for a in list(view.get("advisories") or []) + [a for j in view["joints"] for a in j.get("advisories") or []]:
        k = (a.get("id"), a.get("message"))
        if k not in seen:
            seen.add(k)
            adv.append(a)
    if adv:
        parts.append("<h3>Manufacturing advisories (empirical, never verdicts)</h3><div class='box adv'><ul class='small'>")
        for a in adv:
            parts.append(f"<li><span class='tag'>{_e(a.get('severity') or 'advisory')}</span> {_e(a.get('message') or a.get('id'))}</li>")
        parts.append("</ul></div>")


REPORT_SCHEMA = "motioncheck.workbench-report/1"


def is_claim_stamped(path):
    """True only for a report this Workbench wrote with an ownership claim (see is_claim_stamped_bytes)."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return False
    return is_claim_stamped_bytes(path, data)


def is_claim_stamped_bytes(path, data):
    """True only when exactly `data` is a report this Workbench wrote: the claim meta tag is present and the signed
    record next to it vouches for these bytes (Phase 14, rc6 W3; audit A06: judged on the bytes that are served)."""
    from . import provenance
    if b"<meta name='motioncheck-claim'" not in data[:8192]:
        return False
    return provenance.check_file(path, data, schema=REPORT_SCHEMA)


def stamp_of(data):
    import re as _re
    m = _re.search(rb"<meta name='motioncheck-claim' content=\"([^\"]*)\">", data[:8192])
    if not m:
        return None
    try:
        return json.loads(html.unescape(m.group(1).decode("utf-8")))
    except (UnicodeDecodeError, ValueError):
        return None


def full_claim(path, data):
    """The claim with its full paths, from the signed record beside a page, when that vouches for exactly these bytes; else None."""
    from . import provenance
    if not path or not provenance.check_file(path, data, schema=REPORT_SCHEMA):
        return None
    try:
        claim = json.loads(Path(str(path) + provenance.FILE_SUFFIX).read_text("utf-8"))["extra"]["claim"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return claim if isinstance(claim, dict) else None


def is_legacy_current(data):
    """Phase 16 W2: a page written before Phase 16 whose stamp says current carries an undated present-tense claim
    ("CURRENT. ... the files as they are now") in its bytes. The route never serves it (it cannot be annotated without
    serving bytes other than the recorded ones); it is exported again instead."""
    st = stamp_of(data)
    return isinstance(st, dict) and bool(st.get("current")) and st.get("wording") != WORDING


def live_status(data, runtime=None, served_path=None):
    """Audit A06 / Phase 15 / Phase 16: what can be said NOW, at serve time, about a report page: whether its result is
    still the current verification of its project at the place it is served from. Phase 16 (review rc3 W1/W2): this
    is never written into the page (the route serves exactly the recorded bytes); it travels in dated response headers
    and the page's own bytes stay a dated snapshot. Returns {"checked_at", "written_at", "was_current", "current_now",
    "codes"}."""
    st = full_claim(served_path, data) or stamp_of(data)           # (the page itself names no folder)
    now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    out = {"checked_at": now, "written_at": None, "was_current": False, "current_now": False, "codes": []}
    if not isinstance(st, dict):
        out["codes"] = ["no_claim"]
        return out
    out["written_at"] = st.get("written_at") if isinstance(st.get("written_at"), str) else None
    out["was_current"] = bool(st.get("current"))
    if not st.get("current"):
        out["codes"] = ["not_current_when_written"]
        return out
    from . import ownership
    codes = []
    if served_path and isinstance(st.get("project"), str):
        here = os.path.realpath(os.path.dirname(os.path.abspath(served_path)))
        home = os.path.realpath(os.path.join(os.path.dirname(st["project"]), "results"))
        if here != home:
            codes.append("copied_or_moved")
    c = ownership.claim(st.get("result"), project=st.get("project"), expect_sha256=st.get("sha256"), runtime=runtime)
    codes += [str(r.get("code")) for r in c.get("reasons") or []]
    out["current_now"] = bool(c.get("current")) and not codes
    out["codes"] = codes if not out["current_now"] else []
    if not out["current_now"] and not out["codes"]:
        out["codes"] = ["claim_not_established"]
    return out


def live_headers(status):
    """Dated response headers of a served report (ASCII). The page body is never changed."""
    if status["current_now"]:
        live = f"verified-current-at={status['checked_at']}"
    else:
        live = f"not-current; checked-at={status['checked_at']}; codes=" + ",".join(
            "".join(ch for ch in c if ch.isalnum() or ch in "_-") for c in status["codes"])
    h = {"X-MC-Report-Live": live}
    if status.get("written_at"):
        h["X-MC-Report-Written"] = "".join(ch for ch in status["written_at"] if ch.isalnum() or ch in " :-Z")
    return h


def with_live_status(data, runtime=None, served_path=None):
    """Compatibility helper (Phase 14 A06 callers): the page with a DATED status banner inserted. Phase 16: the file
    route no longer uses this (it serves exactly the recorded bytes; the live state is in its headers)."""
    s = live_status(data, runtime=runtime, served_path=served_path)
    if not s["was_current"] or s["current_now"]:
        return data
    why = "; ".join(_e(c) for c in s["codes"]) or "its claim can no longer be established"
    banner = ("<div class='box stale' role='alert'><strong>NO LONGER CURRENT (checked " + _e(s["checked_at"]) +
              ").</strong> This report was written when its result was the project's current verification. At "
              + _e(s["checked_at"]) + ": " + why + ". Its verdicts are a historical record; it is not re-verified "
              "since " + _e(s["checked_at"]) + ".</div>").encode("utf-8")
    i = data.find(b"<main>")
    return data[:i + 6] + banner + data[i + 6:] if i >= 0 else banner + data


def _result_files(project):
    """The JSON files in the project's results/ folder that are not records of others (their paths, by name)."""
    from . import provenance
    rd = os.path.join(os.path.dirname(project), "results")
    try:
        names = os.listdir(rd)
    except OSError:
        return []
    return [os.path.join(rd, n) for n in sorted(names) if n.endswith(".json") and not n.startswith(".")
            and not n.endswith((provenance.SUFFIX, provenance.FILE_SUFFIX))]


def _newest_first(files):
    """By modification time, then name; a file that is gone by now sorts last."""
    def key(p):
        try:
            return os.stat(p).st_mtime, os.path.basename(p)
        except OSError:
            return float("-inf"), os.path.basename(p)
    return sorted(files, key=key, reverse=True)


def _is_project_result(data):
    return data is not None and b'"motioncheck.project_result"' in data[:4096]


def _is_dfma_result(data):
    return data is not None and b'"tool": "mcdfma"' in data[:4096] and b'"command": "check"' in data[:80000]


def _newest_dfma(project, ids):
    """[the newest mcdfma check result in the project's results/ folder], or [] (what a report draws when none is
    named). Other files are looked at once and leave no trace in the snapshot; the ones already in it are not read
    again."""
    return next(([f] for f in _newest_first(_result_files(project)) if ids.consider(f, _is_dfma_result)), [])


def latest_results(project, runtime=None):
    """The project's results/ folder: newest MotionCheck and DFMA result files (by name, then mtime). MotionCheck results
    that this Workbench's own runs wrote (provenance `run`) come first: a copied or edited file is never the default
    current result (phase 13, lane Q D1). Phase 14: `claims` gives each file's ownership claim for this project; only a
    claim with `current` may be presented as the project's verification. Phase 17: one snapshot for the whole
    listing. Two project files in one folder share its results/: `place` tells whose a result is."""
    from . import ownership
    ids = custody.Snapshot()
    mc, dr, claims = [], [], {}
    for f in _newest_first(_result_files(custody.absolute(project))):
        data, _ = ownership.read_snapshot(f, ids)
        if _is_project_result(data):
            mc.append(f)
            claims[f] = ownership.claim(f, project=project, runtime=runtime, snapshot=ids)
        elif _is_dfma_result(data):
            dr.append(f)
        ids.release(f)
    mc.sort(key=lambda f: (0 if claims[f]["current"] else 1 if claims[f]["origin"] == "run" else 2))   # stable sort
    return {"motioncheck": mc, "dfma": dr,
            # `place`: "here", "moved" (the same project, from another place) or None (another project, whose results lie in the same folder: nobody asked for them)
            "claims": {f: {**{k: claims[f][k] for k in ("status", "origin", "current", "credit", "sha256")}, "place": (claims[f].get("project") or {}).get("place")} for f in mc}}
