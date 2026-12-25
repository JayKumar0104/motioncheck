# What each verdict covers (MotionCheck 0.7.0rc1)

Every verdict concerns the **modeled geometry**: the exported STEP solids, rigid, at their CAD poses unless an
operation moves them. It also concerns the **declared criteria**: floors, strokes, ranges and seating requirements,
which are declared values until measured.
- **PASS** means the criterion was proved over everything declared, never by sampling and never by widening a floor
  or tolerance. For checks with curved parts that takes the Workbench's second run ("What a verdict rests on", below): a run of
  `bin/motioncheck` by itself has none: there such a check is INCONCLUSIVE (`not_proven`, exit code 3), and the checker's own word stands beside it as `checker_verdict`.
- **FAIL** means a verified violation with a witness pose that `motioncheck replay` re-measures from the files.
- **INCONCLUSIVE** means neither could be established. The result names the unproved stretch or the unsupported
  condition, and a next step.

Rows marked "development" were added after the checker's 0.7.0rc1 baseline. They were tested on synthetic cases (`tests/`, and
`examples/phase10/run_demo.sh` for the hinge) and on held-out cases of an independent reviewer that are not part of this repository; they
have been in use for a shorter time than the other rows.

| check | PASS covers | FAIL means | INCONCLUSIVE when |
|---|---|---|---|
| `clearance` (static) | exact B-rep distance between the named parts ≥ floor at the CAD pose; with tolerances, proved over the whole declared range | a measured distance or overlap below the floor (witness) | within the 0.005 mm band of the floor; a kernel failure; an unsupported tolerance |
| straight motion: `check` rules, `move`, `tool_approach` | every position of the straight stroke proved ≥ floor (1-Lipschitz bound, violations bracketed to 0.002 mm); a declared end stop certified by plane separation and a measured seat | a verified violation at a pose in the stroke (first stretch, bracket, pair) | an unproved stretch, the threshold band, a stop that cannot be certified |
| `usb_mating` | the plug enters the receptacle with contact allowed and interference never: exact cross-sections plus a 3D Boolean; the seat measured | interference: common volume > 0.001 mm³ or depth > band, confirmed by a Boolean | a non-axis approach; non-prismatic mating faces that leave the fit unproven |
| `pcb_mounting` | board holes against standoffs and screws: offsets, angles, radial clearance, seating gap within the declared limits | a measured hole or seat outside a limit | an unmatched hole or mount; an unsupported tolerance |
| `lift_off` (planar seat) | a rigid part lifted straight off one planar seat: contact at t = 0 only through the declared seat faces, plane separation, near-seat local floor, floor to the base and every other solid that `obstacles` or `exclude` doesn't leave out, over the whole lift | penetration at the seat, contact through an undeclared face, or a verified violation during the lift (first height, pair) | several seat planes, curved or ambiguous faces, a path not along the seat normal, sliding contact, tolerances on the lift |
| `lift_off` + `variation` | the same, for **every** configuration in a declared box of support height errors along the lift axis (shared plus per-support), from the pose the part takes (seated on the highest support, or held at its CAD pose); every required support within the seating requirement | a verified violation at an **in-range** configuration (configuration, pose, pair, replayable); the part landing on undeclared geometry; penetration of a held part | the seating requirement unmet anywhere (tilt or compliance would be needed); unsupported or unresolved contact geometry; an unproved stretch |
| `lift_off` with seat levels | a rigid part lifted straight off a seat on several parallel planes, each declared as a named level (`[[seats.NAME.level]]`, every pair on its level): every pair of every level measured seated at its declared offset, contact at t = 0 only through the declared pairs, and the lift-off certificate with the solids split at every level | penetration at the seat; contact on an undeclared plane, or through a pair omitted from a declared level (`undeclared_contact`); a verified violation during the lift | a pair not seated at its level; sliding contact at any level; a level whose faces are not all parallel to it; a path not along the seat normal (`seat_unsupported`). Several seat planes **without** declared levels stay `seat_unsupported`, as in phase 7 |
| standoff level, `gap_mm` > 0 | the declared gap measured between the level's faces, which overlap in projection; the standoff exempt from the near-seat floor at the seated pose only, after which the faces must separate; the PASS claim names the level, and the support through unmodeled features is listed as not claimed | as for seat levels | a standoff pair that slides during the near-seat stretch (`seat_unsupported`); `gap_mm` plus the band at or above the near-seat floor is a setup error |
| rigid groups, `[groups.NAME]` | every member solid moved by one translation, so placements within the group are kept; members are not checked against each other (their contacts are listed; fastening between members is not claimed); every pair, witness and headline names the member involved | a verified violation that names the member and the solid it meets | a member missing, ambiguous or unusable (`group_member_missing`, `group_member_ambiguous`, `group_member_unusable`): a group is never evaluated with fewer solids than declared; a group named where groups are not accepted is a setup error (`group_unsupported`) |
| `lift_off` + `variation` with levels, a standoff level, or a group seat | never | never | always INCONCLUSIVE `variation_unsupported`, before any geometry proof; the geometry is still reported |
| procedures (states, operations, transitions) | every required operation PASS and every state transition credited: the checked motion chain runs continuously from the installed pose to the cleared condition, or the step is explicitly assumed (listed) | a required operation FAILs; the first blocked operation and its dependents are named | a dependency cycle (setup error); a transition incomplete or unresolved; a downstream check whose prerequisite is unresolved |
| `slide` on declared guides, `[guides.NAME]` (development) | a rigid part or group translated along a prescribed straight path parallel to up to three declared planar guide planes. The solids are split at every guide plane. Pieces on opposite sides of a guide plane are proved never to interpenetrate, and to touch only on the closures of the declared guide faces. Every other base face keeps the floor from the moving part over the whole stroke, across the guide plane too, and so does every other present solid that `obstacles` or `exclude` doesn't leave out. No moving face comes within 1e-4 mm of the base's guide faces unless it is declared. The same poses are covered sliding back in. The limiting faces and stroke position are reported | a verified violation at a pose in the stroke, with the first stretch, its bracket, the faces and the member: an undeclared contact on a guide plane, geometry below the floor (including a relief under the guide shallower than the floor), an interference, or a penetration at the start | a guide face missing, ambiguous or not planar; a guide pair not coplanar (`guide_not_seated`); a path not parallel to every guide plane, or more than three guide planes (`guide_unsupported`: the guide is not judged, but the start pose and the other solids are); a moving edge passing exactly over a base corner shared by a declared and an undeclared face (`guide_boundary_contact`); a changed guide binding (`guide_moved`); an unproved stretch; tolerances on a slide |
| slide removal (development) | a slide is a chain segment like a lift-off; the removal is credited only when the slide is proved and its far end reaches the cleared condition (escape along the path) | as procedures | a slide that stops short of escape is never credited (`transition_destination_unreached`, credit `incomplete`), so operations after it show an unresolved prerequisite |
| `swing` on a declared hinge, `[hinges.NAME]` (development) | a rigid part or group turned about one fixed axis (measured from the declared cylinder interface, or declared when there is none) through a prescribed angular stroke from a declared start angle. The solids are split at every interface surface (coaxial cylinders, planes perpendicular to the axis); pieces on opposite sides never interpenetrate and touch only on the closures of the declared interface faces. Every other base face and every other present solid that `obstacles` or `exclude` doesn't leave out keeps the floor over the whole stroke, by a continuous proof (between checked angles a moving piece travels at most its axis distance times the angle; pairs apart in axial or radial range are proved for all angles). The same poses are covered closing. The limiting faces and angle are reported | a verified violation at an angle: the first failing angle with its bracket (≤ 0.001°), the offending solids, members and faces, and a replayable pose (the rotation applied): an undeclared contact on an interface surface, geometry below the floor (including a relief near the hinge shallower than the floor), an interference, or a penetration at the start | an interface face missing, ambiguous, of the wrong type, not seated or not exact (`hinge_not_seated`); faces off the axis or a declared axis that disagrees with the modelled one (`hinge_not_coaxial`: the start pose and other solids are still checked); more than three interface surfaces or other unsupported combinations (`hinge_unsupported`); a contact the rule cannot tell from a declared one (`hinge_boundary_contact`); a changed hinge binding (`hinge_moved`); an unproved stretch; tolerances on a swing |
| posed states and pose credit (development) | a state keeps a part present at a new angle (`pose`), and every later operation evaluates against it there; the pose is credited only when a chain of proved swings of that hinge runs continuously from the CAD pose to exactly the posed angle | as procedures | a swing that stops short of the posed angle is never credited (`transition_destination_unreached`, credit `incomplete`); a pose that cannot be built on the revision makes the state's operations `pose_unresolved`; a posed part used as a datum part, seat/guide/hinge role, moving part, tool or target, or a hinge on a posed part, is a setup error; tolerances on posed solids are `tolerance_unsupported` |
| group removal or addition | credited only when every chain segment is a proved operation that moves exactly the group's solids, with the phase-6 chain checks | as procedures | a segment that moves only some members (`transition_group_incomplete`, members `left_behind`) or solids outside the group (`transition_moving_mismatch`): credit never granted |
| `lift_off` with `support = "region"` (development) | as `lift_off`, with the declared base faces forming a planar support region: any moving face may touch them provided every contact point lies on the region's closure and on the seat plane (area contacts only on declared base faces); penetration, the plane split, other supports, off-plane contacts and ambiguous boundaries stay strict | as `lift_off`; an area contact on an undeclared base face or any contact off the region is `undeclared_contact` | as `lift_off`; a line contact reaching off the region is not certified; `support = "region"` with levels or a variation table is a setup error |
| `compare` | no verdict: it lists, check by check, what was recorded before and after. **It verifies no repair**: of a requirement that failed before and passes after it says what is not established (one project, the same requirement, the same parts when they were not pinned, a proof of the PASS, the reason). One project is one project file (the same path, or the same bytes elsewhere): results of two files, whatever their names, count nothing as resolved, and neither do two requirements. The comparison file holds no credit | — | — |
| `replay` | every witness re-measured from the files agrees (distance and margin within 0.00001 mm, volume within 0.000001 mm³ or 0.01 %) | a disagreement (exit 1) | a witness that cannot be replayed (exit 3) |

