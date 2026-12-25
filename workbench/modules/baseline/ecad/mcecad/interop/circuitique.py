"""Optional reader of Circuitique project files (never imports Circuitique; PyYAML only if present).

Maps the mechanically relevant parts of a Circuitique ``requirements.yaml`` to interchange requirements:

* ``manufacturing.parts.<refs>.populated: false``           -> ``not_populated`` (the part has no body)
* ``manufacturing.bodies.<ref>`` (rects, ``max_overhang``)   -> ``body_outline`` (2D outline in the footprint frame) and,
  for a body allowed to overhang one board edge, ``external_access`` with the axis of that edge
* ``manufacturing.orientation.<ref>.body_direction``         -> ``faces`` (the direction the body points)
* ``requirements`` entries of kind ``mfg.keepout``             -> ``keepout`` (areas, when stated as polygons)

and reads a Circuitique identity manifest (``files`` with roles and SHA-256) for pairing. Everything carries its source.
"""
from __future__ import annotations

import json
import os

EDGE_AXIS = {"left": "-x", "right": "+x", "up": "+y", "top": "+y", "down": "-y", "bottom": "-y"}


def _yaml(path):
    try:
        import yaml  # noqa: PLC0415
    except ImportError as e:  # pragma: no cover - depends on the environment
        raise RuntimeError("reading Circuitique YAML needs PyYAML (pip install pyyaml), or export JSON instead") from e
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _refs(key):
    return [r.strip() for r in str(key).split(",") if r.strip()]


def requirements_from_yaml(path) -> list:
    data = _yaml(path) or {}
    src = os.path.basename(path)
    out = []
    mfg = data.get("manufacturing") or {}
    for key, v in (mfg.get("parts") or {}).items():
        if isinstance(v, dict) and v.get("populated") is False:
            for r in _refs(key):
                out.append({"kind": "not_populated", "ref": r, "source": f"circuitique:{src}#manufacturing.parts "
                                                                       f"({v.get('source', '')})".strip()})
    for ref, v in (mfg.get("bodies") or {}).items():
        items = v if isinstance(v, list) else [v]
        rects = []
        for it in items:
            if isinstance(it, dict) and "rect" in it:
                rects.append({"name": it.get("name", ""), "rect": [float(x) for x in it["rect"]],
                              "max_overhang": it.get("max_overhang", {})})
        if rects:
            out.append({"kind": "body_outline", "ref": ref, "rects_footprint_frame": rects,
                        "source": f"circuitique:{src}#manufacturing.bodies.{ref}"})
            edges = {e for r in rects for e in (r["max_overhang"] or {})}
            if len(edges) == 1:
                e = next(iter(edges))
                out.append({"kind": "external_access", "ref": ref, "axis": EDGE_AXIS.get(e),
                            "axis_frame": "board (Circuitique board_frame, y up)",
                            "source": f"circuitique:{src}#manufacturing.bodies.{ref}.max_overhang ({e} edge)"})
    for ref, v in (mfg.get("orientation") or {}).items():
        if isinstance(v, dict) and v.get("body_direction"):
            out.append({"kind": "faces", "ref": ref, "direction": v["body_direction"],
                        "source": f"circuitique:{src}#manufacturing.orientation.{ref}"})
    for r in data.get("requirements") or []:
        if isinstance(r, dict) and r.get("kind") == "mfg.keepout":
            for area in r.get("areas", []) if isinstance(r.get("areas"), list) else []:
                if isinstance(area, dict) and "polygon" in area:
                    out.append({"kind": "keepout", "name": area.get("name", r.get("id", "keepout")),
                                "polygon": area["polygon"], "max_height_mm": area.get("max_height", 0.0),
                                "source": f"circuitique:{src}#{r.get('id', 'mfg.keepout')}"})
    return out


def project_board(project_yaml) -> str | None:
    """The board file a Circuitique project.yaml names (resolved against its folder)."""
    data = _yaml(project_yaml) or {}
    base = os.path.dirname(os.path.abspath(project_yaml))
    for key in ("board", "pcb"):
        v = data.get(key) or (data.get("design") or {}).get(key) or (data.get("artifacts") or {}).get(key)
        if isinstance(v, str):
            return os.path.normpath(os.path.join(base, v))
    return None


def identity_manifest(path) -> dict:
    """A Circuitique identity manifest or result JSON (its ``files`` entries with roles and SHA-256)."""
    with open(path) as fh:
        data = json.load(fh)
    return data.get("identity", data)
