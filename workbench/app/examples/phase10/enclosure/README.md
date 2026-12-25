# Hinged enclosure door

A synthetic electronics enclosure: a door on a vertical hinge has to swing 105 degrees, and then a driver has to reach the earth screw
behind it. All dimensions are declared test values; `make_enclosure.py` lists them and writes the three STEP files.

| file | what it asks | expected |
|---|---|---|
| `enclosure.toml` with `enclosure_source.step` | does the door swing to 105 degrees, and can the driver then reach the screw? | PASS |
| the same with `enclosure_interior.step` | the same, with a stop lug in the wrong place: clear when closed and when open, not in between | FAIL near 17.2 degrees |
| the same with `enclosure_repaired.step` | the same, with the lug beyond the service angle | PASS |
| `enclosure_door_closed.toml` | can the driver reach the screw while the door is closed? | FAIL |
| `enclosure_short_swing.toml` | the swing stops at 60 degrees: the driver check in the 105 degree pose rests on nothing | INCONCLUSIVE |
| `enclosure_no_interface.toml` | the hinge faces are not declared as touching | FAIL |
| `enclosure_axis_off.toml` | the declared axis lies 1 mm beside the modelled hinge | INCONCLUSIVE |

Every part here is curved. Where the table says PASS, the command line found no violation and cannot prove it: its verdict is INCONCLUSIVE, with exit code 3, and the result names the
checker's own word, PASS (`checker_verdict`), and the parts (`not_proven`). The Workbench repeats these checks in its second run and shows which of them that run could confirm.

`../run_demo.sh [OUT]` runs all of them on the command line (one to two minutes), writes reports, measures every witness again and
compares the outcomes with the intended ones (`../check_intended_outcomes.py`).
