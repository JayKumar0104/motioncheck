"""Answers of the addendum (cases17b.py) in exact fractions, with the rule and the model of derive17.py. The model measures the
distance between solids as sets of points: the distance of two unions of boxes is the smallest box distance, 0 as soon as
two boxes overlap, wherever the boundaries are. Nothing here imports or runs mccore, the checker or a CAD kernel.

usage: <any python3> derive17b.py            writes answers17b.json and ANSWERS17B.md beside this file
"""
from __future__ import annotations

import json
from fractions import Fraction as Q
from pathlib import Path

import cases17b as C
import derive17 as X

HERE = Path(__file__).resolve().parent
KEYS = """The keys of ANSWERS17.md apply to every check. In addition, for every pair of a move:

- cover: `pairs[].separated_to_mm` is not after the pair's first contact, and `pairs[].above_fail_line_to_mm` is not after its first
  station below the FAIL line. A pair without either may be reported apart to the end of the stroke.
- bound: `lower_bound_mm` is not above the true smallest distance of the check (every check, moves and static).
- volume: where a pair shares material at the station of its witness, the reported common volume is the true one within the
  measured volume error (0.5 percent), never more.""".splitlines()


def disjoint(boxes):
    """The boxes of one solid have disjoint interiors (the volume model adds them up)."""
    zero = (Q(0),) * 3
    return all(X.BoxPair(X.fbox(a), X.fbox(b), zero).overlap(Q(0))[0] == 0
               for i, a in enumerate(boxes) for b in boxes[i + 1:])


def answer(cid, c):
    assert all(disjoint(b) for b in c["solids"].values()), cid
    if c["type"] == "static":
        return X.static_answer(cid, c)
    a = X.move_answer(cid, c)
    u = tuple(Q(x) for x in c["dir"])
    s0, s1 = (Q(x) for x in c["s"])
    L = Q(a["fail_line"])
    a["pairs"] = {}
    for m in c["movers"]:
        for o in c["obstacles"]:
            p = X.Pair((m, o), c["solids"][m], c["solids"][o], u)
            a["pairs"][f"{m}|{o}"] = {"contact": X.enc(p.first_below(Q(0), s0, s1, strict=False)),
                                      "below": X.enc(p.first_below(L, s0, s1))}
    return a


def main():
    out = {"schema": "motioncheck.analytic17b/1", "source": "exact fractions from cases17b.py; no engine", "sheets": {}}
    md = ["# Phase 17 analytic answers, addendum: solids inside each other", "",
          "Exact fractions, sealed before the containment fix was written or run. Drawings: `cases17b.py`; rule and model:",
          "`derive17.py`, `derive17b.py`.", "", *KEYS, ""]
    n = {}
    for name, sh in C.SHEETS.items():
        ans = out["sheets"][name] = {}
        md += [f"## {name} (frame {sh['frame']}, variants {', '.join(sh['variants'])})", "",
               "| check | decision | smallest distance | below the FAIL line from | first contact per pair | overlap |",
               "|---|---|---|---|---|---|"]
        for cid, c in sh["checks"].items():
            a = ans[cid] = answer(cid, c)
            n[a["decision"]] = n.get(a["decision"], 0) + 1
            if a["type"] == "move":
                th = a["threshold"]
                md.append(f"| {cid} | {a['decision']} | {a['min_distance'][0][:14]} | "
                          f"{'-' if not th else th['crossing'][0][:14] + ' ' + ', '.join('/'.join(p) for p in th['pairs'])} | " +
                          ", ".join(f"{k}: {v['contact'][0][:14] if v['contact'] else 'none'}" for k, v in a["pairs"].items()) +
                          f" | {'yes' if a['volume'] else 'no'} |")
            else:
                md.append(f"| {cid} | {a['decision']} | " + ", ".join(f"{k}: {v['distance'][0][:14]}" for k, v in
                                                                       a["pairs"].items()) + " | | | " +
                          ", ".join(f"{k}: {v['volume'][:14]} mm3" for k, v in a["pairs"].items()) + " |")
        md.append("")
    md.append(f"Totals: {sum(n.values())} checks: " + ", ".join(f"{k} {v}" for k, v in sorted(n.items())) + ".")
    (HERE / "answers17b.json").write_text(json.dumps(out, indent=1) + "\n")
    (HERE / "ANSWERS17B.md").write_text("\n".join(md) + "\n")
    print(md[-1])


if __name__ == "__main__":
    main()
