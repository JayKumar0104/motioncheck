"""Lift-off height variation (phase7/SPEC.md section 2, errata P7-E1): parallel planar supports, a height error of
each support along the lift axis, the rigid-column model, the seating report and the certificate over the box.

Interfaces (phase7/PLAN.md, variation lane):
  parse_variation(seat_name, sv, pairs, pairs_raw, *, err, num) -> VariationDef | None   (seat.parse_seats)
  semantic_variation(vd) -> dict      every declared variation value, for the operation's semantic_sha256
  run(prj, req, scene, matches, progress, budget) -> (result, items, LiftOffContext)     (seat.run_lift_off)
  escape_end(vd, T) -> (offset, record)   the escape test's far offset min(s_lo, min_j g_min_j) + T (P7-E2 Q3)
  lowest_end_offset(vd, T) -> float   s_lo + T, the lowest end pose
  evaluated(result) / claims_of(result) / not_claimed_of(result) / summary_lines(result)

The model (SPEC7 2.2). Support j is the base face F_j of declared pair j; its height error is delta_j = sigma + e_j.
Pi_j is F_j swept against n through the whole base (a finite prism reaching 1 mm below the base's lowest point,
replay.variation_prism); the column K_j = B n Pi_j moves rigidly by delta_j * n; B_rest = B - U Pi_j, the moving part
and every other solid stay nominal. The split is verified by volume (|vol B_rest + sum vol K_j - vol B| <= 1e-3 mm^3 +
1e-6 relative, each K_j non-empty) and the prisms must not overlap (2D overlap of the support faces <= 1e-4 mm^2),
else INCONCLUSIVE kernel_failure / variation_unsupported.

Seating (SPEC7 2.3) is exact rational arithmetic (fractions.Fraction of the declared decimals): seated s0 = sigma +
max_j e_j, gap_k = max_j e_j - e_k; installed s0 = 0, gap_k = -delta_k. The nominal supports are one plane (phase-6
precondition, offsets within 1e-4 mm); their measured offsets are reported, not added to the arithmetic.

The certificate (SPEC7 2.4). Every distance between the moving part M and the varied base depends on one offset:
  V1 support j: M against the single column K_j depends only on u = s - delta_j = g_j + t. It is the phase-6
     certificate (seat._LiftOff, unchanged code) run on base K_j with the single declared pair j, over u in [a, b],
     a = max(g_min_j, 0), b = g_max_j + T: the seated pose and contact classes at u = 0 (when a = 0), the seat-plane
     split, the near-seat floor g over [a, a + z_n] and the floor F over [a + z_n, b]. For a > 0 (support j can
     never establish) the u = 0 classes only name the exempt pairs (the declared pair and its patch boundary, which
     separate at rate 1 like the seat itself); the t = 0 findings are replaced by the local gaps measured at u = a.
     Installed mode with g_min_j < 0: the column overlaps the held part; the common volume at u = g_min_j is the
     verified seat_penetration, its end bracketed by bisection on the Boolean.
  V2 B_rest against M + s*n over [s_lo, s_hi] by engine.PairSearch: floor g on [s_lo, s_lo + z_n], F beyond.
  V3 every other present solid against M + s*n over [s_lo, s_hi], floor F.
  V4 (V1)-(V3) give non-penetration for every configuration and t in (0, T] and contact at t = 0 only through the
     establishing supports.
A violation found at offset s* (u*) becomes a FAIL only when it is realized: an in-range configuration meeting the
seating requirement with s0 (or g_j) such that t* = s* - s0 (u* - g_j) lies in [0, T] in the regime whose floor was
violated (the smallest such t*), re-measured on explicitly built varied geometry (replay.variation_pieces,
lift_off_shape / lift_off_measure: B_rest, K_j + delta_j*n, M + (s0 + t*)*n) with the claim holding on the
re-measured numbers. Otherwise the stretch is INCONCLUSIVE (seating_requirement_unmet when the violation is realized
only at configurations that miss the seating requirement; coverage_gap when re-measurement does not confirm).
A violation against B_rest on a support face's edge (a chamfer, fillet or wall adjoining it, which the model leaves in
B_rest) is INCONCLUSIVE variation_unsupported, not FAIL (P7-E2 Q5). The first failure across pieces is the one with the
smallest realized lift t*, ties in piece order supports, base_rest, others (P7-E2 Q8).
PASS needs the seating requirement met over the whole box and every proof closed; sampling never certifies.
"""
from __future__ import annotations

import dataclasses
import itertools
import time
from fractions import Fraction as Q
from types import SimpleNamespace

from . import engine as _engine
from . import seat as _seat
from .project_types import LiftOffContext, SeatDef, VariationDef, solid_key
from .step_loader import bbox as _bnd, limits as _limits

MODEL = "parallel planar supports, height error along n (phase7/SPEC.md 2.2)"
LABELS = {"test_value": "modeled ranges: declared test values, not measured", "measured": "modeled ranges: measured"}
VARIATION_KEYS = {"start", "shared_mm", "seated_gap_mm", "source", "basis", "note"}
PAIR_VARIATION_KEYS = {"height_mm", "contact"}
STARTS = ("seated", "installed")
SOURCES = ("test_value", "measured")
CONTACTS = ("required", "allowed")
RANGE_LIMIT = 5.0
SPLIT_ABS, SPLIT_REL = 1e-3, 1e-6          # mm^3, relative: the column split must add up (SPEC7 2.2)
MAX_CORNERS = 32
PRISM_EXTRA = 1.0                          # mm the prism reaches below the base's lowest point
FRAME = ("assembly frame of input slot 1, mm; s = translation of the moving part along the seat normal from its CAD "
         "pose, t = s - s0 the lift from the determined pose, u = s - delta_j the lift relative to support column j")
NOT_CLAIMED = ["tilt", "compliance", "lateral or angular variation",
               "variation of the moving part or of non-support base geometry",
               "the support columns' own bottoms (they move with the columns in the model)"]
TEST_VALUE_NOTE = "ranges are test values (declared, not measured)"
_RANK = {"seating": 0, "support": 1, "base_rest": 2, "other": 3, "nominal": 4}


# =============================================================================================
# parsing (SPEC7 2.1)
# =============================================================================================

def _range(v, what, err, num):
    if not isinstance(v, list) or len(v) != 2:
        raise err(f"{what} must be a range [lo, hi] in mm", "bad_range")
    lo, hi = (num(x, f"{what} bound") for x in v)
    if not lo <= hi:
        raise err(f"{what}: lo ({lo:g}) must not exceed hi ({hi:g})", "bad_range")
    for x in (lo, hi):
        if abs(x) > RANGE_LIMIT:
            raise err(f"{what}: each bound must lie in [-{RANGE_LIMIT:g}, {RANGE_LIMIT:g}] mm (got {x:g})", "bad_range")
    return (lo, hi)


def parse_variation(seat_name, sv, pairs, pairs_raw, *, err, num):
    """[seats.NAME.variation] and the pairs' height_mm / contact -> VariationDef, or None without a variation table.
    Problems raise err(message, "bad_range") (unknown keys: "unknown_key")."""
    w = f"[seats.{seat_name}.variation]"
    vv = sv.get("variation")
    if vv is None:
        for p, pv in zip(pairs, pairs_raw):
            extra = sorted(set(pv) & PAIR_VARIATION_KEYS)
            if extra:
                raise err(f"[seats.{seat_name}] pair {p.name}: {', '.join(extra)} need a {w} table (height variation "
                          "model, phase7/SPEC.md 2.1)", "bad_range")
        return None
    if not isinstance(vv, dict):
        raise err(f"{w} must be a table", "bad_range")
    extra = set(vv) - VARIATION_KEYS
    if extra:
        raise err(f"{w}: unknown key(s) {sorted(extra)} (known: {sorted(VARIATION_KEYS)})", "unknown_key")
    start = vv.get("start")
    if start not in STARTS:
        raise err(f"{w}: start must be \"seated\" or \"installed\" (got {start!r})", "bad_range")
    shared = _range(vv.get("shared_mm", [0.0, 0.0]), f"{w}: shared_mm", err, num)
    if "seated_gap_mm" not in vv:
        raise err(f"{w}: missing seated_gap_mm (the largest gap a required support may show at the determined pose)",
                  "bad_range")
    gap = num(vv["seated_gap_mm"], f"{w}: seated_gap_mm", lo=0.0)
    source = vv.get("source", "test_value")
    if source not in SOURCES:
        raise err(f"{w}: source must be \"test_value\" or \"measured\" (got {source!r})", "bad_range")
    basis = vv.get("basis")
    if not isinstance(basis, str) or not basis.strip():
        raise err(f"{w}: basis is required (a short text: where the ranges come from)", "bad_range")
    note = vv.get("note")
    if note is not None and not isinstance(note, str):
        raise err(f"{w}: note must be a text", "bad_range")
    out = {}
    for p, pv in zip(pairs, pairs_raw):
        pw = f"[seats.{seat_name}] pair {p.name}"
        h = _range(pv.get("height_mm", [0.0, 0.0]), f"{pw}: height_mm", err, num)
        c = pv.get("contact", "required")
        if c not in CONTACTS:
            raise err(f"{pw}: contact must be \"required\" or \"allowed\" (got {c!r})", "bad_range")
        out[p.name] = {"height_mm": h, "contact": c}
    return VariationDef(start=start, shared_mm=shared, seated_gap_mm=gap, source=source, basis=basis.strip(),
                        pairs=out, raw=dict(vv))


def semantic_variation(vd):
    """The semantic variation keys (SPEC7 2.1, P7-E2 Q1): start, shared_mm, seated_gap_mm, and per pair height_mm and
    contact. basis, note and source are descriptive: they change the label, not the check."""
    return {"start": vd.start, "shared_mm": [float(x) for x in vd.shared_mm], "seated_gap_mm": float(vd.seated_gap_mm),
            "pairs": [{"name": k, "height_mm": [float(x) for x in v["height_mm"]], "contact": v["contact"]}
                      for k, v in vd.pairs.items()]}


# =============================================================================================
# the box: exact seating arithmetic (SPEC7 2.3) and realizing configurations (SPEC7 2.4)
# =============================================================================================

def _q(x):
    """The exact decimal of a float: the shortest repr (the decimal the file gave; for an evaluated offset, a value
    within one ulp of it, so float(_q(x)) == x and range ends computed in floats compare exactly)."""
    return x if isinstance(x, Q) else Q(repr(float(x)))


def _f(q):
    return None if q is None else float(q) + 0.0


def _clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


