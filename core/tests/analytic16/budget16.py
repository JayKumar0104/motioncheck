"""Phase 16 budget controls (in-process): run mccore.motion.probe_move with reduced evaluation budgets on a generated
fixture and print what the move decision becomes. Test-only: the product never takes a budget from its input.

usage: <qualified python> -B budget16.py CORE_ROOT CASE_TOML BUDGETS_JSON
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def main(argv):
    root, toml, budgets = Path(argv[1]).resolve(), Path(argv[2]).resolve(), json.loads(argv[3])
    sys.path.insert(0, str(root / "src" if (root / "src" / "mccore").is_dir() else root))
    from mccore import bootstrap, engine, motion, schema
    bootstrap.install()
    from motioncheck.step_loader import load_steps
    core = schema.parse(str(toml))
    asm = load_steps(str(Path(core.inputs[0].file)))
    inv = engine.inventory(asm)
    chosen, probs = engine.resolve(core, inv, [i.role for i in core.inputs])
    assert not probs, probs
    leaves = {(lf.slot, lf.path): lf for lf in asm.leaves}
    c = core.checks[0]
    groups = {g.name: list(g.members) for g in core.groups}
    movers = [(m, leaves[(chosen[m]["slot"], chosen[m]["path"])].shape) for m in groups.get(c.moving, [c.moving])]
    obstacles = [(o, leaves[(chosen[o]["slot"], chosen[o]["path"])].shape) for o in c.obstacles]
    fl = float(c.min_clearance_mm) - float(c.band_mm) - 0.001
    mx = motion.probe_move(c, movers, obstacles, {}, fl, budgets=budgets)
    op = {"requirement": {"result": {"pairs": [{"moving": m, "obstacle": o, "status": "PASS",
                                                "certified_lower_bound_mm": 1.0} for m, _ in movers
                                               for o, _ in obstacles]}}}
    d = engine._move_decision(c, op, True, 0.001, mx)
    print(json.dumps({"status": mx["status"], "note": mx["note"], "evaluations": mx["evaluations"],
                      "unresolved": mx["unresolved"], "first_event": mx["first_event"], "decision": d["decision"],
                      "reasons": [r["code"] for r in d["reasons"]]}))


if __name__ == "__main__":
    main(sys.argv)
