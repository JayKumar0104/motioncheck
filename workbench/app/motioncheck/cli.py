"""motioncheck CLI.

In the lines below `motioncheck` stands for this program as you start it: bin/motioncheck in the folder `app` of the Workbench. Files are named from the folder you are in.

  motioncheck project check PROJECT.toml [--input ROLE=FILE] [--out R.json] [--baseline OLD.json] [--brief]
                                                          every requirement of a saved project, with tolerances
  motioncheck project pin PROJECT.toml                    record part identities, so re-exports are checked
  motioncheck project parts PROJECT.toml [--input ROLE=FILE]   how each part alias resolves in these exports
  motioncheck compare OLD.json NEW.json [--out C.json] [--html C.html]   new/resolved failures, reduced margins
  motioncheck project rebind PROJECT.toml ALIAS --to SELECTOR --reason TEXT [--confirm]
                                                          reviewed rebinding of a part alias (recorded in the lock)
  motioncheck replay RESULT.json [--witness ID]          recompute witness poses from the exported geometry
  motioncheck pair --design-revision ID --mechanical R.json --electrical CIRCUITIQUE.json [--out P.json]
                                                          pair with a Circuitique result; verdicts stay separate
  motioncheck reexport TEST.toml [--out R.json]            genuine re-export acceptance test (exporter, units,
                                                          placements, part identity, repeatable results)
  motioncheck doctor A.step [B.step ...]                  check exports: units, solids, names, shared frame
  motioncheck parts A.step [B.step ...] [--filter TEXT]   list solids and copyable selectors
  motioncheck init --usb ENCLOSURE.step PLUG.step --floor MM --out RULE.toml   guided USB-mating rule
  motioncheck init ENCLOSURE.step BOOT.step --floor MM --out RULE.toml         general (boot on the face)
  motioncheck check RULE.toml [--out RESULT.json] [--brief] [--quiet] [--uniform-step MM]
  motioncheck report RESULT.json --out REPORT.html          one offline HTML page per result (also
                                                          project results and comparisons)
  motioncheck holes init A.step --out HOLES.toml            guided PCB-mounting rule
  motioncheck holes check HOLES.toml [--out RESULT.json] [--brief]   PCB mounting-hole alignment
  motioncheck holes report RESULT.json --out REPORT.html   offline HTML table of the holes
  motioncheck holes list A.step [--board]                   list cylindrical features per solid

PASS is a proof between flat faces and straight edges. Of a check with curved parts it is measured, not proven: the output and the field
`not_proven` of the result say so, and the exit code is 3. Run that check in the Workbench, or use motioncheck-core.

Exit codes: 0 PASS, 1 FAIL, 3 INCONCLUSIVE or a PASS that is not proven (including rules or inputs that cannot be checked as
written; JSON is still written with --out), 2 command-line misuse, 4 internal error (an unhandled exception: no
verdict, no result written; phase12/SPEC.md 8).
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import enough, overlaps, words

EXIT = {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 3}


def _summary(res, names):
    """The lines of the summary, and before them what is not proven of it (words.py)."""
    s = res.get("summary") or {}
    out = words.lines(s.get("lines", [s.get("headline", res["verdict"])]), names)
    return ["  " + ln for ln in ([words.note(names)] if names else []) + out]


def _fmt_brief(res):
    """Verdict, blocking or limiting part, where to look, what to change, next step."""
    s = res.get("summary") or {}
    out = [f"{res['rule'].get('name') or res['rule'].get('file')}"]
    out += [ln for ln in _summary(res, words.doubtful(res)) if not ln.startswith("  stroke checked")]
    ins = s.get("inspect")
    if ins and ins.get("how"):
        out.append(f"  where: {ins['how']}")
    for step in s.get("next_steps", [])[:2]:
        out.append(f"  next: {step}")
    return enough.told("\n".join(out), res)


def _fmt(res):
    s, names = res.get("summary") or {}, words.doubtful(res)
    out = [f"{res['rule'].get('name') or res['rule'].get('file')}"]
    out += _summary(res, names)
    ins = s.get("inspect")
    if ins and ins.get("how"):
        out.append(f"  where: {ins['how']}")
    for step in s.get("next_steps", []):
        out.append(f"  next: {step}")
    sel = res.get("selection")
    if sel:
        mv = ", ".join(f"{m['selector']} (file {m['slot']})" for m in sel["moving"])
        if sel.get("receptacle") is not None:
            rc = ", ".join(f"{m['selector']} (file {m['slot']})" for m in sel["receptacle"])
            out.append(f"  parts: plug {mv}; receptacle {rc}; {sel['obstacles']} obstacle solid(s), "
                       f"{sel['excluded']} excluded")
        else:
            stops = ", ".join(f"{m['selector']} (file {m['slot']})" for m in sel["stops"]) or "none declared"
            out.append(f"  parts: moving {mv}; stop {stops}; {sel['obstacles']} obstacle solid(s), "
                       f"{sel['excluded']} excluded")
    for p in res.get("pairs", []):
        if "pruned" in p:
            continue
        tag = (" [mating]" if p["allowed_contact"] == "usb_mating" else
               " [declared stop]" if p["allowed_contact"] else "")
        mine = words.doubtful(res, {"pairs": [p]})
        out.append(f"  - {p['moving']} vs {p['obstacle']}{tag}: {p['status']}: {words.lines([p['reason']], mine)[0]}")
        s0 = (res.get("stroke") or {}).get("start_travel_mm", 0.0)
        w = p.get("end_of_travel_window")
        if w:
            out.append(f"      end-of-travel window: stroke {w['window_mm'][0] - s0:.4f}..{w['window_mm'][1] - s0:.4f} mm, "
                       f"min {w['min_distance_mm']:.4f} mm at stroke {w['at_travel_mm'] - s0:.4f}")
        for c in p.get("contact_intervals", []):
            vol = f", sampled volume up to {c['overlap_max']:.4f} mm^3" if c.get("overlap_max") else ""
            out.append(f"      {c['kind']}: stroke {c['stroke_from_mm']:.4f}..{c['stroke_to_mm']:.4f} mm "
                       "(starts between {:.4f} and {:.4f})".format(*overlaps.outward(c['bracket_from'][0] - s0, c['bracket_from'][1] - s0, digits=4, way=(0, (res.get("stroke") or {}).get("length_mm")))) + vol)
    cv = res.get("coverage", {})
    if res.get("pairs"):
        out.append(f"  coverage: {cv['poses_evaluated']} poses over {cv['pairs_evaluated']} pair(s); "
                   f"{cv['pairs_pruned']} pair(s) pruned (>= {cv.get('pruned_pairs_lower_bound_mm')} mm); "
                   f"{cv.get('unproven_intervals', 0)} unproven interval(s) in pairs that did not fail; "
                   f"delta {cv.get('declared_delta_mm')} mm")
    out.append(f"  {res.get('seconds', 0)} s")
    return enough.told("\n".join(out), res)


def _write(path, res):
    if not path:
        return
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as fh:
        json.dump(words.texts(res), fh, indent=1)


def cmd_parts(a):
    from .errors import SetupError
    from .step_loader import bbox_tuple, load_steps
    try:
        asm = load_steps(a.step if len(a.step) > 1 else a.step[0])
    except SetupError as e:
        print(f"error: {e.message}", file=sys.stderr)
        return 3
    files = asm.files or [(1, asm.source, asm.sha256)]
    checks = asm.load_check.get("files") or [{"file": asm.source, **asm.load_check}]
    for (slot, f, sha), chk in zip(files, checks) if not getattr(a, "json", False) else ():
        status = "ok" if chk.get("ok") else "MISMATCH"
        print(f"[{slot}] {f}\n    sha256 {sha[:16]}  placement check {status} "
              f"({chk.get('named_leaves')} named solids, {chk.get('solids_in_step')} in file)")
    if getattr(a, "json", False):
        rows = [{"selector": asm.selector_for(lf.slot, lf.node_path), "slot": lf.slot, "file": lf.file or asm.source,
                 "path": lf.path, "label": lf.label, "bbox_mm": list(bbox_tuple(lf.shape))} for lf in asm.leaves]
        print(json.dumps({"files": [{"slot": sl, "file": f, "sha256": sha} for sl, f, sha in files],
                          "placement_checks": checks, "solids": rows}, indent=1))
        return 0
    label_count = {}
    for lf in asm.leaves:
        label_count[lf.label] = label_count.get(lf.label, 0) + 1
    shown = 0
    print("\n  selector  (file)  bbox in assembly frame, mm [xmin ymin zmin  xmax ymax zmax]")
    for lf in asm.leaves:
        sel = asm.selector_for(lf.slot, lf.node_path)
        if a.filter and a.filter.lower() not in (lf.path + " " + lf.label).lower():
            continue
        b = bbox_tuple(lf.shape)
        dup = f"   <- name '{lf.label}' is shared by {label_count[lf.label]} solids" if label_count[lf.label] > 1 else ""
        print(f"  {sel}  ({lf.slot})  [{b[0]:.2f} {b[1]:.2f} {b[2]:.2f}  {b[3]:.2f} {b[4]:.2f} {b[5]:.2f}]{dup}")
        shown += 1
    print(f"\n{shown} of {len(asm.leaves)} solid(s) shown. Copy a selector into the rule exactly as printed. "
          "Indices like [2] follow the export order and can change after a re-export; '@N:' picks input file N "
          "when two files share a path.")
    if a.filter and shown == 0:
        print(f"nothing matches '{a.filter}'. If the part (e.g. the plug boot) is not in these files, export it "
              "as its own STEP in the same CAD frame and list both files.")
    return 0


def cmd_check(a):
    from .check import run_rule, setup_result
    from .errors import SetupError
    from .rules import load_rule
    try:
        rule = load_rule(a.rule)
    except SetupError as e:
        res = setup_result(os.path.abspath(a.rule), e)
        _write(a.out, res)
        print(_fmt_brief(res) if a.brief else _fmt(res))
        return EXIT["INCONCLUSIVE"]
    log = (lambda *_: None) if (a.quiet or a.brief) else (lambda m: print(m, file=sys.stderr))
    res = words.record(run_rule(rule, uniform_step=a.uniform_step, progress=words.progress(log)))
    _write(a.out, res)
    print(_fmt_brief(res) if a.brief else _fmt(res))
    return words.code(EXIT[res["verdict"]])


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] in (["--version"], ["-V"]):                # phase7/SPEC.md 3.5
        from . import __version__
        import OCP
        k = f"OCP {OCP.__version__}" if hasattr(OCP, "__version__") else "OCP"
        print(f"motioncheck {__version__} ({k}, Python {sys.version.split()[0]})")
        return 0
    if argv[:1] == ["holes"]:
        from .holes.cli import main as holes_main
        return holes_main(argv[1:])
    if argv[:1] == ["init"]:
        from .init import main as init_main
        return init_main(argv[1:])
    if argv[:1] == ["report"]:
        from .report import main as report_main
        return report_main(argv[1:])
    if argv[:1] == ["project"]:
        from .project import main as project_main
        return words.code(project_main(argv[1:]))
    if argv[:1] == ["reexport"]:
        from .reexport import main as reexport_main      # phase4/SPEC.md section 1
        return reexport_main(argv[1:])
    if argv[:1] == ["replay"]:
        from .replay import main as replay_main          # phase5/SPEC.md 4.2 (reporting lane)
        rc = replay_main(argv[1:])                       # (0: every witness measures the same again. That is no verdict, and proves nothing more)
        for line in words.of_files(argv[1:]):
            print(line)
        return rc
    if argv[:1] == ["pair"]:
        from .pair import main as pair_main              # phase5/SPEC.md 4.4 (reporting lane)
        return pair_main(argv[1:])
    if argv[:1] == ["compare"]:
        from .compare import main as compare_main
        return compare_main(argv[1:])
    if argv[:1] == ["doctor"]:
        from .doctor import main as doctor_main
        return doctor_main(argv[1:])
    ap = argparse.ArgumentParser(prog="motioncheck", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="check one rule file")
    c.add_argument("rule")
    c.add_argument("--out", help="write the JSON result here (also for setup errors)")
    c.add_argument("--uniform-step", type=float, help="fixed-step sampling only (for comparison)")
    c.add_argument("--quiet", action="store_true")
    c.add_argument("--brief", action="store_true", help="print only the verdict, where to look and what to change")
    p = sub.add_parser("parts", help="list the solids in one or more STEP files, with copyable selectors")
    p.add_argument("step", nargs="+")
    p.add_argument("--filter", help="show only solids whose path or name contains this text")
    p.add_argument("--json", action="store_true", help="machine-readable list (selectors, slots, boxes)")
    sub.add_parser("init", help="guided setup: suggest mover, stop, axis and stroke; write a commented rule")
    sub.add_parser("report", help="render a result JSON as one offline HTML page")
    sub.add_parser("doctor", help="check STEP exports before a check: units, solids, names, selectors, shared frame")
    sub.add_parser("project", help="saved project: every requirement, tolerances, re-export checks (see --help there)")
    sub.add_parser("compare", help="compare two project results: new and resolved failures, reduced margins")
    sub.add_parser("reexport", help="re-export acceptance test for genuine CAD exports (see --help there)")
    sub.add_parser("replay", help="recompute a result's witness poses from the exported geometry (see --help there)")
    sub.add_parser("pair", help="pair a mechanical result with a Circuitique result for one design revision")
    sub.add_parser("holes", help="PCB mounting-hole alignment: motioncheck holes check|list ... (see --help there)")
    a = ap.parse_args(argv)
    return cmd_parts(a) if a.cmd == "parts" else cmd_check(a)