class Box:
    """The configuration space sigma x prod_j e_j with exact arithmetic. A configuration is (sigma, {name: e})."""

    def __init__(self, vd, names):
        self.start = vd.start
        self.seated = vd.start == "seated"
        self.names = list(names)
        self.sl, self.sh = _q(vd.shared_mm[0]), _q(vd.shared_mm[1])
        self.l = {k: _q(vd.pairs[k]["height_mm"][0]) for k in self.names}
        self.h = {k: _q(vd.pairs[k]["height_mm"][1]) for k in self.names}
        self.contact = {k: vd.pairs[k]["contact"] for k in self.names}
        self.R = [k for k in self.names if self.contact[k] == "required"]
        self.G = _q(vd.seated_gap_mm)

    # ---- functions of a configuration ----
    def m(self, c):
        return max(c[1].values())

    def s0(self, c):
        return c[0] + self.m(c) if self.seated else Q(0)

    def delta(self, c, k):
        return c[0] + c[1][k]

    def gap(self, c, k):
        return self.m(c) - c[1][k] if self.seated else -(c[0] + c[1][k])

    def in_box(self, c):
        return self.sl <= c[0] <= self.sh and all(self.l[k] <= c[1][k] <= self.h[k] for k in self.names)

    def meets(self, c):
        return all(self.gap(c, k) <= self.G for k in self.R)

    def established(self, c):
        return [k for k in self.names if self.gap(c, k) == 0]

    def nominal(self):
        return (Q(0), {k: Q(0) for k in self.names})

    # ---- unconstrained ranges (the seating report) ----
    def s0_range(self):
        if not self.seated:
            return Q(0), Q(0)
        return self.sl + max(self.l.values()), self.sh + max(self.h.values())

    def delta_range(self, k):
        return self.sl + self.l[k], self.sh + self.h[k]

    def gap_range(self, k):
        if not self.seated:
            return -(self.sh + self.h[k]), -(self.sl + self.l[k])
        others = [j for j in self.names if j != k]
        if not others:
            return Q(0), Q(0)
        return (max(Q(0), max(self.l[j] for j in others) - self.h[k]),
                max(Q(0), max(self.h[j] for j in others) - self.l[k]))

    def can_establish(self, k):
        if not self.seated:
            return self.sh + self.h[k] >= 0          # P7-E1 Q6: the support can touch or overlap at t = 0
        others = [j for j in self.names if j != k]
        return not others or self.h[k] >= max(self.l[j] for j in others)

    def worst(self, k):
        """The configuration with the largest gap of k (a corner)."""
        if not self.seated:
            return (self.sl, dict(self.l))
        others = [j for j in self.names if j != k]
        e = dict(self.l)
        if others:
            jm = max(others, key=lambda j: (self.h[j], -self.names.index(j)))
            e[jm] = self.h[jm]
        return (self.sl, e)

    def dims(self):
        return [("shared", self.sl, self.sh)] + [(k, self.l[k], self.h[k]) for k in self.names]

    def corner_count(self):
        n = 1
        for _, lo, hi in self.dims():
            n *= 1 if lo == hi else 2
        return n

    def corners(self):
        vals = [[lo] if lo == hi else [lo, hi] for _, lo, hi in self.dims()]
        for combo in itertools.product(*vals):
            yield (combo[0], dict(zip(self.names, combo[1:])))

    # ---- the seating-feasible set P (box and seating requirement) ----
    def _LU(self):
        L = max(self.l.values())
        U = max(self.h.values())
        for k in self.R:
            U = min(U, self.h[k] + self.G)
        return L, U

    def feasible(self):
        if self.seated:
            L, U = self._LU()
            return L <= U
        return all(self.sh + self.h[k] >= -self.G for k in self.R)

    def s0_range_ok(self):
        if not self.feasible():
            return None
        if not self.seated:
            return Q(0), Q(0)
        L, U = self._LU()
        return self.sl + L, self.sh + U

    def gap_range_ok(self, j):
        if not self.feasible():
            return None
        if not self.seated:
            smin = max([self.sl] + [-self.G - self.h[k] for k in self.R])
            ej = max(self.l[j], -self.G - smin) if j in self.R else self.l[j]
            return -(self.sh + self.h[j]), -(smin + ej)
        L, U = self._LU()
        lo = max(Q(0), L - self.h[j])
        others = [i for i in self.names if i != j]
        if not others:
            return lo, Q(0)
        Uj = min(U, max(self.h[i] for i in others))
        if Uj < L:
            return lo, Q(0)
        ej = max(self.l[j], Uj - self.G) if j in self.R else self.l[j]
        return lo, Uj - ej

    def _eps_for_m(self, m, j=None, gamma=None):
        e = {}
        for i in self.names:
            lo, hi = self.l[i], min(self.h[i], m)
            if i in self.R:
                lo = max(lo, m - self.G)
            e[i] = _clamp(Q(0), lo, hi) if lo <= hi else lo
        if j is not None:
            e[j] = m - gamma
        if max(e.values()) != m:
            cands = [i for i in self.names if self.h[i] >= m and self.l[i] <= m
                     and not (j is not None and i == j and gamma != 0)]
            if not cands:
                return None
            i = max(cands, key=lambda x: (self.h[x], -self.names.index(x)))
            e[i] = m
        return e

    def _check(self, c, fn=None, want=None):
        if c is None or c[1] is None:
            return None
        if not (self.in_box(c) and self.meets(c)):
            return None
        if fn is not None and fn(c) != want:
            return None
        return c

    def cfg_s0(self, target):
        """A configuration in P with s0 == target, or None."""
        r = self.s0_range_ok()
        if r is None or not (r[0] <= target <= r[1]):
            return None
        if not self.seated:
            return self.cfg_any()
        L, U = self._LU()
        lo, hi = max(self.sl, target - U), min(self.sh, target - L)
        if lo > hi:
            return None
        sig = _clamp(Q(0), lo, hi)
        m = target - sig
        return self._check((sig, self._eps_for_m(m)), self.s0, target)

    def cfg_any(self, sig_pref=Q(0)):
        if not self.feasible():
            return None
        if self.seated:
            r = self.s0_range_ok()
            return self.cfg_s0(_clamp(Q(0), r[0], r[1]))
        smin = max([self.sl] + [-self.G - self.h[k] for k in self.R])
        sig = _clamp(sig_pref, smin, self.sh)
        return self._check((sig, self._eps_installed(sig)))

    def _eps_installed(self, sig, j=None, ej=None):
        e = {}
        for k in self.names:
            e[k] = _clamp(Q(0), self.l[k], self.h[k])
            if k in self.R and sig + e[k] < -self.G:
                e[k] = -self.G - sig
        if j is not None:
            e[j] = ej
        return e

    def cfg_gap(self, j, gamma):
        """A configuration in P with gap_j == gamma, or None."""
        r = self.gap_range_ok(j)
        if r is None or not (r[0] <= gamma <= r[1]):
            return None
        if not self.seated:
            if j in self.R and gamma > self.G:
                return None
            lo = max([self.sl, -gamma - self.h[j]] + [-self.G - self.h[k] for k in self.R if k != j])
            hi = min(self.sh, -gamma - self.l[j])
            if lo > hi:
                return None
            sig = _clamp(Q(0), lo, hi)
            return self._check((sig, self._eps_installed(sig, j, -gamma - sig)), lambda c: self.gap(c, j), gamma)
        if gamma < 0 or (j in self.R and gamma > self.G):
            return None
        L, U = self._LU()
        if gamma == 0:
            lo, hi = L, min(U, self.h[j])
        else:
            others = [i for i in self.names if i != j]
            if not others:
                return None
            Uj = min(U, max(self.h[i] for i in others))
            lo, hi = max(L, self.l[j] + gamma), min(Uj, self.h[j] + gamma)
            if j in self.R:
                lo = max(lo, self.l[j] + gamma)
        if lo > hi:
            return None
        m = _clamp(Q(0), lo, hi)
        sig = _clamp(Q(0), self.sl, self.sh)
        return self._check((sig, self._eps_for_m(m, j, gamma)), lambda c: self.gap(c, j), gamma)

    # ---- realizing an offset (SPEC7 2.4, witness construction) ----
    def realize_s(self, s_star, t_lo, t_hi):
        """(config, s0, t) in P with s0 + t == s_star and t in [t_lo, t_hi] (the smallest t), or None."""
        s_star, t_lo, t_hi = _q(s_star), _q(t_lo), _q(t_hi)
        r = self.s0_range_ok()
        if r is None:
            return None
        lo, hi = max(r[0], s_star - t_hi), min(r[1], s_star - t_lo)
        if lo > hi:
            return None
        c = self.cfg_s0(hi)
        if c is None:
            return None
        s0 = self.s0(c)
        return c, s0, s_star - s0

    def realize_u(self, j, u_star, t_lo, t_hi):
        """(config, s0, t) in P with gap_j + t == u_star and t in [t_lo, t_hi] (the smallest t), or None."""
        u_star, t_lo, t_hi = _q(u_star), _q(t_lo), _q(t_hi)
        r = self.gap_range_ok(j)
        if r is None:
            return None
        lo, hi = max(r[0], u_star - t_hi), min(r[1], u_star - t_lo)
        if lo > hi:
            return None
        c = self.cfg_gap(j, hi)
        if c is None:
            return None
        return c, self.s0(c), u_star - self.gap(c, j)

    # ---- JSON ----
    def cfg_json(self, c):
        return {"shared_mm": _f(c[0]), "pairs": {k: _f(c[1][k]) for k in self.names}}

    def row(self, c):
        return {"configuration": self.cfg_json(c), "s0_mm": _f(self.s0(c)), "established_by": self.established(c),
                "gaps_mm": {k: _f(self.gap(c, k)) for k in self.names}, "requirement_met": self.meets(c)}


# =============================================================================================
# V1: the phase-6 certificate against one support column, over u in [a, b]
# =============================================================================================

class _ColumnLiftOff(_seat._LiftOff):
    """seat._LiftOff on base = one support column K_j (derived solids) with the single declared pair j, lift interval
    [a, b] in u. a = 0 runs the phase-6 certificate unchanged. a > 0 (the support never establishes): the u = 0 contact
    classes only name the pairs exempt from the near-seat floor (the declared pair and the separated patch-boundary
    pairs, which separate at rate 1 like the seat); the t = 0 findings are replaced by the local gaps at u = a."""

    def __init__(self, prj, req, scene, matches, progress, budget, a=0.0):
        super().__init__(prj, req, scene, matches, progress, budget)
        self.a = float(a)

    def _skeleton(self):
        out = super()._skeleton()
        out["path"]["from_mm"] = self.a
        out["near_seat"]["interval_mm"] = [self.a, self.a + self.zn]
        out["clear_segment"]["interval_mm"] = [self.a + self.zn, self.T]
        out["path"]["frame"] = "u = relative lift of the moving part above the support column (column frame)"
        return out

    def _witnesses(self, items):
        return []                       # the variation witnesses are built on the explicitly varied geometry

    def _seated_volume(self):
        if self.a <= 0.0:
            return super()._seated_volume()
        st = self.out["seated"]
        v = self._volume_at(self.a)
        st["boolean_ok"] = v is not None
        st["common_volume_mm3"] = None if v is None else _seat._r(v, 9)
        st["note"] = f"support never establishes: the lowest relative lift is u = {self.a:.6f} mm"
        if v is None:
            self.kernel("seated pose", f"the Boolean common at u = {self.a:.6f} failed", t_mm=self.a)
            return
        if v > _seat.VOL_TOL:
            pair = [solid_key(self.M[0]), solid_key(self.B[0])]
            self.reason("interference", "FAIL", f"the moving part overlaps the column at u = {self.a:.6f}: common "
                        f"volume {v:.6f} mm^3", t_mm=self.a, pair=pair, stage="seated")
            self.fail_cands.append({"t": self.a, "kind": "interference", "interval_mm": [self.a, self.a],
                                    "bracket_mm": [self.a, self.a], "pair": pair, "common_volume_mm3": _seat._r(v, 9),
                                    "distance_mm": 0.0, "stage": "seated", "witness_id": f"{self.rid}/seated_volume"})
            self.witness_plans.append({"kind": "seated_volume", "t": self.a, "m": [(lf, None) for lf in self.M],
                                       "o": [(lf, None) for lf in self.B], "measure": ["distance", "common_volume"],
                                       "claim": "interference", "reported": {"common_volume_mm3": v}, "item": "seat",
                                       "source": "variation support column at u = a"})

    def _seated_pairs(self):
        if self.a <= 0.0:
            return super()._seated_pairs()
        n_r, n_f, n_u, n_w = len(self.reasons), len(self.fail_cands), len(self.unproved), len(self.witness_plans)
        super()._seated_pairs()
        a, zn = self.a, self.zn
        # drop the u = 0 findings (u = 0 is not a pose of this support); keep sliding / unclassified exclusions
        drop = ("undeclared_contact", "below_near_seat_floor", "near_threshold")
        self.reasons = self.reasons[:n_r] + [r for r in self.reasons[n_r:]
                                             if not (r.get("stage") == "seated" and r["code"] in drop)]
        self.fail_cands = self.fail_cands[:n_f]
        keep = []
        for u in self.unproved[n_u:]:
            if u.get("stage") == "seated" and u["code"] == "near_threshold":
                continue
            iv = u["interval_mm"]
            if iv == [0.0, zn]:
                u = dict(u, interval_mm=[a, a + zn])
            keep.append(u)
        self.unproved = self.unproved[:n_u] + keep
        self.witness_plans = self.witness_plans[:n_w]
        st = self.out["seated"]
        exempt = set(self.decl_pairs)
        for fm, fb, d, p1, p2, c in self.contact_pairs:
            if c["class"] in ("seat", "patch_boundary") and c.get("separated"):
                exempt.add(((fm.key, fm.idx), (fb.key, fb.idx)))
        R = max(self.zn, self.g + self.band)
        local, failed = [], 0
        for fm in self.mfaces:
            lim = _seat._shift(fm.lim, self.n, a)
            moved = None
            for fb in self.bfaces:
                if ((fm.key, fm.idx), (fb.key, fb.idx)) in exempt or _seat._gap(lim, fb.lim) > R:
                    continue
                if moved is None:
                    moved = _seat._translate(fm.face, self.n, a)
                r = _seat._dist(moved, fb.face)
                if r is None:
                    failed += 1
                    continue
                local.append((r[0], fm, fb, r[1], r[2]))
        local.sort(key=lambda x: x[0])
        if failed:
            self.kernel("seated pose", f"{failed} distance query(ies) failed at u = {a:.6f}", t_mm=a)
        st["local_gaps"] = [{"moving_face": fm.ref(), "base_face": fb.ref(), "distance_mm": _seat._r(d, 6),
                             "moving_xyz_mm": _seat._rv(p1, 4), "base_xyz_mm": _seat._rv(p2, 4), "u_mm": a}
                            for d, fm, fb, p1, p2 in local[:12]]
        st["local_radius_mm"] = R
        st["note"] = (f"support never establishes: local gaps measured at its lowest relative lift u = {a:.6f} mm; "
                      "the declared pair and its separated patch boundary are exempt (they separate at rate 1)")
        self.local_all = local
        self.local_min = local[0] if local else None
        st["min_local_gap_mm"] = _seat._r(local[0][0], 6) if local else None
        below = [x for x in local if x[0] < self.g - self.band]
        near_t = [x for x in local if abs(x[0] - self.g) <= self.band]
        if below:
            d, fm, fb, p1, p2 = below[0]
            self.reason("below_near_seat_floor", "FAIL", f"at u = {a:.6f} {fm.name()} / {fb.name()} are {d:.6f} mm "
                        f"apart, below the near-seat floor {self.g:g} mm", t_mm=a, pair=[fm.key, fb.key],
                        stage="seated")
            self.fail_cands.append({"t": a, "kind": "below_near_seat_floor", "interval_mm": [a, a],
                                    "bracket_mm": [a, a], "pair": [fm.key, fb.key],
                                    "faces": {"moving": fm.ref(), "base": fb.ref()}, "distance_mm": _seat._r(d, 9),
                                    "stage": "seated", "witness_id": f"{self.rid}/local_gap"})
            self.witness_plans.append({"kind": "local_gap", "t": a, "m": [(fm.leaf, [fm.idx])],
                                       "o": [(fb.leaf, [fb.idx])], "measure": ["distance"], "claim": "below_floor",
                                       "requirement": self.g, "reported": {"distance_mm": d}, "ref": p2,
                                       "item": "seat", "source": "variation local gap at u = a"})
        elif near_t:
            d, fm, fb, p1, p2 = near_t[0]
            self.reason("near_threshold", "INCONCLUSIVE", f"at u = {a:.6f} {fm.name()} / {fb.name()} are {d:.6f} mm "
                        f"apart, inside the band around the near-seat floor", t_mm=a, pair=[fm.key, fb.key],
                        stage="seated")
            self.unproved.append({"interval_mm": [a, a], "pair": [fm.key, fb.key], "code": "near_threshold",
                                  "stage": "seated"})
        self.local_status = "FAIL" if below else "INCONCLUSIVE" if (near_t or failed) else "PASS"
        if st.get("status") == "FAIL" and self.pen is None:
            st["status"] = "PASS"


