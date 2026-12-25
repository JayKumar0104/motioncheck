# Phase 17 analytic answers, addendum: solids inside each other

Exact fractions, sealed before the containment fix was written or run. Drawings: `cases17b.py`; rule and model:
`derive17.py`, `derive17b.py`.

The keys of ANSWERS17.md apply to every check. In addition, for every pair of a move:

- cover: `pairs[].separated_to_mm` is not after the pair's first contact, and `pairs[].above_fail_line_to_mm` is not after its first
  station below the FAIL line. A pair without either may be reported apart to the end of the stroke.
- bound: `lower_bound_mm` is not above the true smallest distance of the check (every check, moves and static).
- volume: where a pair shares material at the station of its witness, the reported common volume is the true one within the
  measured volume error (0.5 percent), never more.

## swallow (frame none, variants v0, v3)

| check | decision | smallest distance | below the FAIL line from | first contact per pair | overlap |
|---|---|---|---|---|---|
| peg | FAIL | 0 | 5.506 a/b | a|b: 6 | yes |
| peg_wall | FAIL | 0 | 5.506 a/b | a|b: 6, a|c: 24 | yes |
| peg_end | FAIL | 0 | 5.506 a/b | a|b: 6 | yes |
| peg_neg | FAIL | 0 | - | a|b: 6 | yes |
| rev | FAIL | 0 | 9.506 a/b | a|b: 10 | yes |
| off | FAIL | 0 | 5.5060003 a/b | a|b: 6.0000003 | yes |
| off_n | FAIL | 0 | 5.5060003 a/b | a|b: 6.0000003 | yes |
| group | FAIL | 0 | 5.506 m/b | a|b: none, a|c: 27, m|b: 6, m|c: none | yes |
| plate | FAIL | 0 | 9.466 a/b | a|b: 9.96 | yes |
| speck | FAIL | 0 | - | a|b: 9.96 | yes |
| speck_low | FAIL | 0 | 9.9598 a/b | a|b: 9.96 | yes |
| flush | FAIL | 0 | 5.506 a/b | a|b: 6 | yes |
| flush_low | FAIL | 0 | 5.9998 a/b | a|b: 6 | yes |
| bore | UNDECIDED | 0.0005 | - | a|b: none | no |
| two | FAIL | 0 | 5.506 a/b2 | a|b: none, a|b2: 6 | yes |
| cup | FAIL | 0 | 8.506 a/b | a|b: 9 | yes |
| cup_ok | PASS | 1.4 | - | a|b: none | no |
| tunnel | PASS | 1.4 | - | a|b: none | no |
| tunnel_n | PASS | 1.4 | - | a|b: none | no |
| void_ok | PASS | 0.7 | - | a|b: none | no |
| void_hit | FAIL | 0 | 1.006 a/b | a|b: 1.5 | yes |
| into | FAIL | 0 | 8.506 a/b | a|b: 9 | yes |
| out_of | FAIL | 0 | 0 a/b | a|b: 0 | yes |
| within | PASS | 1 | - | a|b: none | no |
| beside | PASS | 0.6 | - | a|b: none | no |

## swallow_r3 (frame r3, variants v0)

| check | decision | smallest distance | below the FAIL line from | first contact per pair | overlap |
|---|---|---|---|---|---|
| peg | FAIL | 0 | 5.506 a/b | a|b: 6 | yes |
| peg_wall | FAIL | 0 | 5.506 a/b | a|b: 6, a|c: 24 | yes |
| peg_end | FAIL | 0 | 5.506 a/b | a|b: 6 | yes |
| peg_neg | FAIL | 0 | - | a|b: 6 | yes |
| rev | FAIL | 0 | 9.506 a/b | a|b: 10 | yes |
| off | FAIL | 0 | 5.5060003 a/b | a|b: 6.0000003 | yes |
| off_n | FAIL | 0 | 5.5060003 a/b | a|b: 6.0000003 | yes |
| group | FAIL | 0 | 5.506 m/b | a|b: none, a|c: 27, m|b: 6, m|c: none | yes |
| plate | FAIL | 0 | 9.466 a/b | a|b: 9.96 | yes |
| speck | FAIL | 0 | - | a|b: 9.96 | yes |
| speck_low | FAIL | 0 | 9.9598 a/b | a|b: 9.96 | yes |
| flush | FAIL | 0 | 5.506 a/b | a|b: 6 | yes |
| flush_low | FAIL | 0 | 5.9998 a/b | a|b: 6 | yes |
| bore | UNDECIDED | 0.0005 | - | a|b: none | no |
| two | FAIL | 0 | 5.506 a/b2 | a|b: none, a|b2: 6 | yes |
| cup | FAIL | 0 | 8.506 a/b | a|b: 9 | yes |
| cup_ok | PASS | 1.4 | - | a|b: none | no |
| tunnel | PASS | 1.4 | - | a|b: none | no |
| tunnel_n | PASS | 1.4 | - | a|b: none | no |
| void_ok | PASS | 0.7 | - | a|b: none | no |
| void_hit | FAIL | 0 | 1.006 a/b | a|b: 1.5 | yes |
| into | FAIL | 0 | 8.506 a/b | a|b: 9 | yes |
| out_of | FAIL | 0 | 0 a/b | a|b: 0 | yes |
| within | PASS | 1 | - | a|b: none | no |
| beside | PASS | 0.6 | - | a|b: none | no |

## swallow_st (frame rz37, variants v0, v3)

| check | decision | smallest distance | below the FAIL line from | first contact per pair | overlap |
|---|---|---|---|---|---|
| in | FAIL | a|b: 0 | | | a|b: 3.375 mm3 |
| flush | FAIL | a|b: 0 | | | a|b: 63.952011999 mm3 |
| flush_low | FAIL | a|b: 0 | | | a|b: 63.952011999 mm3 |
| bore | FAIL | a|b: 0.0005 | | | a|b: 0 mm3 |
| bore_low | UNDECIDED | a|b: 0.0005 | | | a|b: 0 mm3 |
| void | PASS | a|b: 1.4 | | | a|b: 0 mm3 |
| void_near | FAIL | a|b: 0.3 | | | a|b: 0 mm3 |
| around | FAIL | a|b: 0 | | | a|b: 56 mm3 |
| shells | FAIL | a|b: 0 | | | a|b: 56 mm3 |
| two | FAIL | a|b: 17.08800749063, a|b2: 0 | | | a|b: 0 mm3, a|b2: 3.375 mm3 |

Totals: 60 checks: FAIL 44, PASS 13, UNDECIDED 3.
