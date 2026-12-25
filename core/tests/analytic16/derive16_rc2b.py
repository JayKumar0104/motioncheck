"""Derive the sealed answers of rc2 addendum 2 (pure geometry). Key per case:
  entry   {pair: [member, obstacle], s_entry_mm}: the first station of the stroke where that pair's true common volume
          is positive (boxes: the earliest overlap interval of the pair; the oblique case: 4.96 / cos 30). Acceptance:
          every interference event of that pair has entry_bracket_mm[0] <= s_entry_mm; the volume event's bracket
          lower end <= s_entry_mm; no field ending in "bracket_mm" anywhere in the volume event or the interference
          events has a lower end after s_entry_mm; the printed entry/volume brackets (rounded outward) too. A boundary
          of "no resolved interpenetration" may lie after the entry only in a field that says so in its name
          ("no_resolved_interpenetration_before_mm"), never as a bracket end.
usage: python3 derive16_rc2b.py OUT_DIR
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cases16 as C  # noqa: E402
import cases16_rc2b as C3  # noqa: E402


def entry(cid, case):
    if cid == "oblique":
        return ["a", "b"], 4.96 / math.cos(math.radians(30.0))
    best = None
    for m in C.members(case):
        for o in case["move"]["obstacles"]:
            for lo, hi, _ in C.overlap_intervals(case, m, o):
                if hi <= case["move"]["from"] or lo >= case["move"]["to"]:
                    continue
                s = max(lo, case["move"]["from"])
                if best is None or s < best[1]:
                    best = ([m, o], s)
    return best


def main(argv):
    out = Path(argv[1]).resolve()
    jp, mp = out / "answers16_rc2b.json", out / "ANSWERS16_RC2B.md"
    if jp.exists() or mp.exists():
        sys.exit("answer files exist")
    ans = {"schema": "motioncheck.analytic16-answers/1-rc2b", "cases": {}}
    L = ["# Phase 16 rc2 addendum 2 answers (sealed before the bracket fix was written)", "",
         "Every reported bracket lower end at or before the analytic first overlap (QA C2-04). Derived from the case "
         "geometry only.", "", "| case | pair | analytic first overlap s |", "|---|---|---|"]
    for cid, case in C3.CASES.items():
        pair, s = entry(cid, case)
        a = {"what": case["what"], "entry": {"pair": pair, "s_entry_mm": s}}
        if cid == "ribA":
            a.update(decision="FAIL", accept=["FAIL"], first=None, earliest_open_interval_mm=[2.108, 2.132],
                     cutoff_crossing_mm=2.108 + 1e-9 / 0.2)
        ans["cases"][cid] = a
        L.append(f"| {cid} | {pair[0]}/{pair[1]} | {s!r} |")
    jp.write_text(json.dumps(ans, indent=1, sort_keys=True) + "\n")
    mp.write_text("\n".join(L) + "\n")
    print(len(ans["cases"]), "cases")


if __name__ == "__main__":
    main(sys.argv)
