"""Phase 16 rc2 addendum 2 (after QA rc1 key C2-04): every reported bracket lower end must lie at or before
the analytic first overlap (never inside it). New case: ribA (QA's fixture geometry: rail0 with the rib at 2.12).
The other cases reuse the sealed definitions of cases16.py and cases16_rc2.py unchanged. Pure geometry."""
from __future__ import annotations

import cases16 as C
import cases16_rc2 as C2

CASES = {
    "ribA": C.rail_case([C.rib(2.12)], what="QA c2_ribA: rail0 with the rib at 2.12 (entry 2.108)"),
}
for k in ("rail0", "rail1", "rail2", "rail_off", "rail_shift", "rail_nx", "rail_py", "rail_pz", "rail_rz30", "rail_r2",
          "rail_w05", "rail_w02", "rail_w01", "rail_d01", "rail_rep3", "rail_rep_close", "rail_rev", "rail_negst",
          "rail_F05", "group_rail", "needle0", "needle_r3", "oblique"):
    CASES[k] = C.CASES[k]
for k in ("block", "skew", "land", "two", "comb0push"):
    CASES[k] = C2.CASES[k]
