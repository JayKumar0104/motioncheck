"""Decision policy of the experimental core (Release.md enforcement item 4; C4).

For a floor F and band b (b >= 0.005 mm) and the numerical guard g (>= 0.001 mm, proposed operating restriction):
  PASS       only on a conservative lower bound L of the clearance over every required pair and station with
             L - u >= F + b + g   (u: validated numerical uncertainty of the kernel in the declared domain)
  FAIL       on an established violation: positive-volume interference, containment, or a measured distance d at a pose
             of the check that lies below F - b - g by more than its own uncertainty: d + u(d) < F - b - g
  UNDECIDED  otherwise (the protected band around the floor, any unproven interval, missing evidence, or any input
             outside the validated domain). A violation already measured is never replaced by UNDECIDED.
At F = 0.500, b = 0.005, g = 0.001, u = 1e-5: credit needs L >= 0.50601 (exactly 0.506 stays UNDECIDED); a
definite violation needs d < 0.494.
The guard does not change the design limit; it is a release-time margin for numerical consistency (C4). Outside the
declared domain the guard is not validated, so positive authority is withheld (UNDECIDED) while violations stand.

Phase 17 (contract M5, M9): every comparison that decides anything is made here, on exact decimals (`exact`, `add`, `sub`,
`Lines`, `is_below`, `is_at_least`), and every distance, bound, line, station and volume is printed by the functions at the
end of this module, which keep each stated relation true for the printed digits.
"""
from __future__ import annotations

import math
from decimal import (ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN, Context, Decimal, DivisionByZero, Inexact,
                     InvalidOperation, Overflow)

GUARD_MM = 0.001
# Validated numerical uncertainty of distances returned through the pinned kernel inside DOMAIN (C4 evidence:
# release/C4_VALIDATION.json records the observed maximum error; u is set an order of magnitude above it).
UNCERTAINTY_MM = 1e-5
# Phase 15 (W3 F1): the vendored checker records any distance at or below its contact tolerance as 0.0 (contact).
# A recorded 0.0 therefore means "at most CONTACT_RESOLUTION_MM", not "exactly 0": it establishes a violation only when
# that resolution is itself below the FAIL line.
CONTACT_RESOLUTION_MM = 1e-4
# Phase 15 (W3 F2): the checker rounds a move's bounding-box pruning bound to 4 decimals, which can raise it by up to
# half a step; the core lowers it by that much before using it as a lower bound.
MOVE_PRUNE_ROUNDING_MM = 5e-5
# Phase 15 (review rc1 C1): the checker serializes distances and certified bounds rounded to 6 decimals. A rounded value
# is used only with directed rounding: a bound is lowered by half a step, a measurement must be below the FAIL line even
# when raised by half a step. Static pairs are measured unrounded by the core itself (engine.exact_static).
ROUNDING_HALF_STEP_MM = 5e-7
# Phase 15 (review rc1 C2): any common volume above numerical zero is positive-volume interference (FAIL). No other
# minimum detectable volume narrows the rule.
INTERFERENCE_MIN_MM3 = 1e-9
# Phase 16 (C3): resolution of the pinned kernel, MEASURED on the calls the core uses (BRepExtrema distance,
# BRepAlgoAPI_Common volume) for solids read through the STEP loader: face, edge, vertex and curved contacts; face areas
# 1e-4..1e4 mm2; coordinates up to +/-1998 mm; axis-aligned and rotated about one, two and three axes (6630
# measurements, docs/DATA_MODEL.md "Resolution"). Observed: true gaps up to 1e-7 can read as 0 (or as noise up to
# 9e-10); readings of true gaps in (1e-7, 2e-7] err by up to 4.2e-8; no true gap above 2e-7 ever read at or below
# 2e-7; away from zero |error| <= 7.6e-10; the common volume is exactly 0 for every penetration <= 4.87e-7 and
# positive for every penetration >= 5e-7, with no positive volume at a touch. The constants keep a margin:
DIST_RES_MM = 2e-7          # a kernel distance at or below this is "within resolution of contact" (never a proven touch)
DIST_NEAR_MM = 1e-6         # readings below this carry the near-zero uncertainty
DIST_NEAR_UNC_MM = 2e-7     # |kernel - true| for readings below DIST_NEAR_MM
DIST_UNC_MM = 1e-8          # |kernel - true| for readings at or above DIST_NEAR_MM inside the domain (observed 7.6e-10)
PEN_RES_MM = 1e-6           # descriptive: slab and two-axis corner overlaps at least 5e-7 deep always read a positive
                            # volume (measured); never used to state a depth bound for a zero or small volume
