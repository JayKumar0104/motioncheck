"""Command line: scan, show, proposals, confirm, replay, profiles, html (SPEC sections 6-8).

Exit codes: 0 complete scan; 1 only with --fail-on when such findings exist; 2 usage; 3 input or setup error;
4 internal error (from __main__); 5 partial scan (budget, cancellation, a failed stage).
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
import textwrap

from . import __version__, profiles

EXIT_OK, EXIT_FINDINGS, EXIT_USAGE, EXIT_SETUP, EXIT_PARTIAL = 0, 1, 2, 3, 5


def _p(*a, **k):
    print(*a, **k)


def _quiet_occt_colours():
    """OCCT's own STEP parser prints coloured error lines (ANSI escapes); keep piped output plain."""
    try:
        from OCP.Message import Message
        printers = Message.DefaultMessenger_s().Printers()
        it = printers.cbegin() if hasattr(printers, "cbegin") else iter(printers)
        for pr in (printers if hasattr(printers, "__iter__") else []):
            if hasattr(pr, "SetToColorize"):
                pr.SetToColorize(False)
        del it
    except Exception:  # noqa: BLE001 - cosmetic only
        pass


class _KernelOutput:
    """Collects what OCCT prints on the process's standard output (its STEP parser writes there directly, bypassing
    Python) while a scan runs in the CLI, so that kernel lines are reported by AutoScan, cleaned, on stderr and in
    the JSON instead of being mixed into the summary. CLI only: the Workbench adapter never redirects descriptors."""

    def __init__(self):
        self.lines = []
        self._saved = self._tmp = None

    @staticmethod
    def _flush_c_stdio():
        """OCCT writes through C stdio, fully buffered when stdout is not a terminal: flush it at the swap."""
        try:
            import ctypes
            ctypes.CDLL(None).fflush(None)
        except Exception:  # noqa: BLE001
            pass

    def __enter__(self):
        import tempfile
        try:
            sys.stdout.flush()
            self._flush_c_stdio()
            self._tmp = tempfile.TemporaryFile()
            self._saved = os.dup(1)
            os.dup2(self._tmp.fileno(), 1)
        except (OSError, ValueError, AttributeError):
            self._saved = None
        return self

    def __exit__(self, *exc):
        if self._saved is None:
            return False
        try:
            sys.stdout.flush()
        except (OSError, ValueError):
            pass
        self._flush_c_stdio()
        os.dup2(self._saved, 1)
        os.close(self._saved)
        self._tmp.seek(0)
        text = self._tmp.read().decode("utf-8", "replace")
        self._tmp.close()
        for raw in text.splitlines():
            line = raw.strip().strip("*").strip()
            if line:
                self.lines.append(line)
        return False


