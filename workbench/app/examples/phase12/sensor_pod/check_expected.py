"""Compare a run of examples/phase12/sensor_pod/run.sh with EXPECTED.md (and EXPECTED_ERRATA.md). Exit 0 when every
intended outcome holds. Verdicts are read from the checker's result files only."""
import json
import os
import sys

out = sys.argv[1]
bad = []


def load(n):
    with open(os.path.join(out, n)) as fh:
        return json.load(fh)


def find(res, rid):
    for r in res.get("requirements") or []:
        if r["id"] == rid:
            return r
    for p in res.get("procedures") or []:
        for o in p.get("operations") or []:
            if f"{p['id']}/{o['id']}" == rid:
                return o
    raise KeyError(rid)


def expect(cond, what):
    print(("  ok    " if cond else "  FAIL  ") + what)
    if not cond:
        bad.append(what)


def margin(x):
    q = x.get("requirement") or x
    return (q.get("margin") or {}).get("margin_mm")


a, b, low = load("revA.json"), load("revB.json"), load("revB_lowered.json")
expect(find(a, "connector_to_lid")["verdict"] == "FAIL", "rev A connector_to_lid FAIL")
expect(abs(margin(find(a, "connector_to_lid")) - (-0.3)) < 1e-6, "rev A connector_to_lid margin -0.300 (gap 0.200 vs 0.5)")
op = find(a, "checks/remove_battery")
expect(op["verdict"] == "FAIL", "rev A remove_battery FAIL")
ff = ((op.get("requirement") or {}).get("result") or {}).get("first_violation") or {}
s0 = ff.get("stroke_mm", ff.get("s_from"))
expect(s0 is not None and 0.69 <= float(s0) <= 0.72, f"rev A first violation near s 0.7 (got {s0})")
expect(find(b, "connector_to_lid")["verdict"] == "PASS", "rev B connector_to_lid PASS")
expect(abs(margin(find(b, "connector_to_lid")) - 0.9) < 1e-6, "rev B connector_to_lid margin +0.900")
# the housing is curved, and the command line has no second run that proves what its kernel measured (README.md): it states INCONCLUSIVE and names the checker's own word
rb = find(b, "checks/remove_battery")
expect((rb["verdict"], rb.get("checker_verdict")) == ("INCONCLUSIVE", "PASS"), "rev B remove_battery: the checker's word is PASS; not proven, so it is INCONCLUSIVE")
expect(abs(margin(find(b, "checks/remove_battery")) - 0.5) < 1e-6, "rev B remove_battery margin +0.500 (0.8 vs 0.3)")
expect(((b.get("comparison") or {}).get("summary") or {}).get("fail_to_pass") == ["connector_to_lid"], "rev A -> rev B: connector_to_lid FAIL before and PASS after")
row = next((r for r in ((b.get("comparison") or {}).get("requirements") or []) if r.get("id") == "checks/remove_battery"), {})
expect([(row.get("overall") or {}).get(k) for k in ("before", "after")] == ["FAIL", "INCONCLUSIVE"], "rev A -> rev B: remove_battery FAIL before and INCONCLUSIVE after")
lc = json.dumps(low.get("comparison") or {})
expect("requirement_changed" in lc, "control (floor lowered): connector_to_lid is requirement_changed")
expect((low.get("comparison") or {}).get("same_project") is False and ((low.get("comparison") or {}).get("summary") or {}).get("fail_to_pass") == [],
       "control: another project file, so nothing is counted, not even remove_battery")
print("= intended outcomes: " + ("ALL HOLD" if not bad else f"{len(bad)} DO NOT HOLD"))
sys.exit(1 if bad else 0)
