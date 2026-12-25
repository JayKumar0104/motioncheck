"""Derive the sealed rc3 addendum answers (pure arithmetic on cases16_rc3.py). usage: python3 derive16_rc3.py OUT_DIR

Keys (besides decision/accept/exit):
  no_depth_claim        no text of the check (CLI block, reasons, notes) claims a depth bound for an overlap: no "mm deep",
                        no "overlapping by less than" (C2)
  sub_cutoff_mm3        a positive measured volume at or below the cutoff, disclosed: static: events.volume with
                        counts_as_interference false and volume within 0.5% of the value; move: some field whose name
                        contains "sub_cutoff" holds a volume in (0, value * 1.005]
  volume_mm3            FAIL with a reported volume within 0.5% of the value
  contact               contact event reported (witness); if established, its lower end at or before the pose where the
                        true distance is 2.42e-7 mm (resolution 2e-7 + the largest near-zero reading error measured,
                        4.2e-8): the bracket encloses every pose whose reading can qualify (C3)
  contact_optional      as contact, but the event may be absent
  witness_open_mm       the volume-event witness lies in the open interval
  witness_above_cutoff_printed  every printed witnessed volume reads back strictly above 1e-9 (C4b)
  source_consistent     a volume established through translated copies is never described as a kernel reading (C4a)
  action_digits         no number in the action line has more than 9 decimals (C4c)
  plain_replay_volume   a coherent edit of the static common volume (core row and derived views) makes plain replay
                        disagree (exit 1) (plain-replay boundary)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cases16_rc3 as C3  # noqa: E402

EXIT = {"PASS": 0, "FAIL": 1, "UNDECIDED": 3}
OUT_ERR = 2.42e-7


def answer(cid, case):
    fam = case["family"]
    a = {"what": case["what"], "action_digits": True}
    if fam == "corner_static":
        d = case["dims"]["d"]
        v = d ** 3
        if v > 1e-9:
            a.update(decision="FAIL", accept=["FAIL"], volume_mm3=v, why="corner overlap %g^3 = %.4g mm3 > cutoff" % (d, v))
        else:
            a.update(decision="UNDECIDED", accept=["UNDECIDED"], sub_cutoff_mm3=v, no_depth_claim=True,
                     why="corner overlap %g deep on each axis, volume %.4g mm3 at or below the cutoff: disclosed, not "
                         "counted; the volume bounds no depth" % (d, v))
        if cid == "small":
            a["plain_replay_volume"] = True
    elif fam == "glide":
        a.update(decision="UNDECIDED", accept=["UNDECIDED"], sub_cutoff_mm3=0.0009 ** 3, no_depth_claim=True,
                 why="corner overlap shrinking from 7.29e-10 mm3 to 0 at s = 0.0009; never above the cutoff")
    elif fam in ("end", "pull"):
        g = case["dims"]["g"]
        s_out = (1.0 - (OUT_ERR - g)) if fam == "end" else 0.0
        if g < -5e-6:
            a.update(decision="FAIL", accept=["FAIL"])
            a["witness_open_mm"] = [1.0 + g, 1.0 + 1e-12] if fam == "end" else [-1e-12, -g]
        elif g < 0:
            a.update(decision="FAIL", accept=["FAIL", "UNDECIDED"], source_consistent=True,
                     why_undecided="3e-7 intrusion is below the measured Boolean resolution; UNDECIDED only with the "
                                   "stated reason")
            a["undecided_reasons_any"] = ["unresolved_contact", "interpenetration_unresolved", "incomplete"]
        else:
            a.update(decision="UNDECIDED", accept=["UNDECIDED"], no_depth_claim=True)
        key = "contact_optional" if g > 2e-7 else "contact"
        a[key] = {"lower_end_at_most_mm": s_out if fam == "end" else 0.0, "witness_range_mm":
                  ([1.0 - (4e-7 - g) - 1e-12, 1.0 + 1e-12] if fam == "end" else [-1e-12, 1e-12])}
        a.setdefault("why", "final gap %g (end) / initial gap %g (pull)" % (g, g))
    elif fam == "slim":
        dep = case["dims"]["depth"]
        cross = 7.103 + 1e-9 / dep
        a.update(decision="FAIL", accept=["FAIL"], witness_open_mm=[cross, 7.143], witness_above_cutoff_printed=True,
                 source_consistent=True,
                 why="overlap %g x overlap_x x 1 exceeds the cutoff for s > %.9g" % (dep, cross))
    a["exit"] = EXIT[a["decision"]]
    a["accept_exit"] = sorted({EXIT[x] for x in a["accept"]})
    return a


def main(argv):
    out = Path(argv[1]).resolve()
    jp, mp = out / "answers16_rc3.json", out / "ANSWERS16_RC3.md"
    if jp.exists() or mp.exists():
        sys.exit("answer files exist")
    ans = {"schema": "motioncheck.analytic16-answers/1-rc3", "cases": {c: answer(c, k) for c, k in C3.CASES.items()}}
    jp.write_text(json.dumps(ans, indent=1, sort_keys=True) + "\n")
    L = ["# Phase 16 rc3 addendum answers (sealed before any rc3 code)", "", "| case | decision (accepted) | keys |",
         "|---|---|---|"]
    for c, a in ans["cases"].items():
        keys = sorted(k for k in a if k not in ("what", "decision", "accept", "exit", "accept_exit", "why"))
        L.append(f"| {c} | {a['decision']} ({', '.join(a['accept'])}) | {', '.join(keys)} |")
    mp.write_text("\n".join(L) + "\n")
    print(len(ans["cases"]), "cases")


if __name__ == "__main__":
    main(sys.argv)
