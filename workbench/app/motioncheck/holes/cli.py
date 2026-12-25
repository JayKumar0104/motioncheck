"""motioncheck holes: PCB mounting-hole alignment check on a STEP assembly
(prototyped in lanes/pcbfit as holecheck; definition in lanes/pcbfit/SPEC.md).

  motioncheck holes check RULE.toml [--out RESULT.json] [--quiet]
  motioncheck holes list ASSEMBLY.step [more.step ...] [--parts SEL ...] [--board]
  motioncheck holes init ASSEMBLY.step [more.step ...] [--board SEL] [--mating SEL ...] [--screw D] --out RULE.toml
  motioncheck holes report RESULT.json --out REPORT.html

Exit codes: 0 PASS, 1 FAIL, 3 INCONCLUSIVE (also a rule that cannot be checked; JSON is still
written with --out), 2 command-line misuse.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

from .. import words


def _brief(res):
    """Verdict, headline, and for a failure where to look and what to change (for scripts and demos)."""
    sm = res.get("summary") or {}
    if not isinstance(sm, dict):
        sm = {"headline": str(sm)}
    name = res["rule"].get("name") or res["rule"].get("file") or res["rule"].get("path")
    out = [f"{name}: {res['verdict']}", f"  {sm.get('headline', '')}"]
    if res["verdict"] != "PASS":
        if (sm.get("inspect") or {}).get("how"):
            out.append(f"  where: {sm['inspect']['how']}")
        if sm.get("dimension"):
            out.append(f"  change: {sm['dimension']['text']}")
        elif sm.get("next_steps"):
            out.append(f"  next: {sm['next_steps'][0]}")
    return "\n".join(out)


def _fmt(res):
    from .advice import mm
    name = res["rule"].get("name") or res["rule"].get("file") or res["rule"].get("path")
    sm = res.get("summary") or {}
    if not isinstance(sm, dict):
        sm = {"lines": [f"{res['verdict']}: {sm}"]}
    out = [f"{name}: {res['verdict']}" + (f"  {res['reasons']}" if res.get("reasons") else "")]
    out += ["  " + ln for ln in sm.get("lines", []) if ln not in set(sm.get("hole_lines", []))]
    ins = sm.get("inspect")
    if ins and ins.get("how"):
        out.append(f"  where: {ins['how']}")
    if sm.get("dimension"):
        out.append(f"  change: {sm['dimension']['text']}")
    for st in sm.get("next_steps", []):
        if not (sm.get("dimension") and st == sm["dimension"]["text"]):
            out.append(f"  next: {st}")
    holes = res.get("holes", [])
    if holes:
        out.append("  hole        status        offset (in-plane d1, d2)        clearance  angle    seat gap  fit")
    for h in holes:
        o = h.get("offset_in_plane")
        if o:
            v = o["vector_mm"]
            s = h["seating"]
            g = "-" if s.get("gap_mm") is None else mm(s["gap_mm"])
            out.append(f"  {h['name']:<11} {h['status']:<13} {mm(h['offset_mm']):>6} ({o['axes'][0]} {v[0]:+.3f}, "
                       f"{o['axes'][1]} {v[1]:+.3f})  {mm(h['clearance_mm']):>8}  {h['angle_deg']:.3f}  {g:>8}  "
                       f"{h['partner']['fit']}  seat {h.get('center_seat_xyz')}")
        else:
            out.append(f"  {h['name']:<11} {h['status']:<13} {h['shape']}  {h.get('reasons')}")
    ign = res.get("ignored_openings") or []
    if ign:
        by = {}
        for o in ign:
            by[(o["shape"], o["size_mm"])] = by.get((o["shape"], o["size_mm"]), 0) + 1
        out.append("  ignored openings (outside hole_diameter_range): "
                   + ", ".join(f"{k} x {sh} {sz} mm" for (sh, sz), k in sorted(by.items(), key=lambda x: -x[0][1])))
    out.append(f"  {res.get('seconds', 0)} s")
    return "\n".join(out)


def _holes(a):
    from motioncheck.step_loader import load_steps

    from . import geometry as G
    asm = load_steps(a.step if len(a.step) > 1 else a.step[0])
    print(f"{asm.source}  placement check ok={asm.load_check.get('ok')}")
    leaves = asm.select(a.parts, what="part") if a.parts else asm.leaves
    for lf in leaves:
        feats = G.cylinder_features(lf.shape, lf.path)
        print(f"{lf.path}: {sum(f['full'] for f in feats)} full / {sum(not f['full'] for f in feats)} partial cylinder feature(s)")
        for f in sorted(feats, key=lambda f: (not f["full"], f["r"])):
            p0, p1 = f["end_pts"]
            kind = "hole" if f["internal"] else "boss/pin"
            span = "" if f["full"] else f"  partial {math.degrees(f['uspan']):.0f}deg"
            print(f"   {kind:<8} d={2 * f['r']:.4f}  axis {[round(float(x), 4) for x in f['dir']]}"
                  f"  from {[round(float(x), 3) for x in p0]} to {[round(float(x), 3) for x in p1]}{span}")
        if a.board:
            try:
                n, ops = G.board_openings(lf.shape)
            except Exception as e:
                print(f"   (not plate-like: {e})")
                continue
            print(f"   board normal {[round(float(x), 4) for x in n]}; {len(ops)} opening(s)")
            for op in sorted(ops, key=lambda o: o["size"]):
                print(f"   opening {op['shape']:<9} size {op['size']:.4f}  at {[round(float(x), 3) for x in op['center']]}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="motioncheck holes", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="check one rule file")
    c.add_argument("rule")
    c.add_argument("--out", help="write the JSON result here")
    c.add_argument("--quiet", action="store_true")
    c.add_argument("--brief", action="store_true", help="print only the verdict, headline, where and change")
    h = sub.add_parser("list", aliases=["holes"], help="list cylindrical features (and board openings) per solid")
    h.add_argument("step", nargs="+")
    h.add_argument("--parts", nargs="*", help="selectors; default all solids")
    h.add_argument("--board", action="store_true", help="also list board openings (inner wires)")
    sub.add_parser("init", help="guided setup: draft a holes rule from STEP files (see `holes init --help`)")
    sub.add_parser("report", help="render a holes result JSON as one offline HTML page")
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["init"]:
        from .init import main as init_main
        return init_main(argv[1:])
    if argv[:1] == ["report"]:
        from .report import main as report_main
        return report_main(argv[1:])
    a = ap.parse_args(argv)

    if a.cmd in ("list", "holes"):
        return _holes(a)

    from .check import run_rule
    from .rules import RuleError, load_rule
    try:
        rule = load_rule(a.rule)
    except RuleError as e:
        # motioncheck contract: a rule that cannot be checked is INCONCLUSIVE (exit 3) with JSON
        res = {"tool": {"name": "motioncheck holes"}, "rule": {"file": os.path.abspath(a.rule)},
               "verdict": "INCONCLUSIVE", "reasons": [{"code": "setup_error", "message": str(e)}], "holes": [],
               "summary": {"headline": f"INCONCLUSIVE: the rule cannot be checked as written: {e}",
                           "lines": [f"INCONCLUSIVE: the rule cannot be checked as written: {e}"],
                           "inspect": None, "dimension": None,
                           "next_steps": ["fix the rule file (schema: lanes/pcbfit/SPEC.md section 7), or draft "
                                          "one with `motioncheck holes init`"]}}
        if a.out:
            os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
            with open(a.out, "w") as fh:
                json.dump(words.texts(res), fh, indent=1)
        print(f"INCONCLUSIVE: {e}")
        return 3
    log = (lambda *_: None) if (a.quiet or a.brief) else (lambda m: print(m, file=sys.stderr))
    res = run_rule(rule, progress=log)
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w") as fh:
            json.dump(words.texts(res), fh, indent=1)
    print(_brief(res) if a.brief else _fmt(res))
    return {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 3}[res["verdict"]]