**Workbench authoring and DFMA.** The Workbench writes the constructs above from graphical
forms and verifies every face binding with the checker's own resolvers; it adds no verdict of its own. Fastener and
manufacturing diagnostics come from the separate mcdfma engine, which is QUARANTINED after an independent audit returned
HOLD and is not part of this distribution: its results are uncertified, issue no
engineering PASS, verified fix, purchasing recommendation or manufacturing approval, and none is covered by this table.

**Never covered:**
- rotation about more than one axis or a moving axis, rotation combined with translation, curved paths, tilt,
  compliance or deformation;
- forces, friction, thread engagement, snap fits;
- print-fit ranges that are not declared;
- anything listed under "assumed" in a procedure (for example screw withdrawal, lead work, power isolation);
- fastening between the members of a group, and support through unmodeled features at a standoff level
  (both are listed as not claimed);
- support or stability along a slide path, friction, and tilt or rocking about a guide edge (the path is
  prescribed, and the guide pairs can carry the part only within their reported contact window);
- support, torque, friction, hinge retention (the pin held along its axis), deflection, sag or play along a swing
  (the motion is prescribed);
- statistical tolerance stacking.

A swing past an obstacle with a round face (a peg, a boss), or of an arm with a round tip, can end INCONCLUSIVE with `kernel_failure` ("radial band piece ...") although
there is room: the checker could not measure how far that face reaches from the hinge axis. It is never a PASS then; the page
and the finding give the reason. (A declared limit.)

