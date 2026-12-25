# Phase 17 analytic answers (exact fractions; sealed before the Phase 17 code ran on them)

Stations and distances are those of the case's own frame; they are invariant under the sheet's frame. See
`derive17.py` for the rule and `cases17.py` for the drawings.

Keys applied to every check (the grader computes with fractions and the exact model of `derive17.py`, never mccore):

- decision in `accept`; exit code of the sheet from its decisions.
- threshold / volume event: absent where the answer is null, otherwise present, its pair among the pairs of the first true
  crossing (or every such pair named beside it), station at or after the crossing, bracket lower end at or before it. With
  `at_start` the station and the bracket are exactly the stroke's own start. `established: true` must be reported so;
  null means either. An event reported as established must contain the true crossing in a bracket no wider than 1e-5.
- contact event: present / absent / optional; station not before `contact_not_before`; an established bracket starts at or
  before `contact_low_end_at_most`.
- smallest distance: no reported distance is below the true minimum by more than 2e-8 (2e-7 below 1e-6). Where the
  minimum lies at a stroke end (`at_end`) the lowest measured distance is that minimum, at that end.
- closest pose: with every distance above the search distance (`above_search_distance`) the record says that the closest pose
  is not established (`limiting_event.closest_pose_established` false, the text says so) and never calls the reported
  distance an exact minimum; otherwise it is true.
- in stroke: every station, bracket end and range in the check record, in the core's probe record and in the printed text is
  finite, ordered and inside the declared stroke.
- distances belong to their stations: every distance the core reports with a station and a pair equals the exact model's
  distance of that pair at that station within the uncertainty.
- decision and events agree: a threshold event exists exactly when a reading of the check is below the FAIL line beyond its
  uncertainty (exact decimals); a FAIL without interference or containment has one; with a FAIL line at or below 0 there
  is none.
- printed relations hold for the printed numbers (inside the band, below / at or above a line, uncertainty), and every
  printed common volume names its source.
- variants of a sheet (order of obstacles, members, parts, part tables) give the same decisions, stations, brackets,
  distances and pairs.
- `replay` and `replay --recheck` of every sheet exit 0.

## ends (frame none, variants v0)

| check | decision | smallest distance | first true crossing of the FAIL line | first overlap | contact |
|---|---|---|---|---|---|
| fu_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| fu_p_f | FAIL | 0.4939999 | 0.9999995 (a/b) | - | absent |
| fd_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| fd_p_f | FAIL | 0.4939999 | 1.0000003 (a/b) | - | absent |
| bd_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| bd_p_f | FAIL | 0.4939999 | 0.0000004 (a/b) | - | absent |
| bu_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| bu_p_f | FAIL | 0.4939999 | -0.0000004 (a/b) | - | absent |
| mfo_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| mfo_p_f | FAIL | 0.4939999 | -0.5000005 (a/b) | - | absent |
| mfi_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| mfi_p_f | FAIL | 0.4939999 | -0.4999997 (a/b) | - | absent |
| mbo_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| mbo_p_f | FAIL | 0.4939999 | -0.9999996 (a/b) | - | absent |
| mbi_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| mbi_p_f | FAIL | 0.4939999 | -1.0000004 (a/b) | - | absent |
| fu_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| fu_n_f | FAIL | 0.4939999 | 0.9999995 (a/b) | - | absent |
| fd_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| fd_n_f | FAIL | 0.4939999 | 1.0000003 (a/b) | - | absent |
| bd_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| bd_n_f | FAIL | 0.4939999 | 0.0000004 (a/b) | - | absent |
| bu_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| bu_n_f | FAIL | 0.4939999 | -0.0000004 (a/b) | - | absent |
| mfo_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| mfo_n_f | FAIL | 0.4939999 | -0.5000005 (a/b) | - | absent |
| mfi_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| mfi_n_f | FAIL | 0.4939999 | -0.4999997 (a/b) | - | absent |
| mbo_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| mbo_n_f | FAIL | 0.4939999 | -0.9999996 (a/b) | - | absent |
| mbi_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| mbi_n_f | FAIL | 0.4939999 | -1.0000004 (a/b) | - | absent |
| dg_c | UNDECIDED | 0.4940002 | - | - | absent |
| dg_f | FAIL | 0.4939999 | 0.9999995 (a/b) | - | absent |

## ends_rz (frame rz37, variants v0)

