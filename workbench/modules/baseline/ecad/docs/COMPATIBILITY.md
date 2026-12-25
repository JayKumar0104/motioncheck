# Compatibility matrix

Generated from `mcecad/kicad/compat.py` (`bin/mcecad compat --markdown`); each board's result carries its own row and
the features it uses (`compatibility`). Status: **tested** = real or KiCad-written files in the regression suite;
**synthetic** = hand-written fixtures of that syntax (`tests/kicad_versions.py`); **supported_untested** = read the same
way, no fixture; **unsupported** = rejected or reported, never guessed.

| KiCad | format | status | note |
|---|---|---|---|
| 5 and earlier | < 20211014 or (module ...) | unsupported | rejected with a message: open and save the board in KiCad 6 or later |
| 6 | 20211014 | synthetic | hand-written KiCad 6 fixture (fp_text references, tstamp, bare locked) |
| 7 | 20221018 | synthetic | hand-written KiCad 7 fixture |
| 8 | 20240108 | synthetic | hand-written KiCad 8 fixture ((property "Reference"), uuid, generator_version) |
| 9 | 20241229 | synthetic | hand-written KiCad 9 fixture (board-level net table) |
| 10 | 20260206 (10.0.8) | tested | two real boards, and boards written by KiCad 10.0.8's pcbnew for the fixtures; model placement compared with kicad-cli 10.0.8's STEP export |

| board feature | status | note |
|---|---|---|
| Board outline: lines, three-point arcs, circles, rectangles, polygons with arcs (Edge.Cuts) | tested | kept exact; B-rep edges are lines and circular arcs |
| Board outline: rounded rectangles (gr_rect with radius) | synthetic | four lines and four arcs |
| Board outline: Bezier curves (gr_curve) | synthetic | exact Bezier edge in B-rep; sampled for 2D logic |
| Board outline drawn inside footprints (fp_* on Edge.Cuts) | tested | transformed with the footprint |
| Internal cutouts | tested | inner loops; islands inside cutouts are rejected |
| Several outer contours (panels) | unsupported | reported; select one board |
| Open, branching or self-crossing outlines | unsupported | reported as outline problems; nothing is repaired |
| Board thickness: (general (thickness)) | tested | used as the nominal thickness |
| Board thickness: stackup layer sum | synthetic | reported; used when no general thickness |
| Coordinate frame: KiCad y-down to board frame (X, -Y, Z up from the bottom face) | tested | matches kicad-cli STEP export without origin options |
| Drill / place origin and grid origin | tested | reported in the board frame; not applied |
| Holes: round and oval (slot) drills, plated and non-plated, drill offsets | tested | a hole is at the pad position; the offset moves the copper only |
| Mounting holes | tested | inferred from the footprint library name or reference prefix and size (listed with the basis); declare them explicitly to override |
| Vias | tested | counted; not cut into the board solid (conservative) |
| Footprints: position, rotation, side (F.Cu / B.Cu), flipped graphics | tested | bottom-side models verified against kicad-cli export |
| Footprint attributes: smd, through_hole, board_only, exclude_from_bom, exclude_from_pos_files, dnp | tested | board_only and BOM+position-excluded footprints have no body (inferred, listed); DNP has no body (declared) |
| Reference designators: (property "Reference") and (fp_text reference) | tested | duplicates are renamed and reported |
| Courtyards (F.CrtYd / B.CrtYd), chained into polygons | tested | open pieces fall back to their convex hull (noted) |
| Keepouts: zones with (keepout ...) rules, board and footprint level | tested | footprints not_allowed is checked against courtyards |
| 3D models: (offset), (rotate), (scale), several models per footprint, (hide yes) | tested | placement equals kicad-cli 10.0.8 export to 0.000 mm in X/Y; non-unity scale is applied as KiCad does and flagged |
| 3D models: legacy (at (xyz)) offsets in inches | synthetic | converted x25.4 and noted |
| 3D model paths: ${KICADn_3DMODEL_DIR}, ${KISYS3DMOD}, ${KIPRJMOD}, kicad_common.json variables, relative paths | tested | resolution source recorded per model |
| 3D models: VRML (.wrl) references | tested | a STEP file of the same name is substituted (noted); VRML alone is missing evidence |
| 3D models: compressed STEP (.stpz), IGES | supported_untested | read through OpenCASCADE |
| 3D models embedded in the board (kicad-embed://) | unsupported | reported as missing (not extracted) |
| Component seating height | tested | top parts on the top face, bottom parts on the bottom face; KiCad 10's export seats them 0.005 mm lower (top) and 0.085 mm lower (bottom) |
| Variants (KiCad 10) | supported_untested | the base design is used; variants are reported |
| Tracks, zones, silkscreen, nets | not_needed | not mechanical; ignored (routing changes do not alter the mechanical fingerprint) |

| STEP feature | status | note |
|---|---|---|
| STEP AP203 / AP214 / AP242 assemblies with names (XCAF) | tested | solid paths from the assembly tree |
| STEP length units mm, cm, m, inch | tested | OpenCASCADE converts to mm; declared units are reported |
| KiCad-exported boards inside MCAD assemblies (KiCad 10 export: 1.51 mm substrate for a 1.6 mm stackup) | tested | matched by holes and outline; the thickness difference is reported, not an error |
| Open shells (surface bodies) | tested | listed; never obstacles for proofs |

## Conventions verified against KiCad 10.0.8

* Board frame = KiCad x, -y, z up from the bottom face: equal to `kicad-cli pcb export step` without origin options
  (registration of the node board on KiCad's own export: identity, residual 0).
* Model placement `T(x, y, z_side) Rz(rot) [Rx(180) bottom] T(offset) Rz(-rz) Ry(-ry) Rx(-rx) S(scale)`: X and Y equal
  KiCad's export to 0.000 mm for 7 + 3 + 43 + 13 parts (convention board with bottom-side parts, offsets and arbitrary
  model rotations; scale board; a real board; the original node); `mcecad crosscheck` repeats this for any board.
* KiCad 10's STEP export models a 1.51 mm substrate for a 1.6 mm stackup and seats top parts at 1.595 and bottom parts
  at -0.085; this package seats them on the physical faces (1.6 and 0), so its parts are 0.005 mm higher (top) and
  0.085 mm higher (bottom) than KiCad's export. MCAD assemblies built on KiCad's export inherit the 0.09 mm
  difference; `[[adjust]]` declares the correction explicitly.
* KiCad applies a model's scale in its STEP export (a 0.3937 scale shrinks the part); this package applies it too and
  makes every finding on that part INCONCLUSIVE `model_scale_suspect`.
* A `.wrl` reference whose file is missing is omitted by KiCad's export; this package substitutes the STEP file of the
  same name and records the substitution (inferred information).
* Zones inside footprints are stored in board coordinates; footprint graphics and pads in the footprint's frame (pad
  angles absolute).
* kicad-cli writes a `.kicad_prl` next to its input and a configuration: it is only run on temporary copies with
  `KICAD_CONFIG_HOME` in a temporary folder.