Ranges labelled "declared test values" are not measurements.

## Restricted tolerance calculation (not a verdict)

The Workbench's Stacks workspace computes closed-box affine worst-case stacks exactly. It is **not** a
MotionCheck verdict and adds no row to the table above:

| outcome | means | never means |
|---|---|---|
| clears the limit | the exact worst-case margin over the declared independent ranges is >= +delta | an engineering PASS, a verified fix, a purchase or a manufacturing approval |
| violates the limit | the exact worst case, attained at the shown witness corner, is below the limit by more than delta | that every unit fails |
| open | the margin is within ±delta, or the worst case rests on an unverified assumption | either of the above |

Its verification authority is disabled pending review (`workbench/server/stack_status.json`, fail-closed). Not covered:
statistical (RSS) stacks, correlated or coupled dimensions, min/max expressions, geometry taken from CAD, strength.

**Run provenance.** The Workbench presents a checker result as a project's current verification
only when one of its own runs wrote exactly those bytes (an HMAC run record next to the result). Results from the
command line, another machine, a shipped example or an edited copy are shown as recorded, labelled IMPORTED or
ALTERED. The same holds for comparisons. A comparison is always shown as recorded,
also when this Workbench computed it from two of its own runs. This does not change any verdict: it decides only whether one is shown as current.