ENTRY_RES_MM = 1e-5         # the widest bracket reported as an established first entry (wider: an unresolved stretch)
CONTACT_OUT_MM = DIST_RES_MM + DIST_NEAR_UNC_MM   # a true distance above this cannot read within the contact resolution


# ---------------------------------------------------------------- exact values (Phase 17, contract M5)
EXACT_DIGITS = 1000      # decimal digits of the decision arithmetic: every accepted number is the shortest representation of
                         # a double (at most 17 significant digits, exponent within about +/-330), so sums of a few of
                         # them need fewer than 700 digits. An inexact sum raises; the caller's context is never used.
_EXACT = Context(prec=EXACT_DIGITS, rounding=ROUND_HALF_EVEN, Emin=-999999, Emax=999999, capitals=1, clamp=0,
                 traps=[Inexact, InvalidOperation, DivisionByZero, Overflow])
_SHOW = Context(prec=4 * EXACT_DIGITS, rounding=ROUND_HALF_EVEN, Emin=-999999, Emax=999999, capitals=1, clamp=0, traps=[])


def exact(x):
    """A number as the exact decimal of its shortest representation: the value as written or as measured (a Decimal is
    returned unchanged). A value that is not finite has no place in a decision: ValueError."""
    if isinstance(x, Decimal):
        if not x.is_finite():
            raise ValueError("not a finite number")
        return x
    x = float(x)
    if not math.isfinite(x):
        raise ValueError("not a finite number")
    return Decimal(repr(x))


_d = exact               # the name used up to Phase 16


def add(*xs):
    """The exact sum."""
    t = Decimal(0)
    for x in xs:
        t = _EXACT.add(t, exact(x))
    return t


def sub(a, b):
    """The exact difference a - b."""
    return _EXACT.subtract(exact(a), exact(b))


def down(x):
    """The largest double not above the exact decimal x, neither as a binary value nor as it is written: for a station,
    whose pose is the binary value."""
    f = float(x)
    while Decimal.from_float(f) > x or exact(f) > x:
        f = math.nextafter(f, -math.inf)
    return f


def up(x):
    """The smallest double not below the exact decimal x, neither as a binary value nor as it is written."""
    f = float(x)
    while Decimal.from_float(f) < x or exact(f) < x:
        f = math.nextafter(f, math.inf)
    return f


def written_down(x):
    """A lower bound for a record: the largest double whose decimal, as it is written and read back, is not above x."""
    f = float(x)
    while exact(f) > x:
        f = math.nextafter(f, -math.inf)
    return f


def dist_unc(d):
    """Uncertainty of a kernel distance reading d (mm). It is not monotone: 2e-7 below 1e-6, 1e-8 from there on."""
    return DIST_NEAR_UNC_MM if d < DIST_NEAR_MM else DIST_UNC_MM


def true_at_most(d, source="core"):
    """Exact: the true distance is at most this. `source` "core": an unrounded kernel reading. "checker": the vendored
    checker's 6-decimal record, raised by half a step as well; its 0 means "at most the contact resolution"."""
    if source == "core":
        return add(d, dist_unc(d))
    if d <= 0:
        return add(CONTACT_RESOLUTION_MM, DIST_UNC_MM)
    return add(d, ROUNDING_HALF_STEP_MM, dist_unc(d))


def true_at_least(d):
    """Exact: the true distance is at least this, from a kernel reading; 0 for a reading within the contact resolution (no
    separation proven)."""
    return Decimal(0) if d <= DIST_RES_MM else sub(d, dist_unc(d))


def is_below(d, line, source="core"):
    """The strict comparison of the rule: the reading is below the line by more than its uncertainty."""
    return true_at_most(d, source) < line


def is_at_least(d, line):
    """The reading certifies a true distance at or above the line."""
    return true_at_least(d) >= line


def dist_upper(d):
    """true_at_most as a double, rounded up (for records and displays; decisions compare the exact value)."""
    return up(true_at_most(d))


def dist_lower(d):
    """true_at_least as a double, rounded down."""
    return down(true_at_least(d))


