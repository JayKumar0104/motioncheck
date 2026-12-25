# Sensor pod: expected outcomes (frozen before any check was run on this geometry)

Declared test geometry from `make_sensor_pod.py` (every value is a demo value). Derived by hand from the generator's
numbers; no checker, recognizer or Workbench output was consulted.

| check | how it is stated | rev A | rev B |
|---|---|---|---|
| `connector_to_lid` static clearance, connector vs lid, min 0.5 mm | `[[requirement]] kind = "clearance"` | **FAIL**: rib bottom Z 26.8 vs connector top Z 26.6, gap 0.200 (connector X 60..70 Y 25..35 lies under the rib X 55..75 Y 28..32) | **PASS**: gap 1.400 |
| `remove_battery`: battery withdrawn along -X, s 0..50, min 0.3 mm, obstacles all | operation `kind = "move"`, direction [-1, 0, 0] | **FAIL mid-stroke**: at s 0 the boss (X 2.5..5.0) is 1.0 ahead of the cartridge front (X 6); the cartridge top (Z 21) is 0.5 above the boss bottom (Z 20.5), so at s = 1.0 the cartridge reaches the boss and overlaps it while passing under (s 1.0..43.5); the 0.3 floor is first violated at s ≈ 0.7 (1.0 − 0.3), measured along X between the cartridge front face and the boss's +X face. At s 50 the cartridge is at X −44..−4, fully outside, clear | **PASS**: the boss bottom is Z 21.8, 0.8 above the cartridge top; the port edges give 1.0 on every side; limiting 0.800 at the boss while passing under it |
| screw bottoming (DFMA), M2.5 x 8 pan head into the D 2.1 pilot | mcdfma joint | **FAIL**: the head bears on the board top (Z 10.6); the pilot bottom is Z 4.0, so 6.6 is available under the head for an 8.0 screw: the tip would be 1.4 below the pilot bottom | **PASS** (bottom clearance 0.6 ≥ 0.3 declared) |
| static interference, screws vs housing | (shown by the CAD) | rev A: each modelled screw tip overlaps the standoff below the pilot (Z 2.6..4.0), and the D 2.5 shank overlaps the D 2.1 pilot wall everywhere (a thread-forming screw is drawn at its major diameter) | rev B: the shank/pilot overlap remains (modelling convention); the tip is clear of the pilot bottom |

Comparison rev A → rev B with the project unchanged: `connector_to_lid` and `remove_battery` become **verified fixes**.
A project in which the floor of either requirement is lowered, or the stroke shortened, must not earn that credit.
