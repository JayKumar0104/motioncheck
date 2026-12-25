"""Integration adapter for the MotionCheck Workbench (docs/INTEGRATION.md).

Two ways to integrate, both read-only towards the Workbench and the checker:

1. In-process (the Workbench server imports this module):

       from autoscan.adapter import scan_for_workbench
       result = scan_for_workbench(paths, profile="screening", on_event=send_to_browser, cancel=threading_event)

   It returns the `motioncheck.autoscan/1` result with a `workbench` block added: for every finding the solids to draw
   by role (the Workbench's focus / ghost display), the faces to highlight (the Workbench's face_index), a marker and a
   section plane through the witness; for every proposal the authoring form it pre-fills. Solid keys and face indices
   are the Workbench's own (geometry.load_model), so no translation is needed.

2. As a job (the Workbench's job system runs subprocesses):

       bin/autoscan scan FILE... --out RESULT.json --progress jsonl --cancel-file RESULT.cancel

   Progress events are JSON lines on stderr; creating the cancel file stops the scan, which still writes RESULT.json
   with status "partial". Exit codes: 0 complete, 5 partial, 3 input error, 4 internal error (no valid result).

The adapter never turns a finding into a verdict: `workbench.verdict` does not exist. Verdicts stay with the checker
runs the Workbench already makes; proposals reach the checker only through `autoscan confirm` (or the Workbench's own
authoring forms, which the user saves explicitly).
"""
from __future__ import annotations

import math

import numpy as np

from . import engine
from .progress import Control

FORM_OF = {"clearance": "clearance", "move": "move", "tool_approach": "tool_access", "pcb_mounting": "pcb_mounting",
           "group": "rigid_group", "intent": "acknowledge"}


class _EventControl(Control):
    """Control that also stops when an external threading.Event is set (the Workbench's job cancel button)."""

    def __init__(self, cancel=None, **kw):
        super().__init__(**kw)
        self._external = cancel

    def stopped(self):
        if self._external is not None and self._external.is_set():
            self.cancel("cancelled by the Workbench")
            return True
        return super().stopped()


def scan_for_workbench(paths, *, profile=None, intent_path=None, budget_s=None, on_event=None, cancel=None):
    ctl = _EventControl(cancel=cancel, budget_s=budget_s)
    res = engine.scan(paths, profile=profile, intent_path=intent_path, progress_mode="none",
                      listeners=[on_event] if on_event else (), control=ctl)
    res["workbench"] = workbench_block(res)
    return res


def _unit(v):
    v = np.asarray(v, dtype=float)
    n = float(np.linalg.norm(v))
    return (v / n).tolist() if n > 1e-12 else None


def _section_normal(f):
    """A plane normal through the witness that shows the condition in section."""
    w = f.get("witness") or {}
    q = w.get("query")
    if q == "exact_distance" and w.get("points_mm"):
        a, b = w["points_mm"]
        n = _unit(np.subtract(b, a))
        if n:
            # a section containing the gap direction: perpendicular to it and to the dominant axis
            ax = np.eye(3)[int(np.argmin(np.abs(n)))]
            return _unit(np.cross(n, ax))
    if q in ("corridor_common", "translation_witness") and w.get("direction"):
        d = np.asarray(w["direction"], dtype=float)
        ax = np.eye(3)[int(np.argmin(np.abs(d)))]
        return _unit(np.cross(d, ax))
    inter = f.get("interference") or {}
    if inter.get("thinnest_axis"):
        return _unit(inter["thinnest_axis"])
    if (inter.get("fit") or {}).get("axis_direction"):
        d = np.asarray(inter["fit"]["axis_direction"], dtype=float)
        ax = np.eye(3)[int(np.argmin(np.abs(d)))]
        return _unit(np.cross(d, ax))
    if (inter.get("planar") or {}).get("n"):
        n = np.asarray(inter["planar"]["n"], dtype=float)
        ax = np.eye(3)[int(np.argmin(np.abs(n)))]
        return _unit(np.cross(n, ax))
    return [0.0, 0.0, 1.0]


PRIMARY_ROLES = {"part", "fastener_or_pin", "inserted", "moving", "trapped", "floating", "fastener", "hole_part",
                 "instance", "variant_a", "solid", "unit"}


def workbench_block(res):
    out = {"findings": {}, "proposals": {}, "groups": {},
           "note": "display hints only: every value is copied from the finding it belongs to"}
    for f in res.get("findings", []):
        keys = []
        primary, secondary = [], []
        for c in f["components"]:
            ks = c.get("solids") or [c["key"]]
            keys += ks
            (primary if c.get("role") in PRIMARY_ROLES else secondary).extend(ks)
        if not primary and keys:
            primary = keys[:1]
            secondary = keys[1:]
        loc = f.get("location_mm")
        hint = {"focus": sorted(set(keys)), "primary": sorted(set(primary)), "secondary": sorted(set(secondary) -
                                                                                                set(primary)),
                "ghost_others": True,
                "faces": [{"solid": x["solid"], "face_index": x["face_index"]} for x in f.get("faces", [])],
                "marker_mm": loc,
                "section": ({"point_mm": loc, "normal": _section_normal(f)} if loc and all(map(math.isfinite, loc))
                            else None),
                "badge": {"kind": f["kind"], "priority": f"P{f['priority']}", "evidence": f["evidence"],
                          "confidence": f["confidence"], "acknowledged": bool(f.get("acknowledged") and not
                                                                              f["acknowledged"].get("stale"))}}
        w = f.get("witness") or {}
        if w.get("query") == "exact_distance" and w.get("points_mm"):
            hint["dimension"] = {"from_mm": w["points_mm"][0], "to_mm": w["points_mm"][1],
                                 "value_mm": w.get("distance_mm")}
        if w.get("query") == "translation_witness":
            hint["motion_preview"] = {"moving": w.get("moving"), "direction": w.get("direction"),
                                      "to_s_mm": w.get("witness_s_mm"), "note": "display only: the Workbench animates "
                                      "the exact rigid translation; the witness volume is the scan's"}
        out["findings"][f["id"]] = hint
    for g in res.get("groups", []):
        out["groups"][g["id"]] = {"members": g["members"], "representative": g["representative"]}
    for p in res.get("proposals", []):
        out["proposals"][p["id"]] = {"form": FORM_OF.get(p["kind"], p["kind"]), "prefill": p["construct"],
                                     "fields": p.get("fields", {}), "validated": (p.get("validation") or {}).get(
                                         "validated"), "from_findings": p["from_findings"]}
    return out
