# Original field sensor node

An original, unrelated electronics assembly used to exercise every check and as the base of the qualification defects.

* `board_spec.json` -> `node.kicad_pcb`: a 72 x 46 mm KiCad 10 board written by KiCad's own pcbnew
  (`tools/kicad_boardgen.py`): rounded corners, a cable cutout, four M3 holes in an asymmetric pattern, a USB-C
  receptacle and a 3.5 mm jack at the edges, a tall electrolytic, a tact switch, a UART header, SMD parts on both sides,
  a buzzer without a 3D model (declared envelope in the project) and a test pad (no body).
* `kicad_parts.json`, `node_kicad_export.step`: KiCad's own STEP export of the board (kicad-cli 10.0.8). The enclosure
  takes its connector positions from here, not from motioncheck-ecad.
* `make_enclosure.py` -> `enclosure.step`: base with standoffs and openings, lid with a rib and a button hole, four
  screws; built in the board frame and turned 90° into its own assembly frame. `VARIANTS` holds the qualification
  defects and rev B.
* `node.toml`: requirements, tolerances (±0.1 mm board float, 0.1 mm print profile), states, connectors and plugs.

| Run | Verdict |
|---|---|
| `bin/mcecad check examples/original_node/node.toml` (rev A) | **FAIL**: the USB opening's rounded corner clears the declared receptacle profile by 0.2916 mm nominally but 0.1217 mm in the worst declared tolerance scenario, against 0.25 mm. Everything else PASSes. |
| `bin/mcecad check examples/original_node/revB/node_revB.toml` (enclosure rev B: opening 10.6 x 4.8) | **PASS** on all 13 checks (J1 0.714 nominal, 0.473 proved net of tolerances) |

`EXPECTED.md` lists the values derived from the parameters.
