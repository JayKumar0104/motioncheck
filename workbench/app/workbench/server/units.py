"""Unit-aware dimension entry (phase12/SPEC.md 1 I5). Lead-owned.

Both engines store lengths in millimetres (MotionCheck keys end in _mm) and angles in degrees. The Workbench accepts a
number with a unit and converts it exactly: the factor is a decimal constant (1 in = 25.4 mm by definition), the
product is computed in decimal arithmetic and rounded to 1e-9 mm, and the original entry is returned with the value so
the user sees both. A bare number takes the field's unit (mm or deg). Anything else is an error, never a guess: a comma, too,
which is a decimal point in one country and nothing in another ("0,25 mm" was saved as 25 mm; Phase 17, lane reh F4).
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

LENGTH = {"mm": Decimal(1), "millimeter": Decimal(1), "millimetre": Decimal(1), "cm": Decimal(10), "m": Decimal(1000),
          "um": Decimal("0.001"), "µm": Decimal("0.001"), "micron": Decimal("0.001"), "in": Decimal("25.4"),
          "inch": Decimal("25.4"), '"': Decimal("25.4"), "thou": Decimal("0.0254"), "mil": Decimal("0.0254")}
ANGLE = {"deg": Decimal(1), "°": Decimal(1), "degree": Decimal(1), "degrees": Decimal(1),
         "rad": None, "radian": None, "radians": None}
_NUM = re.compile(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(.*?)\s*$")
Q = Decimal("1e-9")


class UnitError(ValueError):
    pass


def _split(text):
    if isinstance(text, bool):
        raise UnitError(f"{text!r} is not a number")
    if isinstance(text, (int, float)):
        return Decimal(repr(text)), ""
    if not isinstance(text, str) or not text.strip():
        raise UnitError("a number is required")
    if "," in text:
        raise UnitError(f"{text!r}: write a decimal point and no commas (0.25, 1250.5)")
    m = _NUM.match(text)
    if not m:
        raise UnitError(f"{text!r} is not a number with a unit (e.g. 0.5 mm, 0.02 in, 90 deg)")
    try:
        return Decimal(m.group(1)), m.group(2).strip().lower()
    except InvalidOperation:
        raise UnitError(f"{text!r} is not a number")


def length_mm(text):
    """'0.5', '0.5 mm', '20 thou', '0.02 in' -> (mm as float, normalized entry text)."""
    v, u = _split(text)
    u = u or "mm"
    if u not in LENGTH:
        raise UnitError(f"unknown length unit {u!r} (use mm, cm, m, um, in or thou)")
    mm = (v * LENGTH[u]).quantize(Q)
    return float(mm), f"{v} {u}"


def angle_deg(text):
    """'90', '90 deg', '1.5708 rad' -> degrees. Radians are converted with pi to 30 digits."""
    v, u = _split(text)
    u = u or "deg"
    if u not in ANGLE:
        raise UnitError(f"unknown angle unit {u!r} (use deg or rad)")
    if ANGLE[u] is None:
        pi = Decimal("3.141592653589793238462643383279")
        deg = (v * Decimal(180) / pi).quantize(Q)
    else:
        deg = (v * ANGLE[u]).quantize(Q)
    return float(deg), f"{v} {u}"


def convert(field_kind, text):
    """field_kind: 'length' | 'angle' | 'number' | 'count'."""
    if field_kind == "length":
        return length_mm(text)
    if field_kind == "angle":
        return angle_deg(text)
    v, u = _split(text)
    if u:
        raise UnitError(f"{text!r}: this field takes a plain number")
    if field_kind == "count":
        if v != v.to_integral_value():
            raise UnitError(f"{text!r} must be a whole number")
        return int(v), str(int(v))
    return float(v), str(v)