# =============================================================================================
# the run
# =============================================================================================

def _worst(*vs):
    order = {"PASS": 0, "INCONCLUSIVE": 1, "FAIL": 2}
    vs = [v for v in vs if v]
    return max(vs, key=lambda v: order.get(v, 1)) if vs else None


def _sample_viol(smp, req, band, tol=_seat.VOL_TOL):
    return (smp.overlap is not None and smp.overlap > tol) or smp.d < req - band


class _Variation:
    def __init__(self, prj, req, scene, matches, progress, budget):
        self.prj, self.req, self.scene, self.matches, self.budget = prj, req, scene, matches, budget
        self.progress = progress or (lambda *_: None)
        self.t0 = time.time()
        self.reasons, self.fails, self.unproved, self.wplans = [], [], [], []
        self.evals = 0
        mx = getattr(budget, "max_seconds_per_requirement", None) if budget is not None else None
        self.deadline = self.t0 + float(mx) if mx else None

    def log(self, msg):
        try:
            self.progress("    variation: " + msg)
        except Exception:  # noqa: BLE001
            pass

    def reason(self, code, status, message, **extra):
        r = {"code": code, "status": status, "message": message, "stage": "variation"}
        r.update({k: v for k, v in extra.items() if v is not None})
        self.reasons.append(r)
        return r

    # ---- entry ----------------------------------------------------------------------------------
    def run(self):
        lo6 = _seat._LiftOff(self.prj, self.req, self.scene, self.matches, self.progress, self.budget)
        out6, items6, ctx6 = lo6.run()
        self.lo6 = lo6
        sd = lo6.sd
        self.sd, self.vd = sd, sd.variation
        self.n = lo6.n
        self.T, self.zn, self.g, self.F, self.band = lo6.T, lo6.zn, lo6.g, lo6.floor, lo6.band
        self.box = Box(self.vd, [p.name for p in sd.pairs])
        self.in_range = self.box.in_box(self.box.nominal())
        self.V = self._skeleton()
        self.log(f"seat {sd.id}: start {self.vd.start}, {self.box.corner_count()} corner(s), nominal "
                 f"{'in' if self.in_range else 'out of'} range ({self.V['label']})")
        self._seating()
        self.evaluated = self._preconditions() and self._split()
        if self.evaluated:
            self._supports()
            self._base_rest()
            self._others()
        if self.in_range and out6.get("verdict") == "FAIL":
            self._nominal_fail(out6)
        return self._conclude(out6, items6, ctx6)

    def _skeleton(self):
        b, vd = self.box, self.vd
        s_lo, s_hi = b.s0_range()
        return {"model": MODEL, "source": vd.source, "label": LABELS[vd.source], "start": vd.start,
                "shared_mm": [float(x) for x in vd.shared_mm], "seated_gap_mm": float(vd.seated_gap_mm),
                "basis": vd.basis,
                "pairs": [{"name": k, "contact": b.contact[k], "height_mm": [float(x) for x in vd.pairs[k]["height_mm"]]}
                          for k in b.names],
                "box_corners": b.corner_count(), "verdict": None, "evaluated": False, "reasons": [],
                "nominal": {"in_range": self.in_range}, "seating": None, "split": None,
                "s_range_mm": [_f(s_lo), _f(s_hi + Q(repr(self.T)))],
                "floors": {"near_seat_floor_mm": self.g, "near_seat_mm": self.zn, "min_clearance_mm": self.F,
                           "band_mm": self.band, "to_mm": self.T},
                "proofs": {"supports": [], "base_rest": None, "others": []},
                "continuity": None, "first_failure": None, "first_unproved": None, "claims": [], "not_claimed": [],
                "witnesses": [], "frame": FRAME}

    # ---- SPEC7 2.3: seating report ------------------------------------------------------------------
    def _seating(self):
        b = self.box
        s_lo, s_hi = b.s0_range()
        pairs, unmet = [], []
        for k in b.names:
            glo, ghi = b.gap_range(k)
            wc = b.worst(k)
            pairs.append({"name": k, "contact": b.contact[k], "delta_range_mm": [_f(x) for x in b.delta_range(k)],
                          "can_establish": b.can_establish(k), "gap_range_mm": [_f(glo), _f(ghi)],
                          "worst": {"configuration": b.cfg_json(wc), "s0_mm": _f(b.s0(wc)), "gap_mm": _f(b.gap(wc, k)),
                                    "established_by": b.established(wc)},
                          "requirement": "required" if k in b.R else "allowed (not checked)",
                          "requirement_met": (ghi <= b.G) if k in b.R else None})
            if k in b.R and ghi > b.G:
                unmet.append((ghi - b.G, k, wc, ghi))
        n = b.corner_count()
        corners = ([b.row(c) for c in b.corners()] if n <= MAX_CORNERS else
                   [dict(b.row(b.worst(k)), worst_of=k) for k in b.names])
        nom = dict(b.row(b.nominal()), in_range=self.in_range)
        self.V["seating"] = {"start": b.start, "requirement_mm": _f(b.G), "status": "unmet" if unmet else "met",
                             "s0_range_mm": [_f(s_lo), _f(s_hi)], "pairs": pairs, "corners": corners,
                             "corners_listed": "all" if n <= MAX_CORNERS else "worst case of each pair",
                             "nominal": nom, "feasible": b.feasible(),
                             "arithmetic": "exact (rational) on the declared ranges; nominal supports on one plane",
                             "measured_offsets_mm": self._offsets()}
        self.seating_unmet = bool(unmet)
        if unmet:
            ex, k, wc, ghi = max(unmet, key=lambda x: (x[0], -b.names.index(x[1])))
            self.reason("seating_requirement_unmet", "INCONCLUSIVE",
                        f"seating requirement unmet: at the in-range configuration {_cfg_text(b, wc)} the determined "
                        f"pose (s0 = {_f(b.s0(wc)):g} mm, established by {', '.join(b.established(wc)) or 'none'}) "
                        f"leaves required support {k} {_f(ghi):g} mm from the part (requirement <= {_f(b.G):g} mm): "
                        "seating it would need tilt or compliance, which the model does not cover",
                        pair=k, configuration=b.cfg_json(wc), gap_mm=_f(ghi), piece="seating",
                        next_step="narrow the declared ranges, relax seated_gap_mm (a design decision), or declare "
                                  "the support allowed")
            self.unproved.append({"code": "seating_requirement_unmet", "piece": "seating", "coord": "s",
                                  "interval_mm": [_f(b.s0(wc)), _f(b.s0(wc))], "configuration": b.cfg_json(wc),
                                  "pair": k, "gap_mm": _f(ghi), "_key": (Q(-10 ** 9), 0)})
        if not b.feasible():
            self.log("no configuration in the box meets the seating requirement: no FAIL can be realized")

    def _offsets(self):
        rec = self.lo6.rec or {}
        out = {}
        for p in rec.get("pairs") or []:
            bf = p.get("base_face") or {}
            out[p["name"]] = bf.get("plane_offset_mm")
        return out

    # ---- SPEC7 2.2: preconditions ---------------------------------------------------------------------
    def _preconditions(self):
        lo6, rec = self.lo6, self.lo6.rec
        path = [r for r in lo6.reasons if r.get("stage") == "path"]
        if path:
            self.reason(path[0]["code"], "INCONCLUSIVE", "variation model not evaluated: " + path[0]["message"],
                        piece="precondition")
            self.unproved.append({"code": path[0]["code"], "piece": "precondition", "coord": "s", "interval_mm": None,
                                  "_key": (Q(-10 ** 9), 1)})
            return False
        if not lo6.M or not lo6.B:
            self.reason("seat_face_missing", "INCONCLUSIVE", "variation model not evaluated: the moving or base part "
                        "has no usable solid in this state", piece="precondition")
            self.unproved.append({"code": "seat_face_missing", "piece": "precondition", "coord": "s",
                                  "interval_mm": None, "_key": (Q(-10 ** 9), 1)})
            return False
        if rec.get("allowance") != "granted" or not rec.get("binding_complete") or lo6.z0 is None:
            rs = rec.get("reasons") or []
            codes = list(dict.fromkeys(r["code"] for r in rs)) or ["seat_unsupported"]
            for r in rs or [{"code": "seat_unsupported", "message": "the seat is not seated on one plane"}]:
                self.reason(r["code"], "INCONCLUSIVE",
                            "variation model not evaluated (the nominal seat must satisfy phase6/SPEC.md 2.2: every "
                            "pair resolved and seated, one plane): " + r["message"], piece="precondition",
                            pair=r.get("pair"))
            self.unproved.append({"code": codes[0], "piece": "precondition", "coord": "s", "interval_mm": None,
                                  "_key": (Q(-10 ** 9), 1)})
            self.log(f"not evaluated: {', '.join(codes)}")
            return False
        return True

    # ---- SPEC7 2.2: the rigid-column split ----------------------------------------------------------
    def _split(self):
        from .replay import variation_pieces, variation_prism
        lo6, n = self.lo6, self.n
        z0 = float(lo6.z0)
        byref = {(fr.key, fr.idx): fr for fr in lo6.bfaces}
        faces = []
        for p in lo6.rec["pairs"]:
            bf = p["base_face"]
            fr = byref.get((bf.get("solid"), bf.get("face_index")))
            if fr is None:
                self.reason("kernel_failure", "INCONCLUSIVE", f"support {p['name']}: its base face is not among the "
                            "base solids' faces", piece=f"support:{p['name']}")
                self.unproved.append({"code": "kernel_failure", "piece": "split", "coord": "s", "interval_mm": None,
                                      "_key": (Q(-10 ** 9), 2)})
                return False
            faces.append((p["name"], fr))
        sp = {"base_volume_mm3": None, "rest_volume_mm3": None, "columns": [], "verified": False,
              "prism_depth_mm": None, "overlaps": [], "problems": []}
        self.V["split"] = sp
        # the prisms must not overlap: 2D overlap of the support faces (they lie on one plane)
        for (na, fa), (nb, fb) in itertools.combinations(faces, 2):
            off = _seat._dot(n, fb.plane[1]) - _seat._dot(n, fa.plane[1])
            area = _seat._overlap_area(fa, fb, n, off)
            if area is None:
                return self._split_fail(f"the overlap Boolean of supports {na} and {nb} failed")
            if area > _seat.AREA_TOL:
                sp["overlaps"].append({"pairs": [na, nb], "area_mm2": _seat._r(area, 6)})
        if sp["overlaps"]:
            o = sp["overlaps"][0]
            self.reason("variation_unsupported", "INCONCLUSIVE",
                        f"the prisms of supports {o['pairs'][0]} and {o['pairs'][1]} overlap ({o['area_mm2']} mm^2 of "
                        "their faces coincide in projection along n): the rigid-column model needs disjoint supports",
                        piece="split", pairs=o["pairs"],
                        next_step="declare each support face once (one pair per pad or tower)")
            self.unproved.append({"code": "variation_unsupported", "piece": "split", "coord": "s", "interval_mm": None,
                                  "_key": (Q(-10 ** 9), 2)})
            return False
        lowest = min(_seat._proj(_limits(_bnd(b.shape)), n)[0] for b in lo6.B)
        depth = round(z0 - lowest + PRISM_EXTRA, 6)
        sp["prism_depth_mm"] = depth
        self.depth = depth
        try:
            prisms = [(name, variation_prism(fr.face, n, depth)) for name, fr in faces]
            pcs = variation_pieces([(solid_key(b), b.shape) for b in lo6.B], prisms)
        except Exception as e:  # noqa: BLE001
            return self._split_fail(f"{type(e).__name__}: {e}")
        vb = vr = 0.0
        colv = {name: 0.0 for name, _ in faces}
        try:
            for b, row in zip(lo6.B, pcs["per_base"]):
                v = _seat._volume(b.shape)
                r = sum(_seat._volume(s) for s in row["rest"])
                cs = {name: sum(_seat._volume(s) for s in row["columns"][name]) for name, _ in faces}
                err = abs(r + sum(cs.values()) - v)
                if err > SPLIT_ABS + SPLIT_REL * v:
                    sp["problems"].append(f"{solid_key(b)}: vol(B_rest) {r:.6f} + columns {sum(cs.values()):.6f} differ "
                                          f"from vol(B) {v:.6f} mm^3 by {err:.3g}")
                vb, vr = vb + v, vr + r
                for k in cs:
                    colv[k] += cs[k]
        except Exception as e:  # noqa: BLE001
            return self._split_fail(f"volume query failed: {type(e).__name__}: {e}")
        for name, fr in faces:
            if not pcs["columns"][name] or not colv[name] > 0.0:
                sp["problems"].append(f"column {name} is empty")
        sp.update(base_volume_mm3=_seat._r(vb, 6), rest_volume_mm3=_seat._r(vr, 6),
                  columns=[{"pair": name, "volume_mm3": _seat._r(colv[name], 6),
                            "faces": [{"solid": fr.key, "face_index": fr.idx}],
                            "solids": [k for k, _ in pcs["columns"][name]]} for name, fr in faces],
                  rest_solids=[k for k, _ in pcs["rest"]], verified=not sp["problems"],
                  tolerance=f"{SPLIT_ABS} mm^3 + {SPLIT_REL:g} relative")
        if sp["problems"]:
            return self._split_fail("; ".join(sp["problems"]))
        self.faces = faces
        self.pieces = pcs
        self.derived = {k: s for lst in list(pcs["columns"].values()) + [pcs["rest"]] for k, s in lst}
        self.var_block = {"base_solids": [solid_key(b) for b in lo6.B],
                          "column_faces": {name: [fr.idx] for name, fr in faces},
                          "column_face_solids": {name: fr.key for name, fr in faces},
                          "normal": list(n), "prism_depth_mm": depth, "start": self.vd.start}
        self.log(f"split verified: base {vb:.3f} = rest {vr:.3f} + columns "
                 + ", ".join(f"{k} {v:.3f}" for k, v in colv.items()) + " mm^3")
        return True

    def _split_fail(self, msg):
        self.V["split"]["verified"] = False
        self.reason("kernel_failure", "INCONCLUSIVE", f"rigid-column split: {msg}", piece="split",
                    next_step="re-export the base; check for broken or self-intersecting solids")
        self.unproved.append({"code": "kernel_failure", "piece": "split", "coord": "s", "interval_mm": None,
                              "_key": (Q(-10 ** 9), 2)})
        return False

    # ---- derived leaves -------------------------------------------------------------------------------
    def _leaves_for(self, lst, base_by_key):
        out = []
        for k, s in lst:
            bkey = k.split("#", 1)[0]
            b = base_by_key[bkey]
            out.append(dataclasses.replace(b, path=k.split(":", 1)[1], shape=s))
        return out

    # ---- V1 -------------------------------------------------------------------------------------------
    def _supports(self):
        lo6, b = self.lo6, self.box
        base_by_key = {solid_key(x): x for x in lo6.B}
        for p in self.sd.pairs:
            name = p.name
            piece = f"support:{name}"
            glo, ghi = b.gap_range(name)
            a = max(glo, Q(0))
            top = ghi + _q(self.T)
            entry = {"pair": name, "piece": piece, "u_range_mm": [_f(glo), _f(top)], "lift_from_u_mm": _f(a),
                     "can_establish": b.can_establish(name), "status": None, "near_seat": None, "clear": None,
                     "seated": None, "certified_lower_bound_mm": None, "closest": None, "penetration": None,
                     "column": None, "reasons": []}
            self.V["proofs"]["supports"].append(entry)
            cols = self._leaves_for(self.pieces["columns"][name], base_by_key)
            entry["column"] = {"solids": [solid_key(x) for x in cols],
                               "base_face": next(c["faces"][0] for c in self.V["split"]["columns"] if c["pair"] == name)}
            alias = f"{self.sd.base}#{name}"
            m_alias = self.sd.moving
            matches = {m_alias: self.matches.get(m_alias),
                       alias: SimpleNamespace(alias=alias, status="matched", usable=True, identity="unchanged",
                                              leaves=cols)}
            sdj = SeatDef(id=f"{self.sd.id}#{name}", moving=m_alias, base=alias, normal=self.sd.normal, pairs=[p],
                          basis=self.sd.basis)
            scene = SimpleNamespace(leaves=list(lo6.M) + cols, files=getattr(self.scene, "files", None) or [])
            rec = _seat.resolve_seat(sdj, scene, matches)
            entry["column"]["seat"] = {"status": rec.get("status"), "allowance": rec.get("allowance"),
                                       "pairs": rec.get("pairs")}
            if rec.get("allowance") != "granted":
                msg = "; ".join(r["message"] for r in rec.get("reasons") or []) or "not seated"
                self._piece_unproved(entry, "kernel_failure", [_f(a), _f(top)], "u",
                                     f"{piece}: the column's top face could not be bound to the declared pair: {msg}")
                continue
            # the column's top face must be the whole support face (a Boolean that split it would make a part of the
            # support look like an undeclared in-plane contact)
            a_col = ((rec.get("pairs") or [{}])[0].get("base_face") or {}).get("area_mm2")
            a_nom = next((((x.get("base_face") or {}).get("area_mm2")) for x in lo6.rec.get("pairs") or []
                          if x.get("name") == name), None)
            if a_col is None or a_nom is None or abs(a_col - a_nom) > 1e-3:
                self._piece_unproved(entry, "kernel_failure", [_f(a), _f(top)], "u",
                                     f"{piece}: the column's top face ({a_col} mm^2) is not the whole support face "
                                     f"({a_nom} mm^2): the column split is not usable")
                continue
            values = {"direction": list(self.n), "to_mm": float(top), "near_seat_mm": self.zn,
                      "near_seat_floor_mm": self.g, "min_clearance_mm": self.F, "band_mm": self.band,
                      "basis": "variation support column"}
            reqj = SimpleNamespace(id=f"{self.req.id}#{piece}", values=values, raw={},
                                   aliases={"moving": [m_alias], "base": [alias], "obstacles": []},
                                   context={"operation": SimpleNamespace(seat=sdj.id), "seat": rec})
            prjj = SimpleNamespace(seats={sdj.id: sdj}, inputs=getattr(self.prj, "inputs", None))
            sub = _ColumnLiftOff(prjj, reqj, scene, matches, self.progress, self.budget, a=float(a))
            self.log(f"{piece}: u in [{_f(glo):g}, {_f(top):g}] (lift from u = {_f(a):g}), column "
                     f"{', '.join(solid_key(x) for x in cols)}")
            outj, _, _ = sub.run()
            self.evals += sub.evals
            entry["sub"] = sub
            entry["near_seat"] = _strip(outj.get("near_seat"))
            entry["clear"] = _strip(outj.get("clear_segment"))
            entry["seated"] = {k: outj["seated"].get(k) for k in ("status", "common_volume_mm3", "boolean_ok",
                                                                   "contact_classes", "min_local_gap_mm", "note")}
            entry["separation"] = {k: (outj.get("separation") or {}).get(k) for k in ("split_ok", "claim")}
            bounds = [x for x in ((outj.get("near_seat") or {}).get("certified_lower_bound_mm"),
                                  (outj.get("clear_segment") or {}).get("certified_lower_bound_mm")) if x is not None]
            entry["certified_lower_bound_mm"] = min(bounds) if bounds else None
            cl = [c for c in ((outj.get("near_seat") or {}).get("closest"), (outj.get("clear_segment") or {}).get("closest"))
                  if c]
            entry["closest"] = _u_closest(min(cl, key=lambda c: c["distance_mm"])) if cl else None
            entry["sub_verdict"] = outj.get("verdict")
            entry["sub_reasons"] = [{k: r.get(k) for k in ("code", "status", "message", "stage")} for r in sub.reasons]
            if not b.seated and glo < 0:
                self._penetration(entry, sub, name, glo)
            self._absorb_support(entry, sub, name, a)

    def _penetration(self, entry, sub, name, glo):
        """Installed mode, a raised column (g_min < 0): verified overlap at the largest raise (SPEC7 2.4 V1)."""
        b = self.box
        u0 = float(glo)
        v = sub._volume_at(u0)
        pen = {"u_mm": u0, "common_volume_mm3": None if v is None else _seat._r(v, 9)}
        entry["penetration"] = pen
        if v is None:
            self._piece_unproved(entry, "kernel_failure", [u0, 0.0], "u",
                                 f"support:{name}: the Boolean common at u = {u0:g} failed")
            return
        if v <= _seat.VOL_TOL:
            self._piece_unproved(entry, "coverage_gap", [u0, 0.0], "u",
                                 f"support:{name}: the column is raised up to {-u0:g} mm into the held part, but the "
                                 f"common volume {v:.6f} mm^3 is within the tolerance: neither penetration nor clearance "
                                 "is verified")
            return
        lo, hi, vhi = u0, None, None
        for cand in (u0 / 2.0, 0.0):
            vc = sub._volume_at(cand)
            if vc is None:
                break
            if vc <= _seat.VOL_TOL:
                hi, vhi = cand, vc
                break
            lo = cand
        while hi is not None and hi - lo > _seat.BISECT_RES:
            mid = (lo + hi) / 2.0
            vm = sub._volume_at(mid)
            if vm is None:
                break
            if vm > _seat.VOL_TOL:
                lo = mid
            else:
                hi, vhi = mid, vm
        pen.update(interval_mm=[u0, _seat._r(lo, 6)], bracket_mm=[u0, None if hi is None else _seat._r(hi, 6)],
                   volume_at_bracket_mm3=None if vhi is None else _seat._r(vhi, 9))
        c = b.cfg_gap(name, glo)
        if c is None:                                   # the largest raise misses the seating requirement
            c = (b.sh, dict(b.h))
            ok = b.in_box(c)
        else:
            ok = True
        self.fails.append({"piece": f"support:{name}", "coord": "u", "at": _q(u0), "kind": "seat_penetration", "sub": sub,
                           "interval_mm": pen["interval_mm"], "bracket_mm": pen["bracket_mm"], "cfg": c,
                           "t": Q(0), "realized": ok, "j": name,
                           "plan": {"kind": "seat_penetration", "m": [(lf, None) for lf in sub.M],
                                    "o": [(lf, None) for lf in sub.B], "measure": ["distance", "common_volume"],
                                    "claim": "penetration", "reported": {"common_volume_mm3": v}},
                           "distance_mm": 0.0, "common_volume_mm3": _seat._r(v, 9),
                           "message": (f"installed pose: support {name} raised by {-u0:g} mm overlaps the held part "
                                       f"(common volume {v:.6f} mm^3); still overlapping at u = {lo:.4f}"
                                       + (f", clear by u = {hi:.4f}" if hi is not None else ""))})

    def _absorb_support(self, entry, sub, name, a):
        """Turn the V1 sub-run into realized failures, unrealized violations and unproved stretches (u)."""
        b = self.box
        piece = f"support:{name}"
        status = "PASS"
        # failures: t = 0 / u = a findings, and the engine's violating stretches
        for c in sub.fail_cands:
            st = c.get("stage", "seated")
            kind = c["kind"]
            u = c["t"]
            if st == "seated":
                plan = self._seated_plan(sub, kind)
                d = c.get("distance_mm") or 0.0
                vol = c.get("common_volume_mm3")
                trials = [(u, d, vol, plan, None)]
            else:
                res = _res_of(sub, c)
                trials = []
                smp0 = c.get("_sample")
                frs = c.get("_frs") or (None, None)
                if st == "near_seat" and c.get("_piece") is None and (frs[0] is None or frs[1] is None):
                    smp0 = None             # a face-set search without located faces: no witness of its own pair
                if smp0 is not None:
                    trials.append((smp0.s, smp0.d, smp0.overlap, sub._plan_from_sample("first_failure", c, smp0), smp0))
                if res is not None and (c.get("_piece") is not None or st == "clear_segment"):
                    req = self.g if st == "near_seat" else self.F
                    for smp in res.samples:
                        if smp is smp0 or not (c["interval_mm"][0] - 1e-12 <= smp.s <= (c["interval_mm"][1] or smp.s)):
                            continue
                        if _sample_viol(smp, req, self.band):
                            cc = dict(c, _sample=smp)
                            trials.append((smp.s, smp.d, smp.overlap, sub._plan_from_sample("first_failure", cc, smp),
                                           smp))
            got = None
            for u_i, d, vol, plan, smp in trials:
                if plan is None:
                    continue
                r = self._try_realize("u", name, u_i, d, vol, kind if st == "seated" else None)
                if r is not None:
                    got = (u_i, d, vol, plan, r)
                    break
            if got is None:
                status = _worst(status, "INCONCLUSIVE")
                if not [x for x in trials if x[3] is not None]:
                    self._piece_unproved(entry, "coverage_gap", c.get("interval_mm") or [u, u], "u",
                                         f"{piece}: a violation at u = {u:.4f} mm has no witness on its own faces; not "
                                         "a FAIL")
                else:
                    self._unrealized(entry, piece, "u", u, c.get("interval_mm"), kind)
                continue
            u_i, d, vol, plan, (cfg, s0, t) = got
            status = "FAIL"
            self.fails.append({"piece": piece, "coord": "u", "at": _q(u_i), "kind": kind, "stage": st, "sub": sub,
                               "interval_mm": c.get("interval_mm"), "bracket_mm": c.get("bracket_mm"), "cfg": cfg,
                               "s0": s0, "t": t, "realized": True, "j": name, "plan": plan, "distance_mm": d,
                               "common_volume_mm3": vol, "faces": c.get("faces"), "pair": c.get("pair")})
        # unproved stretches (coverage, near threshold, kernel, sliding contact, ...)
        for u in sub.unproved:
            iv = u.get("interval_mm") or [None, None]
            status = _worst(status, "INCONCLUSIVE")
            msg = next((r["message"] for r in sub.reasons if r["code"] == u["code"] and r["status"] == "INCONCLUSIVE"),
                       u["code"])
            self._piece_unproved(entry, u["code"], iv, "u", f"{piece}: {msg}", log=False)
        if status == "FAIL" or (entry["penetration"] and entry["penetration"].get("interval_mm")):
            entry["status"] = "FAIL"
        else:
            entry["status"] = "INCONCLUSIVE" if (status != "PASS" or entry.get("unproved")) else "PASS"
        self.log(f"{piece}: {entry['status']} (sub-run {entry['sub_verdict']}), proven >= "
                 f"{entry['certified_lower_bound_mm']} mm")

    def _seated_plan(self, sub, kind):
        want = {"seat_penetration": "seated_volume", "undeclared_contact": "undeclared_contact",
                "below_near_seat_floor": "local_gap", "interference": "seated_volume"}.get(kind)
        p = next((x for x in sub.witness_plans if x.get("kind") == want), None)
        if p is None:
            return None
        p = dict(p)
        if kind == "below_near_seat_floor":
            p["claim"] = "below_floor"
        return p

    # ---- V2 / V3 ------------------------------------------------------------------------------------
    def _base_rest(self):
        lo6 = self.lo6
        s_lo, s_hi = self.V["s_range_mm"]
        base_by_key = {solid_key(x): x for x in lo6.B}
        rest = self._leaves_for(self.pieces["rest"], base_by_key)
        self.rest_leaves = rest
        entry = {"piece": "base_rest", "status": "PASS", "s_range_mm": [s_lo, s_hi], "solids": [solid_key(x) for x in rest],
                 "near_seat": {"interval_mm": [s_lo, s_lo + self.zn], "floor_mm": self.g, "status": "PASS",
                               "certified_lower_bound_mm": None, "closest": None},
                 "clear": {"interval_mm": [s_lo + self.zn, s_hi], "floor_mm": self.F, "status": "PASS",
                           "certified_lower_bound_mm": None, "closest": None},
                 "certified_lower_bound_mm": None, "closest": None, "searches": []}
        self.V["proofs"]["base_rest"] = entry
        st_g = _engine.Settings(min_clearance=self.g, band=self.band)
        st_F = _engine.Settings(min_clearance=self.F, band=self.band)
        for m in lo6.M:
            for r in rest:
                for which, a, bnd, req, st in (("near_seat", s_lo, s_lo + self.zn, self.g, st_g),
                                               ("clear", s_lo + self.zn, s_hi, self.F, st_F)):
                    if self._out_of_time(entry, entry[which], [a, bnd]):
                        continue
                    ps = _engine.PairSearch((m.path, m.shape), (f"{r.path}", r.shape), tuple(self.n), a, bnd, req, st)
                    res = self._search(ps)
                    self._absorb_search(entry, entry[which], res, "base_rest", req, m, r, which, (a, bnd))
        entry["status"] = _worst(entry["near_seat"]["status"], entry["clear"]["status"])
        bs = [x for x in (entry["near_seat"]["certified_lower_bound_mm"], entry["clear"]["certified_lower_bound_mm"])
              if x is not None]
        entry["certified_lower_bound_mm"] = min(bs) if bs else None
        cl = [c for c in (entry["near_seat"]["closest"], entry["clear"]["closest"]) if c]
        entry["closest"] = min(cl, key=lambda c: c["distance_mm"]) if cl else None
        self.log(f"base_rest: {entry['status']}, proven >= {entry['certified_lower_bound_mm']} mm")

    def _others(self):
        lo6 = self.lo6
        s_lo, s_hi = self.V["s_range_mm"]
        st_F = _engine.Settings(min_clearance=self.F, band=self.band)
        for o in lo6.obstacles:
            entry = {"obstacle": solid_key(o), "piece": f"other:{solid_key(o)}", "status": "PASS",
                     "s_range_mm": [s_lo, s_hi], "floor_mm": self.F, "certified_lower_bound_mm": None,
                     "closest": None, "interval_mm": [s_lo, s_hi]}
            self.V["proofs"]["others"].append(entry)
            for m in lo6.M:
                if self._out_of_time(entry, entry, [s_lo, s_hi]):
                    continue
                ps = _engine.PairSearch((m.path, m.shape), (o.path, o.shape), tuple(self.n), s_lo, s_hi, self.F, st_F)
                res = self._search(ps)
                if res.pruned_bound is not None:
                    entry["pruned_bound_mm"] = res.pruned_bound
                    entry["note"] = "proven clear by the bounding box of the swept path"
                self._absorb_search(entry, entry, res, entry["piece"], self.F, m, o, "others", (s_lo, s_hi))
            if entry["status"] != "PASS" or entry.get("pruned_bound_mm") is None:
                self.log(f"{entry['piece']}: {entry['status']}, proven >= {entry['certified_lower_bound_mm']} mm")

    def _out_of_time(self, entry, blk, iv):
        if self.deadline is None or time.time() <= self.deadline:
            return False
        blk["status"] = "INCONCLUSIVE"
        entry["status"] = "INCONCLUSIVE"
        self._piece_unproved(entry, "search_limit", list(iv), "s", f"{entry['piece']}: time budget spent before the "
                             "search", log=False)
        return True

    def _search(self, ps):
        try:
            res = ps.run()
        except Exception as e:  # noqa: BLE001
            res = ps.res
            res.status = "INCONCLUSIVE"
            res.reasons.append({"code": "evaluation_failure", "status": "INCONCLUSIVE",
                                "message": f"{type(e).__name__}: {e}"})
        self.evals += res.evals
        return res

    def _absorb_search(self, entry, blk, res, piece, req, m, o, which, iv):
        bound = res.certified_lower_bound if res.certified_lower_bound is not None else res.pruned_bound
        if bound is not None:
            blk["certified_lower_bound_mm"] = bound if blk.get("certified_lower_bound_mm") is None else \
                min(blk["certified_lower_bound_mm"], bound)
        if res.closest is not None:
            cl = {"s_mm": _seat._r(res.closest.s, 6), "distance_mm": _seat._r(res.closest.d, 6),
                  "moving_xyz_mm": _seat._rv(res.closest.p_moving, 4), "obstacle_xyz_mm": _seat._rv(res.closest.p_obstacle, 4),
                  "pair": [solid_key(m), solid_key(o)]}
            if blk.get("closest") is None or cl["distance_mm"] < blk["closest"]["distance_mm"]:
                blk["closest"] = cl
                blk["_closest"] = (res.closest, m, o)
        blk.setdefault("searches", []).append({"pair": [solid_key(m), solid_key(o)], "interval_mm": [iv[0], iv[1]],
                                               "status": res.status, "certified_lower_bound_mm": res.certified_lower_bound,
                                               "pruned_bound_mm": res.pruned_bound, "poses": res.evals,
                                               "seconds": res.seconds})
        status = "PASS"
        order = sorted(res.samples, key=lambda s: s.s)
        viol = [s for s in order if _sample_viol(s, req, self.band)]
        if viol:
            got, edge_runs, realized_any = None, [], False
            run_of, k = {}, -1
            for i, x in enumerate(order):               # stretches of consecutive violating poses
                if _sample_viol(x, req, self.band):
                    if i == 0 or not _sample_viol(order[i - 1], req, self.band):
                        k += 1
                    run_of[id(x)] = k
            skip = set()
            for smp in viol:
                if run_of[id(smp)] in skip:
                    continue
                r = self._try_realize("s", piece, smp.s, smp.d, smp.overlap, None)
                if r is None:
                    continue
                realized_any = True
                edge = self._support_edge(smp, m, o, order) if piece == "base_rest" else None
                if edge is not None:                    # P7-E2 Q5: geometry adjoining a support's edge
                    edge_runs.append((smp, edge))
                    skip.add(run_of[id(smp)])
                    continue
                got = (smp, r)
                break
            for smp, (name, pt, how) in edge_runs:
                status = _worst(status, "INCONCLUSIVE")
                self._piece_unproved(entry, "variation_unsupported", [_seat._r(smp.s, 6), _seat._r(smp.s, 6)], "s",
                                     f"{piece} ({which}): at s = {smp.s:.4f} mm the part "
                                     + ("slides along" if how == "sliding" else "meets")
                                     + f" the rest of the base at {_seat._rv(pt, 4)}, on the edge of support {name}: "
                                     f"geometry adjoining support {name}'s edge is outside its column; the rigid-column "
                                     "model does not move it (phase7/SPEC.md P7-E2 Q5). Not a FAIL",
                                     pair=None)
            if got is None and not realized_any:
                status = "INCONCLUSIVE"
                self._unrealized(entry, piece, "s", viol[0].s, [viol[0].s, viol[-1].s], "below_minimum")
            elif got is not None:
                smp, (cfg, s0, t) = got
                status = "FAIL"
                runs = [v for v in res.violations if v["s_from"] - 1e-12 <= smp.s <= v["s_to"] + 1e-12]
                run = runs[0] if runs else None
                plan = {"kind": "first_failure", "m": [(m, None)], "o": [(o, None)],
                        "measure": ["distance", "common_volume"], "ref": smp.p_obstacle,
                        "reported": {"distance_mm": smp.d, "s_mm": smp.s}}
                self.fails.append({"piece": piece, "coord": "s", "at": _q(smp.s), "kind": None, "stage": which,
                                   "interval_mm": [_seat._r(run["s_from"], 6), _seat._r(run["s_to"], 6)] if run else None,
                                   "bracket_mm": ([_seat._r(run["bracket_from"][0], 6),
                                                   _seat._r(run.get("bracket_to", [0, run["s_to"]])[1], 6)]
                                                  if run else None),
                                   "cfg": cfg, "s0": s0, "t": t, "realized": True, "plan": plan,
                                   "distance_mm": smp.d, "common_volume_mm3": smp.overlap,
                                   "pair": [solid_key(m), solid_key(o)], "res": res, "run": run, "m": m, "o": o})
        for r in res.reasons:
            if r["status"] != "INCONCLUSIVE":
                continue
            code = {"evaluation_failure": "kernel_failure", "overlap_unknown": "kernel_failure"}.get(r["code"], r["code"])
            ivr = r.get("interval") or ([r["s"], r["s"]] if r.get("s") is not None else list(iv))
            status = _worst(status, "INCONCLUSIVE")
            self._piece_unproved(entry, code, [_seat._r(x, 6) if x is not None else None for x in ivr], "s",
                                 f"{piece} ({which}): {r['message']}", log=False)
        if res.status == "FAIL" and status == "PASS":
            status = "INCONCLUSIVE"
        blk["status"] = _worst(blk.get("status") or "PASS", status)
        if blk is not entry:
            entry["status"] = _worst(entry.get("status") or "PASS", status)

    # ---- realization (SPEC7 2.4 witness construction) ---------------------------------------------------
    def _try_realize(self, coord, j, at, d, vol, seated_kind):
        """(cfg, s0, t) realizing a violation at offset `at` (s, or u of support j), or None."""
        b = self.box
        overlap = vol is not None and vol > _seat.VOL_TOL
        if seated_kind is not None:
            # a u = 0 (or u = a) finding of the column: at the determined pose of a configuration with g_j = u
            t_lo, t_hi = Q(0), (Q(0) if b.seated else _q(self.T))
        elif overlap or d < self.g - self.band:
            t_lo, t_hi = Q(0), _q(self.T)
        elif d < self.F - self.band:
            t_lo, t_hi = _q(self.zn), _q(self.T)
        else:
            return None
        if coord == "u":
            return b.realize_u(j, at, t_lo, t_hi)
        if j.startswith("other:"):                      # other solids: floor F at every t
            t_lo = Q(0)
        return b.realize_s(at, t_lo, t_hi)

    def _unrealized(self, entry, piece, coord, at, iv, kind):
        b = self.box
        why = ("no configuration in the box meets the seating requirement" if not b.feasible() else
               "it is realized only at configurations that miss the seating requirement or outside the declared box")
        self._piece_unproved(entry, "seating_requirement_unmet", iv or [at, at], coord,
                             f"{piece}: a violation at {coord} = {at:.4f} mm is not a FAIL: {why}")

    def _support_edge(self, smp, m, o, order):
        """P7-E2 Q5: (support name, base-side point, "edge" | "sliding") when a violation against B_rest is support-edge
        geometry, None when it keeps its FAIL.
          - Overlap: the common of M (at s) and B_rest is split into its solids; it is support-edge geometry only when
            every solid that is not within 1e-6 mm of a declared support face's closure together holds at most
            1e-3 mm^3 (a ledge away from the supports still FAILs beside a chamfered pad).
          - Touch or near-floor: the base-side witness point within 1e-6 mm of a support face's closure; or a touching
            contact on a B_rest face that adjoins such a closure (sliding along the support's edge).
        A failed kernel query gives None: the violation keeps its FAIL."""
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
        from .replay import _solids_of
        overlap = (smp.overlap is not None and smp.overlap > _seat.VOL_TOL) or getattr(smp, "contained", False)
        mm = _seat._translate(m.shape, self.n, smp.s)

        def near_support(shape):
            for name, fr in self.faces:
                r = _seat._dist(shape, fr.face)
                if r is not None and r[0] <= 1e-6:
                    return name, r[2]
            return None
        if overlap:
            try:
                op = BRepAlgoAPI_Common(mm, o.shape)
                if not op.IsDone():
                    return None
                comps = _solids_of(op.Shape())
            except Exception:  # noqa: BLE001
                return None
            if not comps:
                return None
            hit, away = None, 0.0
            for c in comps:
                ns = near_support(c)
                if ns is None:
                    away += _seat._volume(c)
                elif hit is None:
                    hit = ns
            if hit is None or away > _seat.VOL_TOL:
                return None
            return hit[0], _pt3(hit[1]), "edge"
        p = smp.p_obstacle
        if p is None:
            return None
        for name, fr in self.faces:
            if _seat._point_box_gap(p, fr.lim) > 1e-5:
                continue
            d = _seat._point_dist(p, fr.face)
            if d is not None and d <= 1e-6:
                return name, list(p), "edge"
        if smp.d > _seat.CONTACT_TOL:
            return None
        for fo in _seat._faces_of(o):                   # the touched B_rest face(s)
            if _seat._point_box_gap(p, fo.lim) > 1e-5:
                continue
            d = _seat._point_dist(p, fo.face)
            if d is None or d > 1e-5:
                continue
            for name, fr in self.faces:
                if _seat._gap(fo.lim, fr.lim) > 1e-6:
                    continue
                r = _seat._dist(fo.face, fr.face)
                if r is not None and r[0] <= 1e-6:
                    return name, list(p), "sliding"
        return None

    def _touch_boundary(self, order, m, o, s_from):
        """The touch at the upper end of the touching / overlapping stretch that holds s_from: (s, point on o), by
        bisection on the exact distance (contact 1e-9 mm, to 1e-7 mm). None if it cannot be located."""
        last = None
        for x in order:
            if x.s < s_from - 1e-12:
                continue
            if x.d <= 1e-9:
                last = x
            else:
                break
        if last is None:
            return None
        nxt = next((x for x in order if x.s > last.s), None)
        if nxt is None:
            return None
        lo, hi = last.s, nxt.s

        def dist(s):
            return _seat._dist(_seat._translate(m.shape, self.n, s), o.shape)
        for _ in range(60):
            if hi - lo <= 1e-7:
                break
            mid = (lo + hi) / 2.0
            r = dist(mid)
            if r is None:
                return None
            if r[0] <= 1e-9:
                lo = mid
            else:
                hi = mid
        r = dist(hi)
        if r is None:
            return None
        return lo, r[2]

    def _piece_unproved(self, entry, code, iv, coord, message, log=True, pair=None):
        entry.setdefault("unproved", []).append({"code": code, "interval_mm": iv, "message": message})
        if entry.get("status") in (None, "PASS"):
            entry["status"] = "INCONCLUSIVE"
        piece = entry.get("piece") or f"support:{entry.get('pair')}"
        self.reason(code, "INCONCLUSIVE", message, piece=piece, interval=iv)
        lo = iv[0] if iv and iv[0] is not None else None
        self.unproved.append({"code": code, "piece": piece, "coord": coord, "interval_mm": iv,
                              "_key": (Q(lo) if lo is not None else Q(0), _RANK.get(piece.split(":")[0], 9))})
        if log:
            self.log(f"{piece}: {code}: {message}")

    def _nominal_fail(self, out6):
        """The nominal configuration is in range and its phase-6 certificate FAILs with a verified witness: that is a
        FAIL at an in-range configuration meeting the seating requirement (every gap is 0 at nominal). It counts
        whether or not the variation proof ran (it is ranked after the variation pieces at the same offset)."""
        ff = out6.get("first_failure") or {}
        b = self.box
        self.fails.append({"piece": "nominal", "coord": "s", "at": _q(ff.get("t_mm") or 0.0), "kind": ff.get("kind"),
                           "interval_mm": ff.get("interval_mm"), "bracket_mm": ff.get("bracket_mm"),
                           "cfg": b.nominal(), "s0": Q(0), "t": _q(ff.get("t_mm") or 0.0), "realized": True,
                           "plan": None, "distance_mm": ff.get("distance_mm"),
                           "common_volume_mm3": ff.get("common_volume_mm3"), "pair": ff.get("pair"),
                           "faces": ff.get("faces"), "witness_id": ff.get("witness_id"), "nominal": True})

    # ---- witnesses on explicitly varied geometry ----------------------------------------------------
    def _lookup(self):
        look = {solid_key(lf): lf.shape for lf in list(self.lo6.M) + list(self.lo6.B) + list(self.lo6.obstacles)}
        look.update(getattr(self, "derived", {}) or {})
        return look

    def _confirm(self, f, wid):
        """Re-measure a realized failure on the explicitly built varied geometry; returns (witness, kind) or None."""
        from .replay import lift_off_claim, lift_off_measure, lift_off_shape
        b, n = self.box, self.n
        plan, cfg = f["plan"], f["cfg"]
        s0, t = f.get("s0", Q(0)), f["t"]
        if plan is None:
            return None
        if f["piece"].startswith("support:"):
            j = f["j"]
            delta = b.delta(cfg, j)
            s = (Q(f["at"]) + delta) if f["coord"] == "u" else s0 + t
            if f["kind"] == "seat_penetration" and f["coord"] == "u" and not b.seated:
                s = Q(0)
                t = Q(0)
            o_tr = [float(delta) * c for c in n]
        else:
            delta = None
            s = s0 + t
            o_tr = None
        m_tr = [float(s) * c for c in n]

        def sel(lst):
            keys, faces, clips = [], {}, {}
            for entry in lst:
                lf, idx = entry[0], entry[1]
                clip = entry[2] if len(entry) > 2 else None
                k = solid_key(lf)
                keys.append(k)
                if idx is not None:
                    faces[k] = list(idx)
                    if clip:
                        clips.setdefault(k, {})[str(idx[0])] = clip
                elif clip:
                    clips.setdefault(k, {})["solid"] = clip
            return keys, (faces or None), (clips or None)
        mk, mfaces, mclips = sel(plan["m"])
        ok, ofaces, oclips = sel(plan["o"])
        sub = f.get("sub")
        plane = (getattr(sub, "plane_spec", None) or getattr(self.lo6, "plane_spec", None)) if (mclips or oclips) else None
        look = self._lookup()
        for e in plan["m"] + plan["o"]:
            look.setdefault(solid_key(e[0]), e[0].shape)
        measure = list(plan.get("measure") or ["distance", "common_volume"])
        if "common_volume" not in measure and f["kind"] in ("seat_penetration", "interference"):
            measure.append("common_volume")
        try:
            ms = lift_off_shape(mk, mfaces, lambda k: look[k], m_tr, mclips, plane)
            os_ = lift_off_shape(ok, ofaces, lambda k: look[k], o_tr, oclips, plane)
            ref = plan.get("ref")
            if ref is not None and o_tr is not None:
                ref = [ref[i] + o_tr[i] for i in range(3)]
            meas = lift_off_measure(ms, os_, measure, ref)
        except Exception as e:  # noqa: BLE001
            f["confirm_error"] = f"{type(e).__name__}: {e}"
            return None
        d = meas["distance_mm"]
        vol = meas.get("common_volume_mm3")
        overlap = vol is not None and vol > _seat.VOL_TOL
        piece = f["piece"]
        kind = f.get("kind")
        if kind in ("seat_penetration", "undeclared_contact") and f.get("stage", "seated") == "seated" and \
                piece.startswith("support:"):
            claim = "penetration" if kind == "seat_penetration" else "contact"
            if kind == "undeclared_contact" and t > 0:
                kind, claim = "below_near_seat_floor", "below_floor"
        elif kind == "seat_penetration":
            claim = "penetration"
        elif piece.startswith("other:"):
            kind, claim = ("interference", "interference") if overlap else ("below_minimum", "below_floor")
        elif t == 0 and (overlap or d <= _seat.CONTACT_TOL):
            kind, claim = "undeclared_contact", "contact"
        elif overlap:
            kind, claim = "interference", "interference"
        else:
            kind = "below_near_seat_floor" if t < _q(self.zn) else "below_minimum"
            claim = "below_floor"
        req = None
        if claim == "below_floor":
            req = self.F if (piece.startswith("other:") or t >= _q(self.zn)) else self.g
        exp = {"distance_mm": d, "claim": claim}
        if "common_volume" in measure:
            exp["common_volume_mm3"] = vol
        if req is not None:
            exp["requirement_mm"] = req
            exp["band_mm"] = self.band
        exp["holds"] = lift_off_claim(claim, meas, exp)
        if not exp["holds"]:
            f["confirm_error"] = (f"the re-measurement on the varied geometry gives distance {d:.6f} mm"
                                  + (f", common volume {vol:.6f} mm^3" if vol is not None else "")
                                  + f": claim {claim} does not hold")
            return None
        var = dict(self.var_block, configuration=b.cfg_json(cfg), s0_mm=_f(s0 if not f["coord"] == "u" else
                                                                            b.s0(cfg)),
                   t_mm=_f(t), s_mm=_f(s), piece=piece,
                   delta_mm={k: _f(b.delta(cfg, k)) for k in b.names})
        if f["coord"] == "u":
            var["u_mm"] = _f(Q(f["at"]))
        if piece.startswith("support:"):
            var["s0_mm"] = _f(b.s0(cfg))
        w = {"id": wid, "kind": f"variation_{kind}", "family": "lift_off", "rule": self.req.id,
             "item": "lift_off:variation", "source": "result.variation.first_failure", "inputs": self.lo6._inputs(),
             "mover": {"solids": mk, "faces": mfaces, **({"clips": mclips} if mclips else {})},
             "obstacle": {"solids": ok, "faces": ofaces, **({"clips": oclips} if oclips else {})},
             **({"seat_plane": plane} if plane else {}),
             "pose": {"frame": FRAME, "s_mm": _f(s), "t_mm": _f(t), "direction": list(n), "mover_translation_mm": m_tr,
                      "obstacle_translation_mm": o_tr},
             "variation": var, "measure": measure, "expected": exp,
             "reported": {k: (_seat._r(v, 9) if isinstance(v, float) else v)
                          for k, v in (plan.get("reported") or {}).items()},
             "points": {"mover_xyz_mm": _seat._rv(meas["mover_xyz_mm"], 6),
                        "obstacle_xyz_mm": _seat._rv(meas["obstacle_xyz_mm"], 6)},
             "replay": f"motioncheck replay RESULT.json --witness {wid}"}
        f["_meas"] = {"mover_xyz_mm": list(meas["mover_xyz_mm"]), "obstacle_xyz_mm": list(meas["obstacle_xyz_mm"]),
                      "m_tr": m_tr, "o_tr": o_tr, "shapes": (ms, os_), "overlap": overlap}
        return w, kind, d, vol

    # ---- conclusion ---------------------------------------------------------------------------------
    def _conclude(self, out6, items6, ctx6):
        V, b = self.V, self.box
        V["evaluated"] = self.evaluated
        witnesses = []
        # every piece with realized failures: confirm its lowest one on the explicitly varied geometry (the next one if
        # the re-measurement does not confirm); unconfirmed failures leave the piece unproved, never FAIL
        confirmed = []
        bypiece = {}
        for f in sorted([f for f in self.fails if f.get("realized")],
                        key=lambda f: (f["at"], _RANK.get(f["piece"].split(":")[0], 9))):
            bypiece.setdefault(f["piece"], []).append(f)
        for piece, fs in bypiece.items():
            got = None
            for f in fs:
                if f.get("nominal"):
                    got = (f, None, f.get("kind"), f.get("distance_mm"), f.get("common_volume_mm3"))
                    break
                r = self._confirm(f, f"{self.req.id}/variation_{piece.replace(':', '_').replace('@', '')}")
                if r is not None:
                    got = (f,) + tuple(r)
                    break
            if got is None:
                f = fs[0]
                self._mark_piece(piece, "INCONCLUSIVE")
                self._piece_unproved({"piece": piece}, "coverage_gap",
                                     f.get("interval_mm") or [_f(f["at"]), _f(f["at"])], f["coord"],
                                     f"{piece}: a violation at {f['coord']} = {_f(f['at']):.4f} mm was realized at "
                                     f"{_cfg_text(b, f['cfg'])} but the re-measurement on the varied geometry did not "
                                     f"confirm it ({f.get('confirm_error')})")
                continue
            self._mark_piece(piece, "FAIL")
            confirmed.append(got)
            if got[1] is not None:
                witnesses.append(got[1])
        ff = None
        if confirmed:
            # P7-E2 Q8: across pieces the smallest realized lift t*, ties in piece order (supports, base_rest,
            # others); within a piece its lowest coordinate was confirmed first (bypiece)
            f, w, kind, d, vol = min(confirmed, key=lambda g: (_q(g[0].get("t") or 0), _RANK.get(g[0]["piece"].split(":")[0], 9),
                                                               g[0]["at"]))
            ff = self._ff_nominal(f, out6) if f.get("nominal") else self._ff(f, w, kind, d, vol)
            if w is not None:
                w["source"] = "result.variation.first_failure"
            for g in confirmed:
                if g[1] is not None and g[1] is not w:
                    g[1]["source"] = f"result.variation.proofs ({g[0]['piece']})"
        for f in [f for f in self.fails if not f.get("realized")]:
            self._piece_unproved({"piece": f["piece"]}, "seating_requirement_unmet",
                                 f.get("interval_mm") or [_f(f["at"]), _f(f["at"])], f["coord"],
                                 f"{f['piece']}: {f.get('message') or 'violation'} only at configurations that miss the "
                                 "seating requirement")
        V["first_failure"] = ff
        # verdict
        if ff is not None:
            verdict = "FAIL"
        elif any(r["status"] == "INCONCLUSIVE" for r in self.reasons) or self.unproved:
            verdict = "INCONCLUSIVE"
        else:
            verdict = "PASS"
        if ff is not None:
            self.reasons.insert(0, {"code": ff["kind"], "status": "FAIL", "message": ff["message"],
                                    "stage": "variation", "piece": ff["piece"], "interval": ff.get("interval_mm"),
                                    "configuration": ff.get("configuration")})
        V["verdict"] = verdict
        fu = None
        if verdict != "PASS" and self.unproved:
            u = min(self.unproved, key=lambda u: u["_key"])
            fu = {k: v for k, v in u.items() if not k.startswith("_")}
            if u.get("interval_mm") and u["interval_mm"][0] is not None and "configuration" not in fu \
                    and u["piece"] not in ("precondition", "split", "seating"):
                r = (b.realize_u(u["piece"].split(":", 1)[1], u["interval_mm"][0], Q(0), _q(self.T))
                     if u["coord"] == "u" else b.realize_s(u["interval_mm"][0], Q(0), _q(self.T)))
                if r is not None:
                    fu["configuration"] = b.cfg_json(r[0])
                    fu["s0_mm"], fu["t_mm"] = _f(r[1]), _f(r[2])
        V["first_unproved"] = fu
        V["reasons"] = self.reasons
        V["continuity"] = {"status": verdict if self.evaluated else "not_run",
                           "claim": ("(V1)-(V3) together give non-penetration for every configuration of the box and "
                                     f"t in (0, {self.T:g}] and contact at t = 0 only through the establishing supports"
                                     if verdict == "PASS" else
                                     f"not certified: the proofs are {verdict}")}
        V["claims"] = self._claims() if verdict == "PASS" else []
        nc = list(NOT_CLAIMED)
        if self.vd.source == "test_value":
            nc.append(TEST_VALUE_NOTE)
        V["not_claimed"] = nc
        V["witnesses"] = [w["id"] for w in witnesses]
        V["coverage"] = {"poses_evaluated": self.evals,
                         "method": "V1 by the phase-6 certificate on each support column (u); V2 / V3 by the "
                                   "1-Lipschitz interval search (engine.PairSearch) over s; the seating report and "
                                   "every realizing configuration by exact rational arithmetic"}
        V["seconds"] = round(time.time() - self.t0, 2)
        for e in V["proofs"]["supports"]:
            e.pop("sub", None)
        for blk in ([V["proofs"]["base_rest"]] if V["proofs"]["base_rest"] else []):
            for k in ("near_seat", "clear"):
                blk[k].pop("_closest", None)
            blk.pop("_closest", None)
        for e in V["proofs"]["others"]:
            e.pop("_closest", None)
        V["summary"] = summary_lines({"variation": V})
        self.log(f"{verdict} in {V['seconds']}s")
        return self._combine(out6, items6, ctx6, witnesses)

    def _mark_piece(self, piece, status):
        for e in self._piece_entries():
            if e.get("piece") == piece or (e.get("pair") and f"support:{e['pair']}" == piece):
                e["status"] = status if status == "FAIL" else _worst("INCONCLUSIVE", e.get("status") if
                                                                      e.get("status") != "FAIL" else None)

    def _piece_entries(self):
        P = self.V["proofs"]
        return list(P["supports"]) + ([P["base_rest"]] if P["base_rest"] else []) + list(P["others"])

    def _ff(self, f, w, kind, d, vol):
        b = self.box
        var = w["variation"]
        coord = "u_mm" if f["coord"] == "u" else "s_mm"
        out = {"kind": kind, "piece": f["piece"], coord: _f(Q(f["at"])), "interval_mm": f.get("interval_mm"),
               "bracket_mm": f.get("bracket_mm"), "configuration": var["configuration"], "s0_mm": var["s0_mm"],
               "t_mm": var["t_mm"], "s_mm": var["s_mm"], "pair": f.get("pair") or [w["mover"]["solids"][0],
                                                                                   w["obstacle"]["solids"][0]],
               "faces": self._ff_faces(f), "distance_mm": _seat._r(d, 9),
               "common_volume_mm3": None if vol is None else _seat._r(vol, 9),
               "witness": {"moving_xyz_mm": w["points"]["mover_xyz_mm"], "base_xyz_mm": w["points"]["obstacle_xyz_mm"]},
               "witness_id": w["id"], "delta_mm": var["delta_mm"]}
        if f["coord"] == "u":
            out["s_mm"] = var["s_mm"]
        where = f"{f['coord']} = {_f(Q(f['at'])):.4f} mm"
        msg = (f"{f['piece']}: {kind} at {where} (configuration {_cfg_text(b, f['cfg'])}, s0 = {var['s0_mm']:g}, "
               f"t = {var['t_mm']:.4f} mm): distance {d:.6f} mm"
               + (f", common volume {vol:.6f} mm^3" if vol is not None and vol > _seat.VOL_TOL else ""))
        if f.get("message"):
            msg = f"{msg}; {f['message']}"
        if kind == "undeclared_contact" and f["piece"] == "base_rest" and b.seated:
            touch = self._first_touch(f)
            if touch is not None:
                out["first_touch_s_mm"] = touch["s_mm"]
                out["covers"] = touch["covers"]
                msg += (f"; the part rests on undeclared geometry before reaching the supports: descending, it first "
                        f"touches at s = {touch['s_mm']:.4f} mm, so every configuration with s0 in "
                        f"[{touch['covers']['s0_range_mm'][0]:g}, {touch['covers']['s0_range_mm'][1]:.4f}] mm"
                        + (f" (sigma in [{touch['covers']['shared_mm'][0]:g}, {touch['covers']['shared_mm'][1]:.4f}] mm)"
                           if touch["covers"].get("shared_mm") else "")
                        + " lands on it")
        out["message"] = msg
        return out

    def _first_touch(self, f):
        """Seated undeclared contact with B_rest: the highest s at which M touches B_rest (exact distance 0, 1e-9 mm) in
        the violating stretch, located by bisection on the exact distance to 1e-7 mm."""
        res, m, o = f.get("res"), f.get("m"), f.get("o")
        if res is None:
            return None
        tb = self._touch_boundary(sorted(res.samples, key=lambda x: x.s), m, o, float(f["at"]))
        if tb is None:
            return None
        s_t = _seat._r(tb[0], 6)
        s_lo = self.V["s_range_mm"][0]
        covers = {"s0_range_mm": [s_lo, s_t]}
        b = self.box
        if all(b.l[k] == b.h[k] for k in b.names):
            m0 = max(b.l.values())
            covers["shared_mm"] = [_f(b.sl), _seat._r(min(float(b.sh), s_t - float(m0)), 6)]
        return {"s_mm": s_t, "covers": covers}

    def _ff_faces(self, f):
        """SPEC7 2.5 / P7-E4 item 3: the first failure's face pair in the phase-6 format, {"moving": {"solid",
        "face_index"}, "obstacle": {"solid", "face_index"}}, on the INPUT solids. The re-measured witness points (at
        the varied pose) are moved back by the translations that placed the part and the column, then each is mapped to
        the face of the input solid that contains it (within 1e-6 mm; the nearest if several). A derived piece
        (base_rest, a support column) maps to the original base solid's faces. A side whose point lies on no input face
        (a cut face inside the base solid) is null."""
        meas = f.get("_meas")
        if not meas:
            return None
        lo6 = self.lo6
        piece = f["piece"]
        pm = [meas["mover_xyz_mm"][i] - meas["m_tr"][i] for i in range(3)]
        po = list(meas["obstacle_xyz_mm"])
        if meas.get("o_tr"):
            po = [po[i] - meas["o_tr"][i] for i in range(3)]
        if piece.startswith("other:"):
            key = piece.split(":", 1)[1]
            olv = [lf for lf in lo6.obstacles if solid_key(lf) == key]
        else:
            olv = list(lo6.B)
        pmw, pow_ = meas["mover_xyz_mm"], meas["obstacle_xyz_mm"]
        got = self._pick_faces(self._face_cands(pm, lo6.M), self._face_cands(po, olv),
                               [pow_[i] - pmw[i] for i in range(3)])
        if got is None and meas.get("overlap") and meas.get("shapes"):
            # an overlap: the kernel's witness point may lie inside the other solid (an edge piercing a face); take the
            # points of the Boolean section of the two posed shapes (on both boundaries), nearest to the witness first,
            # and report the first whose two sides lie on input faces
            o_tr = meas.get("o_tr") or [0.0, 0.0, 0.0]
            for q in sorted(_seat._section_points(*meas["shapes"]),
                            key=lambda x: sum((x[i] - pmw[i]) ** 2 for i in range(3))):
                got = self._pick_faces(self._face_cands([q[i] - meas["m_tr"][i] for i in range(3)], lo6.M),
                                       self._face_cands([q[i] - o_tr[i] for i in range(3)], olv), [0.0, 0.0, 0.0])
                if got is not None:
                    break
        if got is not None:
            return {"moving": got[0], "obstacle": got[1]}
        a, b = self._face_cands(pm, lo6.M), self._face_cands(po, olv)
        return {"moving": a[0][1].ref() if a else None, "obstacle": b[0][1].ref() if b else None}

    def _face_cands(self, p, leaves):
        """[(distance, face)] of the input faces holding point p within 1e-6 mm, nearest first."""
        out = []
        for lf in leaves:
            for fr in _seat._faces_of(lf, self.__dict__.setdefault("_fcache", {})):
                if _seat._point_box_gap(p, fr.lim) > 1e-6:
                    continue
                d = _seat._point_dist(p, fr.face)
                if d is not None and d <= 1e-6:
                    out.append((d, fr))
        out.sort(key=lambda x: (x[0], x[1].key, x[1].idx))
        return out

    def _pick_faces(self, cm, co, gap_vec):
        """The face pair at a witness point that lies on several faces (an edge or a vertex). A gap: the faces whose
        outward normals face the other point. A touch or an overlap: anti-parallel faces, then faces across the lift
        axis (the leading faces the motion pushes into the obstacle). Ties: the nearest, then the lowest index."""
        if not cm or not co:
            return None
        L = sum(x * x for x in gap_vec) ** 0.5
        u = [x / L for x in gap_vec] if L > 1e-9 else None
        n = self.n

        def nrm(fr):
            pl = fr.plane
            return pl[0] if pl is not None else None

        def score(a, b):
            na, nb = nrm(a), nrm(b)
            if na is None or nb is None:
                return 0.0
            if u is not None:
                return _seat._dot(na, u) - _seat._dot(nb, u)
            return -_seat._dot(na, nb) + abs(_seat._dot(na, n)) + abs(_seat._dot(nb, n))
        best = max(((score(a[1], b[1]), -(a[0] + b[0]), -a[1].idx, -b[1].idx, a[1], b[1]) for a in cm for b in co),
                   key=lambda x: x[:4])
        return best[4].ref(), best[5].ref()

    def _ff_nominal(self, f, out6):
        ff = out6.get("first_failure") or {}
        return {"kind": ff.get("kind"), "piece": "nominal", "s_mm": ff.get("t_mm"), "interval_mm": ff.get("interval_mm"),
                "bracket_mm": ff.get("bracket_mm"), "configuration": self.box.cfg_json(self.box.nominal()),
                "s0_mm": 0.0, "t_mm": ff.get("t_mm"), "pair": ff.get("pair"), "faces": _p6_faces(ff.get("faces")),
                "distance_mm": ff.get("distance_mm"), "common_volume_mm3": ff.get("common_volume_mm3"),
                "witness": ff.get("witness"), "witness_id": ff.get("witness_id"),
                "message": (("the variation model was not evaluated, but " if not self.evaluated else "")
                            + f"the nominal configuration is in range and its phase-6 certificate FAILs: "
                            f"{ff.get('kind')} at t = {ff.get('t_mm')} mm (phase-6 witness {ff.get('witness_id')})")}

    def _claims(self):
        b, vd = self.box, self.vd
        eps = "; ".join(f"e_{k} in [{float(vd.pairs[k]['height_mm'][0]):g}, {float(vd.pairs[k]['height_mm'][1]):g}]"
                        for k in b.names)
        req = ", ".join(b.R) or "none"
        return [f"lift-off from the declared supports over the declared height-variation box (sigma in "
                f"[{float(vd.shared_mm[0]):g}, {float(vd.shared_mm[1]):g}] mm, {eps} mm; start {vd.start}): every "
                f"determined pose meets the seating requirement (required supports {req} within "
                f"{float(vd.seated_gap_mm):g} mm); contact only through the declared supports at t = 0; no penetration "
                f"for t in [0, {self.T:g}] mm; near-seat gap >= {self.g:g} mm for t < {self.zn:g} mm, >= {self.F:g} mm "
                f"to the base beyond and to every other present solid over the whole lift "
                f"({self.V['label']})"]

    # ---- the requirement result -----------------------------------------------------------------------
    def _combine(self, out6, items6, ctx6, witnesses):
        V = self.V
        res = out6
        nominal_reasons = list(out6.get("reasons") or [])
        res["variation"] = V
        res["nominal"] = {"in_range": self.in_range, "verdict": out6.get("verdict"), "reasons": nominal_reasons,
                          "first_failure": out6.get("first_failure"), "first_unproved": out6.get("first_unproved"),
                          "note": ("the phase-6 blocks describe the nominal configuration (sigma = e_j = 0), which is "
                                   "in the declared range" if self.in_range else
                                   "nominal configuration out of the declared range: the phase-6 blocks describe it "
                                   "for reference only; the verdict comes from the variation proof")}
        if not self.in_range:
            for k in ("seated", "separation", "near_seat", "clear_segment", "limiting"):
                if isinstance(res.get(k), dict):
                    res[k]["note"] = "nominal configuration out of the declared range"
            for e in res.get("others") or []:
                e["note"] = "nominal configuration out of the declared range"
        res["verdict"] = V["verdict"]
        res["reasons"] = list(V["reasons"])
        res["claims"] = list(V["claims"])
        res["not_claimed"] = list(dict.fromkeys(list(res.get("not_claimed") or []) + V["not_claimed"]))
        res["reverse"] = {"status": V["verdict"],
                          "claim": ("the same poses traversed downward onto the declared supports, for every "
                                    "configuration of the box: contact only at t = 0 through the establishing supports"
                                    if V["verdict"] == "PASS" else
                                    f"not certified: the reverse traversal has the same status ({V['verdict']})")}
        sm = res.get("summary") or {"headline": "", "lines": []}
        head = (f"{V['verdict']} (height variation, {V['label']})"
                + (f": {V['first_failure']['kind']} at {V['first_failure']['piece']}" if V["first_failure"] else
                   f": first unproved {V['first_unproved']['piece']} ({V['first_unproved']['code']})"
                   if V["first_unproved"] else ""))
        res["summary"] = {"headline": head, "lines": [head] + list(V["summary"]) +
                          [f"nominal (phase-6 certificate, {'in' if self.in_range else 'out of'} range): {ln}"
                           for ln in sm.get("lines") or []]}
        items = (list(items6) if self.in_range else []) + [self._item()]
        if not self.in_range:
            res["nominal"]["items"] = [{k: it.get(k) for k in ("key", "kind", "status", "margin_mm")} for it in items6]
        all_w = list(ctx6.witnesses or []) + witnesses
        res["witnesses"] = [w.get("id") for w in all_w]
        res["seconds"] = round(time.time() - self.t0, 2)
        return res, items, LiftOffContext(requirement_id=self.req.id, result=res, witnesses=all_w)

    def _item(self):
        V, lo6 = self.V, self.lo6
        parts = [solid_key(lo6.M[0]), solid_key(lo6.B[0])] if lo6.M and lo6.B else []
        ff = V["first_failure"]
        if ff and ff.get("pair") and len(ff["pair"]) == 2:
            parts = list(ff["pair"])
        margins, proved = [], []
        for e in self._piece_entries():
            for blk, floor in ((e.get("near_seat"), self.g), (e.get("clear"), self.F)) if "clear" in e else \
                    ((e, self.F),):
                if not isinstance(blk, dict):
                    continue
                c = blk.get("closest")
                if c and c.get("distance_mm") is not None:
                    margins.append((c["distance_mm"] - floor, c, floor))
                bd = blk.get("certified_lower_bound_mm")
                if bd is not None:
                    proved.append(bd - floor)
        lim = min(margins, key=lambda x: x[0]) if margins else None
        status = V["verdict"]
        if ff is not None:                      # the realized failure is the limiting value
            near = not str(ff.get("piece")).startswith("other:") and (ff.get("t_mm") or 0.0) < self.zn
            floor = self.g if near else self.F
            d = 0.0 if (ff.get("common_volume_mm3") or 0.0) > _seat.VOL_TOL else (ff.get("distance_mm") or 0.0)
            lim = (d - floor, {"distance_mm": _seat._r(d, 6)}, floor)
        return {"key": "lift_off:variation", "kind": "seat_variation",
                "label": f"seat {self.sd.id}: height variation over the declared box ({V['label']})",
                "parts": parts, "status": status, "value_mm": None if lim is None else lim[1]["distance_mm"],
                "requirement_mm": None if lim is None else lim[2],
                "margin_mm": None if lim is None else _seat._r(lim[0], 6),
                "margin_proved_mm": _seat._r(min(proved), 6) if status == "PASS" and proved else None,
                "margin_kind": "at_most" if status == "FAIL" else "evaluated",
                "where": ({"kind": ff["kind"], "piece": ff["piece"], "configuration": ff["configuration"],
                           "at_t_mm": ff.get("t_mm"), "xyz_mm": (ff.get("witness") or {}).get("base_xyz_mm")}
                          if ff else None),
                "correction": None, "stage": "variation"}