class Lines:
    """The exact decision lines of one requirement: fail = F - b - g, clear = F + b + g, need = clear + u. Nothing else
    computes a line, and no binary copy of one decides anything."""

    def __init__(self, floor, band, guard=GUARD_MM, u=UNCERTAINTY_MM):
        self.floor, self.band, self.guard, self.u = exact(floor), exact(band), exact(guard), exact(u)
        self.fail = sub(sub(self.floor, self.band), self.guard)
        self.clear = add(self.floor, self.band, self.guard)
        self.need = add(self.clear, self.u)

    def violated(self, d, source="core"):
        return is_below(d, self.fail, source)

    def cleared(self, bound):
        """PASS: the conservative bound less u reaches floor + band + guard."""
        return sub(bound, self.u) >= self.clear

    def place(self, d, source="core"):
        """Where a lowest measured distance lies; the reason codes and the action both follow from this word."""
        x = exact(d)
        if self.violated(d, source):
            return "below"
        if source != "core" and d <= 0:
            return "below_contact_resolution"          # recorded contact, a FAIL line inside the checker's resolution
        if source == "core" and d <= DIST_RES_MM and self.fail > 0:
            return "contact_within_resolution"
        if x < self.fail:
            return "within_distance_uncertainty"
        return "measured_inside_band" if x < self.need else "clear"


def sweep_band(band):
    """Phase 15 (W3 F3/F5): the band handed to the checker's sweep for a move. The checker refines every interval until
    its certified bound reaches floor + band, and brackets a violation below floor - band. Handing it
    band + guard + u (+1 nm against rounding) makes the refinement target the core's PASS line and the first-event level
    the core's FAIL line minus u, so a clear stroke is proven instead of left undecided, and a first event is a pose
    definitely below the FAIL line. A search target only: it decides nothing."""
    return round(band + GUARD_MM + UNCERTAINTY_MM + 1e-9, 12)


def resolution():
    return {"distance_resolution_mm": DIST_RES_MM, "distance_uncertainty_near_zero_mm": DIST_NEAR_UNC_MM,
            "near_zero_below_mm": DIST_NEAR_MM, "distance_uncertainty_mm": DIST_UNC_MM,
            "penetration_resolution_mm": PEN_RES_MM, "volume_cutoff_mm3": INTERFERENCE_MIN_MM3,
            "contact_out_mm": CONTACT_OUT_MM,
            "entry_resolution_mm": ENTRY_RES_MM,
            "meaning": "a kernel distance at or below the distance resolution is contact within resolution: the "
                       "solids touch, overlap (a distance of 0 bounds no overlap depth) or are apart by at most "
                       f"{DIST_RES_MM + DIST_NEAR_UNC_MM:g} mm; never a proven touch or overlap. A zero kernel common "
                       "volume means no common volume resolved, never no overlap; a positive volume at or below the "
                       "cutoff is measured, disclosed and not counted by the rule; neither bounds the depth of an "
                       "overlap. A FAIL on a distance needs the reading plus its uncertainty below the FAIL line"}
DOMAIN = {
    "max_abs_coordinate_mm": 2000.0,      # every solid's bounding box inside +/-2000 mm of the STEP origin
    "min_feature_mm": 0.01,               # thinnest solid (min of box extent and 2V/A, rotation-invariant)
    "swept_poses": True,                  # moving solids are checked at both stroke ends (every pose lies between)
    "max_stroke_mm": 500.0,
    "max_floor_mm": 50.0,
    "units": "mm",
}


# ---------------------------------------------------------------- text (Phase 17, contract M9): derived, never read back
def plain(x, places=6):
    """An exact decimal printed exactly, in positional notation, with at least `places` decimals (0.494 -> 0.494000,
    0.4000001 -> 0.4000001). No context rounds it."""
    t = format(exact(x), "f")
    if t.startswith("-") and exact(x) == 0:
        t = t[1:]
    whole, _, frac = t.partition(".")
    return f"{whole}.{frac.rstrip('0').ljust(places, '0')}" if places or frac.rstrip("0") else whole


_dt = plain              # the name used up to Phase 16


def near(x, places, against=(), rounding=ROUND_HALF_EVEN):
    """x with `places` decimals, or as many more as it takes for the printed value to stand to every line in `against` as x
    itself does: below it, or at or above it (the two relations the rule uses)."""
    x = exact(x)
    full = max(places, -x.as_tuple().exponent)
    for p in range(places, full + 1):
        q = x.quantize(Decimal((0, (1,), -p)), rounding=rounding, context=_SHOW)
        if all((q < v) == (x < v) for v in against):
            break
    else:                                            # never reached: at p = full, q == x
        q = x
    t = format(q, "f")
    return t[1:] if t.startswith("-") and q == 0 else t


