# MotionCheck Printability v1

A local FDM review tool for a single part. Open the included sensor hub, click **Bridge span** and inspect the two bearings. Then compare the upright enclosure with a side pose. The face marker, section, raw depth probe and build directions all refer to the same mesh.

In the Workbench it is the *Printability* page. It can also run on its own, as described here. Methods and limits: [docs/CAPABILITIES.md](docs/CAPABILITIES.md); tests: [docs/VALIDATION.md](docs/VALIDATION.md).

## Run locally

In Terminal, in this folder, run the following, leave the process running and visit [the local viewer](http://127.0.0.1:8976/). Stop it with Ctrl-C. Use `./run serve --port 8977` if the default port is occupied.

```sh
./run
```

The launcher tries `PRINTABILITY_PYTHON`, `MOTIONCHECK_PYTHON`, the Python that the Workbench's installer remembered, and `python3`; it needs the packages of [requirements.txt](requirements.txt). The Three.js modules and fonts in `web/lib` work offline. A C++17 compiler has to be available as `c++` (the macOS command-line tools): the first analysis compiles a small ray library into a temporary folder. The tested platform is macOS arm64 with Chromium.

### A first design review

1. Choose **Open part** or drop a STEP, STL or 3MF. Declare the STL units. The info button beside the filename selects a solid or build item and shows topology, hashes and sampling coverage. The imported pose starts with +Z up. All lengths are millimetres.
2. Choose the printer control and pick the **A1 PLA** or **A1 PETG** preset. Check the material and dimensions. Spread starts unknown. Project settings within an uploaded 3MF never override your process.
3. Read **Findings**. A warning is a reason to inspect a region. A violation identifies an extent outside the declared box in this pose. Gold marks the selected geometry. A clean list gives no qualification. A grey heatmap cell has no accepted hit.
4. Choose **Thickness** and click a face. The readout uses the centroid of the picked cell. Its edge length describes sampling resolution. Use **M** and two picks for a straight mesh distance. Choose **S** for a movable section or **Section here** on a finding. Hatching shows the cut through material.
5. **Overhangs** reveals the undersides through the housing. Toggle the layers icon to see only visible faces. **Contact** looks up at the footprint. Drag to orbit, Shift-drag to pan and scroll to zoom. Click a coloured axis to look along it. **F** fits, **I** returns to isometric, and Escape clears the current tool.
6. Star exterior faces whose finish matters, then set **Priorities**. Click a ranking row to rotate the build. **Compare** keeps two independently orbitable panes. Each menu changes its own pose. Ranking rows change the second pane during comparison. Each pane fits independently, so use the table for size comparisons.
7. Download the advisory JSON from the header. Keep the original CAD and profile for reproducibility. Reopen the example menu on the filename to switch revisions.

## Use the analysis engine

```sh
./run inspect samples/Hub-A.step
./run inspect samples/Hub-B.stl --units mm --profile profiles/a1-petg.json
./run inspect samples/Calibration.step --pitch 1 --weights '{"contact":7,"exposure":6}'
```

`--index` selects a zero-based solid or 3MF item. `--cosmetic` accepts one-based face IDs. Use `--display` to include typed geometry buffers and masks. The default report keeps numeric findings, witnesses and metadata. For a future Workbench client, see the [isolated Python adapter](printability/adapter.py) and [wire contract](docs/ADAPTER.md).

## What changed in the example

The original sensor hub has a roof over an 18 mm opening, thin guide ribs, two light screw posts and a horizontal service bore. Revision B opens the roof and vents upward, reinforces the posts and rails, increases the mark size and moves the bore to the floor. The new bed-face opening deserves a fit check. This example changes interfaces to show the manufacturing tradeoff. Neither revision replaces released hardware.

## Scope and custody

Use trusted local design files. This prototype binds to loopback. It has no printer driver, dispatch, approval, publishing or repository-writing path. Uploaded bytes are held for the active request and STEP conversion uses a disposable directory. Profile edits and the most recent 100 coupon records stay in browser storage. The viewer retains one part and at most two scenes.

Tests: `MOTIONCHECK_PYTHON=... "$MOTIONCHECK_PYTHON" -B -m unittest discover -s tests` in this folder. Slicing, dry fits and physical validation remain to be done separately.