# =============================================================================================
# helpers
# =============================================================================================

def _res_of(sub, cand):
    smp = cand.get("_sample")
    if smp is None:
        return None
    for _, res in sub.searches:
        for v in res.violations:
            if v.get("first") is smp:
                return res
    return None


def _strip(blk):
    if not isinstance(blk, dict):
        return blk
    out = {k: v for k, v in blk.items() if not k.startswith("_") and k not in ("searches",)}
    if isinstance(out.get("closest"), dict):
        out["closest"] = _u_closest(out["closest"])
    out["coordinate"] = "u"
    return out


def _u_closest(c):
    if not isinstance(c, dict):
        return c
    c = {k: v for k, v in c.items() if not k.startswith("_")}
    if "t_mm" in c:
        c["u_mm"] = c.pop("t_mm")
    return c


def _p6_faces(fc):
    """A phase-6 face record ({"moving", "base" | "obstacle"}) in the variation format ({"moving", "obstacle"})."""
    if not isinstance(fc, dict):
        return None
    return {"moving": fc.get("moving"), "obstacle": fc.get("obstacle", fc.get("base"))}


def _pt3(p):
    return [float(x) for x in p] if p is not None else None


def _cfg_text(b, c):
    return f"sigma {_f(c[0]):g}" + "".join(f", e_{k} {_f(c[1][k]):g}" for k in b.names)


