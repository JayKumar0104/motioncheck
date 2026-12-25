"""Selectable review profiles (SPEC section 4). Every threshold a finding uses comes from here, with its basis and
the profile's name (SPEC A4). Built-in profiles live in autoscan/profiles/*.toml; a user file may be given instead.
"""
from __future__ import annotations

import hashlib
import os
import tomllib

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "profiles")
DEFAULT = "screening"

# Values common to every profile unless a profile overrides them (the checker's own tolerances where they exist).
COMMON = {
    "contact_tol_mm": (1e-4, "the MotionCheck checker's contact tolerance (engine.Settings.contact_tol)"),
    "volume_tol_mm3": (1e-3, "the MotionCheck checker's interference volume tolerance (engine.Settings.overlap_vol_tol)"),
    "press_fit_a": (0.0015, "press-fit band: diametral interference <= a * D + b covers ISO 286 H7/s6..u6 fits"),
    "press_fit_b_mm": (0.02, "press-fit band constant term (see press_fit_a)"),
    "thread_ratio_lo": (0.70, "hole/shank radius ratio of a thread modelled at its major diameter in a tap-drill or "
                              "pilot hole (ISO metric minor/major about 0.8 to 0.9; thread-forming pilots 0.75 to 0.9)"),
    "thread_ratio_hi": (0.95, "upper end of the thread-engagement ratio range"),
    "coaxial_tol_mm": (0.01, "two cylinder axes count as one line within 0.01 mm"),
    "coaxial_tol_deg": (0.5, "and within 0.5 degrees"),
    "min_solid_volume_mm3": (1e-6, "a solid below 1e-6 mm^3 is a sliver"),
    "min_solid_extent_mm": (0.01, "a solid whose largest extent is under 0.01 mm is a sliver"),
    "max_tolerance_mm": (0.01, "a shape tolerance above 0.01 mm hides contact and gap differences of that size"),
    "parallel_tol_deg": (0.5, "planar faces count as anti-parallel within 0.5 degrees"),
    "axis_parallel_tol_deg": (1.0, "hole axes count as parallel within 1 degree (misalignment search)"),
    "stack_gap_mm": (1.0, "holes of stacked parts are adjacent when their ends are within 1 mm along the axis"),
    "duplicate_fraction": (0.99, "a copy shares at least 99 % of the smaller volume"),
    "coincident_fraction": (0.90, "two different solids sharing at least 90 % of the smaller volume are coincident"),
    "repeat_rel_tol": (0.02, "near-identical definitions: volume within 2 %"),
    "max_directions": (14, "at most 14 candidate removal directions per unit"),
    "sweep_max_evals": (400, "exact distance evaluations allowed per direction relation"),
    "witness_step_mm": (0.05, "a blocked relation is witnessed by a Boolean this far past first contact"),
}

ORDER = ["static_clearance_mm", "near_band_mm", "alignment_tol_mm", "tool_margin_mm", "tool_length_mm",
         "corridor_length_mm", "mouth_zone_mm", "near_miss_mm"]


class ProfileError(Exception):
    pass


class Profile:
    def __init__(self, name, title, description, values, basis, source, sha256):
        self.name, self.title, self.description = name, title, description
        self.values, self.basis, self.source, self.sha256 = values, basis, source, sha256

    def __getitem__(self, k):
        return self.values[k]

    def threshold(self, key, **extra):
        """A threshold record for a finding (SPEC 5: value, profile, basis)."""
        d = {"name": key, "value": self.values[key], "profile": self.name, "basis": self.basis.get(key, "")}
        d.update(extra)
        return d

    def to_json(self):
        return {"name": self.name, "title": self.title, "description": self.description, "source": self.source,
                "sha256": self.sha256, "values": dict(self.values), "basis": dict(self.basis),
                "assumptions": [f"{k} = {self.values[k]}: {self.basis.get(k, '')}" for k in ORDER if k in self.values]}


def available():
    return sorted(f[:-5] for f in os.listdir(HERE) if f.endswith(".toml"))


def load(name_or_path=None):
    """A built-in profile by name, or a TOML file path. Unknown keys and missing values are errors (never
    silently defaulted)."""
    name_or_path = name_or_path or DEFAULT
    if os.path.sep in name_or_path or name_or_path.endswith(".toml"):
        path = os.path.abspath(os.path.expanduser(name_or_path))
    else:
        path = os.path.join(HERE, name_or_path + ".toml")
        if not os.path.isfile(path):
            raise ProfileError(f"unknown profile {name_or_path!r} (built in: {', '.join(available())}; or give a "
                               "path to a profile .toml)")
    try:
        with open(path, "rb") as fh:
            blob = fh.read()
        d = tomllib.loads(blob.decode())
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise ProfileError(f"cannot read profile {path}: {e}") from None
    extra = set(d) - {"profile", "values", "basis"}
    if extra:
        raise ProfileError(f"{path}: unknown section(s) {sorted(extra)}")
    pr = d.get("profile") or {}
    vals = d.get("values") or {}
    basis = d.get("basis") or {}
    if not pr.get("name"):
        raise ProfileError(f"{path}: [profile] name is required")
    allowed = set(ORDER) | set(COMMON)
    unknown = set(vals) - allowed
    if unknown:
        raise ProfileError(f"{path}: unknown value(s) {sorted(unknown)} (allowed: {sorted(allowed)})")
    missing = [k for k in ORDER if k not in vals]
    if missing:
        raise ProfileError(f"{path}: missing value(s) {missing}: a profile states every screening value it uses")
    values, bas = {}, {}
    for k, (v, b) in COMMON.items():
        values[k], bas[k] = v, b
    for k, v in vals.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v < 0:
            raise ProfileError(f"{path}: {k} must be a finite non-negative number, not {v!r}")
        values[k] = float(v)
        bas[k] = str(basis.get(k) or "")
        if not bas[k]:
            raise ProfileError(f"{path}: {k} needs a basis line in [basis] (SPEC A4)")
    return Profile(pr["name"], pr.get("title", pr["name"]), pr.get("description", ""), values, bas, path,
                   hashlib.sha256(blob).hexdigest())


def press_fit_band(profile, diameter):
    return profile["press_fit_a"] * diameter + profile["press_fit_b_mm"]
