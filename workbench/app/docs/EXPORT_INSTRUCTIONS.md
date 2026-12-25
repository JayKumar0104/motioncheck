# Exporting from Fusion or Onshape for `motioncheck`

**Status (2026-12-08).**

- A few facts were measured on genuine Fusion exports of 2026-12-09 (marked [G]); no genuine Onshape export was tried.
- These steps were checked against the vendors' help pages on 2026-12-08.
- Tags used below:
  - **[V]**: verified on an official page; the source number is listed at the end.
  - **[U]**: not verified (from forum posts, inference, or not found).
  - **[T]**: tested, on synthetic look-alike files or one genuine Autodesk file.

## What motioncheck needs from you

1. **Closed solids.** Surface bodies are not checked. The checker's own output does not mention them; `motioncheck doctor` names each one, and the
   Workbench lists them and never shows a result as current that passed one over.
2. **Millimetres**, or a unit that the doctor shows was converted.
3. **One coordinate frame for the plug and the enclosure.**
   - Safest: one export of the whole design, with the plug parked in front of the port, or seated in it.
   - Second-safest: two exports from the same design, with nothing moved.
4. **Unique, meaningful names** for the plug and the receptacle.
5. **The insertion axis and its sign.** Find it from the boxes `motioncheck parts` prints (section 4).

Then run the doctor before anything else:

```sh
motioncheck doctor enclosure.step [usb_plug.step]    ...
```

| Exit code | Meaning |
|---|---|
| 0 | Ready |
| 3 | Fix the BLOCKING items in CAD and export again |
| 2 | Command misuse |

## 1. Autodesk Fusion

### 1a. Units

- For new designs: **My Profile** (top right) > **Preferences** > **General** > **Default Units** > **Design** > *Millimeter* [V1]. (That the setting sits under **General** is [U].)
- For an open design: **Browser** > **Document Settings** > **Units** > hover > **Change Active Units** > *Millimeter* [U, support-article snippet only].
- Which unit the STEP file is written in is not documented. **Measured on 2026-12-09:** Fusion 2706.1.17 writes `SI_UNIT(.CENTI.,.METRE.)` (centimetres) even when the design's units are millimetres. The importer converts it exactly, and `motioncheck reexport` records the conversion [G].
- Inch or centimetre files are fine: the importer converts them, and the doctor shows the conversion [T].

### 1b. Names

- In the **Browser**, double-click (or right-click > *Rename*) each component and body you will need. For example, name the plug `usb_plug` and the receptacle `usb_receptacle` [U: rename UI not read on an official page].
- motioncheck selectors use the **component** name. They do not use the occurrence name.
  - `usb_plug:1` is listed as `usb_plug`.
  - A component placed twice is listed as `Standoff[1]` and `Standoff[2]` [T, synthetic].
  - That Fusion writes the component name as the STEP product name and `name:1` as the instance name is [U].
  - **Measured, genuine Fusion 2706.1.17** [G]:
    - **Same-named occurrences.** A component placed twice is listed as `Standoff[1]` and `Standoff[2]`, as above.
    - **Imported STEP is wrapped.** Fusion wraps an imported STEP in a component named after its root
      product, so every path gains a prefix (`Enclosure_rev_4/usb-liner`). Selectors by name still
      match; exact-path selectors written for the original file do not.
    - **Duplicate names are renamed.** Where an imported file uses one product name for several
      distinct parts (for example 30 resistors all named `R_0603_1608Metric`), Fusion keeps one and
      renames the rest `R_0603_1608Metric (2)`, `(3)` and so on. motioncheck lists them as
      `R_0603_1608Metric__2_`. A selector that meant all 30 then names one. Give distinct parts distinct
      component names before exporting, and pin the project (`motioncheck project pin`) so a re-export
      that renames is flagged.
