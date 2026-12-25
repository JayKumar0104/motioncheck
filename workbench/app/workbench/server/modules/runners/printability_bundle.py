"""Subprocess runner: Printability's own `printability.adapter.review_bundle` on the Workbench's actual MeshBundle.

Runs under the CAD interpreter (passed explicitly by the adapter), never inside the Workbench server process:

    python -B -I printability_bundle.py --repo REPO --module PRINTABILITY_ROOT --out RESULT.json \
        --bundle-out BUNDLE.json (--files A.step [B.step ...] | --bundle BUNDLE_IN.json) --solid KEY \
        [--expect-model-id ID] [--profile JSON] [--priorities JSON] [--cosmetic JSON]

With --files the MeshBundle comes from the Workbench's own geometry service (`workbench.server.geometry.load_model`
then `mesh_bundle`), exactly as the viewer receives it; it is saved next to the result so the review is bound to the
triangles it analysed. With --bundle a MeshBundle JSON the Workbench already produced is analysed as it is.

This runner computes nothing itself: the review is the module's return value, written unchanged under `event`.
Exit codes: 0 reviewed; 3 refused by the module or the binding (ambiguous key, broken or partial face mapping, model
id mismatch, unreadable input); 2 usage; 4 internal error.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import traceback

RUNNER_SCHEMA = "motioncheck.workbench-module-runner/1"


def _sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, allow_nan=False)
    os.replace(tmp, path)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="printability_bundle")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--module", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--bundle-out", required=True)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--files", nargs="+")
    src.add_argument("--bundle")
    ap.add_argument("--solid", required=True)
    ap.add_argument("--expect-model-id")
    ap.add_argument("--profile")
    ap.add_argument("--priorities")
    ap.add_argument("--cosmetic")
    a = ap.parse_args(argv)
    sys.dont_write_bytecode = True
    # explicit import roots only (the interpreter runs with -I: no PYTHONPATH, no script directory)
    sys.path.insert(0, os.path.abspath(a.repo))
    sys.path.insert(0, os.path.abspath(a.module))
    out = {"schema": RUNNER_SCHEMA, "module_call": "printability.adapter.review_bundle", "solid": a.solid,
           "refused": False, "refused_by": None, "error": None, "model": None, "bundle": None, "event": None}
    stage = "the Workbench geometry service (load_model / mesh_bundle)" if a.files else "the MeshBundle file reader"
    try:
        profile = json.loads(a.profile) if a.profile else None
        priorities = json.loads(a.priorities) if a.priorities else None
        cosmetic = json.loads(a.cosmetic) if a.cosmetic else None
    except ValueError as e:
        print(f"printability_bundle: bad JSON argument: {e}", file=sys.stderr)
        return 2
    try:
        if a.files:
            from workbench.server import geometry
            info = geometry.load_model(a.files)
            bundle = geometry.mesh_bundle(info["model_id"])
            out["model"] = {"model_id": info["model_id"], "files": info["files"],
                            "solids": [s.get("key") for s in info.get("solids", [])],
                            "tessellation": info.get("tessellation"), "warnings": info.get("warnings", []),
                            "source": "workbench.server.geometry.load_model + mesh_bundle"}
            blob = json.dumps(bundle, sort_keys=True).encode("utf-8")
            with open(a.bundle_out, "wb") as fh:
                fh.write(blob)
        else:
            with open(a.bundle, "rb") as fh:
                blob = fh.read()
            bundle = json.loads(blob.decode("utf-8"))
            with open(a.bundle_out, "wb") as fh:
                fh.write(blob)
            out["model"] = {"model_id": bundle.get("model_id"), "files": None, "solids": None,
                            "source": f"MeshBundle file {os.path.abspath(a.bundle)}"}
        out["bundle"] = {"path": os.path.abspath(a.bundle_out), "sha256": _sha_bytes(blob), "bytes": len(blob),
                         "model_id": bundle.get("model_id"),
                         "solid_entries_for_key": sum(1 for s in bundle.get("solids", []) if s.get("key") == a.solid)}
        stage = "the runner's model-id binding"
        if a.expect_model_id and bundle.get("model_id") != a.expect_model_id:
            raise ValueError(f"model id {bundle.get('model_id')} is not the requested model {a.expect_model_id}: the "
                             "geometry or the tessellation policy changed since the model was opened")
        from printability.adapter import review_bundle
        stage = "the module (printability.adapter.review_bundle)"
        out["event"] = review_bundle(bundle, a.solid, profile=profile, priorities=priorities, cosmetic=cosmetic)
    except (ValueError, LookupError, KeyError, TypeError) as e:
        out["refused"] = True
        out["refused_by"] = stage
        out["error"] = f"{type(e).__name__}: {e}"
        _write_json(a.out, out)
        print(f"printability_bundle: refused: {out['error']}", file=sys.stderr)
        return 3
    except Exception as e:  # noqa: BLE001 - internal error: no valid review
        traceback.print_exc()
        out["refused"] = False
        out["error"] = f"internal error {type(e).__name__}: {e}"
        _write_json(a.out, out)
        return 4
    _write_json(a.out, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
