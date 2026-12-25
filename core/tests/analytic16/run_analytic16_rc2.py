"""Run the Phase 16 rc2 addendum (cases16_rc2.py, answers16_rc2.json, sealed in SEAL16_RC2.txt) through bin/mccore and
grade it against the sealed keys only. Reuses the grading of run_analytic16.py for the keys shared with rc1 and adds the
rc2 keys: no_interference (C1), the contact onset (C3a) and the display keys (C3b, C3c) for every move.

usage: <any python3> tests/analytic16/run_analytic16_rc2.py OUT_DIR [CASE ...]   (MCCORE_PYTHON: qualified interpreter)
Exit 0 when nothing is graded MISMATCH.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cases16_rc2 as C2  # noqa: E402
import run_analytic16 as R16  # noqa: E402

NUM = r"-?\d+(?:\.\d+)?(?:e-?\d+)?"


def check_text(g, c, stdout):
    """C3b/C3c on the check's own block of the text: printed brackets contain the JSON brackets, printed witnesses read
    back as the JSON stations, non-established events never worded as 'first'."""
    block = stdout.split(f"{c['id']}  [", 1)[-1].split("\n\n", 1)[0]
    ev = c.get("events") or {}
    lines = {"first event:": c.get("first_event"), "earliest event:": c.get("earliest_event"),
             "distance-threshold event:": ev.get("distance_threshold"), "contact event:": ev.get("contact"),
             "volume event:": ev.get("volume")}
    for line in block.splitlines():
        s = line.strip()
        for label, e in lines.items():
            if not s.startswith(label) or not isinstance(e, dict) or not isinstance(e.get("pose"), dict):
                continue
            if label == "first event:" and "first entry not established" in s:
                continue
            m = re.search(r"s = (" + NUM + r") mm", s)
            js = e["pose"].get("s_mm")
            g.row(f"text {label} witness as recorded", m is not None and float(m.group(1)) == js,
                  m.group(1) if m else None, js)
            b = re.search(r"bracket \[(" + NUM + r"), (" + NUM + r")\]", s)
            br = e["pose"].get("bracket_mm") or []
            g.row(f"text {label} bracket rounded outward", b is not None and len(br) == 2 and
                  float(b.group(1)) <= br[0] and float(b.group(2)) >= br[1], b.groups() if b else None, br)
            if not e.get("established"):
                g.row(f"text {label} witnessed language (not established)",
                      "first " not in s.replace("first entry not established", ""), s[:90])


def main(argv):
    out = Path(argv[1]).resolve()
    only = set(argv[2:])
    py = os.environ.get("MCCORE_PYTHON")
    if not py:
        sys.exit("set MCCORE_PYTHON to the qualified interpreter")
    out.mkdir(parents=True, exist_ok=False)
    seal = {}
    for line in (HERE / "SEAL16_RC2.txt").read_text().splitlines():
        parts = line.split()
        if len(parts) == 2 and len(parts[0]) == 64:
            seal[parts[1]] = R16.sha(HERE / parts[1]) == parts[0]
    ans = json.loads((HERE / "answers16_rc2.json").read_text())
    fx = out / "fixtures"
    gen = subprocess.run([py, "-B", str(HERE / "make_analytic16_rc2.py"), str(fx), *sorted(only)], capture_output=True,
                         text=True)
    if gen.returncode:
        sys.exit("fixture generation failed:\n" + gen.stderr[-2000:])
    fixtures = json.loads((fx / "FIXTURES.json").read_text())
    runs = out / "runs"
    runs.mkdir()
    results, table = {}, []
    for cid, a in ans["cases"].items():
        if only and cid not in only:
            continue
        case = C2.CASES[cid]
        g = R16.G(cid)
        res_p = runs / f"{cid}.json"
        r, secs = R16.run(["check", fx / cid / f"{cid}.core.toml", "--json", res_p, "--quiet"], runs, cid)
        c = {}
        if not res_p.exists():
            g.row("result written", False, r.stderr[-400:])
            kind = "MISMATCH"
        else:
            c = json.loads(res_p.read_text())["checks"][0]
            core = {k: v for k, v in a.items() if k not in ("contact", "no_interference", "text",
                                                            "lower_bound_never_above_mm3")}
            kind = (R16.grade_static(g, core, c, None, r.returncode) if a["type"] == "static" else
                    R16.grade_move(g, cid, core, case, fixtures[cid], c, None, r.returncode))
            if a.get("no_interference"):
                g.row("no interference event", not (c.get("interference_events") or []), c.get("interference_events"))
                vol = (c.get("events") or {}).get("volume")
                g.row("no volume event counted as interference", not vol or vol.get("counts_as_interference") is False,
                      vol)
                g.row("no first or earliest interference", not any(
                    isinstance(x, dict) and x.get("kind") == "first_interference"
                    for x in (c.get("first_event"), c.get("earliest_event"))), c.get("earliest_event"))
                g.row("never recommends removing an overlap", "remove the positive-volume overlap" not in
                      str(c.get("action")), c.get("action"))
            if a.get("type") == "static" and c.get("decision") == "FAIL" and a.get("true_common_volume_mm3"):
                v = max([e.get("overlap_mm3") or 0.0 for e in c.get("interference_events") or []] or [0.0])
                g.row("reported volume never above the true volume (+0.5%)",
                      v <= a["true_common_volume_mm3"] * 1.005 + 1e-12, v, a["true_common_volume_mm3"])
            if a.get("lower_bound_never_above_mm3") is not None and c.get("decision") == "FAIL":
                v = max([e.get("overlap_mm3") or 0.0 for e in c.get("interference_events") or []] or [0.0])
                g.row("lower bound never above the true volume", v <= a["lower_bound_never_above_mm3"] * (1 + 1e-6), v)
            ct = a.get("contact")
            if ct:
                ce = (c.get("events") or {}).get("contact") or {}
                br = (ce.get("pose") or {}).get("bracket_mm") or [None, None]
                stn = (ce.get("pose") or {}).get("s_mm")
                g.row("contact event established", ce.get("established") is True, ce.get("established"))
                if ct.get("at_start"):
                    g.row("contact event at the start of the stroke", stn == ct["s0"] and br == [ct["s0"], ct["s0"]],
                          [stn, br], ct["s0"])
                else:
                    g.row(f"contact lower end at or before {ct['lower_end_at_most_mm']!r} (outside the resolution)",
                          isinstance(br[0], (int, float)) and br[0] <= ct["lower_end_at_most_mm"] + 1e-12, br)
                    g.row("contact witness within its analytic window", isinstance(stn, (int, float)) and
                          ct["witness_at_least_mm"] - 1e-12 <= stn <= ct["witness_at_most_mm"], stn)
                    g.row("contact bracket no wider than 1e-5", isinstance(br[1], (int, float)) and
                          br[1] - br[0] <= ct["max_width_mm"], br)
                    if ct.get("must_cover_mm") is not None:
                        g.row(f"no reading within resolution before the bracket ({ct['must_cover_mm']!r})",
                              isinstance(br[0], (int, float)) and br[0] <= ct["must_cover_mm"], br)
            if a.get("text"):
                check_text(g, c, r.stdout)
        rp = runs / f"{cid}.replay.json"
        rr, rsecs = R16.run(["replay", res_p, "--recheck", "--json", rp], runs, f"{cid}.replay") if res_p.exists() \
            else (None, 0.0)
        g.row("replay --recheck exit 0 (same kernel: reproducibility)", rr is not None and rr.returncode == 0,
              None if rr is None else rr.returncode)
        if any(not x["ok"] for x in g.rows):
            kind = "MISMATCH"
        probe = ((c.get("coverage") or {}).get("core_probe") or {})
        results[cid] = {"grade": kind, "exit": r.returncode, "decision": c.get("decision"), "seconds": secs,
                        "replay_seconds": rsecs, "evaluations": probe.get("evaluations"), "rows": g.rows,
                        "observed": {k: c.get(k) for k in ("decision", "measured_mm", "first_event", "earliest_event",
                                                           "events", "unresolved_intervals", "interference_events",
                                                           "action")} | {
                            "reasons": [x.get("code") for x in c.get("reasons") or []]}}
        bad = [x for x in g.rows if not x["ok"]]
        table.append([cid, a["decision"], ",".join(a["accept"]), c.get("decision"), r.returncode, kind, secs,
                      json.dumps(probe.get("evaluations"))])
        print(f"{kind:<12} {cid:<16} {c.get('decision')!s:<10} exit {r.returncode} {secs:6.1f}s evals "
              f"{probe.get('evaluations')}" + (f"   [{'; '.join(x['what'] + ' -> ' + str(x['got'])[:70] for x in bad[:3])}]"
                                               if bad else ""), flush=True)
    counts = {}
    for v in results.values():
        counts[v["grade"]] = counts.get(v["grade"], 0) + 1
    (out / "results.json").write_text(json.dumps({"summary": {"grades": counts, "seal_verified": seal,
                                                              "cases": len(results)}, "cases": results}, indent=1,
                                                 default=str) + "\n")
    md = ["| case | sealed | accepted | observed | exit | grade | seconds | evaluations |",
          "|---|---|---|---|---|---|---|---|"]
    md += [f"| {x[0]} | {x[1]} | {x[2]} | {x[3]} | {x[4]} | {x[5]} | {x[6]} | {x[7]} |" for x in table]
    (out / "results.md").write_text("\n".join(md) + "\n")
    print(json.dumps({"grades": counts, "seal_verified": seal}))
    return 0 if not counts.get("MISMATCH") and seal and all(seal.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
