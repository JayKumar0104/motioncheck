"""Rigid poses shared by every Workbench module (phase11/SPEC.md 3.3, 3.4). Lead-owned.

A pose is a 4x4 rigid transform, row-major, lengths in mm, as a flat list of 16 floats ("Mat4"). It is applied to a
solid placed in the assembly frame (the frame of input slot 1), so the identity is the CAD pose.

The conventions are the checker's own:
- translation: the solid moves by `direction * t` (direction normalised here, as the checker normalises it);
- rotation: the right-hand rotation by `angle_deg` about the axis through `point_mm` along `axis`, the same as
  `motioncheck.replay._rotation_trsf` (OCCT gp_Trsf.SetRotation(gp_Ax1(point, dir), radians)).

Pure Python: no OCP import, so the evidence adapter and the tests stay light. `to_gp_trsf` converts for OCCT callers.
"""
from __future__ import annotations

import math

IDENTITY = [1.0, 0.0, 0.0, 0.0,
            0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0,
            0.0, 0.0, 0.0, 1.0]


def _unit(v):
    v = [float(c) for c in v]
    n = math.sqrt(sum(c * c for c in v))
    if not (n > 0.0) or not math.isfinite(n):
        raise ValueError(f"not a direction: {v}")
    return [c / n for c in v]


def translation(direction, t_mm):
    """Mat4 for a translation by unit(direction) * t_mm."""
    d = _unit(direction)
    t = float(t_mm)
    return [1.0, 0.0, 0.0, d[0] * t,
            0.0, 1.0, 0.0, d[1] * t,
            0.0, 0.0, 1.0, d[2] * t,
            0.0, 0.0, 0.0, 1.0]


def translation_vector(v_mm):
    """Mat4 for a translation by the vector v_mm (not normalised)."""
    x, y, z = (float(c) for c in v_mm)
    return [1.0, 0.0, 0.0, x,
            0.0, 1.0, 0.0, y,
            0.0, 0.0, 1.0, z,
            0.0, 0.0, 0.0, 1.0]


def rotation(point_mm, axis, angle_deg):
    """Mat4 for the right-hand rotation by angle_deg about the axis through point_mm (Rodrigues)."""
    k = _unit(axis)
    p = [float(c) for c in point_mm]
    th = math.radians(float(angle_deg))
    c, s = math.cos(th), math.sin(th)
    C = 1.0 - c
    x, y, z = k
    r = [[c + x * x * C, x * y * C - z * s, x * z * C + y * s],
         [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
         [z * x * C - y * s, z * y * C + x * s, c + z * z * C]]
    # x' = R (x - p) + p  ->  translation part p - R p
    tx = [p[i] - sum(r[i][j] * p[j] for j in range(3)) for i in range(3)]
    return [r[0][0], r[0][1], r[0][2], tx[0],
            r[1][0], r[1][1], r[1][2], tx[1],
            r[2][0], r[2][1], r[2][2], tx[2],
            0.0, 0.0, 0.0, 1.0]


def compose(a, b):
    """a @ b (apply b first, then a)."""
    out = [0.0] * 16
    for i in range(4):
        for j in range(4):
            out[i * 4 + j] = sum(a[i * 4 + k] * b[k * 4 + j] for k in range(4))
    return out


def apply(m, xyz):
    x, y, z = (float(c) for c in xyz)
    return [m[0] * x + m[1] * y + m[2] * z + m[3],
            m[4] * x + m[5] * y + m[6] * z + m[7],
            m[8] * x + m[9] * y + m[10] * z + m[11]]


def is_identity(m, tol=1e-12):
    return all(abs(float(a) - b) <= tol for a, b in zip(m, IDENTITY))


def max_abs_diff(a, b):
    return max(abs(float(x) - float(y)) for x, y in zip(a, b))


def validate(m):
    """Raise ValueError unless m is 16 finite numbers forming a rigid transform (orthonormal rotation, det +1)."""
    if not isinstance(m, (list, tuple)) or len(m) != 16:
        raise ValueError("a pose must be 16 numbers (row-major 4x4)")
    v = [float(c) for c in m]
    if not all(math.isfinite(c) for c in v):
        raise ValueError("a pose must be finite")
    if abs(v[12]) > 1e-12 or abs(v[13]) > 1e-12 or abs(v[14]) > 1e-12 or abs(v[15] - 1.0) > 1e-12:
        raise ValueError("a pose's last row must be 0 0 0 1")
    r = [[v[0], v[1], v[2]], [v[4], v[5], v[6]], [v[8], v[9], v[10]]]
    for i in range(3):
        for j in range(3):
            d = sum(r[k][i] * r[k][j] for k in range(3))
            if abs(d - (1.0 if i == j else 0.0)) > 1e-9:
                raise ValueError("a pose's rotation part must be orthonormal")
    det = (r[0][0] * (r[1][1] * r[2][2] - r[1][2] * r[2][1])
           - r[0][1] * (r[1][0] * r[2][2] - r[1][2] * r[2][0])
           + r[0][2] * (r[1][0] * r[2][1] - r[1][1] * r[2][0]))
    if abs(det - 1.0) > 1e-9:
        raise ValueError("a pose must be a proper rotation (det +1), not a reflection")
    return v


def to_gp_trsf(m):
    """OCCT gp_Trsf for a validated Mat4."""
    from OCP.gp import gp_Trsf
    v = validate(m)
    t = gp_Trsf()
    t.SetValues(v[0], v[1], v[2], v[3],
                v[4], v[5], v[6], v[7],
                v[8], v[9], v[10], v[11])
    return t


def motion_pose(motion, value):
    """Mat4 of a Motion (phase11/SPEC.md 3.4) at parameter `value` (mm for translation, deg for rotation)."""
    if motion.get("kind") == "translation":
        tr = motion["translation"]
        return translation(tr["direction"], value)
    if motion.get("kind") == "rotation":
        ro = motion["rotation"]
        return rotation(ro["axis_point_mm"], ro["axis_direction"], value)
    raise ValueError(f"unknown motion kind {motion.get('kind')!r}")