def up_text(x, places):
    """An exact decimal rounded UP to `places` decimals: a target that is always sufficient."""
    return format(exact(x).quantize(Decimal((0, (1,), -places)), rounding=ROUND_CEILING, context=_SHOW), "f")


def _places(u):
    """decimal places that carry the uncertainty u (1e-8 -> 8, 2e-7 -> 7)."""
    return max(0, int(math.ceil(-math.log10(u) - 1e-9)))


def reading_lines(d, lines=None):
    """The values a printed reading is compared with in the texts: the FAIL line, the FAIL line less the uncertainty and
    the PASS line."""
    if lines is None:
        return ()
    return (lines.fail, sub(lines.fail, dist_unc(d)), lines.need)


def meas_text(d, lines=None):
    """A kernel distance with no digits beyond its uncertainty (C3: no artificial precision): six decimals when they are
    exact, otherwise down to the uncertainty's decimal (1e-8: eight). With `lines` (Lines) it gets the further digits it
    needs to lie on the same side of them as the reading. A reading within the contact resolution is never printed as a
    proven touch."""
    if d <= DIST_RES_MM:
        return (f"within contact resolution (kernel distance {d:.1e} mm <= {DIST_RES_MM:g} mm: the solids touch, "
                f"overlap by an amount a distance cannot show, or are apart by at most "
                f"{DIST_RES_MM + DIST_NEAR_UNC_MM:g} mm; not a proven touch)")
    x = exact(d)
    six = x.quantize(Decimal("0.000001"), context=_SHOW)
    return near(x, 6 if six == x else max(6, _places(dist_unc(d))), reading_lines(d, lines)) + " mm"


def unc_text(d):
    return "kernel reading" if d is None else f"+/- {dist_unc(d):g} mm"


def bound_text(lb, lines=None):
    """A lower bound printed without false digits: six decimals when exact, else rounded DOWN at 1e-8 (a printed bound is
    never above the bound), with further digits where the printed value would change sides of the PASS line."""
    x = exact(lb)
    six = x.quantize(Decimal("0.000001"), context=_SHOW)
    return near(x, 6 if six == x else 8, () if lines is None else (lines.need,), ROUND_FLOOR)


def st_text(s):
    """A station the core measured, exactly as recorded (all digits of its shortest representation, never an exponent): a
    station is an input the probe chose, so its digits are not a physical claim; brackets and ranges are printed with
    lo_text / hi_text instead (Phase 16 rc2, review rc1 C3)."""
    return "n/a" if s is None else plain(s, 1)


def _dec7(x, rounding, end, beyond):
    q = exact(x).quantize(Decimal("0.0000001"), rounding=rounding, context=_SHOW)
    if end is not None and beyond(q, exact(end)):
        q = exact(end)                              # never beyond the stroke's own end, which is printed exactly
    return plain(q, 1)


def lo_text(x, stroke=None):
    """A lower end rounded DOWN to 1e-7 mm (a printed bracket never excludes what the recorded one contains), but never
    before the start of the stroke [s0, s1] it belongs to."""
    return "n/a" if x is None else _dec7(x, ROUND_FLOOR, stroke and stroke[0], lambda q, e: q < e <= exact(x))


def hi_text(x, stroke=None):
    """An upper end rounded UP to 1e-7 mm, but never past the end of the stroke."""
    return "n/a" if x is None else _dec7(x, ROUND_CEILING, stroke and stroke[1], lambda q, e: q > e >= exact(x))


def range_text(a, b, stroke=None):
    """A station range rounded outward: 'lo..hi'."""
    return f"{st_text(a)}..{st_text(b)}" if a == b else f"{lo_text(a, stroke)}..{hi_text(b, stroke)}"


def bracket_text(br, stroke=None):
    """A bracket rounded outward to 1e-7 mm: '[lo, hi]' contains the recorded bracket and stays inside the stroke. A bracket
    of one station prints that station."""
    br = list(br or [])
    if len(br) != 2:
        return "[]"
    if br[0] == br[1]:
        return f"[{st_text(br[0])}, {st_text(br[1])}]"
    return f"[{lo_text(br[0], stroke)}, {hi_text(br[1], stroke)}]"


