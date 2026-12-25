"""C4 numerical consistency run: generate the sealed gauge fixtures, write motioncheck.core/1 inputs, evaluate every
file in this process on the qualified runtime, and grade against EXPECTED.json (written by the generator before any
run; the generator source is sealed in tests/expected/SEAL.txt).

usage: <qualified python> run_c4.py OUT_DIR     (MCCORE_CHECKER_ROOT set, or run from a built distribution)
Writes OUT_DIR/c4_results.json and prints one line per check; exit 0 only if every decision matches.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src" if (HERE.parent / "src" / "mccore").is_dir() else HERE.parent))


def core_input(step, solids, checks):
    h = hashlib.sha256(step.read_bytes()).hexdigest()
    L = ['schema = "motioncheck.core/1"', "[project]", f'name = "C4 {step.stem}"', 'units = "mm"',
         "[inputs.a]", f'file = "{step.name}"', f'sha256 = "{h}"']
    for s in solids:
        L += [f"[parts.{s}]", 'input = "a"', f'select = "{s}"', 'confirmed_by = "generated C4 fixture (make_gauges.py)"']
    L += checks
    p = step.with_suffix(".core.toml")
    p.write_text("\n".join(L) + "\n")
    return p


def clearance(cid, a, b, floor):
    return ["[[clearance]]", f'id = "{cid}"', f'parts = ["{a}"]', f'against = ["{b}"]', f"min_clearance_mm = {floor}",
            "band_mm = 0.005", 'basis = "C4 gauge"']


def move(cid, m, obs, to, floor):
    return ["[[move]]", f'id = "{cid}"', f'moving = "{m}"', "direction = [1.0, 0.0, 0.0]", "from_mm = 0.0",
            f"to_mm = {to}", f"min_clearance_mm = {floor}", "band_mm = 0.005", f'obstacles = ["{obs}"]',
            'basis = "C4 sweep"']


def main(argv):
    out = Path(argv[1]).resolve()
    fx = out / "fixtures"
    r = subprocess.run([sys.executable, "-B", str(HERE / "fixtures" / "make_gauges.py"), str(fx)])
    if r.returncode:
        sys.exit("fixture generation failed")
    exp = json.loads((fx / "EXPECTED.json").read_text())["files"]
    from mccore import bootstrap, engine, schema
    build = bootstrap.install()
    inputs = {}
    for fam in ("boxes_rc6", "boxes_far", "boxes_rot", "cylinders", "outside"):
        ids = sorted(exp[fam])
        solids = [f"{i}{s}" for i in ids for s in ("a", "b")]
        checks = sum((clearance(i, f"{i}a", f"{i}b", 0.5) for i in ids), [])
        inputs[fam] = core_input(fx / f"{fam}.step", solids, checks)
    inputs["containment"] = core_input(fx / "containment.step", ["outer", "inner"],
                                       clearance("inside", "inner", "outer", 0.5))
    for k, fl in (("tiny_cross", 0.6), ("tiny_beside_07", 0.6), ("tiny_beside_06", 0.6)):
        inputs[k] = core_input(fx / f"{k}.step", ["mover", "plate"], move(k.replace("tiny_", "").replace("beside", "beside"),
                                                                           "mover", "plate", 50.0, fl))
    for k in ("pin_hit", "pin_offset"):
        inputs[k] = core_input(fx / f"{k}.step", ["pin", "post"], move(k, "pin", "post", 147.0, 0.08))
    want = {}
    for fam, ids in exp.items():
        if fam == "tiny":
            want.update({"cross": ids["cross"], "beside_07": ids["beside_07"], "beside_06": ids["beside_06"]})
        else:
            want.update(ids)
    results, bad = {}, []
    for name, p in inputs.items():
        core = schema.parse(str(p))
        res = engine.evaluate(core, build=build)
        for c in res["checks"]:
            ok = want.get(c["id"]) == c["decision"]
            results[c["id"]] = {"file": name, "decision": c["decision"], "expected": want.get(c["id"]), "ok": ok,
                                "lower_bound_mm": c.get("lower_bound_mm"), "measured_mm": c.get("measured_mm"),
                                "reasons": [x["code"] for x in c.get("reasons") or []]}
            if not ok:
                bad.append(c["id"])
            print(f"{'ok  ' if ok else 'BAD '} {name:16s} {c['id']:12s} {c['decision']:10s} expected "
                  f"{want.get(c['id'])}  L={c.get('lower_bound_mm')} d={c.get('measured_mm')}", flush=True)
    # numerical error against exact drawing values (box and cylinder gaps)
    gaps = {"493": 0.493, "495": 0.495, "505": 0.505, "508": 0.508}
    errs = [abs(v["measured_mm"] - gaps[k.split("_")[1]]) for k, v in results.items()
            if v["measured_mm"] is not None and "_" in k and k.split("_")[1] in gaps]
    summary = {"checks": len(results), "matched": len(results) - len(bad), "mismatched": bad,
               "max_abs_distance_error_mm": max(errs) if errs else None, "distance_samples": len(errs),
               "build": build, "expected_sha256": hashlib.sha256((fx / "EXPECTED.json").read_bytes()).hexdigest(),
               "fixtures": json.loads((fx / "FIXTURES.json").read_text())}
    (out / "c4_results.json").write_text(json.dumps({"summary": summary, "results": results}, indent=1) + "\n")
    print(json.dumps({k: summary[k] for k in ("checks", "matched", "mismatched", "max_abs_distance_error_mm",
                                              "distance_samples")}))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
