# Engineering capability matrix

## Reading the evidence

**Measured** refers to a quantity computed on a specified geometric representation. A CAD cylinder radius comes from the underlying analytic surface. A facet area or an extent is measured on the tessellation. **Sampled** describes a finite set of rays. **Heuristic** denotes feature recognition or an interpretation such as access risk. **Assumption** denotes a user or profile threshold. A measurement can trigger a heuristic warning.

The only red violation is a posed mesh extent greater than a declared box dimension by more than 0.000001 mm. It establishes that dimensional comparison only. Warnings use amber triangles, notes use information icons and the review does not generate a checker verdict. No tool here predicts print time, strength, adhesion, sag, dimensional accuracy or finished quality.

| Review area | Evidence and decision | Suggested response and limits |
|---|---|---|
| STEP | OCCT transfers the roots, reports length units and converts to mm. One solid at a time. BRepCheck validity, optimal CAD bounding box, complete face mapping and tessellation with 0.025 mm chord and 0.16 rad angular settings | Mixed or missing units and incomplete meshing are rejected. CAD faces follow exploration order. Inspect build item and pose. Assembly semantics, PMI and material metadata are outside scope. |
| STL | ASCII or binary facets, explicit mm, cm, m or inch scale. Recomputed normals | Confirm export units. One file is treated as one part including disconnected skins. |
| 3MF | Core triangle objects, nested components, common production-extension package references, mirrored transforms, declared units and individual build items | No assembly constraints, lattice, modifiers, paint, automatic plate selection or embedded process settings. Standard 3D/3dmodel.model root. Mixed component units refused. |
| Integrity and coverage | Edge incidence and direction after rounding topology coordinates to a 0.000001 mm grid, degenerate triangles, shell connectivity, signed volume, mapped faces, accepted sample area | Ray thickness, bearings and cavity screening are withheld on failed integrity. Normals can still be wrong. No self-intersection, shell containment or Boolean-union proof. Open sheets should be repaired before using pose metrics. |
| Local wall | Adaptive centroid ray to the first opposing surface. Side facet normals within 30° of the bed plane. Standing wall marker favours triangles spanning two layers. Threshold 0.80 mm | Investigate short paths with sections. A longer path can cross a rib junction. Small taper ends can return tiny distances. A warning localizes a question, never a global wall minimum. |
| Internal corner | One mid-edge bisector into material on near-vertical concave edges with adjacent normal dot product between −0.5 and 0.9. Edge length and exit cosine retained. Up to 24 shortest suspect edges per pose | Finds e.g. hidden hex-pocket skins. No longitudinal guarantee. Confirm surrounding stock and fastener engagement. |
| Thin ribs, strokes and isolated tips | Side depth versus line width, plus small horizontal caps bounded by at least three near-vertical steps. Cap extent below one line in one bed axis and two in both | Widen, brace or combine. Letters, identifiers, thin decorative tabs and fillet fragments can look alike. |
| Embossing and engraving | Short near-upright coplanar side patches below two layers. Ignores triangle heights ≤0.025 mm. Marking depth is measured from facet extents | Inspect lettering in a layer preview. No OCR. Fine faceting can imitate text and relief. |
| Layer and line compatibility | Horizontal normal paths below two layers. Width and first-layer width compared with sampled detail. Layer over 80% or normal width outside 85–160% of nozzle triggers process review | Variable-width perimeter generation, adaptive layers, flow and nozzle wear are unmodelled. First layer is assumed to have the configured nominal height. |
| Overhang | Downward facet tilt arcsin(−n·up) measured from vertical. Over the user limit plus 0.1° counts. Horizontal bed facets excluded | Change a shelf to a chamfer or turn it upward. Underlying partial contours and bead overlap can help. Exposure is summed horizontal projection, including bridges and overlapping surfaces. |
| Bridge | For nearly level elevated undersides, test both build X and Y. Search for opposing bearings half a layer below, capped at 0.12 mm, and require continuous roof material 0.002 mm above. Take the shorter supported chord at each sample, then the largest such value | Check the highlighted bearing pair. One-sided ledges stay in overhangs. Diagonal bridge lines, multiple islands, shallow ledges, thin roofs and uneven anchoring can defeat this model. Zero means none detected. |
| Hole axes | Near-full CAD cylinders or fitted axis-aligned mesh rings. Inward normals identify bores. Tilt >30° warns, >85° is horizontal. Diameter below the guide warns | Rotate the axis, consider a teardrop or gauge a coupon. Split semicircles, open guide slots and off-axis mesh bores can be missed. Compound bores can count multiple times. |
| Bosses and bore surrounds | Overlapping coaxial cylinders give a radius difference. Fit uses angular coverage and residual tests. Without a pair, examine accepted radial samples | Increase stock or move the bore. Cup rims can be mistaken for screw bosses. A radial difference does not rule out a side cutout. No torque or stress model. |
| Contact | Area of downward flat facets coplanar with the lowest point to 0.00001 mm. Review floor 5 mm² | Enlarge the footprint or inspect a brim. Ignores textured surfaces, warping and near-bed layer expansion. |
| Tall features | Approximate rise from edges of a horizontal cap to adjacent side bottoms, divided by the smaller projected cap extent. Screen above 8× with rise ≥2 mm | Brace or reorient. A narrow rib, label or local step can resemble a slender post. No dynamic stability model. |
| Elephant foot | Signed inner boundary loops of the bed surface. If a per-side scenario is entered, display twice that amount as potential closure | Check existing flares before adding relief. Outside fits, compensation and mating clearances are unknown. |
| Trapped support | Negative-volume connected shells and blocked outgoing directions at up to 4,000 underside probes. Directions drawn from 26 axial, edge and corner directions | Section the pocket and plan removal. A negative shell may be reversed. Clear rays ignore tool size and bends. No support generation, fluid access test or accessibility proof. |
| Build volume | Mesh-aligned dimensions in each candidate frame against the chosen nominal rectangular box | Include brim, purge area, safety margins and machine exclusions when slicing. Unchecked yaw rotations can fit other boxes. |

