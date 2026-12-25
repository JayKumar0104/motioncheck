# Sensor pod: three defects and their repair

> **Preview note.** MotionCheck does not verify repairs. A comparison shows what was recorded before and after, and what is not established. Engineering decisions need the checks rerun and reviewed.

A small enclosure for the whole way through the Workbench: start from an unconfigured STEP file, create the checks graphically, find real
failures, load the repaired export and compare. Every dimension is a declared test value (`make_sensor_pod.py` lists them). The expected
outcomes were derived by hand and written down before any check ran (`EXPECTED.md`; corrections to them are in `EXPECTED_ERRATA.md`).

| file | what |
|---|---|
| `sensor_pod_revA.step` | three defects: the lid rib 0.2 mm above a 16 mm connector; a wire-guide boss 0.5 mm into the battery cartridge's withdrawal path; standoff pilots 5.0 mm deep for M2.5 x 8 screws |
| `sensor_pod_revB.step` | the repairs: rib 1.4 mm above, boss 0.8 mm clear, pilots 7.0 mm deep |
| `sensor_pod.toml` | the project as it was authored in the Workbench (clearance and removal); it runs unchanged on the command line |
| `sensor_pod.dfma.toml` | the fastener joint for the DFMA engine. That engine is quarantined and not part of this distribution, so the third defect is not checked here |
| `sensor_pod_floor_lowered.toml` | control: the connector floor lowered to 0.1 (a changed requirement is never a fix) |
| `run.sh`, `check_expected.py` | the example on the command line |

In the Workbench: choose *Sensor pod* among the examples, then **STEP** to begin from scratch, or **project** to open the authored one.

Outcomes of `run.sh` (rev A ends with exit code 1; rev B with 3, because `remove_battery` rests on the curved housing: a PASS that this command line measures
and does not prove): rev A `connector_to_lid` FAIL (0.200 against 0.5) and `remove_battery` FAIL from s = 0.706 mm (the boss); rev B
`connector_to_lid` PASS (+0.900; it failed before, `fail_to_pass`) and `remove_battery` INCONCLUSIVE (measured +0.500, the checker's own word is PASS, `checker_verdict`); the control is another project file: nothing of it is counted, and its
lowered floor is recorded as `requirement_changed`.