| check | decision | smallest distance | first true crossing of the FAIL line | first overlap | contact |
|---|---|---|---|---|---|
| fu_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| fu_p_f | FAIL | 0.4939999 | 0.9999995 (a/b) | - | absent |
| fd_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| fd_p_f | FAIL | 0.4939999 | 1.0000003 (a/b) | - | absent |
| bd_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| bd_p_f | FAIL | 0.4939999 | 0.0000004 (a/b) | - | absent |
| bu_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| bu_p_f | FAIL | 0.4939999 | -0.0000004 (a/b) | - | absent |
| mfo_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| mfo_p_f | FAIL | 0.4939999 | -0.5000005 (a/b) | - | absent |
| mfi_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| mfi_p_f | FAIL | 0.4939999 | -0.4999997 (a/b) | - | absent |
| mbo_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| mbo_p_f | FAIL | 0.4939999 | -0.9999996 (a/b) | - | absent |
| mbi_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| mbi_p_f | FAIL | 0.4939999 | -1.0000004 (a/b) | - | absent |
| fu_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| fu_n_f | FAIL | 0.4939999 | 0.9999995 (a/b) | - | absent |
| fd_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| fd_n_f | FAIL | 0.4939999 | 1.0000003 (a/b) | - | absent |
| bd_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| bd_n_f | FAIL | 0.4939999 | 0.0000004 (a/b) | - | absent |
| bu_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| bu_n_f | FAIL | 0.4939999 | -0.0000004 (a/b) | - | absent |
| mfo_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| mfo_n_f | FAIL | 0.4939999 | -0.5000005 (a/b) | - | absent |
| mfi_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| mfi_n_f | FAIL | 0.4939999 | -0.4999997 (a/b) | - | absent |
| mbo_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| mbo_n_f | FAIL | 0.4939999 | -0.9999996 (a/b) | - | absent |
| mbi_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| mbi_n_f | FAIL | 0.4939999 | -1.0000004 (a/b) | - | absent |
| dg_c | UNDECIDED | 0.4940002 | - | - | absent |
| dg_f | FAIL | 0.4939999 | 0.9999995 (a/b) | - | absent |

## ends_r3 (frame r3, variants v0)

| check | decision | smallest distance | first true crossing of the FAIL line | first overlap | contact |
|---|---|---|---|---|---|
| fu_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| fu_p_f | FAIL | 0.4939999 | 0.9999995 (a/b) | - | absent |
| fd_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| fd_p_f | FAIL | 0.4939999 | 1.0000003 (a/b) | - | absent |
| bd_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| bd_p_f | FAIL | 0.4939999 | 0.0000004 (a/b) | - | absent |
| bu_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| bu_p_f | FAIL | 0.4939999 | -0.0000004 (a/b) | - | absent |
| mfo_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| mfo_p_f | FAIL | 0.4939999 | -0.5000005 (a/b) | - | absent |
| mfi_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| mfi_p_f | FAIL | 0.4939999 | -0.4999997 (a/b) | - | absent |
| mbo_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| mbo_p_f | FAIL | 0.4939999 | -0.9999996 (a/b) | - | absent |
| mbi_p_c | UNDECIDED | 0.4940002 | - | - | absent |
| mbi_p_f | FAIL | 0.4939999 | -1.0000004 (a/b) | - | absent |
| fu_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| fu_n_f | FAIL | 0.4939999 | 0.9999995 (a/b) | - | absent |
| fd_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| fd_n_f | FAIL | 0.4939999 | 1.0000003 (a/b) | - | absent |
| bd_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| bd_n_f | FAIL | 0.4939999 | 0.0000004 (a/b) | - | absent |
| bu_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| bu_n_f | FAIL | 0.4939999 | -0.0000004 (a/b) | - | absent |
| mfo_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| mfo_n_f | FAIL | 0.4939999 | -0.5000005 (a/b) | - | absent |
| mfi_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| mfi_n_f | FAIL | 0.4939999 | -0.4999997 (a/b) | - | absent |
| mbo_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| mbo_n_f | FAIL | 0.4939999 | -0.9999996 (a/b) | - | absent |
| mbi_n_c | UNDECIDED | 0.4940002 | - | - | absent |
| mbi_n_f | FAIL | 0.4939999 | -1.0000004 (a/b) | - | absent |
| dg_c | UNDECIDED | 0.4940002 | - | - | absent |
| dg_f | FAIL | 0.4939999 | 0.9999995 (a/b) | - | absent |

## spans (frame none, variants v0)

