# Verification record

## Original revision experiment

The sensor hub is independent demo geometry defined in [tools/examples.py](../tools/examples.py). Both supplied STEP and STL files are included. The comparison below uses +Z and the default A1 PLA analysis profile. Each value assigned to construction comes from the primitive definitions. The measurements are separate outputs of the imported STEP analysis.

| Change in construction | Revision A finding | Revision B result |
|---|---|---|
| Two 32 mm guide ribs, width 0.56 → 1.40 mm | Normal ray ≈0.560 mm on face 47, 1.482 mm cell edge | Wall finding removed |
| Polarity mark stroke 0.32 → 1.00 mm and relief 0.14 → 0.60 mm | Stroke ≈0.320 mm on face 59, 3.843 mm cell edge. Mesh rise 0.140 mm on face 52 | Fine stroke and shallow relief findings removed |
| Right-hand boss outer radii 2.1 → 3.4 mm, bore radius unchanged at 1.5 mm | Two CAD radius differences of 0.600 mm on faces 50 and 69 | Nominal difference becomes 1.900 mm, both below-guide findings removed |
| Locator radius 0.72 → 1.80 mm, exposed height 15 → 10 mm, rails widened | Three slender candidates including the ribs. Largest estimated ratio 12.5× | No tall-cap candidate over the 8× guide |
| Port width 18 → 9 mm, open top. Five vent roofs opened | Longest sampled chord 18.00 mm on face 19 | No two-bearing chord detected |
| Ø6 side bore replaced by Ø6 vertical floor opening | Horizontal hole and overhang on face 43 | Both disappear. A new inner bed contour triggers a first-layer warning |
| Same 84 × 54 × 18 mm outer box | Contact 4514.46 mm², projected exposure 84.68 mm² | Contact 4486.21 mm², projected exposure 0.00 mm² |

The first two sampled widths have no ± bound. Each comes from an inward normal at the cell centroid. Junction, taper, edge and curvature bias can dominate. STEP meshing used a 0.025 mm chord target per skin. Area with accepted depth was 99.64% and 99.63% respectively. Nine warnings become one different warning. Changing a connector port or moving a bore requires a separate packaging and interface review.

For an independent path comparison we also sliced the two original STLs with the same flattened A1 **PETG** example settings, translating each only in XY to the centre of the plate. Both had 90 deposition layers. Revision A had 48 positive-XY-extrusion moves tagged Overhang wall, B had zero. Neither had a Bridge feature tag. The 18 mm geometric roof is real even though the toolpath used another category. These counts should be interpreted within this same-process pair. No material performance follows.

## Analytical checks

The suite exported independently dimensioned primitives and re-imported them. It compares measurements to the design inputs and closed-form values, checks invalid geometry handling and verifies identities through display buffers. The 24 tests include the following cases.

| Fixture | Expected observation |
|---|---|
| 24 × 0.6 × 10 mm wall | 0.6 mm sampled side path and 14.4 mm² contact. Side classification changes on rotation |
| U roof with two 3 mm bearings and a 12 mm gap | 96 mm² projected exposure, 48 mm² contact, 12 mm bridge. No chord after inversion |
| Same roof, one bearing removed | Exposed ledge, zero detected bridge |
| 18 × 16 × 14 mm box minus enclosed 14 × 12 × 10 mm box | Negative internal shell volume of 1680 mm³ magnitude, restricted access |
| Rounded 16 × 12 mm pad, radius 2 | Contact within 0.03 mm² of 192 − 4(4 − π). No inferred opening |
| Concentric radii 2.1 and 1.5 mm | CAD radial difference 0.6 mm. Mesh circle fit checked separately |
| Rotated square pocket | 0.5 mm bisector depth at mid-height on a 6 mm edge |
| Transverse cylinder and inclined slab | Hole penalty changes from 1 to 0. Sloped face seating recovers a 192 mm² footprint |
| 3 × 3 × 36 mm tower, shallow stroke and small tip | Height indicator changes after rotation. Relief, detail and island screens fire |
| 0.48 mm first layer | 0.46 mm PLA and 0.50 mm PETG screens produce different outcomes |

Tests also cover rigid frames, exact build-box boundary, user weights, cosmetic tags, recalculation binding, explicit unit handling, 3MF transforms, multiple STEP solids, open and nonfinite input, per-probe provenance, the Workbench adapter, scenario separation and the A/B regression. Fixture tests are regression checks for these shapes. They provide no statistical recall or precision estimate.

## Browser and limits

The interface was exercised in a local Chromium at 1500 × 940, 1280 × 800 and 1024 × 700: two-point measurement, face picking, section, two poses side by side, cosmetic selection, editable priorities, a build-box violation, reset, simulated coupon observations, revision switching, STL units and resampling. No real coupon measurements are included, and no comparison with a printed part was made.

The tests run with `"$MOTIONCHECK_PYTHON" -B -m unittest discover -s tests` in the module's folder. The slicer comparison above was made once by hand and is not repeated by a test.

The 32 MiB file cap, the limit of 220,000 source triangles, the 128 MiB cap for an expanded 3MF and the lock that lets one analysis run at a time bound the work of a request. Do not open untrusted files, and do not expose the server on a network.