def vol_text(v, lower=False):
    """A common volume with three significant digits, more where needed so that the printed value lies on the same
    side of the volume cutoff as the value itself (strictly: a witness of 1.00091e-9 never prints as 1e-09, and
    9.99999e-10 never prints as 1e-09 either); a lower
    bound is rounded DOWN (a printed bound is never above the bound). Phase 16 rc3 (review rc2 C4)."""
    x = exact(v)
    if x == 0:
        return "0 mm3"
    cut = exact(INTERFERENCE_MIN_MM3)
    for sig in range(3, 18):
        e = x.adjusted() - sig + 1
        q = x.quantize(Decimal((0, (1,), e)), rounding=ROUND_FLOOR if lower else ROUND_HALF_EVEN, context=_SHOW)
        if (q > cut) - (q < cut) == (x > cut) - (x < cut):
            break
    return f"{float(q):.{sig}g} mm3"


def vol_relation(v):
    """The strict relation of a volume to the rule's cutoff, in words."""
    return (f"above the {INTERFERENCE_MIN_MM3:g} mm3 cutoff" if v > INTERFERENCE_MIN_MM3 else
            f"not above the {INTERFERENCE_MIN_MM3:g} mm3 cutoff: disclosed, not counted as interference")


# where a common volume comes from (structured field `volume_source`; the text never decides anything)
VOLUME_SOURCES = {"kernel": "kernel common volume",
                  "translated_copy": "proven lower bound from a copy translated by 1e-5 mm (the kernel's own Boolean reads "
                                     "0 at this pose)",
                  "checker": "the checker's record (6 decimals)"}


def volume_text(v, source="kernel"):
    """A common volume that names its source: the kernel's reading, a proven lower bound, or the checker's record."""
    if source == "translated_copy":
        return (f"common volume at least {vol_text(v, lower=True)} (proven from a translated copy; the kernel's Boolean "
                "reads 0 at this pose)")
    if source == "checker":
        return f"checker-recorded common volume {vol_text(v)} (rounded to 6 decimals)"
    return f"kernel common volume {vol_text(v)}"


def _mm(x, places=6):
    """`places` decimals when that is exact; otherwise the shortest decimal that reads back as the same number
    (recheck N07, review rc1 C6: a threshold and a measurement that differ are never printed equal)."""
    return plain(x, places)


def dist_text(measured, *, exact=True, lines=None):
    """A measured distance as text: a value recorded at or below the checker's contact tolerance is contact; a core
    (kernel) reading is printed with its uncertainty, and a reading within the contact resolution is never a proven
    touch (Phase 16 C3). `exact`: a core reading; False: the checker's 6-decimal record."""
    if measured is None:
        return "none"
    if exact:
        return meas_text(measured, lines)
    if measured <= 0.0:
        return f"contact (at most {_mm(CONTACT_RESOLUTION_MM)} mm)"
    return f"{_mm(measured)} mm"