def main(argv=None):
    _quiet_occt_colours()
    ap = argparse.ArgumentParser(prog="autoscan", description="MotionCheck AutoScan: automatic mechanical review "
                                 "of a STEP assembly. Findings and proposals, never verdicts.")
    ap.add_argument("--version", action="version", version=f"motioncheck-autoscan {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="scan one or more STEP files (one scene)")
    s.add_argument("files", nargs="+")
    s.add_argument("--profile", default=None, help=f"review profile: {', '.join(profiles.available())} or a .toml "
                   f"(default {profiles.DEFAULT})")
    s.add_argument("--out", help="write the result JSON here")
    s.add_argument("--html", help="write an offline HTML page here")
    s.add_argument("--intent", help="confirmed intent file (acknowledgments, rigid groups)")
    s.add_argument("--budget-s", type=float, default=None, help="stop after this many seconds (result is PARTIAL)")
    s.add_argument("--cancel-file", help="stop when this file appears (result is PARTIAL)")
    s.add_argument("--progress", choices=("text", "jsonl", "none"), default="text", help="progress on stderr")
    s.add_argument("--fail-on", choices=("P1", "P2", "P3"), help="exit 1 when findings at or above this priority exist")
    s.add_argument("--all", action="store_true", help="print every group, P4 included")
    s.add_argument("--max-lines", type=int, default=40)
    s.add_argument("--skip", default="", help="comma-separated stages to skip (they are reported as skipped)")

    sh = sub.add_parser("show", help="filter and print a saved scan")
    sh.add_argument("scan")
    sh.add_argument("--check", help="comma-separated check ids, e.g. C04,C05")
    sh.add_argument("--kind", help="comma-separated kinds: defect, review, info, coverage")
    sh.add_argument("--max-priority", type=int)
    sh.add_argument("--component", help="a solid key, selector or label")
    sh.add_argument("--confidence", help="comma-separated: high, medium, low")
    sh.add_argument("--finding", help="one finding id: print it in full")
    sh.add_argument("--json", action="store_true")
    sh.add_argument("--all", action="store_true")

    pp = sub.add_parser("proposals", help="list a scan's proposed requirements")
    pp.add_argument("scan")
    pp.add_argument("--json", action="store_true")
    pp.add_argument("--id", help="print one proposal with its TOML")

    c = sub.add_parser("confirm", help="make chosen proposals authoritative (writes a MotionCheck project)")
    c.add_argument("scan")
    c.add_argument("--accept", required=True, help="comma-separated proposal ids (no wildcard)")
    c.add_argument("--project", help="MotionCheck project file to create or extend (created by autoscan only)")
    c.add_argument("--intent", help="intent file for acknowledgments and rigid groups")
    c.add_argument("--reason", required=True)
    c.add_argument("--by")
    c.add_argument("--set", action="append", default=[], help="override a field: P-ID.field=value")
    c.add_argument("--input", action="append", default=[], metavar="SLOT=FILE",
                   help="name this copy of the scanned file in the project (it must hold the same bytes)")
    c.add_argument("--place", help="the folder that the project is meant for, when a draft of it is written elsewhere")

    r = sub.add_parser("replay", help="re-measure the witnesses of a saved scan from the STEP files")
    r.add_argument("scan")
    r.add_argument("--finding", help="only this finding id")

    pr = sub.add_parser("profiles", help="list or show review profiles")
    pr.add_argument("--show")

    h = sub.add_parser("html", help="render a saved scan as an offline HTML page")
    h.add_argument("scan")
    h.add_argument("--out", required=True)

    df = sub.add_parser("diff", help="compare two scans (for example two revisions): new, resolved, persisting")
    df.add_argument("before")
    df.add_argument("after")
    df.add_argument("--json", action="store_true")

    a = ap.parse_args(argv)
    return {"scan": cmd_scan, "show": cmd_show, "proposals": cmd_proposals, "confirm": cmd_confirm,
            "replay": cmd_replay, "profiles": cmd_profiles, "html": cmd_html, "diff": cmd_diff}[a.cmd](a)


# ------------------------------------------------------------------------------------------------ scan

def cmd_scan(a):
    from . import engine
    for f in a.files:
        if not os.path.isfile(os.path.expanduser(f)):
            print(f"autoscan: input error: no such file: {f}", file=sys.stderr)
            return EXIT_SETUP
        with open(os.path.expanduser(f), "rb") as fh:
            head = fh.read(64).lstrip()
        if not head.startswith(b"ISO-10303-21"):
            print(f"autoscan: input error: {f} is not a STEP (ISO 10303-21) text file"
                  + (" (it is empty)" if not head else ""), file=sys.stderr)
            if a.out:
                from . import engine
                _write_json(a.out, {"schema": engine.SCHEMA, "run": {"status": "setup_error", "complete": False,
                                                                     "error": f"not a STEP file: {f}"},
                                    "findings": [], "proposals": []})
            return EXIT_SETUP
    try:
        prof = profiles.load(a.profile)
    except profiles.ProfileError as e:
        print(f"autoscan: {e}", file=sys.stderr)
        return EXIT_USAGE
    kernel = _KernelOutput()
    try:
        from .progress import Control
        ctl = Control(budget_s=a.budget_s, cancel_file=a.cancel_file)
        ctl.install_signal_handlers()
        with kernel:
            res = engine.scan(a.files, profile=prof, intent_path=a.intent, progress_mode=a.progress,
                              skip_stages=tuple(x for x in a.skip.split(",") if x), control=ctl)
    except SystemExit as e:              # the checker's SetupError (unreadable or empty STEP)
        msg = getattr(e, "message", str(e))
        truncated = []
        for f in a.files:
            try:
                with open(os.path.expanduser(f), "rb") as fh:
                    fh.seek(max(0, os.path.getsize(os.path.expanduser(f)) - 256))
                    tail = fh.read()
                if b"END-ISO-10303-21" not in tail:
                    truncated.append(f)
            except OSError:
                pass
        if truncated:
            msg = (f"{', '.join(truncated)} is truncated: it has no END-ISO-10303-21 terminator, and the STEP reader "
                   "read no shape from it")
        print(f"autoscan: input error: {msg}", file=sys.stderr)
        for line in kernel.lines[:5]:
            print(f"  STEP reader: {line}", file=sys.stderr)
        if truncated:
            print("  next step: export the file again (the copy or download was cut short)", file=sys.stderr)
        elif getattr(e, "next_step", None):
            print(f"  next step: {e.next_step}", file=sys.stderr)
        if a.out:
            _write_json(a.out, {"schema": engine.SCHEMA, "run": {"status": "setup_error", "complete": False,
                                                                 "error": msg, "kernel_messages": kernel.lines},
                                "findings": [], "proposals": []})
        return EXIT_SETUP
    except (ValueError, OSError) as e:
        print(f"autoscan: {e}", file=sys.stderr)
        return EXIT_SETUP
    if kernel.lines:
        res["run"]["kernel_messages"] = kernel.lines
        print(f"autoscan: the STEP reader reported {len(kernel.lines)} message(s) (run.kernel_messages in the JSON)",
              file=sys.stderr)
    if a.out:
        _write_json(a.out, res)
    if a.html:
        from .report_html import render
        with open(a.html, "w") as fh:
            fh.write(render(res))
    print_summary(res, all_groups=a.all, max_lines=a.max_lines, out=a.out)
    if not res["run"]["complete"]:
        return EXIT_PARTIAL
    if a.fail_on:
        lim = int(a.fail_on[1])
        if any(f["priority"] <= lim for f in res["findings"]):
            return EXIT_FINDINGS
    return EXIT_OK


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(obj, fh, indent=1, sort_keys=False, allow_nan=False)
    os.replace(tmp, path)


def status_line(res):
    run, cov = res["run"], res["coverage"]
    names = ", ".join(os.path.basename(i["path"]) for i in res["inputs"])
    cnt = res["inventory"]["counts"]
    if run["complete"]:
        head = f"COMPLETE scan of {names}"
    else:
        head = (f"PARTIAL SCAN of {names} ({run.get('stopped_because') or 'a stage did not finish'}): "
                f"{cov['evaluated_fraction']:.0%} of {cov['planned_units']} planned units evaluated; "
                "the findings below are INCOMPLETE")
    return (f"{head} - {cnt['solids']} solids, {cnt['components']} components, {cnt['faces']} faces, "
            f"{run['seconds']:.1f} s")


def print_summary(res, *, all_groups=False, max_lines=40, out=None, stream=None):
    w = stream or sys.stdout
    P = res["profile"]
    pv = P["values"]
    print(f"MotionCheck AutoScan {res['tool']['version']}: {status_line(res)}", file=w)
    print(f"Profile: {P['name']}{' (default)' if P['name'] == profiles.DEFAULT else ''}. Screening values, not "
          f"requirements: clearance {pv['static_clearance_mm']:g} mm, near band {pv['near_band_mm']:g} mm, "
          f"alignment {pv['alignment_tol_mm']:g} mm, tool margin {pv['tool_margin_mm']:g} mm.", file=w)
    cov = res["coverage"]
    incomplete = [s for s in cov["stages"] if s["status"] != "done"]
    print(f"Coverage: {cov['evaluated_units']}/{cov['planned_units']} planned units evaluated, "
          f"{cov['unresolved_units']} unresolved, {cov['skipped_units']} not evaluated"
          + (f"; stages not done: {', '.join(s['stage'] + ' ' + s['status'] for s in incomplete)}" if incomplete
             else ""), file=w)
    sm = res["summary"]
    bp = sm["by_priority"]
    print(f"Findings: {sm['findings']} in {sm['groups']} groups (P1 {bp['P1']}, P2 {bp['P2']}, P3 {bp['P3']}, "
          f"P4 {bp['P4']}); {sm['needs_user_input']} need your input. A scan never issues PASS.", file=w)
    shown = 0
    for g in res["groups"]:
        if g["priority"] >= 4 and not all_groups:
            continue
        if shown >= max_lines and not all_groups:
            rest = sum(1 for x in res["groups"] if x["priority"] < 4) - shown
            print(f"  ... {rest} more groups (use --all or `autoscan show`)", file=w)
            break
        rep = next(f for f in res["findings"] if f["id"] == g["representative"])
        mv = rep["measured"][0] if rep["measured"] else None
        val = f"  [{mv['name']} {mv['value']:.4g} {mv['unit']}]" if mv and isinstance(mv["value"], (int, float)) else ""
        ack = "  (acknowledged)" if rep.get("acknowledged") and not rep["acknowledged"].get("stale") else ""
        print(f"  P{g['priority']} {g['check']} {g['classification']:<26} {g['title']}{val}{ack}  {rep['id']}", file=w)
        shown += 1
    n4 = sum(1 for g in res["groups"] if g["priority"] == 4)
    if n4 and not all_groups:
        print(f"  ({n4} P4 information groups: classified intended conditions; `--all` lists them)", file=w)
    props = res.get("proposals", [])
    if props:
        kinds = {}
        for p in props:
            kinds[p["kind"]] = kinds.get(p["kind"], 0) + 1
        print(f"Proposals: {len(props)} ({', '.join(f'{v} {k}' for k, v in sorted(kinds.items()))}); none is "
              "authoritative until confirmed with `autoscan confirm --accept ID`.", file=w)
    if out:
        print(f"Result: {out}", file=w)


# ------------------------------------------------------------------------------------------------ show etc.

def _load(path):
    with open(path) as fh:
        return json.load(fh)


def cmd_show(a):
    from .findings import select
    res = _load(a.scan)
    if a.finding:
        f = next((x for x in res["findings"] if x["id"] == a.finding), None)
        if f is None:
            print(f"autoscan: no finding {a.finding}", file=sys.stderr)
            return EXIT_USAGE
        print(json.dumps(f, indent=1) if a.json else _finding_text(f))
        return EXIT_OK
    sel = select(res, checks=a.check.split(",") if a.check else None, kinds=a.kind.split(",") if a.kind else None,
                 max_priority=a.max_priority, component=a.component,
                 confidence=a.confidence.split(",") if a.confidence else None)
    if a.json:
        print(json.dumps(sel, indent=1))
        return EXIT_OK
    print(status_line(res))
    for f in sel:
        if f["priority"] >= 4 and not a.all and not a.max_priority:
            continue
        print(f"P{f['priority']} {f['check']} {f['classification']:<26} {f['title']}  {f['id']}")
    return EXIT_OK


def _finding_text(f):
    lines = [f"{f['id']}  P{f['priority']} {f['kind']}  {f['check']} {f['check_name']} / {f['classification']}",
             f"  {f['title']}", ""]
    lines += textwrap.wrap(f["explanation"], 110, initial_indent="  ", subsequent_indent="  ")
    lines.append(f"  evidence: {f['evidence']}; confidence: {f['confidence']}")
    lines.append("  components: " + ", ".join(f"{c['key']} ({c.get('role')})" for c in f["components"]))
    if f["faces"]:
        lines.append("  faces: " + ", ".join(f"{x['solid']}#{x['face_index']} {x['surface']}" for x in f["faces"]))
    if f["location_mm"]:
        lines.append("  location: (" + ", ".join(f"{v:.4f}" for v in f["location_mm"]) + ") mm")
    for m in f["measured"]:
        v = m["value"]
        lines.append(f"  measured: {m['name']} = {v:.6g} {m['unit']}" if isinstance(v, (int, float))
                     else f"  measured: {m['name']} = {v} {m['unit']}")
    for t in f["thresholds"]:
        lines.append(f"  threshold: {t['name']} = {t['value']} (profile {t['profile']}: {t['basis']})")
    for s in f["assumptions"]:
        lines.append(f"  assumption: {s}")
    lines += textwrap.wrap("action: " + f["action"], 110, initial_indent="  ", subsequent_indent="    ")
    if f["needs_user_input"]:
        lines.append(f"  needs your input: {f['user_input']}")
    if f["witness"]:
        lines.append("  witness: " + json.dumps(f["witness"])[:400])
    if f["related"]:
        lines.append("  related: " + ", ".join(f["related"]))
    if f["proposals"]:
        lines.append("  proposals: " + ", ".join(f["proposals"]))
    return "\n".join(lines)


def cmd_proposals(a):
    res = _load(a.scan)
    props = res.get("proposals", [])
    if a.json:
        print(json.dumps(props, indent=1))
        return EXIT_OK
    if a.id:
        p = next((x for x in props if x["id"] == a.id), None)
        if p is None:
            print(f"autoscan: no proposal {a.id}", file=sys.stderr)
            return EXIT_USAGE
        print(f"{p['id']} {p['kind']} ({p['status']}): {p['title']}")
        print(textwrap.fill(p["rationale"], 110, initial_indent="  ", subsequent_indent="  "))
        print("  inferred: " + "; ".join(p["inferred"]))
        for k, v in p.get("fields", {}).items():
            print(f"  field {k} = {v['value']} {v['unit']} (source {v['source']}{', confirm' if v['confirm_required'] else ''})")
        print("  validation: " + json.dumps(p.get("validation")))
        print("  from findings: " + ", ".join(p["from_findings"]))
        print("\n" + (p.get("toml") or "(no TOML)"))
        return EXIT_OK
    if not res["run"]["complete"]:
        print("NOTE: this scan is PARTIAL; proposals may be incomplete and cannot be confirmed.")
    for p in props:
        v = p.get("validation", {}).get("validated")
        vt = {True: "validated", False: "INVALID", None: "intent"}[v]
        print(f"{p['id']}  {p['kind']:<13} {vt:<9} {p['title']}")
    return EXIT_OK


def cmd_confirm(a):
    from .proposals import ConfirmError, confirm
    res = _load(a.scan)
    inputs = {}
    for x in a.input:
        slot, eq, path = x.partition("=")
        if not (eq and path and slot.isdecimal()):
            print(f"autoscan confirm: --input {x!r}: use SLOT=FILE", file=sys.stderr)
            return EXIT_USAGE
        inputs[int(slot)] = os.path.expanduser(path)
    try:
        written = confirm(res, a.scan, [x.strip() for x in a.accept.split(",") if x.strip()], project=a.project,
                          intent=a.intent, reason=a.reason, by=a.by, sets=a.set, inputs=inputs, place=a.place)
    except ConfirmError as e:
        print(f"autoscan confirm: {e}", file=sys.stderr)
        return EXIT_USAGE
    for w in written:
        print(f"wrote {w}")
    if a.project and any(w == os.path.abspath(a.project) for w in written):
        print(f"next: bin/motioncheck project check {shlex.quote(os.path.abspath(a.project))}   (verdicts come only from the checker)")
    return EXIT_OK


def cmd_replay(a):
    from .replay import replay
    res = _load(a.scan)
    rep = replay(res, only=a.finding)
    for r in rep["results"]:
        print(f"{r['status']:<12} {r['finding']}  {r.get('detail', '')}")
    print(f"replay: {rep['agree']} agree, {rep['disagree']} disagree, {rep['not_replayable']} not replayable")
    if rep.get("error"):
        print(f"replay: {rep['error']}", file=sys.stderr)
        return EXIT_SETUP
    return 1 if rep["disagree"] else (EXIT_OK if not rep["not_replayable"] or a.finding is None else 3)


def cmd_profiles(a):
    if a.show:
        p = profiles.load(a.show)
        print(json.dumps(p.to_json(), indent=1))
        return EXIT_OK
    for n in profiles.available():
        p = profiles.load(n)
        print(f"{n:<22} {p.title}: clearance {p['static_clearance_mm']:g} mm, near band {p['near_band_mm']:g} mm"
              f"{'  (default)' if n == profiles.DEFAULT else ''}")
    return EXIT_OK


def cmd_html(a):
    from .report_html import render
    res = _load(a.scan)
    with open(a.out, "w") as fh:
        fh.write(render(res))
    print(f"wrote {a.out}")
    return EXIT_OK


def diff(before, after):
    """Findings by stable id: new in `after`, resolved (gone from `after`), persisting (with value changes). A
    finding id includes its component keys, so a renamed part reads as resolved plus new. Never a verified fix:
    findings are not verdicts; a repair is verified only by the checker on a confirmed requirement."""
    b = {f["id"]: f for f in before["findings"]}
    a = {f["id"]: f for f in after["findings"]}
    out = {"new": [], "resolved": [], "persisting": [],
           "note": "a resolved finding is not a verified fix: confirm a requirement and let the checker verify it",
           "comparable": before.get("profile", {}).get("sha256") == after.get("profile", {}).get("sha256"),
           "before_complete": before["run"]["complete"], "after_complete": after["run"]["complete"]}
    for k in sorted(set(a) - set(b)):
        out["new"].append({"id": k, "priority": a[k]["priority"], "title": a[k]["title"]})
    for k in sorted(set(b) - set(a)):
        out["resolved"].append({"id": k, "priority": b[k]["priority"], "title": b[k]["title"]})
    for k in sorted(set(a) & set(b)):
        va = a[k]["measured"][0]["value"] if a[k]["measured"] else None
        vb = b[k]["measured"][0]["value"] if b[k]["measured"] else None
        out["persisting"].append({"id": k, "priority": a[k]["priority"], "title": a[k]["title"], "before": vb,
                                  "after": va})
    return out


def cmd_diff(a):
    d = diff(_load(a.before), _load(a.after))
    if a.json:
        print(json.dumps(d, indent=1))
        return EXIT_OK
    if not d["comparable"]:
        print("NOTE: the two scans used different profiles; differences may come from the thresholds")
    if not (d["before_complete"] and d["after_complete"]):
        print("NOTE: at least one scan is PARTIAL: 'resolved' may only mean 'not evaluated'")
    for k in ("new", "resolved", "persisting"):
        print(f"{k}: {len(d[k])}")
        for x in d[k]:
            if x["priority"] <= 3:
                extra = f"  ({x['before']} -> {x['after']})" if k == "persisting" else ""
                print(f"  P{x['priority']} {x['title']}  {x['id']}{extra}")
    print(d["note"])
    return EXIT_OK
