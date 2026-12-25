"""mcecad command line.

  mcecad inspect BOARD.kicad_pcb [--json OUT] [--var NAME=PATH]     ECAD extraction, model coverage, compatibility
  mcecad step-info ASSEMBLY.step [--filter TEXT]                     solids, names, units, sizes
  mcecad register PROJECT.toml [--json OUT]                          registration only, with residuals and alternatives
  mcecad check PROJECT.toml [--out R.json] [--html R.html] [--scene S.json] [--brief] [--only a,b]
                            [--board B.kicad_pcb] [--enclosure E.step ...]
  mcecad report RESULT.json --out PAGE.html                          offline engineering page
  mcecad scene PROJECT.toml --out SCENE.json [--glb SCENE.glb]       visualization-ready geometry (display only)
  mcecad pin PROJECT.toml                                            record this revision (PROJECT.lock.json)
  mcecad compat [--markdown]                                         compatibility matrix
  mcecad crosscheck BOARD.kicad_pcb [--json OUT]                     model placement against kicad-cli's STEP export
  mcecad interchange export BOARD --out X.json [--requirements R.json] | validate X.json | findings RESULT.json --out F.json
  mcecad version

Exit codes: 0 PASS, 1 FAIL, 2 usage or unreadable input, 3 INCONCLUSIVE or setup error, 4 internal error.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import TOOL, __version__
from .errors import EXIT, InputError, SetupError


def _p(*a):
    print(*a, flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mcecad", description="PCB-to-enclosure mechanical verification (KiCad + STEP)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("inspect")
    s.add_argument("board")
    s.add_argument("--json")
    s.add_argument("--var", action="append", default=[])
    s = sub.add_parser("step-info")
    s.add_argument("step")
    s.add_argument("--filter")
    s = sub.add_parser("register")
    s.add_argument("project")
    s.add_argument("--json")
    s = sub.add_parser("check")
    s.add_argument("project")
    s.add_argument("--out")
    s.add_argument("--html")
    s.add_argument("--scene")
    s.add_argument("--brief", action="store_true")
    s.add_argument("--only")
    s.add_argument("--board")
    s.add_argument("--enclosure", nargs="+")
    s.add_argument("--quiet", action="store_true")
    s = sub.add_parser("report")
    s.add_argument("result")
    s.add_argument("--out", required=True)
    s = sub.add_parser("scene")
    s.add_argument("project")
    s.add_argument("--out", required=True)
    s.add_argument("--glb")
    s.add_argument("--result")
    s = sub.add_parser("pin")
    s.add_argument("project")
    s.add_argument("--force", action="store_true")
    s = sub.add_parser("compat")
    s.add_argument("--markdown", action="store_true")
    s = sub.add_parser("crosscheck")
    s.add_argument("board")
    s.add_argument("--json")
    s.add_argument("--var", action="append", default=[])
    s = sub.add_parser("interchange")
    s.add_argument("action", choices=["export", "validate", "findings"])
    s.add_argument("path")
    s.add_argument("--out")
    s.add_argument("--requirements")
    sub.add_parser("version")
    a = ap.parse_args(argv)
    try:
        return _dispatch(a)
    except (InputError, FileNotFoundError) as e:
        _p(f"input error: {e}")
        return EXIT["USAGE"]
    except SetupError as e:
        _p(f"setup error ({e.code}): {e}")
        return EXIT["SETUP"]


def _vars(items):
    out = {}
    for it in items:
        k, _, v = it.partition("=")
        out[k] = v
    return out


def _dispatch(a):
    if a.cmd == "version":
        from .run import versions
        _p(json.dumps(versions(), indent=1))
        return 0
    if a.cmd == "compat":
        from .kicad import compat
        if a.markdown:
            _p(compat_markdown())
        else:
            _p(json.dumps(compat.matrix(), indent=1))
        return 0
    if a.cmd == "inspect":
        return _inspect(a)
    if a.cmd == "step-info":
        from .assembly import Assembly
        asm = Assembly.load([a.step])
        f = asm.files[0]
        _p(f"{f.path}\n  sha256 {f.sha256}\n  schema {f.header['schema']}  system {f.header['originating_system']}\n"
           f"  declared units {[u['unit'] for u in f.header['declared_length_units']]}  ({len(f.solids)} bodies, "
           f"{f.load_seconds} s)")
        for s in asm.solids:
            if a.filter and a.filter.lower() not in s.path.lower():
                continue
            bb = s.bbox
            _p(f"  {s.kind:5s} {s.path}\n        box ({bb[0]:.3f}, {bb[1]:.3f}, {bb[2]:.3f}) .. ({bb[3]:.3f}, {bb[4]:.3f}, "
               f"{bb[5]:.3f})  volume {s.volume:.3f} mm3")
        return 0
    if a.cmd == "register":
        return _register_cmd(a)
    if a.cmd == "check":
        return _check(a)
    if a.cmd == "report":
        from .report import write_report
        with open(a.result) as fh:
            res = json.load(fh)
        write_report(res, a.out)
        _p(f"wrote {a.out}")
        return 0
    if a.cmd == "scene":
        from .scene import scene_from_project
        sc = scene_from_project(a.project, a.out, a.glb, a.result)
        _p(f"wrote {a.out} ({len(sc['objects'])} objects)" + (f" and {a.glb}" if a.glb else ""))
        return 0
    if a.cmd == "pin":
        return _pin(a)
    if a.cmd == "crosscheck":
        from .crosscheck import crosscheck
        rep = crosscheck(a.board, _vars(a.var))
        if a.json:
            with open(a.json, "w") as fh:
                json.dump(rep, fh, indent=1)
        _p(f"kicad-cli {rep['kicad_cli']}: {rep['compared']} components compared; max XY deviation "
           f"{rep['max_xy_deviation_mm']} mm; max Z deviation {rep['max_z_deviation_mm']} mm "
           f"(KiCad seats parts {rep['kicad_seat_offset_mm']})")
        for d in rep["disagreements"]:
            _p(f"  DISAGREE {d['ref']}: {d}")
        for m in rep["only_kicad"]:
            _p(f"  only in KiCad's export: {m}")
        for m in rep["only_mcecad"]:
            _p(f"  only here: {m}")
        return 0 if not rep["disagreements"] else 3
    if a.cmd == "interchange":
        from .interop import interchange
        return interchange.cli(a)
    return EXIT["USAGE"]


def _inspect(a):
    from . import geometry
    from .kicad import compat
    from .kicad.board import load_board
    from .kicad.models3d import Resolver
    b = load_board(a.board)
    rs = Resolver(a.board, _vars(a.var))
    comps = geometry.build_components(b, rs)
    cov = geometry.coverage(comps)
    s = b.summary()
    rep = compat.board_report(b)
    o = b.outline
    _p(f"{a.board}\n  KiCad {b.series} (format {b.version}, {b.generator} {b.generator_version}): {rep['status']}")
    _p(f"  title {b.title_block.get('title', '')!r} rev {b.title_block.get('rev', '')!r}  sha256 {b.sha256[:16]}  "
       f"mechanical fingerprint {b.fingerprint()['all'][:16]}")
    _p(f"  thickness {b.thickness} mm ({b.thickness_basis})")
    if o.usable:
        bb = o.outer.bbox()
        _p(f"  outline {bb[2] - bb[0]:.3f} x {bb[3] - bb[1]:.3f} mm, area {s['outline']['area_mm2']} mm2, "
           f"{len(o.cutouts)} cutout(s), {o.pieces} pieces")
    else:
        _p(f"  OUTLINE NOT USABLE: {'; '.join(o.problems)}")
    for w in o.warnings:
        _p(f"  outline warning: {w}")
    _p(f"  holes: {s['holes_by_kind']}  vias {b.via_count}  keepouts {len(b.keepouts)}")
    for h in b.mounting_holes():
        _p(f"    mounting {h.name}: Ø{h.diameter} at KiCad ({h.x:.3f}, {-h.y:.3f}) {'plated' if h.plated else 'NPTH'} "
           f"({h.kind_basis})")
    _p(f"  footprints {cov['total_footprints']} (with a body {cov['with_body']}): "
       + ", ".join(f"{k} {v}" for k, v in cov["by_evidence"].items()))
    for m in cov["missing"]:
        _p(f"    MISSING {m['ref']} ({m['footprint']}, {m['side']}): {m['reason']}")
    for n in b.notes:
        _p(f"  note: {n}")
    if a.json:
        with open(a.json, "w") as fh:
            json.dump({"board": s, "compatibility": rep, "coverage": cov,
                       "components": [c.as_dict() for c in comps.values()],
                       "footprints": [f.as_dict() for f in b.footprints.values()],
                       "holes": [h.as_dict() for h in b.holes], "keepouts": [k.as_dict() for k in b.keepouts],
                       "model_resolution": rs.describe()}, fh, indent=1)
        _p(f"wrote {a.json}")
    return 0 if o.usable else 3


def _register_cmd(a):
    from .run import run, write
    res = run(a.project, only={"__none__"}, log=lambda *x: None)
    reg = res.get("registration", {})
    _p(f"registration: {reg.get('method')} {reg.get('status')}  rms {reg.get('rms_mm')} mm  max {reg.get('max_residual_mm')} mm"
       f"  uncertainty {reg.get('uncertainty_mm')} mm")
    for e in reg.get("evidence", []):
        _p(f"  evidence: {e}")
    for pr in reg.get("problems", []):
        _p(f"  PROBLEM {pr['code']}: {pr['message']}")
    for c in reg.get("cross_checks", []):
        _p(f"  cross-check: {c}")
    if reg.get("transform_board_to_assembly"):
        _p("  board -> assembly transform:")
        for row in reg["transform_board_to_assembly"]:
            _p("    " + "  ".join(f"{v:12.6f}" for v in row))
    for alt in reg.get("alternatives", []):
        _p(f"  ALTERNATIVE: {alt.get('angle_deg')} deg mirrored={alt.get('mirrored')}")
    if a.json:
        write(res, a.json)
    if res["status"] != "ok":
        _p(res.get("setup_error") or res.get("internal_error"))
        return res["exit_code"]
    return 0 if reg.get("status") == "registered" else 3


def _check(a):
    from .run import run, write
    ov = {}
    if a.board:
        ov["board"] = a.board
    if a.enclosure:
        ov["enclosure"] = a.enclosure
    only = set(a.only.split(",")) if a.only else None
    log = (lambda *x: None) if (a.quiet or a.brief) else (lambda *x: print("  ..", *x, file=sys.stderr, flush=True))
    res = run(a.project, ov, only, log)
    if a.out:
        write(res, a.out)
    brief(res)
    if a.html:
        from .report import write_report
        write_report(res, a.html)
        _p(f"report {a.html}")
    if a.scene and res.get("status") == "ok":
        from .scene import scene_from_project
        scene_from_project(a.project, a.scene, None, a.out, overrides=ov)
        _p(f"scene {a.scene}")
    return res["exit_code"]


def brief(res):
    _p(f"{TOOL} {__version__}: {res['verdict']}  ({res.get('project', {}).get('name', '')}, {res.get('seconds')} s)")
    if res.get("status") != "ok":
        _p(f"  {res['status']}: {res.get('setup_error') or res.get('internal_error', {}).get('message')}")
        return
    reg = res.get("registration", {})
    _p(f"  registration {reg.get('method')} {reg.get('status')} (max residual {reg.get('max_residual_mm')} mm)")
    if res.get("blocked"):
        _p(f"  BLOCKED {res['blocked']['code']}: {res['blocked']['message']}")
    cov = res.get("coverage")
    if cov:
        _p(f"  models: {cov['by_evidence']}  missing: {', '.join(m['ref'] for m in cov['missing']) or 'none'}")
    for c in res.get("checks", []):
        cnt = c["counts"]
        _p(f"  {c['verdict']:13s} {c['check']}: {cnt['PASS']} pass, {cnt['FAIL']} fail, {cnt['INCONCLUSIVE']} inconclusive")
        left = list(dict.fromkeys(x for f in c["findings"] for x in f["information"].get("not_checked") or []))
        for x in left[:12]:                                        # a verdict that is silent about a part reads as if it covered it
            _p(f"      not checked: {x}")
        if len(left) > 12:
            _p(f"      not checked: {len(left) - 12} more (see the result file)")
        for f in c["findings"]:
            if f["verdict"] == "PASS":
                continue
            codes = ",".join(r["code"] for r in f["reasons"])
            m = f.get("margin_mm")
            _p(f"      {f['verdict']:12s} {f['title']}  [{codes}]" + (f"  margin {m:+.3f} mm" if isinstance(m, float) else ""))
            if f.get("action") and f["verdict"] == "FAIL":
                _p(f"         change: {f['action']}")


def _pin(a):
    from .assembly import Assembly
    from .checks.consistency import lock_data
    from .kicad.board import load_board
    from .project import load_project
    from .run import _register
    from . import geometry
    p = load_project(a.project)
    if os.path.exists(p.lock_path) and not a.force:
        _p(f"{p.lock_path} exists; rerun with --force to replace it")
        return EXIT["USAGE"]
    b = load_board(p.board_path)
    asm = Assembly.load(p.enclosure_paths)
    from .assembly import infer_fasteners
    roles = p.data.get("roles", {})
    for role in ("board", "board_parts", "modules", "fasteners", "ignore", "enclosure"):
        sel, _ = asm.select_all(roles.get(role, []))
        asm.set_role([x for x in sel if not x.role], role, "declared")
    infer_fasteners(asm)
    bs, _ = geometry.board_solid(b)
    reg, _ = _register(p, b, asm, bs)
    data = lock_data(b, asm, reg)
    with open(p.lock_path, "w") as fh:
        json.dump(data, fh, indent=1)
    _p(f"wrote {p.lock_path}: board {b.title_block.get('rev', '')!r} fingerprint {data['board']['fingerprint']['all'][:16]}")
    return 0


def compat_markdown():
    from .kicad import compat
    m = compat.matrix()
    out = ["| KiCad | format | status | note |", "|---|---|---|---|"]
    out += [f"| {v['series']} | {v['format']} | {v['status']} | {v['note']} |" for v in m["kicad_versions"]]
    out += ["", "| board feature | status | note |", "|---|---|---|"]
    out += [f"| {f['feature']} | {f['status']} | {f['note']} |" for f in m["board_features"]]
    out += ["", "| STEP feature | status | note |", "|---|---|---|"]
    out += [f"| {f['feature']} | {f['status']} | {f['note']} |" for f in m["step"]]
    return "\n".join(out)


if __name__ == "__main__":
    sys.exit(main())