| check | decision | smallest distance | first true crossing of the FAIL line | first overlap | contact |
|---|---|---|---|---|---|
| sp7_c | UNDECIDED | 0.4940001 | - | - | absent |
| sp7_f | FAIL | 0.49399995 | 0.30000005 (a/b) | - | absent |
| sp8_f | FAIL | 0.4 | 0.1234567 (a/b) | - | absent |
| sp8_c | UNDECIDED | 0.4940001 | - | - | absent |
| sp9_p | PASS | 1 | - | - | absent |
| sp9_f | FAIL | 0.3 | 0.25 (a/b) | - | absent |
| sp12_p | PASS | 1 | - | - | absent |
| sp_out_c | UNDECIDED | 0.4940001 | - | - | absent |
| sp_out_f | FAIL | 0.3 | 0.00000042 (a/b) | - | absent |
| near_c | UNDECIDED | 0.4940002 | - | - | absent |
| near_f | FAIL | 0.4939999 | 0.99999951 (a/b) | - | absent |
| nz_c | UNDECIDED | 0.4940002 | - | - | absent |
| nz_f | FAIL | 0.4939999 | 125.4567895 (a/b) | - | absent |
| early_off | FAIL | 0.20000001 | 0.00000003 (a/b) | - | absent |
| stop1 | UNDECIDED | 0.0000004 | - | - | absent |
| touch_end | UNDECIDED | 0 | - | - | present |
| touch_start | UNDECIDED | 0 | - | - | present |
| ov_end | FAIL | 0 | - | 1.000000001 (a/b) | present |
| ov_start | FAIL | 0 | 0.0000004 (a/b) | 0.0000004 (a/b) | present |
| ov_neg | FAIL | 0 | - | 2.000000001 (a/b) | present |
| neg_line | UNDECIDED | 0.003 | - | - | absent |
| tf_pass | PASS | 0.0070004 | - | - | absent |
| tf_band | UNDECIDED | 0.006 | - | - | absent |
| pass_end | PASS | 0.5060114 | - | - | absent |
| pass_start | PASS | 0.5060114 | - | - | absent |
| big_f | FAIL | 49.7989 | 0.9998996 (a/b) | - | absent |
| big_c | UNDECIDED | 49.7992 | - | - | absent |
| ulp_lo_p | PASS | 1 | - | - | absent |
| ulp_lo_f | FAIL | 0.4939999 | 0.8999999 (a/b) | - | absent |
| ulp_hi_p | PASS | 1 | - | - | absent |
| ulp_hi_c | UNDECIDED | 0.4940002 | - | - | absent |
| long_c | UNDECIDED | 0.4940002 | - | - | absent |
| long_f | FAIL | 0.4939999 | 249.6666662 (a/b) | - | absent |
| step_mv | FAIL | 0.00000099 | 0.99999989 (a/b) | - | absent |
| step_mv1 | FAIL | 0.00000099 | 0.99999989 (a/b) | - | absent |

## inside (frame none, variants v0)

| check | decision | smallest distance | first true crossing of the FAIL line | first overlap | contact |
|---|---|---|---|---|---|
| hit | FAIL | 0 | 37.039 (a/b) | 37.133000001 (a/b) | present |
| hit_n | FAIL | 0 | 37.039 (a/b) | 37.133000001 (a/b) | present |
| lat_f | FAIL | 0.35 | 61.4143798628879851983 (a/b) | - | absent |
| lat_graze | FAIL | 0.4939 | 20.0730606841281705912 (a/b) | - | absent |
| lat_band | UNDECIDED | 0.5 | - | - | absent |
| lat_c | PASS | 0.6 | - | - | absent |
| two | FAIL | 0 | 19.8791961727542880513 (a/b) | 60.460000001 (a/c) | present |
| two_neg | FAIL | 0 | 4.76329617275428805137 (a/b) | 9.460000001 (a/c) | present |
| late | UNDECIDED | 0.4940002 | - | - | absent |
| free | PASS | 2 | - | - | absent |

## inside_r3 (frame r3, variants v0)

| check | decision | smallest distance | first true crossing of the FAIL line | first overlap | contact |
|---|---|---|---|---|---|
| hit | FAIL | 0 | 37.039 (a/b) | 37.133000001 (a/b) | present |
| hit_n | FAIL | 0 | 37.039 (a/b) | 37.133000001 (a/b) | present |
| lat_f | FAIL | 0.35 | 61.4143798628879851983 (a/b) | - | absent |
| lat_graze | FAIL | 0.4939 | 20.0730606841281705912 (a/b) | - | absent |
| lat_band | UNDECIDED | 0.5 | - | - | absent |
| lat_c | PASS | 0.6 | - | - | absent |
| two | FAIL | 0 | 19.8791961727542880513 (a/b) | 60.460000001 (a/c) | present |
| two_neg | FAIL | 0 | 4.76329617275428805137 (a/b) | 9.460000001 (a/c) | present |
| late | UNDECIDED | 0.4940002 | - | - | absent |
| free | PASS | 2 | - | - | absent |

## far (frame none, variants v0)

| check | decision | smallest distance | first true crossing of the FAIL line | first overlap | contact |
|---|---|---|---|---|---|
| far_end | PASS | 1.8 | - | - | absent |
| far_mid | PASS | 1.8 | - | - | absent |
| far_pruned | PASS | 1.8 | - | - | absent |
| far_ctl | PASS | 1.2 | - | - | absent |

## groups (frame none, variants v0, v1, v2, v3)

