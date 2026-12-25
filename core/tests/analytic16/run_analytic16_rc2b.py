"""Run rc2 addendum 2 (cases16_rc2b.py, answers16_rc2b.json, sealed in SEAL16_RC2B.txt): every reported bracket lower
end at or before the analytic first overlap (QA C2-04), in the JSON and in the text. Keys come only from the answers.
usage: <any python3> tests/analytic16/run_analytic16_rc2b.py OUT_DIR [CASE ...]   (MCCORE_PYTHON: qualified interpreter)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_analytic16 as R16  # noqa: E402

NUM = r"-?\d+(?:\.\d+)?(?:e-?\d+)?"


def main(argv):
    out = Path(argv[1]).resolve()
    only = set(argv[2:])
    py = os.environ.get("MCCORE_PYTHON")
    if not py:
        sys.exit("set MCCORE_PYTHON to the qualified interpreter")
    out.mkdir(parents=True, exist_ok=False)
    seal = {}
    for line in (HERE / "SEAL16_RC2B.txt").read_text().splitlines():
        p = line.split()
        if len(p) == 2 and len(p[0]) == 64:
            seal[p[1]] = R16.sha(HERE / p[1]) == p[0]
    ans = json.loads((HERE / "answers16_rc2b.json").read_text())
    fx = out / "fixtures"
    gen = subprocess.run([py, "-B", str(HERE / "make_analytic16_rc2b.py"), str(fx), *sorted(only)], capture_output=True,
                         text=True)
    if gen.returncode:
        sys.exit("fixture generation failed:\n" + gen.stderr[-2000:])
    runs = out / "runs"
    runs.mkdir()
    results = {}
    for cid, a in ans["cases"].items():
        if only and cid not in only:
            continue
        g = R16.G(cid)
        res_p = runs / f"{cid}.json"
        r, secs = R16.run(["check", fx / cid / f"{cid}.core.toml", "--json", res_p, "--quiet"], runs, cid)
        c = json.loads(res_p.read_text())["checks"][0] if res_p.exists() else {}
        g.row("result written", res_p.exists())
        pair, se = a["entry"]["pair"], a["entry"]["s_entry_mm"]
        evs = [e for e in c.get("interference_events") or [] if [e.get("member_a"), e.get("member_b")] == pair and
               e.get("first_interpenetrating_s_mm") is not None]
        g.row("an interference event of the pair", bool(evs), len(evs))
        for e in evs:
            for k, v in e.items():
                if k.endswith("bracket_mm") and isinstance(v, list) and v:
                    g.row(f"interference {k} lower end <= {se!r}", v[0] <= se + 1e-12, v[0])
        vol = (c.get("events") or {}).get("volume") or {}
        br = (vol.get("pose") or {}).get("bracket_mm") or [None]
        g.row(f"volume event bracket lower end <= {se!r}", isinstance(br[0], (int, float)) and br[0] <= se + 1e-12, br)
        for k, v in vol.items():
            if k.endswith("bracket_mm") and isinstance(v, list) and v:
                g.row(f"volume event {k} lower end <= {se!r}", v[0] <= se + 1e-12, v[0])
        block = r.stdout.split(f"{c.get('id')}  [", 1)[-1].split("\n\n", 1)[0]
        for line in block.splitlines():
            s = line.strip()
            if s.startswith("volume event:") or s.startswith("interference:"):
                for m in re.finditer(r"bracket \[(" + NUM + r"), (" + NUM + r")\]", s):
                    g.row(f"printed bracket lower end <= {se!r} ({s[:14]})", float(m.group(1)) <= se + 1e-12,
                          m.group(1))
        if a.get("decision"):
            g.row(f"decision {a['decision']}", c.get("decision") in a["accept"], c.get("decision"))
            g.row("first entry not reported", c.get("first_event") is None, c.get("first_event"))
            s = ((c.get("earliest_event") or {}).get("pose") or {}).get("s_mm")
            lo, hi = a["earliest_open_interval_mm"]
            g.row(f"earliest inside ({lo}, {hi})", isinstance(s, (int, float)) and lo < s < hi, s)
        rp = runs / f"{cid}.replay.json"
        rr, _ = R16.run(["replay", res_p, "--recheck", "--json", rp], runs, f"{cid}.replay")
        g.row("replay --recheck exit 0", rr.returncode == 0, rr.returncode)
        kind = "MATCH" if all(x["ok"] for x in g.rows) else "MISMATCH"
        results[cid] = {"grade": kind, "exit": r.returncode, "decision": c.get("decision"), "seconds": secs, "rows": g.rows}
        bad = [x for x in g.rows if not x["ok"]]
        print(f"{kind:<10} {cid:<16} {c.get('decision')!s:<10} exit {r.returncode} {secs:5.1f}s" +
              (f"   [{'; '.join(x['what'] + ' -> ' + str(x['got'])[:60] for x in bad[:3])}]" if bad else ""), flush=True)
    counts = {}
    for v in results.values():
        counts[v["grade"]] = counts.get(v["grade"], 0) + 1
    (out / "results.json").write_text(json.dumps({"summary": {"grades": counts, "seal_verified": seal},
                                                  "cases": results}, indent=1, default=str) + "\n")
    print(json.dumps({"grades": counts, "seal_verified": seal}))
    return 0 if not counts.get("MISMATCH") and seal and all(seal.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