- Spaces, `.`, `(` and `)` become `_`.
- Avoid `#`, `/`, `[` and `]` in names. With the current loader they make selectors collide or fail (see the checker's README, Limits).
- Keep each body you need to move or name in **its own component**. Several bodies in one component can only be selected together, and body names are not selectors [T].
- Fusion adds a version suffix to the design name: the genuine file's only product is `volumetric_speed_test v1` [T].
  - When a file holds just one part, that name *is* the selector (`..._v1`), and it changes every time you save.
  - Use `@2:*` for "the only solid in input file 2", or make the plug a named component inside the enclosure design.

### 1c. Solids, not surfaces

- Fusion defines a solid as having "defining surfaces ... tightly connected along all edges, forming a closed ('water tight') volume" [V2]. "A surface has no thickness" [V3].
- To turn surfaces into a solid, use **Stitch** (surfaces into a solid) or **Thicken** [U: tool names not read on an official page].
- The doctor flags every surface body by name [T].

### 1d. Export: Route A, one file (recommended)

1. Put the plug, or its overmould envelope, as a component **in the enclosure design**.
   - Park it in front of the port on the insertion axis, or seat it.
   - Don't move it to the origin.
2. **File** > **Export** [V4].
3. Enter a **Name**.
4. Set **Type** to *STEP Files (\*.stp, \*.step)* [V4].
5. Set **Location**. On the desktop app, tick *Save to my computer*. That check-box label is [U]; [V4] only says "Specify the Location to save the file".
6. Click **Export** [V4]. In the web client the export is processed in the cloud and a download link arrives by email [V4].
7. In the rule, set `assembly = ["design.step"]` and `moving = ["usb_plug"]`. Or run `motioncheck init design.step --mover usb_plug --floor ...`. This route was tested end to end on a synthetic look-alike: PASS [T].

### 1e. Export: Route B, plug as its own file, same frame

- A per-component STEP export exists (right-click the component in the Browser > *Export*). Only an Autodesk KB snippet mentions it [U].
- **No official statement says whether that export keeps the component's position in the design frame** [U]. Don't rely on it.
- Safe variant:
  1. **File** > **Save As** a copy of the design.
  2. In the copy, delete everything except the plug. Don't move anything.
  3. **File** > **Export** as in 1d. The remaining plug keeps its design coordinates, because nothing was moved (reasoning, [U]).
- A plug saved as **its own design** has its own origin. That is the "moved to origin" mistake: the doctor exits 3 with `frame_mismatch`.
  - Run as-is, `check` returns a misleading FAIL ("the opening is missing") [T].

### 1f. STEP flavour

- Neither the Export dialog page nor the API's STEP export options list an AP214/AP242 choice [V4, V5]. No such option was found, so there is nothing to choose.
- The genuine Autodesk file declares `AUTOMOTIVE_DESIGN { 1 0 10303 214 3 1 1 }`, which is AP214 [T]. motioncheck reads AP214 and AP242 [T].
- **Measured, Fusion 2706.1.17** [G]: the export API writes AP214. Its header names `originating_system 'Autodesk Translation Framework v15.17.0.0'` and `preprocessor_version 'ST-DEVELOPER v20.2'`. Exporting the same design twice gives files that differ only in the header's name and time stamp.

### 1g. Axes

- "The default modeling orientation is Z up". It can be switched to **Y up** in Preferences, which needs a restart [V1].
- The Browser's **Origin** folder "Contains the origin point, X/Y/Z axes, and XY/XZ/YZ planes" [V6].
- Axis colours (X red, Y green, Z blue) and whether STEP export writes Fusion's internal axes unchanged are [U].
- So **don't read the axis from the ViewCube.** Read it from the exported boxes (section 4).

## 2. Onshape

### 2a. Units

- In the Export dialog, tick **Use custom units for export** and choose **Millimeter**. "If unchecked, the STEP file defaults to Meters" [V7].
- Metres are still converted correctly by the importer [T]. The doctor reports the unit, so a mm-thinking user isn't surprised.

### 2b. Names

- Rename a part: in the **Parts list**, right-click the part > **Properties** > **Name** [V8].
- Rename a tab: right-click > **Rename** [V8].
- Default names such as `Part 1`, `Part Studio 1` and instance names like `Part 1 <1>` are [U] (forum only). The doctor flags them as defaults.
- motioncheck selectors use part names, not instance names.
  - `Part 1 <1>` is listed as `Part_1`.
  - Two different parts both named `Part 1` are ambiguous: copy the full path from `parts`, or rename one [T, synthetic].

### 2c. Solids, not surfaces

- Parts must be solids. A surface that appears in the Parts list is dropped by motioncheck [T].
- Close surfaces into a solid with **Enclose** or **Thicken** [U: tool names not read on an official page].

### 2d. Export: Route A, one file (recommended)

1. Place the plug in the **Assembly** (or the Part Studio) in front of the port, or seated. Hide nothing you need.
2. Right-click the **Assembly** (or Part Studio) **tab** > **Export**. For an Assembly this "exports the entire Assembly at once" [V7].
3. Set **Format** to *STEP* [V7].
4. **Version**: keep **Use latest version** (the default) [V7].
   - Onshape supports AP203, AP214 and AP242 [V9]. The exact dropdown labels are [U].
   - AP242 and AP214 both load [T].
5. Tick **Use custom units for export** > **Millimeter** [V7].
6. Leave **Export models oriented Y axis up** **unticked** [V7: the option exists]. That ticking it would rotate the file away from the frame you measured in is an inference [U].
7. Leave **Export unique parts as individual files** unticked: "By default (unchecked) ... exported as one file" [V7].
8. **Include hidden instances in export**: leave it unticked unless the plug is hidden [V7].
9. Set **Options** to **Download** [V7].
10. Leave **Preprocessing** at *None* [V7: the option exists; the advice is [U]].

### 2e. Export: Route B, plug as its own file, same frame

- Right-click the plug in the **Parts list** > **Export** [V10]. The file name defaults to the tab name plus the part name [V10].
- Whether the part keeps its Part Studio coordinates is [U].
  - It is likely, because the Part Studio *is* the frame, but run the doctor's frame check.
  - A plug from a **different** Part Studio has a different origin: the doctor exits 3 with `frame_mismatch` [T].
- Assembly exports "should match your assembly", according to a forum reply that is not confirmed as Onshape staff [U].

### 2f. Axes

- "Every Part Studio, by default, has three planes (Top, Front, Right) and an Origin" [V8].
- The view cube is in the upper right corner [V11].
- Top = XY with Z up is [U]. Read the axis from the exported boxes (section 4).

## 3. Measure before you check

Write these down in CAD before you export. You will need them for the rule and to sanity-check `motioncheck parts`.

1. **Receptacle position.**
   - The XYZ of the face the plug seats against.
   - Its outward normal (for example −Y). The plug moves *against* this normal.
2. **Plug envelope.** The overmould or boot width × height × length in mm, and its leading face. The box from `parts` must match it within about 0.01 mm.
3. **Stroke.**
   - Parked plug: the distance from its leading face to the seat face. This is `travel`, with `start = 0`.
   - Seated plug: how far out insertion starts. That gives `travel` and `start = -travel`.
4. **Port opening.** Its size and centre, so you know the clearance you expect before the tool tells you.
5. **Clearance floor.** The `min` you require, and why (print tolerance, cable tolerance). The tool never chooses it.
6. **One known dimension of the enclosure**, for example the outer length, to compare with the doctor's model box. This catches unit and scale mistakes.

## 4. Which way is "into the port"?

Use the exported boxes, not the CAD view.

1. Run `motioncheck parts enclosure.step usb_plug.step --filter usb` (or `--filter <receptacle name>`).
2. Find the one axis on which the plug's box and the receptacle's box are **separated**. The other two axes overlap, because the plug is lined up with the port. That axis is the motion axis.
3. The **sign** points from the plug toward the receptacle. In the synthetic example:
   - plug `[25 -30 6.5  35 -10 11.5]`, receptacle `[26 6 6  34 14 12]`;
   - they are separated on Y (the plug's max Y is −10, the receptacle's min Y is 6) and overlap on X and Z;
   - so the direction is **+Y** (`direction = [0, 1, 0]`) and the gap 6 − (−10) = 16 mm is the parked `travel`.
4. Cross-check in CAD: measure from the plug's leading face to the seat face. The non-zero component (dX, dY or dZ) gives the axis, its sign and the stroke.
5. `motioncheck init` derives the same axis when it can identify the stop [T]. Pass `--axis=+Y --stop ...` when it asks.

## Sources (read 2026-12-08)

| # | Official page | Used for |
|---|---|---|
| V1 | https://help.autodesk.com/cloudhelp/ENU/Fusion-GetStarted/files/GUID-878489CD-3A23-4303-8450-C2F4F8E410B1.htm | Preferences: Default Units > Design; "default modeling orientation is Z up"; Y up needs a restart; My Profile > Preferences |
| V2 | https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/BRepGeometry_UM.htm | definition of a solid (closed, watertight) |
| V3 | https://help.autodesk.com/cloudhelp/ENU/Fusion-Patch/files/GUID-B1A3AD96-A19E-4A7E-A5A3-27327A4E074B.htm | "A surface has no thickness" |
| V4 | https://help.autodesk.com/cloudhelp/ENU/Fusion-Designs/files/ASM-EXPORT-DESIGN.htm | File > Export, Name, Type "STEP files (*.stp, *.step)", Location, Export; web client emails a link |
| V5 | https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/fusion_STEPExportOptions.htm | no schema option; geometry may be an occurrence or the root component |
| V6 | https://help.autodesk.com/cloudhelp/ENU/Fusion-Designs/files/GUID-38F2A3B4-CE01-4375-A21D-4CC9A743B2A1.htm | Browser Origin folder |
| V7 | https://cad.onshape.com/help/Content/File/exporting_files.htm (page states "Last Updated: December 02, 2026") | tab right-click > Export; STEP options: Use latest version, Use custom units (default metres), Y axis up, unique parts as individual files, hidden instances, Options: Download |
| V8 | https://cad.onshape.com/help/Content/PartStudio/part_studios.htm | Parts list > Properties > Name; tab Rename; Top/Front/Right planes and Origin |
| V9 | https://cad.onshape.com/help/Content/translation.htm | export supports STEP AP203, AP214, AP242 |
| V10 | https://cad.onshape.com/help/Content/exporting-files.htm | single part: Parts list > right-click > Export; default file name |
| V11 | https://cad.onshape.com/help/Content/View/view_navigation_and_the_view_cube.htm | view cube location |

The Fusion supported-formats page (https://help.autodesk.com/cloudhelp/ENU/Fusion-Designs/files/TPD-SUPPORTED-FILE-FORMATS.htm) lists STEP as an export format.

These could not be read: autodesk.com support articles, the Fusion blog and forums.autodesk.com (HTTP 403). Statements from them appear only as [U].

## Not verified (do these once with a real account, then update this file)

[G] marks facts measured on genuine Fusion 2706.1.17 exports on 2026-12-09. They were made through the
Fusion API's STEP export from unsaved designs; File > Export in the user interface was not separately
exercised. Onshape has not been exercised.

- **Fusion**
  - Whether a component-level STEP export (Browser right-click) keeps design coordinates.
  - The STEP length unit and schema Fusion writes today. *Now measured [G]: centimetres, AP214.*
  - Whether body names reach the STEP file.
  - The rename UI.
  - The Stitch and Thicken tool names.
  - Whether hidden components are left out of File > Export.
  - The exact "Save to my computer" label.
- **Onshape**
  - The STEP Version dropdown labels.
  - Whether a single-part export keeps Part Studio coordinates.
  - The default names ("Part 1", "Part 1 <1>").
  - The header `originating_system` string.
  - Whether "Y axis up" rotates the exported coordinates.
  - The Enclose and Thicken tool names.
- **One quick test settles the frame questions for either CAD.**
  1. Export the enclosure and the plug.
  2. Run the doctor.
  3. It must print READY with no `frame_*` item.
  4. The plug's box from `parts` must sit where you measured it (section 3, item 1).
