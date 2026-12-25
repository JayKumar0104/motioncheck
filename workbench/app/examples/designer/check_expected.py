"""Compare a designer-example run with expected.json.
usage: bin/py check_expected.py OUT_DIR      (OUT_DIR as written by run.sh)
       bin/py check_expected.py --inputs     (only verify the STEP files against their hashes)"""
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
exp = json.load(open(os.path.join(HERE, "expected.json")))
rows = []


def row(name, ok, got):
    rows.append((name, bool(ok), got))


def near(a, b, tol):
    return isinstance(a, (int, float)) and abs(a - b) <= tol


for name, sha in exp["inputs_sha256"].items():
    got = hashlib.sha256(open(os.path.join(HERE, name), "rb").read()).hexdigest()
    row(f"input {name} sha256 {sha[:16]}", got == sha, got[:16])
if sys.argv[1:] == ["--inputs"]:
    bad = [r for r in rows if not r[1]]
    for name, ok, got in rows:
        print(f"  {'ok  ' if ok else 'FAIL'}  {name}   [{got}]")
    sys.exit(2 if bad else 0)

out = os.path.abspath(sys.argv[1])


def load(name):
    try:
        return json.load(open(os.path.join(out, name)))
    except (OSError, ValueError):
        return {}


def code(name):
    try:
        return int(open(os.path.join(out, "logs", name + ".exit")).read())
    except (OSError, ValueError):
        return None


def operation(res):
    ops = [o for p in res.get("procedures") or [] for o in p.get("operations") or [] if o.get("id") == "lower_module"]
    o = ops[0] if ops else {}
    req = o.get("requirement") or {}
    return o, req, req.get("result") or {}


def items(req):
    return {(i.get("label") or ""): i for i in req.get("items") or []}


# revision A: the FAIL a designer inspects
e = exp["revA"]
o, req, res = operation(load("revA.json"))
fv, ca = res.get("first_violation") or {}, res.get("closest_approach") or {}
dim = (res.get("summary") or {}).get("dimension") or {}
row(f"rev A: project exit {e['project_exit_code']}", code("check_revA") == e["project_exit_code"], code("check_revA"))
row(f"rev A: lower_module {e['overall']}", o.get("overall") == e["overall"], o.get("overall"))
row(f"rev A: blocked by {e['blocking_part']}", fv.get("obstacle") == e["blocking_part"], fv.get("obstacle"))
row(f"rev A: first violation at s = {e['first_failure_s_mm']} +/- {e['first_failure_tol_mm']}",
    near(fv.get("travel_mm"), e["first_failure_s_mm"], e["first_failure_tol_mm"]), fv.get("travel_mm"))
row(f"rev A: lowest distance {e['lowest_distance_mm']} (contact and overlap)",
    near(ca.get("distance_mm"), e["lowest_distance_mm"], e["tol_mm"]), ca.get("distance_mm"))
row(f"rev A: margin {e['margin_mm']}", near((req.get("margin") or {}).get("margin_mm"), e["margin_mm"], e["tol_mm"]),
    (req.get("margin") or {}).get("margin_mm"))
c = e["change"]
row(f"rev A: change: move the {c['part']} face {c['change_mm']} mm toward {c['direction']} ({c['overlap_mm']} mm overlap)",
    dim.get("part") == c["part"] and dim.get("axis") == c["axis"] and dim.get("direction") == c["direction"]
    and near(dim.get("overlap_mm"), c["overlap_mm"], 1e-3) and near(dim.get("change_mm"), c["change_mm"], 1e-3),
    {k: dim.get(k) for k in ("part", "axis", "direction", "overlap_mm", "change_mm")})
hi = items(req).get("module / housing") or {}
row(f"rev A: module / housing lowest {e['housing_lowest_distance_mm']} (PASS)",
    hi.get("status") == "PASS" and near(hi.get("value_mm"), e["housing_lowest_distance_mm"], e["tol_mm"]),
    (hi.get("status"), hi.get("value_mm")))

# revision B: the fix
e = exp["revB"]
o, req, res = operation(load("revB.json"))
ca = res.get("closest_approach") or {}
row(f"rev B: project exit {e['project_exit_code']}", code("check_revB") == e["project_exit_code"], code("check_revB"))
row(f"rev B: lower_module {e['overall']}", o.get("overall") == e["overall"], o.get("overall"))
row(f"rev B: lowest distance {e['lowest_distance_mm']} (module / cable_clip)",
    ca.get("obstacle") == "cable_clip" and near(ca.get("distance_mm"), e["lowest_distance_mm"], e["tol_mm"]),
    (ca.get("obstacle"), ca.get("distance_mm")))
row(f"rev B: margin +{e['margin_mm']}", near((req.get("margin") or {}).get("margin_mm"), e["margin_mm"], e["tol_mm"]),
    (req.get("margin") or {}).get("margin_mm"))
lb = ca.get("certified_lower_bound_mm")
row(f"rev B: every position proved >= {e['proved_at_least_mm']} (floor + band)",
    isinstance(lb, (int, float)) and lb >= e["proved_at_least_mm"], lb)

# the comparison: what was recorded before and after. No file of this version credits a repair
e = exp["compare"]
cmp_ = load("A_to_B.json")
sm = cmp_.get("summary") or {}
row(f"compare: exit {e['exit_code']}", code("compare") == e["exit_code"], code("compare"))
row(f"compare: FAIL before and PASS after ({', '.join(e['fail_to_pass'])}), {e['new_failures']} new failures, no repair credited",
    sm.get("verified_fixes") == e["verified_fixes"] and sm.get("fail_to_pass") == e["fail_to_pass"]
    and sm.get("new_failures") == e["new_failures"], (sm.get("verified_fixes"), sm.get("fail_to_pass"), sm.get("new_failures")))

# witnesses re-measured from the STEP files
e = exp["replay"]
for rev in ("revA", "revB"):
    sm = load(f"{rev}.replay.json").get("summary") or {}
    agree = sm.get("witnesses", 0) > 0 and sm.get("disagree", 1) == 0 and sm.get("not_replayable", 1) == 0
    row(f"replay {rev}: every witness re-measured and agrees",
        agree == e["all_agree"] and code(f"replay_{rev}") == e["exit_code"],
        {k: sm.get(k) for k in ("witnesses", "agree", "disagree", "not_replayable")})

for name, ok, got in rows:
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}   [{got}]")
bad = sum(1 for _, ok, _ in rows if not ok)
print("designer example: " + ("as expected" if not bad else f"{bad} check(s) differ from expected.json"))
sys.exit(0 if not bad else 1)