## What a depth value means

The engine splits long triangles by edge bisection. Every retained source triangle starts with a cell. The default target is 2 mm, with a 0.1–20 mm control, 12 refinement rounds and a 135,000-cell refinement budget. Inputs already above the budget retain all their triangles. Skinny triangles can reach four times the target before budget limits. Every accepted thickness record includes the actual cell longest edge or the bisector edge length, sample point, opposite point and limiting assumptions. The display buffers preserve one resolution value per cell. An inward ray must meet its first surface with opposing cosine at least 0.75. Rays skip intersections at travel ≤0.000001 mm.

The spatial resolution is independent of ray-length precision. No finite ± error bound is established. Unsampled necks, offset planes, edges, grazing hits, source tessellation and curvature can change a result substantially. The STEP chord setting is a meshing request, never an accuracy guarantee. STL and 3MF chord error is unknown. Mesh ring fits report maximum angular step converted to arc length and radial residual. These describe the input polygon only. A measured CAD radius difference is exact for those analytic radii, within kernel arithmetic and the axis-matching tolerance.

The heatmap interpolates neighbouring readings at common vertices with similar normals. Its numeric scale saturates at the larger of 2 mm and four wall guides. Grey denotes no accepted ray. Use the picked centroid value for a local assessment. Coverage is the area fraction of cells with an accepted normal hit. It says nothing about unseen local minima. Distances from the ruler use two display-mesh points and include selection and tessellation error.

## Pose ranking

Each candidate is a right-handed matrix of build axes expressed in source coordinates. The six signed source axes are evaluated plus up to two qualifying large sloping planar seats. Translate the lowest point to the plate and centre the XY bounds. The search does not optimize yaw, supports, strength or toolpaths.

| Metric | Preferred direction | Default weight |
|---|---|---:|
| Summed exposed projection including bridges | lower | 4 |
| Coplanar bed area | higher | 2 |
| Box height | lower | 1 |
| Longest detected bridge | lower | 2 |
| Sum of squared sine of detected bore tilts | lower | 2 |
| Marked cosmetic area on the bed or over the angle limit | lower | 4 |

For each metric, divide its distance from the best observed value by the candidate range. Constant metrics contribute zero. Sum the penalties weighted by each priority divided by total priority. Sort in-box poses first, then by ascending penalty. Input order breaks ties. This is only a relative comparison within that candidate set. The filename menu starts in source pose even if it ranks lower. Raising the cosmetic weight has no effect until faces are marked. A STEP pick marks a CAD face, a mesh pick marks a source triangle.

## Presets and calibration

The [Bambu Lab A1 technical specification](https://store.bblcdn.com/8137fad1525a4454ac8a28502edbc919.pdf) supplies the 256 × 256 × 256 mm nominal volume and included 0.4 mm nozzle. Two example jobs supply the material label, 0.20 mm layer and 0.42 mm nominal line. Their initial widths differ at 0.46 mm for PLA and 0.50 mm for PETG. Both use a representative A1. These settings describe example jobs. The active foreground profile controls the review.

The generic DFMA FDM defaults motivate the 0.80 mm wall, 45° angle, 1 mm hole and 10 mm bridge screens. A 1.20 mm boss guide, 5 mm² contact floor, 8× slenderness guide and two-layer relief rule are editable engineering assumptions or documented screening rules. The process controls make no polymer-specific mechanical predictions. Reassess the bridge guide for filament, cooling and process. The profile records fields changed from its source. First-layer spread is initially null. Slicer compensation is not a measurement of actual growth.

Use **Printer → Calibration** to download the original millimetre coupon. Record the batch, tool, nominal dimension, instrument uncertainty and at least two repeated readings. Measure the ribs, bores or 50 mm span in a consistent location after cooling. Record poor or missing paths separately. The log stores repeats, mean, offset and the current process. Export the log to retain it. Use an independent coupon to check any proposed adjustment before changing process allowances manually. No automatic correction, printer tolerance, qualification or hardware communication occurs.
