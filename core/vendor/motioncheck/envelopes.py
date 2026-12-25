"""Modeled envelopes (phase5/SPEC.md 2.3): bodies that are not in the STEP, built by the checker in the
assembly frame of input slot 1 and keyed `@env:<name>`.

A cylinder's tip is the centre of its leading end face; the body extends `length_mm` behind the tip,
opposite to the approach direction. The envelope is built at the s = 0 pose of its operation (the tip on
the target datum); the engines then translate it along the approach direction like any moving part.
"""
from __future__ import annotations

import math

from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

from .step_loader import Leaf

ENV_SLOT = "env"
FRAME = "assembly frame of input slot 1, mm"


def _unit(v):
    n = math.sqrt(sum(float(x) * float(x) for x in v))
    if not n:
        raise ValueError("envelope direction must not be [0, 0, 0]")
    return [float(x) / n for x in v]


def build(defn, tip_mm, direction, slot=ENV_SLOT) -> Leaf:
    """The envelope solid `defn` (project_types.EnvelopeDef) with its tip at `tip_mm`, approaching along
    `direction`. Returns a Leaf whose solid_key is "@env:<name>" (slot "env", path = name)."""
    if defn.kind != "cylinder":
        raise ValueError(f"envelope {defn.id}: kind {defn.kind!r} is not supported (cylinder)")
    u = _unit(direction)
    tip = [float(x) for x in tip_mm]
    L, r = float(defn.length_mm), float(defn.diameter_mm) / 2.0
    base = [tip[i] - L * u[i] for i in range(3)]
    ax = gp_Ax2(gp_Pnt(*base), gp_Dir(*u))
    shape = BRepPrimAPI_MakeCylinder(ax, r, L).Shape()
    leaf = Leaf(path=defn.id, label=defn.id, ancestors=(), shape=shape, slot=slot, file="", node=defn.id)
    leaf.envelope = record(defn, tip, u)
    return leaf


def record(defn, tip_mm, direction):
    """The built-envelope record (SPEC 2.3; witness `mover.envelope`, SPEC 4.2)."""
    return {"name": defn.id, "key": f"@{ENV_SLOT}:{defn.id}", "kind": defn.kind,
            "diameter_mm": float(defn.diameter_mm), "length_mm": float(defn.length_mm),
            "tip_mm": None if tip_mm is None else [round(float(x), 9) + 0.0 for x in tip_mm],
            "direction": None if direction is None else [round(float(x), 12) + 0.0 for x in direction],
            "basis": defn.basis, "frame": FRAME,
            "note": "tip = centre of the leading end face at the s = 0 pose; the body extends length_mm behind "
                    "the tip, opposite to the direction"}
