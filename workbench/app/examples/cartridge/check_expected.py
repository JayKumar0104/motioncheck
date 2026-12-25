"""Compare a sensor-cartridge example run with expected.json.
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
    return isinstance(a, (int, float)) and not isinstance(a, bool) and abs(a - b) <= tol


def leaf(name):
    return str(name or "").split(":", 1)[-1].rsplit("/", 1)[-1]


for name, sha in exp["inputs_sha256"].items():
    got = hashlib.sha256(open(os.path.join(HERE, name), "rb").read()).hexdigest()
    row(f"input {name} sha256 {sha[:16]}", got == sha, got[:16])
if sys.argv[1:] == ["--inputs"]:
    bad = [r for r in rows if not r[1]]
    for name, ok, got in rows:
        print(f"  {'ok  ' if ok else 'FAIL'}  {name}   [{got}]")
    sys.exit(2 if bad else 0)

out = os.path.abspath(sys.argv[1])
tol = exp["tol_mm"]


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


def requirement(res, rid):
    r = [x for x in res.get("requirements") or [] if x.get("id") == rid]
    r = r[0] if r else {}
    pairs = (r.get("result") or {}).get("pairs") or [{}]
    return r, pairs[0]


def operation(res):
    ops = [o for p in res.get("procedures") or [] for o in p.get("operations") or [] if o.get("id") == "extract"]
    o = ops[0] if ops else {}
    return o, ((o.get("requirement") or {}).get("result") or {})


# revision A: the FAIL
e = exp["revA"]
res = load("revA.json")
row(f"rev A: project exit {e['project_exit']}", code("check_revA") == e["project_exit"], code("check_revA"))
r, p = requirement(res, "keepout")
row(f"rev A: keepout {e['keepout']['verdict']} at {e['keepout']['distance_mm']} mm",
    r.get("overall") == e["keepout"]["verdict"] and near(p.get("distance_mm"), e["keepout"]["distance_mm"], tol),
    (r.get("overall"), p.get("distance_mm")))
o, res_op = operation(res)
ex = e["extract"]
row(f"rev A: extract {ex['verdict']}", o.get("overall") == ex["verdict"], o.get("overall"))
fv, ca = res_op.get("first_violation") or {}, res_op.get("closest_approach") or {}
lo, hi = ex["first_violation"]["travel_mm"]
row(f"rev A: first violation {ex['first_violation']['moving']} / {ex['first_violation']['obstacle']} at s in "
    f"[{lo:.6f}, {hi:.6f}]", leaf(fv.get("moving")) == ex["first_violation"]["moving"]
    and leaf(fv.get("obstacle")) == ex["first_violation"]["obstacle"] and isinstance(fv.get("travel_mm"), (int, float))
    and lo - tol <= fv["travel_mm"] <= hi + tol, (fv.get("moving"), fv.get("obstacle"), fv.get("travel_mm")))
row(f"rev A: limiting {ex['closest_approach']['moving']} / {ex['closest_approach']['obstacle']} "
    f"{ex['closest_approach']['distance_mm']} mm (a different pair, later in the stroke)",
    leaf(ca.get("moving")) == ex["closest_approach"]["moving"] and leaf(ca.get("obstacle")) ==
    ex["closest_approach"]["obstacle"] and near(ca.get("distance_mm"), ex["closest_approach"]["distance_mm"], tol),
    (ca.get("moving"), ca.get("obstacle"), ca.get("distance_mm"), ca.get("travel_mm")))

# revision B: the edit
e = exp["revB"]
res = load("revB.json")
row(f"rev B: project exit {e['project_exit']}", code("check_revB") == e["project_exit"], code("check_revB"))
r, p = requirement(res, "keepout")
row(f"rev B: keepout {e['keepout']['verdict']} at {e['keepout']['distance_mm']} mm",
    r.get("overall") == e["keepout"]["verdict"] and near(p.get("distance_mm"), e["keepout"]["distance_mm"], tol),
    (r.get("overall"), p.get("distance_mm")))
o, res_op = operation(res)
ex = e["extract"]
ca = res_op.get("closest_approach") or {}
row(f"rev B: extract {ex['verdict']}", o.get("overall") == ex["verdict"], o.get("overall"))
row(f"rev B: lowest {ex['closest_approach']['distance_mm']} mm ({ex['closest_approach']['moving']} / "
    f"{ex['closest_approach']['obstacle']})", leaf(ca.get("moving")) == ex["closest_approach"]["moving"]
    and leaf(ca.get("obstacle")) == ex["closest_approach"]["obstacle"]
    and near(ca.get("distance_mm"), ex["closest_approach"]["distance_mm"], tol),
    (ca.get("moving"), ca.get("obstacle"), ca.get("distance_mm")))
lb = ca.get("certified_lower_bound_mm")
row(f"rev B: every position proved >= {ex['certified_lower_bound_min_mm']} (floor + band)",
    isinstance(lb, (int, float)) and lb >= ex["certified_lower_bound_min_mm"], lb)
row("rev B: no first violation", not res_op.get("first_violation"), res_op.get("first_violation"))

# the borderline question
e = exp["borderline"]
res = load("borderline.json")
row(f"borderline: project exit {e['project_exit']}", code("check_borderline") == e["project_exit"],
    code("check_borderline"))
r, p = requirement(res, "rear_gap")
row(f"borderline: rear_gap {e['rear_gap']['verdict']} at {e['rear_gap']['distance_mm']} mm",
    r.get("overall") == e["rear_gap"]["verdict"] and near(p.get("distance_mm"), e["rear_gap"]["distance_mm"], tol),
    (r.get("overall"), p.get("distance_mm")))

# witnesses re-measured from the STEP files
for rev in ("revA", "revB"):
    sm = load(f"{rev}.replay.json").get("summary") or {}
    agree = sm.get("witnesses", 0) > 0 and sm.get("disagree", 1) == 0 and sm.get("not_replayable", 1) == 0
    row(f"replay {rev}: every witness re-measured and agrees", agree and code(f"replay_{rev}") == exp["replay"][rev],
        {k: sm.get(k) for k in ("witnesses", "agree", "disagree", "not_replayable")})

for name, ok, got in rows:
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}   [{got}]")
bad = sum(1 for _, ok, _ in rows if not ok)
print("cartridge example: " + ("as expected" if not bad else f"{bad} check(s) differ from expected.json"))
sys.exit(0 if not bad else 1)
