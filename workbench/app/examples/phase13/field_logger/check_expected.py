"""Compare a run.sh output folder with EXPECTED.md (as frozen) and EXPECTED_ERRATA.md (FL-E1, FL-E2).

Reads the checker's result and comparison JSON only; prints one line per expectation and exits 1 on any miss."""
import json
import sys
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from workbench.server.stackcalc import service  # noqa: E402

out = Path(sys.argv[1])
A = json.loads((out / "revA.json").read_text())
B = json.loads((out / "revB.json").read_text())
L = json.loads((out / "revB_lowered.json").read_text())
bad = []


def verdicts(d):
    v = {r["id"]: r["verdict"] for r in d.get("requirements", [])}
    for pr in d.get("procedures", []):
        for op in pr.get("operations", []):
            v[op["id"]] = op["verdict"]
    return v


def expect(what, got, want):
    ok = got == want
    print(("ok   " if ok else "MISS ") + f"{what}: {got!r}" + ("" if ok else f" (expected {want!r})"))
    if not ok:
        bad.append(what)


va, vb = verdicts(A), verdicts(B)
for k in ("board_mounts", "c1_to_cover", "install_pcb", "insert_usb_plug", "driver_screw_2"):
    expect(f"rev A {k}", va.get(k), "FAIL")
expect("rev A remove_cover (FL-E1: the checker's near-seat rule)", va.get("remove_cover"), "FAIL")
# what rests on a curved part is INCONCLUSIVE on the command line, and the checker's own word for it is PASS (../../../README.md, "Reading a result")
open_ = {x["id"].split("/")[-1]: x for x in (B.get("not_proven") or {}).get("checks") or []}
for k in ("board_mounts", "c1_to_cover", "install_pcb", "insert_usb_plug", "driver_screw_2", "remove_cover"):
    expect(f"rev B {k}", (vb.get(k), (open_.get(k) or {}).get("checker_verdict")), ("INCONCLUSIVE", "PASS") if k in open_ else ("PASS", None))
expect("rev B: the hole pattern rests on no curved search", "board_mounts" in open_, False)
cmp_ = B.get("comparison") or {}
moved = sorted((cmp_.get("summary") or {}).get("fail_to_pass") or [])
six = ["board_mounts", "c1_to_cover", "checks/install_pcb", "checks/insert_usb_plug", "checks/driver_screw_2", "checks/remove_cover"]
expect("rev A -> rev B: FAIL before and PASS after, of those that are proven", moved, sorted(x for x in six if x.split("/")[-1] not in open_))
after = {r.get("id"): (r.get("overall") or {}).get("after") for r in cmp_.get("requirements") or []}
expect("rev A -> rev B: none of the six fails any more", sorted(x for x in six if after.get(x) == "FAIL"), [])
lcmp = L.get("comparison") or {}
row = next((r for r in lcmp.get("requirements", []) if r.get("id") == "c1_to_cover"), {})
expect("floor-lowered control: c1_to_cover has another requirement than before",
       (row.get("definition_changed"), [(c.get("field"), c.get("before"), c.get("after")) for c in row.get("definition_changes") or []]), (True, [("min_clearance_mm", 0.5, 0.1)]))
expect("floor-lowered control: nothing is counted as FAIL before and PASS after", (lcmp.get("summary") or {}).get("fail_to_pass"), [])

for name, margin, outcome in (("cover_rib_to_c1_worst_case", Fraction(-3, 50), "violates"),
                              ("cover_rib_to_c1_lowprofile", Fraction(7, 50), "clears")):
    p = HERE / "stacks" / f"{name}.stack.toml"
    c = service.compute(p.read_text(), stem=name)
    expect(f"stack {name} margin", Fraction(c["result"]["margin"]["exact"]), margin)
    expect(f"stack {name} outcome", c["result"]["outcome"], outcome)
    expect(f"stack {name} verification", c["verification"]["status"], "agrees")
print("field logger: " + ("ALL HOLD" if not bad else f"{len(bad)} MISS(ES): " + ", ".join(bad)))
sys.exit(1 if bad else 0)