**What a verdict rests on.** The checker takes three answers of the geometry kernel for exact: the distance of two parts, whether a
point lies inside one, and the box around one. Between flat faces and straight edges the kernel calculates the distance. Everywhere else, plain
pins and holes included, it only looks for the closest place and can miss it: by 0.037 mm between two long rods, by millimetres at cones, rings
and free-form faces, and now and then it reads 0 for a pin in a tube. So every check runs twice. The first run is the checker as it is, and gives
the result. The second is the same checker with the same files, while the job is still running, and a referee stands between it and the kernel: an answer
about curved parts counts only when a search of the Workbench's own proves it, and is replaced by the proven one otherwise. Whether a point
lies inside a part is counted anew for flat parts, too (of a bar that is swept through itself the kernel calls a whole leg "outside"). The
rules are the checker's own in both runs, so every kind of check is covered alike: clearances, moves, tools, stops, lift-offs, slides, swings, plugs, states, tolerances.

| The second run ... | The result |
|---|---|
| confirms every answer | is current as ever; its measured and certified values stand as long as it is current |
| has the same verdicts and other values | is current; the checks concerned show their distances as upper bounds ("≤", "at most") and nothing certified |
| has a PASS as something else | is shown as recorded, never as current, with the reason that the checker gives in the second run |
| has a FAIL as a PASS | the same: the kernel saw a contact or an overlap where there is none |
| could not decide a PASS (a surface that cannot be bounded, too much work, or two real points that are closer than a proof of its own) or did not end | the same, with that reason |
| could not decide a FAIL for such a reason | is current, and says so: its distances are upper bounds |
| measured a solid that is not valid (borders of a face that overlap or cross, faces that run through each other) | is shown as recorded, never as current, be it a PASS or a FAIL: repair the solid |

A result is current as a whole: one PASS in it that does not stand is enough to show all of it as recorded, also when another check fails. The
second run takes a second for most checks, about half a minute for the shipped hinge, some minutes for a design with a very large number of
curved fits. Not proven in either run: what the checker takes from the kernel beside distances, points in solids and boxes. That is the volume
two parts have in common, by which it tells a touch from an overlap where parts touch by design (of a body that runs through itself that can be
wrong; not every such body is noticed); what it cuts, joins or sections for a seat, a
guide or a hinge; and whether a point lies on a face. Edges of an imported model that lie up to 0.0001 mm off its faces count as lying on
them. AutoScan asks the same kernel; its findings are advisory and are not looked at again: a distance in it that involves a curved part can be too
large, so that something is not listed. ECAD holds the distances of its own checks against the same search as the second run, and says
`not_proven` where that cannot prove one; its Boolean volumes are the kernel's.