# =============================================================================================
# public helpers (procedure, report)
# =============================================================================================

def lowest_end_offset(vd, T):
    """s_lo + T: the lowest end pose of a lift-off with this variation (SPEC7 2.4 Transitions, P7-E1 Q5)."""
    names = list(vd.pairs)
    if vd.start != "seated" or not names:
        lo = Q(0)
    else:
        lo = _q(vd.shared_mm[0]) + max(_q(vd.pairs[k]["height_mm"][0]) for k in names)
    return float(lo + _q(T))


def escape_end(vd, T):
    """P7-E2 Q3, the accepted conservative rule: the escape test puts the moved solids at (min(s_lo, min_j g_min_j) + T)
    n against the whole nominal base and the other solids. The worst case over the box is the part at its lowest end
    s_lo + T against B_rest and the other solids, and at relative lift g_min_j + T against each column K_j (which moves
    with delta_j), so the smaller offset against the whole nominal base covers both. Returns (offset, record)."""
    names = list(vd.pairs)
    b = Box(vd, names)
    s_lo = b.s0_range()[0]
    gmin = {k: b.gap_range(k)[0] for k in names}
    off = min([s_lo] + list(gmin.values())) + _q(T)
    return float(off), {"end": "lowest", "rule": "conservative",
                        "rule_text": "the moved solids at (min(s_lo, min_j g_min_j) + T) n against the whole nominal "
                                     "base and the other solids (phase7/SPEC.md P7-E2 Q3)",
                        "s_lo_mm": _f(s_lo), "g_min_mm": {k: _f(v) for k, v in gmin.items()}, "to_mm": float(T),
                        "offset_mm": _f(off)}


