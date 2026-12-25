"""holecheck rule files (TOML). Schema: SPEC.md section 7."""
from __future__ import annotations

import hashlib
import math
import os
import tomllib
from dataclasses import dataclass, field


class RuleError(Exception):
    """Malformed rule file: a usage error (exit 2), not a verdict."""


@dataclass
class Rule:
    path: str
    sha256: str
    name: str
    assembly: object
    board: list
    hole_range: tuple
    expected_holes: int | None
    mating: list
    side: tuple | None
    search_radius: float
    search_depth: float
    pair_angle_deg: float
    screw_d: float
    min_clearance: float
    max_offset: float
    max_angle_deg: float
    max_gap: float
    band: float
    angle_band_deg: float
    seat_annulus: float
    raw: dict = field(default_factory=dict)


def _list(v, what):
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list) or not v or not all(isinstance(x, str) and x for x in v):
        raise RuleError(f"{what} must be a non-empty string or list of strings")
    return v


def load_rule(path: str) -> Rule:
    try:
        with open(path, "rb") as fh:
            blob = fh.read()
        d = tomllib.loads(blob.decode())
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise RuleError(f"{path}: {e}") from e
    base = os.path.dirname(os.path.abspath(path))

    def get(sec, key, default=KeyError):
        v = d.get(sec, {}).get(key, default)
        if v is KeyError:
            raise RuleError(f"{path}: missing [{sec}] {key}")
        return v

    def num(sec, key, default=KeyError, positive=False, nonneg=False):
        v = get(sec, key, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise RuleError(f"{path}: [{sec}] {key} must be a number")
        if positive and v <= 0:
            raise RuleError(f"{path}: [{sec}] {key} must be > 0")
        if nonneg and v < 0:
            raise RuleError(f"{path}: [{sec}] {key} must be >= 0")
        return float(v)

    def resolve(p):
        if not isinstance(p, str):
            raise RuleError(f"{path}: [check] assembly must be a path or list of paths")
        p = os.path.expanduser(p)
        return p if os.path.isabs(p) else os.path.normpath(os.path.join(base, p))

    asm = get("check", "assembly")
    asm = resolve(asm) if isinstance(asm, str) else [resolve(p) for p in asm]
    rng = get("board", "hole_diameter_range")
    if (not isinstance(rng, list) or len(rng) != 2 or not all(isinstance(x, (int, float)) for x in rng)
            or not 0 < rng[0] <= rng[1]):
        raise RuleError(f"{path}: [board] hole_diameter_range must be [min, max] with 0 < min <= max")
    exp = get("board", "expected_holes", None)
    if exp is not None and (isinstance(exp, bool) or not isinstance(exp, int) or exp < 0):
        raise RuleError(f"{path}: [board] expected_holes must be a non-negative integer")
    side = get("mating", "side", None)
    if side is not None:
        if not isinstance(side, list) or len(side) != 3 or not all(isinstance(x, (int, float)) for x in side):
            raise RuleError(f"{path}: [mating] side must be a 3-vector")
        n = math.sqrt(sum(x * x for x in side))
        if n == 0:
            raise RuleError(f"{path}: [mating] side must be non-zero")
        side = tuple(x / n for x in side)
    return Rule(
        path=os.path.abspath(path), sha256=hashlib.sha256(blob).hexdigest(),
        name=str(d.get("check", {}).get("name", os.path.basename(path))),
        assembly=asm,
        board=_list(get("board", "parts"), "[board] parts"),
        hole_range=(float(rng[0]), float(rng[1])),
        expected_holes=exp,
        mating=_list(get("mating", "parts"), "[mating] parts"),
        side=side,
        search_radius=num("mating", "search_radius", positive=True),
        search_depth=num("mating", "search_depth", 10.0, positive=True),
        pair_angle_deg=num("mating", "pair_angle_deg", 10.0, positive=True),
        screw_d=num("screw", "diameter", positive=True),
        min_clearance=num("limits", "min_radial_clearance"),
        max_offset=num("limits", "max_offset", nonneg=True),
        max_angle_deg=num("limits", "max_angle_deg", nonneg=True),
        max_gap=num("limits", "max_seating_gap", nonneg=True),
        band=num("limits", "band", 0.005, nonneg=True),
        angle_band_deg=num("limits", "angle_band_deg", 0.01, nonneg=True),
        seat_annulus=num("limits", "seat_annulus", 1.0, positive=True),
        raw=d,
    )
