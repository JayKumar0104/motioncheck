# Sealed expectations

| seal | sealed | covers | where |
|---|---|---|---|
| Phase 14 | 2026-12-20T07:24:04Z, before any motioncheck-core check run | `tests/expected/quickstart.json` (514e0cd2…5652), `tests/fixtures/make_gauges.py` (d62e76f2…6652), `examples/quickstart/quickstart.core.toml` (ee1c2918…aac), the Phase 14 `policy.py` of that hour (60acb11e…c50), and internal-only material that is not shipped | the seal file is kept with the internal material and in the Phase 14 review archive; the first three files above are byte-identical to it in this release |
| Phase 15 | `SEAL15.txt` | `tests/expected/phase15_examples.json` (precise rows: certified bound vs measurement, first event vs limiting case, replay scope and recheck) | this folder |

`mccore/policy.py` changed after the Phase 14 seal, inside Phase 14 (the audit fix A09 "FAIL iff measured < floor −
band − guard"); its released bytes since then are 2d6def4d…a2. The sealed quickstart expectations are evaluated
unchanged as the historical score; Phase 14 erratum E1 (a bound, not a measurement) is resolved by the Phase 15 rows,
not by editing the sealed file.