| check | decision | smallest distance | first true crossing of the FAIL line | first overlap | contact |
|---|---|---|---|---|---|
| g9 | UNDECIDED | 0.4940002 | - | - | absent |
| g9f | FAIL | 0.4939999 | 0.9999995 (a/b) | - | absent |
| tie | FAIL | 0.3 | 1.806 (a/b, m/c) | - | absent |
| tie_c | UNDECIDED | 0.4940002 | - | - | absent |
| tie_hit | FAIL | 0 | - | 2.300000001 (a/b, m/c) | present |
| copy3 | FAIL | 0.3 | 1.806 (m/c) | - | absent |
| copy8 | FAIL | 0.3 | 1.806 (m/c) | - | absent |
| mix | FAIL | 0 | 2.606 (m/c) | 3.100000001 (m/c) | present |
| two_ends | PASS | 0.6 | - | - | absent |

## static (frame none, variants v0, v3)

| check | decision | smallest distance | first true crossing of the FAIL line | first overlap | contact |
|---|---|---|---|---|---|
| leq | UNDECIDED | 0.5 | - | - | |
| leq_bdn | FAIL | 0.5 | a/b | - | |
| leq_bup | UNDECIDED | 0.5 | - | - | |
| leq_fup | FAIL | 0.5 | a/b | - | |
| leq_fdn | UNDECIDED | 0.5 | - | - | |
| neq | PASS | 0.5 | - | - | |
| neq_fup | UNDECIDED | 0.5 | - | - | |
| neq_fdn | PASS | 0.5 | - | - | |
| neq_bup | UNDECIDED | 0.5 | - | - | |
| neq_bdn | PASS | 0.5 | - | - | |
| tri0 | UNDECIDED | 0.5 | - | - | |
| tri1 | UNDECIDED | 0.5 | - | - | |
| tri2 | UNDECIDED | 0.5 | - | - | |
| tri3 | UNDECIDED | 0.5 | - | - | |
| tri4 | FAIL | 0.5 | a/b | - | |
| mm35 | FAIL | 0.35 | a/b | - | |
| mm49 | FAIL | 0.49 | a/b | - | |
| mm50 | UNDECIDED | 0.5 | - | - | |
| mm51 | PASS | 0.51 | - | - | |
| mm12 | PASS | 1.2 | - | - | |
| lo5 | UNDECIDED | 0.493999995 | - | - | |
| lo40 | FAIL | 0.49399996 | a/b | - | |
| hi5 | UNDECIDED | 0.494000005 | - | - | |
| step2 | FAIL | 0.00000099 | a/c | - | |
| step2r | FAIL | 0.00000099 | a/c | - | |
| step_b | UNDECIDED | 0.00000099 | - | - | |
| step_c | FAIL | 0.00000105 | a/c | - | |
| step_all | FAIL | 0.00000099 | a/b | - | |
| neg0 | UNDECIDED | 0 | - | - | |
| neg5 | UNDECIDED | 0.005 | - | - | |
| neg20 | PASS | 0.02 | - | - | |
| negov | FAIL | 0 | - | a/b | |
| zero0 | UNDECIDED | 0 | - | - | |
| zero1 | UNDECIDED | 0.001 | - | - | |
| touch | FAIL | 0 | a/b | - | |
| ov | FAIL | 0 | a/b | a/b | |
| nest | FAIL | 0 | - | a/b | |
| tf100 | UNDECIDED | 0.00601 | - | - | |
| tf324 | UNDECIDED | 0.00601 | - | - | |
| tf9_p | PASS | 0.0060101 | - | - | |
| tf9_u | UNDECIDED | 0.00601 | - | - | |
| tb | PASS | 0.51 | - | - | |
| mix4 | FAIL | 0.45 | a/b | - | |

## static_rz (frame rz37, variants v0)

| check | decision | smallest distance | first true crossing of the FAIL line | first overlap | contact |
|---|---|---|---|---|---|
| mm35 | FAIL | 0.35 | a/b | - | |
| mm49 | FAIL | 0.49 | a/b | - | |
| mm50 | UNDECIDED | 0.5 | - | - | |
| mm51 | PASS | 0.51 | - | - | |
| mm12 | PASS | 1.2 | - | - | |
| neg5 | UNDECIDED | 0.005 | - | - | |
| neg20 | PASS | 0.02 | - | - | |
| negov | FAIL | 0 | - | a/b | |
| zero1 | UNDECIDED | 0.001 | - | - | |
| ov | FAIL | 0 | a/b | a/b | |
| nest | FAIL | 0 | - | a/b | |
| tb | PASS | 0.51 | - | - | |
| mix4 | FAIL | 0.45 | a/b | - | |

Totals: 226 checks: FAIL 105, PASS 28, UNDECIDED 93.
