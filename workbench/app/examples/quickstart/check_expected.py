"""Compare a quick-example run with expected.json. usage: bin/py check_expected.py RESULT.json REPLAY.json EXIT_CODE REPLAY_EXIT"""
import json
import os
import sys

res, rep = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
code, rcode = int(sys.argv[3]), int(sys.argv[4])
exp = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "expected.json")))
ops = {o["id"]: o for p in res.get("procedures", []) for o in p["operations"]}
rows = [("project exit code", code == exp["project_exit_code"], code)]
for oid, e in exp["operations"].items():
    o = ops.get(oid) or {}
    rows.append((f"{oid}: {e['overall']}", o.get("overall") == e["overall"], o.get("overall")))
    if "first_failure_s_mm" in e:
        fv = ((o.get("requirement") or {}).get("result") or {}).get("first_violation") or {}
        s = fv.get("travel_mm")
        rows.append((f"{oid}: first violation at s = {e['first_failure_s_mm']} +/- {e['first_failure_tol_mm']}",
                     s is not None and abs(s - e["first_failure_s_mm"]) <= e["first_failure_tol_mm"], s))
        ca = ((o.get("requirement") or {}).get("result") or {}).get("closest_approach") or {}
        d = ca.get("distance_mm")
        rows.append((f"{oid}: lowest distance {e['min_distance_mm']}",
                     d is not None and abs(d - e["min_distance_mm"]) <= e["min_distance_tol_mm"], d))
summ = rep.get("summary") or {}
agree = rcode == 0 and summ.get("disagree", 1) == 0 and summ.get("not_replayable", 1) == 0
rows.append(("replay: every witness re-measured and agrees", agree == exp["replay"]["all_agree"] and rcode == exp["replay"]["exit_code"],
             {k: summ.get(k) for k in ("witnesses", "agree", "disagree", "not_replayable")}))
for name, ok, got in rows:
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}   [{got}]")
bad = sum(1 for _, ok, _ in rows if not ok)
print("quick example: " + ("as expected" if not bad else f"{bad} check(s) differ from expected.json"))
sys.exit(0 if not bad else 1)