def evaluated(res):
    """True when a lift-off result carries a variation proof that ran (the split verified)."""
    v = (res or {}).get("variation") if isinstance(res, dict) else None
    return isinstance(v, dict) and bool(v.get("evaluated"))


def claims_of(res):
    v = (res or {}).get("variation") or {}
    return list(v.get("claims") or [])


def not_claimed_of(res):
    v = (res or {}).get("variation") or {}
    return list(v.get("not_claimed") or [])


def summary_lines(res):
    """Text lines for result.variation (requirement summary, procedure summary)."""
    V = (res or {}).get("variation") or {}
    if not V:
        return []
    out = [f"variation ({V.get('label')}): start {V.get('start')}, shared {V.get('shared_mm')} mm, "
           f"{V.get('box_corners')} corner(s): {V.get('verdict')}"]
    st = V.get("seating") or {}
    if st:
        est = ", ".join(f"{p['name']} {'can' if p.get('can_establish') else 'cannot'} establish, gap "
                        f"{p['gap_range_mm'][0]:g}..{p['gap_range_mm'][1]:g} mm ({p['contact']})"
                        for p in st.get("pairs") or [])
        out.append(f"seating {st.get('status')} (required supports within {st.get('requirement_mm'):g} mm; s0 "
                   f"{st.get('s0_range_mm')} mm): {est}")
    P = V.get("proofs") or {}
    parts = [f"{e.get('piece')} {e.get('status')}" for e in P.get("supports") or []]
    if P.get("base_rest"):
        parts.append(f"base_rest {P['base_rest'].get('status')}")
    parts += [f"{e.get('piece')} {e.get('status')}" for e in P.get("others") or [] if e.get("status") != "PASS"
              or e.get("pruned_bound_mm") is None]
    if parts:
        out.append("proofs: " + ", ".join(parts))
    ff, fu = V.get("first_failure"), V.get("first_unproved")
    if ff:
        out.append(f"first failure: {ff.get('message')}")
    elif fu:
        out.append(f"first unproved: {fu.get('piece')} {fu.get('code')}"
                   + (f" over {fu.get('interval_mm')}" if fu.get("interval_mm") else "")
                   + (f" at configuration {fu['configuration']}" if fu.get("configuration") else ""))
    return out


def run(prj, req, scene, matches, progress, budget=None):
    """SPEC7 2: the lift-off of a seat with a variation table. Returns (result, items, LiftOffContext)."""
    return _Variation(prj, req, scene, matches, progress, budget).run()


__all__ = ["parse_variation", "semantic_variation", "run", "lowest_end_offset", "evaluated", "claims_of",
           "not_claimed_of", "summary_lines", "Box", "MODEL", "LABELS"]