def decide(*, floor, band, lower_bound=None, measured=None, interference=False, containment=False,
           in_domain=True, complete=True, guard=GUARD_MM, u=UNCERTAINTY_MM, measured_exact=True,
           interference_text=None, extra_reasons=(), evidence=None, blocked=()):
    """The decision rule: (decision, reasons). `lower_bound`: conservative bound over the whole required scope, or None.
    `measured`: the lowest measured distance at a pose of the check, or None. `measured_exact`: False when it is the
    checker's 6-decimal record (then it establishes a violation only when it is below the FAIL line even raised by half
    a step, and a recorded 0 means contact, at most the contact resolution).
    `evidence` (Phase 17 M6): {"distance_mm", "source", "pair"} of the reading the check's distance-threshold event rests
    on. The uncertainty is not monotone, so the lowest reading may decide nothing while another one does; without
    `evidence` the lowest reading is the only one. FAIL on a distance exactly when that reading is below the FAIL line
    beyond its uncertainty. `blocked` (M1, M4): reasons that forbid any decision (evidence that contradicts itself)."""
    if blocked:
        return "UNDECIDED", list(blocked) + [r for r in extra_reasons]
    if interference:
        return "FAIL", [{"code": "interference", "message": interference_text or
                         "positive-volume interference measured (a violation of any positive floor)"}]
    if containment:
        return "FAIL", [{"code": "containment", "message": "one solid lies inside the other"}]
    ln = Lines(floor, band, guard, u)
    source = "core" if measured_exact else "checker"
    if evidence is None and measured is not None:
        evidence = {"distance_mm": measured, "source": source, "pair": None}
    if evidence is not None and ln.violated(evidence["distance_mm"], evidence["source"]):
        e, core = evidence["distance_mm"], evidence["source"] == "core"
        who = f"{evidence['pair']}: " if evidence.get("pair") else ""
        return "FAIL", [{"code": "below_floor", "message": f"{who}{dist_text(e, exact=core, lines=ln)} measured "
                                                           f"against a {_mm(floor, 3)} mm minimum (a definite violation "
                                                           f"is below {plain(ln.fail)} mm: floor - band {_mm(band, 3)} - "
                                                           f"guard {guard}; the reading plus its uncertainty"
                                                           f"{'' if core else ' and rounding'} is below it)"}]
    reasons = []
    where = ln.place(measured, source) if measured is not None else None
    if where == "below_contact_resolution":
        reasons.append({"code": where, "message": f"distance recorded as contact (at most {_mm(CONTACT_RESOLUTION_MM)} mm, "
                                                  f"the checker's contact resolution), but the FAIL line {plain(ln.fail)} "
                                                  "mm is not above that resolution: no definite violation and no positive "
                                                  "claim"})
        return "UNDECIDED", reasons + list(extra_reasons)
    if where == "contact_within_resolution":
        reasons.append({"code": where, "message": f"{meas_text(measured)}; the FAIL line {plain(ln.fail)} mm lies within "
                                                  "that resolution: no definite violation, and no positive claim"})
    elif where == "within_distance_uncertainty":
        margin, unc = (("no more than its uncertainty", unc_text(measured)) if measured_exact else
                       ("no more than the record's rounding and uncertainty", "checker record, 6 decimals"))
        reasons.append({"code": where,
                        "message": f"measured {dist_text(measured, exact=measured_exact, lines=ln)} ({unc}) is below the "
                                   f"FAIL line {plain(ln.fail)} mm by {margin}: not a definite violation (the comparison is "
                                   "strict and decided only beyond the kernel's measured distance uncertainty)"})
    if measured is not None and ln.fail <= exact(measured) < ln.need:
        reasons.append({"code": "measured_inside_band",
                        "message": f"lowest measured {dist_text(measured, exact=measured_exact, lines=ln)} lies inside the "
                                   f"protected band [{plain(ln.fail)}, {plain(ln.need)}) mm: neither a definite violation "
                                   "nor enough for a PASS"})
    if not complete:
        reasons.append({"code": "incomplete", "message": "the evidence does not prove every required pair and "
                                                         "station clear: no positive claim"})
    if not in_domain:
        reasons.append({"code": "outside_validated_domain",
                        "message": "the geometry lies outside the declared numerical domain: positive authority "
                                   "withheld"})
    if lower_bound is None:
        reasons.append({"code": "no_lower_bound", "message": "no conservative lower bound: no positive claim"})
    elif not ln.cleared(lower_bound):
        reasons.append({"code": "inside_protected_band",
                        "message": f"lower bound {bound_text(lower_bound, ln)} mm is below the {plain(ln.need)} mm a PASS "
                                   f"needs (floor {_mm(floor, 3)} + band {_mm(band, 3)} + guard {guard} + uncertainty {u}): "
                                   "undecided, not a violation"})
    reasons += [r for r in extra_reasons if r.get("code") not in {x.get("code") for x in reasons}]
    if reasons:
        return "UNDECIDED", reasons
    return "PASS", [{"code": "cleared", "message": f"lower bound {bound_text(lower_bound, ln)} mm >= {plain(ln.need)} mm "
                                                   f"(floor {_mm(floor, 3)} + band {_mm(band, 3)} + guard {guard} + "
                                                   f"uncertainty {u})"}]


def overall(decisions):
    """Project roll-up: any FAIL is FAIL (a refusal or undecided check never hides it); else any UNDECIDED; else
    PASS. An empty set is UNDECIDED."""
    ds = list(decisions)
    if not ds:
        return "UNDECIDED"
    if "FAIL" in ds:
        return "FAIL"
    if all(d == "PASS" for d in ds):
        return "PASS"
    return "UNDECIDED"


def describe():
    return {"guard_mm": GUARD_MM, "uncertainty_mm": UNCERTAINTY_MM, "domain": dict(DOMAIN),
            "min_band_mm": 0.005, "resolution": resolution(),
            "rule": "PASS iff lower_bound - u >= floor + band + guard over every required pair and station; FAIL iff "
                    "interference, containment, or some measured distance plus its uncertainty < floor - band - guard "
                    "at a pose of the check; else UNDECIDED. Outside the domain: no PASS; violations stand.",
            "comparison": "exact decimals of the shortest representations of every reading, uncertainty and line (no "
                          "rounded copy of a line decides anything)"}
