"""Phase 15 (W2) synthetic fixtures for the module adapters. Original geometry, generated here; nothing is copied from
hardware projects. Run with the CAD interpreter from the app folder:

    PYTHONPATH=. $MOTIONCHECK_PYTHON -B workbench/tests_modules/fixtures/phase15/make_phase15_fixtures.py [--force]

captive_box.step            Control for the C11 rotated-slide presentation: a closed 30 x 30 x 30 mm `case` with a
                            20 x 20 x 20 mm cavity and a 10 x 10 x 10 mm `block` resting on the cavity floor,
                            world-aligned. The block really cannot leave by any straight move, and every wall is
                            axis-aligned, so no untried in-plane slide exists: AutoScan's C11 must stay a trap item.
ambiguous_key.meshbundle.json
                            A Workbench MeshBundle (the geometry service's own encoding) of a 20 x 10 x 5 mm `plate`
                            in which the solid key `plate` appears twice (a second, translated copy of the same mesh
                            under the same key). Printability's review_bundle must refuse it ("Need one identified
                            solid"): the mapping from the key to triangles is ambiguous. Reachable in the UI through
                            Printability -> "Review a saved MeshBundle file".
plate.step                  The single plate the MeshBundle was made from (so the bundle is reproducible).
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STAMP = "2026-12-20T00:00:00"


def _export(bd, parts, path, label):
    root = bd.Compound(children=parts)
    root.label = label
    assert bd.export_step(root, path, timestamp=STAMP), path


def _labelled(shape, label):
    sols = shape.solids()
    assert len(sols) == 1, (label, len(sols))
    s = sols[0]
    s.label = label
    return s


def captive_box(bd):
    case = bd.Box(30, 30, 30, align=(bd.Align.MIN,) * 3) - bd.Box(20, 20, 20, align=(bd.Align.MIN,) * 3).moved(
        bd.Location((5, 5, 5)))
    block = bd.Box(10, 10, 10, align=(bd.Align.MIN,) * 3).moved(bd.Location((10, 10, 5)))
    return [_labelled(case, "case"), _labelled(block, "block")]


def plate(bd):
    return [_labelled(bd.Box(20, 10, 5, align=(bd.Align.MIN,) * 3), "plate")]


def ambiguous_bundle(step_path):
    import base64

    import numpy as np

    from workbench.server import geometry
    info = geometry.load_model([step_path])
    bundle = copy.deepcopy(geometry.mesh_bundle(info["model_id"]))
    assert len(bundle["solids"]) == 1, [s.get("key") for s in bundle["solids"]]
    twin = copy.deepcopy(bundle["solids"][0])
    pos = np.frombuffer(base64.b64decode(twin["positions"]), "<f4").reshape(-1, 3).copy()
    pos[:, 0] += 40.0                                   # a second instance, 40 mm along X, under the same key
    twin["positions"] = base64.b64encode(pos.astype("<f4").tobytes()).decode("ascii")
    bundle["solids"].append(twin)
    bundle["note"] = ("synthetic Phase 15 fixture: the key " + twin["key"] + " names two solids; Printability must "
                      "refuse it as an ambiguous mapping")
    return bundle


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    import build123d as bd
    made = []
    for name, build in (("captive_box.step", captive_box), ("plate.step", plate)):
        path = os.path.join(HERE, name)
        if os.path.exists(path) and not a.force:
            print(f"exists, kept: {path}")
            continue
        _export(bd, build(bd), path, name.removesuffix(".step"))
        made.append(path)
    path = os.path.join(HERE, "ambiguous_key.meshbundle.json")
    if not os.path.exists(path) or a.force:
        b = ambiguous_bundle(os.path.join(HERE, "plate.step"))
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(b, fh, sort_keys=True, indent=1)
            fh.write("\n")
        made.append(path)
    for p in made:
        print(f"wrote {os.path.basename(p)} ({os.path.getsize(p)} bytes)")


if __name__ == "__main__":
    sys.exit(main())
