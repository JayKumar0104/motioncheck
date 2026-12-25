"""Shared phase-3 contracts (phase3/SPEC.md). Owned by the lead: lanes import these, never edit
them. If a lane needs a change, it asks the lead.

Who fills what:
  * project.py (lead): loads the project file, loads every input once, resolves aliases (through
    identity.py), runs each requirement on the existing engines, builds items (SPEC 3.5), then calls
    tolerance.analyze() and, with --baseline, compare.compare().
  * identity.py (identity lane): resolve_parts(), fingerprint(), make_lock(), read_lock(), write_lock().
  * tolerance.py (tolerance lane): analyze(ctx) -> the SPEC 4.5 "tolerance" block.
  * compare.py, project_report.py (comparison lane): compare(), render_project(), render_comparison().
"""
from __future__ import annotations

from dataclasses import dataclass, field


# ---- project file -------------------------------------------------------------------------

@dataclass
class PartDef:
    """One [parts] alias."""
    alias: str
    input: str                  # role name in [inputs]
    select: list                # selectors, resolved inside that input only
    many: bool = False          # False: must match exactly one occurrence or assembly node


@dataclass
class AliasMatch:
    """Result of resolving one alias (SPEC 2). Filled by identity.resolve_parts()."""
    alias: str
    input: str
    select: list
    many: bool
    status: str                 # matched | missing | ambiguous
    identity: str               # unchanged | moved | changed | match_changed | count_changed | not_pinned
                                # | unresolved (pinned, but missing or ambiguous now: SPEC erratum P3-E1)
    nodes: list = field(default_factory=list)       # [{"slot", "node_path", "selector", "path", "label", "solids"}]
    leaves: list = field(default_factory=list)      # step_loader.Leaf objects of every matched node
    fingerprint: dict | None = None                 # SPEC 2.2, current
    pinned: dict | None = None                      # SPEC 2.2, from the lock
    changes: dict | None = None                     # deltas against the pin (moved/changed)
    candidates: list = field(default_factory=list)  # [{"selector", "path", "reason", "bbox_mm"}]
    message: str | None = None
    next_step: str | None = None

    @property
    def usable(self):
        """Requirements using this alias may be evaluated (SPEC 2.1, 2.2)."""
        return self.status == "matched" and self.identity != "match_changed"

    def to_json(self):
        return {"alias": self.alias, "input": self.input, "select": list(self.select), "many": self.many,
                "status": self.status, "identity": self.identity, "nodes": self.nodes,
                "fingerprint": self.fingerprint, "pinned": self.pinned, "changes": self.changes,
                "candidates": self.candidates, "message": self.message, "next_step": self.next_step}


@dataclass
class ToleranceDef:
    """One [[tolerance]] as written (SPEC 4.1); lengths in mm."""
    id: str
    kind: str                   # placement | profile | position | diameter | rotation (phase 4)
    parts: list = field(default_factory=list)       # aliases (placement, profile)
    box: tuple | None = None    # placement: ((xlo, xhi), (ylo, yhi), (zlo, zhi))
    t: float | None = None      # profile: plus/minus
    zone_d: float | None = None  # position: zone diameter
    of: str | None = None       # position: board_holes | mounts; diameter: board_holes | screw
    diameter: tuple | None = None  # diameter: (lo, hi) change of diameter
    datum_point: tuple | None = None  # rotation (phase4/SPEC.md 2): a point on the axis, mm
    datum_axis: tuple | None = None   # rotation: unit axis direction (right-hand rule)
    angle_deg: tuple | None = None    # rotation: (lo, hi) degrees
    basis: str | None = None
    applies_to: list | None = None  # requirement ids; None = every requirement it can affect
    raw: dict = field(default_factory=dict)


@dataclass
class ResolvedTolerance:
    """A tolerance bound to the solids of the current scene."""
    defn: ToleranceDef
    leaf_ids: set = field(default_factory=set)      # id(Leaf) of every solid it moves or offsets
    paths: list = field(default_factory=list)       # "@slot:path" of those solids, for reporting

    @property
    def id(self):
        return self.defn.id

    @property
    def kind(self):
        return self.defn.kind


@dataclass
class ToleranceBudget:
    max_cells_per_pair: int = 48       # PairSearch runs (or static evaluations x 8) per pair
    max_seconds_per_requirement: float = 600.0
    refine_worst: int = 6              # extra evaluations spent sharpening the worst scenario


# ---- requirement contexts handed to tolerance.analyze() ----------------------------------------

@dataclass
class StaticPair:
    """One (a, b) pair of a static clearance requirement at nominal (SPEC 3.1)."""
    a: object                   # Leaf
    b: object                   # Leaf
    requirement: float
    status: str                 # PASS | FAIL | INCONCLUSIVE
    distance: float | None      # exact B-rep distance (0 if overlapping); None if pruned or failed
    p_a: tuple | None = None
    p_b: tuple | None = None
    overlap_mm3: float | None = None
    contained: bool = False
    pruned_bound: float | None = None   # box gap when pruned
    reasons: list = field(default_factory=list)


@dataclass
class MotionContext:
    """clearance (static), insertion and usb_mating requirements."""
    requirement_id: str
    kind: str                   # clearance | insertion | usb_mating
    asm: object                 # step_loader.Assembly (all inputs)
    band: float                 # delta
    tolerances: list            # [ResolvedTolerance] that apply to this requirement
    budget: ToleranceBudget
    nominal_items: list         # SPEC 3.5 item dicts, as the lead built them
    # motion requirements (insertion, usb_mating); None / [] for static clearance
    rule: object | None = None          # rules.Rule (engine rule built from the requirement)
    settings: object | None = None      # engine.Settings of the nominal run
    movers: list = field(default_factory=list)       # moving Leafs (static: set A)
    obstacles: list = field(default_factory=list)    # obstacle Leafs (static: set B)
    receptacle: list = field(default_factory=list)   # usb_mating: receptacle Leafs
    stops: list = field(default_factory=list)        # insertion: declared stop Leafs
    requirement_for: dict = field(default_factory=dict)  # id(Leaf) -> mm, overrides of T
    nominal_pairs: list = field(default_factory=list)    # engine PairResult (motion) or StaticPair (static)
    nominal_result: dict | None = None                   # engine result JSON (motion); None for static
    min_clearance: float = 0.0          # T


@dataclass
class HolesContext:
    """pcb_mounting requirements."""
    requirement_id: str
    asm: object
    rule: object                # holes.rules.Rule
    board: list                 # Leafs
    mounts: list                # Leafs
    nominal_result: dict        # holes result JSON (holes[] carry offset_vector_seat_xyz / _far_xyz)
    nominal_items: list
    tolerances: list
    band: float


# ---- keys (SPEC 3.5) ----------------------------------------------------------------------

def solid_key(leaf) -> str:
    return f"@{leaf.slot}:{leaf.path}"


def pair_key(a, b) -> str:
    """a, b: Leafs or solid keys."""
    ka = a if isinstance(a, str) else solid_key(a)
    kb = b if isinstance(b, str) else solid_key(b)
    return f"{ka} | {kb}"


def hole_key(name: str) -> str:
    return f"hole:{name}"


VERDICT_ORDER = {"PASS": 0, "INCONCLUSIVE": 1, "FAIL": 2}


def worst(*verdicts):
    vs = [v for v in verdicts if v]
    return max(vs, key=VERDICT_ORDER.get) if vs else None


# ---- phase 5 (phase5/SPEC.md): datums, envelopes, states, procedures --------------------------
# Owned by the lead. Parsed by procedure.parse_procedures() (procedure lane); every lane reads them.

PHASE5_REASON_CODES = (
    # SPEC 1.3: blocking reasons (prevent PASS); each also appears in record.gate.blocking
    "dependency_missing", "dependency_ambiguous", "dependency_match_changed", "dependency_count_changed",
    "dependency_partial", "tolerance_unbound", "binding_narrowed", "datum_unresolved", "proof_incomplete",
)
FIX_STATUSES = ("verified_fix", "reviewed_remap", "requirement_changed", "binding_changed", "nominal_only",
                "proof_incomplete", "same_geometry")      # SPEC 1.7, in the order the conditions are tested


@dataclass
class DatumDef:
    """[datums.NAME] (SPEC 2.2)."""
    id: str
    kind: str                       # axis | plane | point
    source: str                     # measured (part given) | declared (point_mm given)
    part: str | None = None         # alias the datum is measured on
    feature: str | None = None      # cylinder (axis) | plane (plane) ; point datums: declared only
    radius_mm: float | None = None  # cylinder radius to match, +-0.005
    near_mm: tuple | None = None    # the measured feature must pass within 0.5 mm of this point
    direction: tuple | None = None  # unit; axis direction (declared) or its required sign (measured)
    normal: tuple | None = None     # unit; plane outward normal
    point_mm: tuple | None = None   # declared point
    basis: str | None = None
    raw: dict = field(default_factory=dict)


@dataclass
class EnvelopeDef:
    """[envelopes.NAME] (SPEC 2.3): a modeled body, built by the checker, keyed @env:NAME."""
    id: str
    kind: str                       # cylinder
    diameter_mm: float
    length_mm: float
    basis: str | None = None
    raw: dict = field(default_factory=dict)


@dataclass
class StateDef:
    """[[state]] (SPEC 2.4)."""
    id: str
    present: object = None          # "*" | [aliases] | None (when `from` is given)
    from_state: str | None = None
    remove: list = field(default_factory=list)
    add: list = field(default_factory=list)
    after: list = field(default_factory=list)        # operation ids (same procedure, or PROC/OP)
    assumed: dict = field(default_factory=dict)      # alias -> reason
    checked_by: dict = field(default_factory=dict)   # alias -> operation id (phase 5); phase 6: alias -> [operation
                                                     # ids], a chain from the installed pose outward (SPEC6 1.2)
    cleared: dict = field(default_factory=dict)      # phase 6: alias -> "escape" | {"translation_mm": [x, y, z]}
    actions: list = field(default_factory=list)      # phase 6: assumed actions without geometry change (SPEC6 1.4)
    raw: dict = field(default_factory=dict)
    pose: dict = field(default_factory=dict)         # phase 10: alias -> {"hinge", "angle_deg"} (phase10/SPEC.md 6.1)


@dataclass
class OperationDef:
    """[[procedure.operation]] (SPEC 2.5)."""
    id: str
    procedure: str
    kind: str                       # tool_approach | move | clearance | lift_off (phase 6)
    state: str
    required: bool = True
    aliases: dict = field(default_factory=dict)      # role -> [aliases] | "*" (moving, obstacles, exclude, stop,
                                                     # parts, against); tool_approach: no `moving`, see `tool`
    tool: str | None = None         # envelope id (tool_approach)
    axis: str | None = None         # datum id (tool_approach; move with axis = ...)
    target: str | None = None       # datum id (tool_approach)
    seat: str | None = None         # phase 6: seat id (lift_off)
    guide: str | None = None        # phase 9: guide id (slide)
    hinge: str | None = None        # phase 10: hinge id (swing)
    values: dict = field(default_factory=dict)       # from_mm, to_mm, min_clearance_mm, band_mm, direction;
                                                     # phase 6: origin_mm (move); to_mm, near_seat_mm,
                                                     # near_seat_floor_mm, direction (lift_off)
    basis: str | None = None
    raw: dict = field(default_factory=dict)

    @property
    def key(self):
        return f"{self.procedure}/{self.id}"


@dataclass
class ProcedureDef:
    """[[procedure]] (SPEC 2.5)."""
    id: str
    basis: str | None = None
    operations: list = field(default_factory=list)   # [OperationDef], file order
    raw: dict = field(default_factory=dict)


# ---- phase 6 (phase6/SPEC.md): planar seats and lift-off ---------------------------------------
# Owned by the lead. Parsed by seat.parse_seats() (seat lane); procedure.py and project.py read them.

PHASE6_TRANSITION_CODES = (
    "transition_initial_pose_uncovered", "transition_gap", "transition_segment_failed",
    "transition_segment_unresolved", "transition_segment_state_mismatch", "transition_segment_obstacles_partial",
    "transition_destination_unreached",
)
PHASE6_SEAT_CODES = (
    "seat_face_missing", "seat_face_ambiguous", "seat_unsupported", "seat_not_seated", "seat_moved",
    "seat_penetration", "undeclared_contact", "below_near_seat_floor", "below_minimum", "interference",
    "coverage_gap", "near_threshold", "kernel_failure", "tolerance_unsupported",
)


@dataclass
class SeatPairDef:
    """[[seats.NAME.pair]] (SPEC6 2.2): one declared mating face pair, each face measured near a point."""
    name: str
    moving_near_mm: tuple
    base_near_mm: tuple
    raw: dict = field(default_factory=dict)
    level: str | None = None        # phase8/SPEC.md 1.1: the pair's level (only when the seat declares levels)


@dataclass
class SeatLevelDef:
    """[[seats.NAME.level]] (phase8/SPEC.md 1.1): one declared seat level."""
    name: str
    offset_mm: float                # declared elevation n.x of the level's moving seat faces at the CAD pose
    gap_mm: float = 0.0             # declared standoff (0: the level touches); the base faces lie gap_mm below
    basis: str | None = None
    raw: dict = field(default_factory=dict)


@dataclass
class SeatDef:
    """[seats.NAME] (SPEC6 2.2)."""
    id: str
    moving: str                     # alias (one part)
    base: str                       # alias (one part)
    normal: tuple                   # unit outward normal of the base seat faces = lift direction
    pairs: list = field(default_factory=list)        # [SeatPairDef]
    basis: str | None = None
    raw: dict = field(default_factory=dict)
    variation: object = None        # phase 7: VariationDef ([seats.NAME.variation]); None = the phase-6 lift-off
    levels: list | None = None      # phase 8: [SeatLevelDef] ([[seats.NAME.level]]); None = no levels declared


# ---- phase 7 (phase7/SPEC.md 2): lift-off height variation ------------------------------------------
# Parsed by seat_variation.parse_variation() (variation lane), called from seat.parse_seats().

@dataclass
class VariationDef:
    """[seats.NAME.variation] with the pairs' height_mm / contact (phase7/SPEC.md 2.1). Ranges are closed
    intervals (lo, hi) in mm, kept as the floats the file gave (seat_variation recovers the exact decimals)."""
    start: str                      # seated | installed
    shared_mm: tuple                # (lo, hi): sigma, common to every support, along n
    seated_gap_mm: float            # seating requirement: largest gap of a required support at the determined pose
    source: str                     # test_value | measured
    basis: str
    pairs: dict = field(default_factory=dict)        # pair name -> {"height_mm": (lo, hi), "contact": str}
    raw: dict = field(default_factory=dict)


@dataclass
class LiftOffContext:
    """What project._run_requirement keeps of a lift_off evaluation (no tolerance analysis in phase 6)."""
    requirement_id: str
    kind: str = "lift_off"
    tolerances: list = field(default_factory=list)
    result: dict | None = None
    witnesses: list = field(default_factory=list)


# ---- phase 9 (phase9/SPEC.md 1-2, P9-E1): guided sliding contact -----------------------------------
# Parsed by slide.parse_guides() / slide.parse_slide() (slide lane); only projects that declare [guides] or an
# operation of kind "slide" ever build these.

@dataclass
class GuidePairDef:
    """[[guides.NAME.pair]] (phase9/SPEC.md 1.1): one declared guide face pair, each face measured near a point."""
    name: str
    normal: tuple                   # unit outward normal of the BASE guide face (normalized declared value)
    moving_near_mm: tuple
    base_near_mm: tuple
    raw: dict = field(default_factory=dict)


@dataclass
class GuideDef:
    """[guides.NAME] (phase9/SPEC.md 1.1)."""
    id: str
    moving: str                     # part alias (many = false) or group
    base: str                       # part alias (many = false) or group
    pairs: list = field(default_factory=list)        # [GuidePairDef]
    basis: str | None = None
    raw: dict = field(default_factory=dict)


@dataclass
class SlideContext:
    """What project._run_requirement keeps of a slide evaluation (no tolerance analysis: tolerance_unsupported)."""
    requirement_id: str
    kind: str = "slide"
    tolerances: list = field(default_factory=list)
    result: dict | None = None
    witnesses: list = field(default_factory=list)


# ---- phase 10 (phase10/SPEC.md 1-2, 6, P10-E1): rotation about one fixed axis --------------------------
# Parsed by swing.parse_hinges() / swing.parse_swing() / procedure (state pose); only projects that declare [hinges]
# ever build these.

@dataclass
class HingeInterfaceDef:
    """[[hinges.NAME.interface]] (phase10/SPEC.md 1.1): one declared bearing (cylinder) or thrust (plane) face pair."""
    name: str
    kind: str                       # "cylinder" | "plane"
    moving_near_mm: tuple
    base_near_mm: tuple
    raw: dict = field(default_factory=dict)


@dataclass
class HingeDef:
    """[hinges.NAME] (phase10/SPEC.md 1.1)."""
    id: str
    moving: str                     # part alias (many = false) or group
    base: str                       # part alias (many = false) or group
    axis_direction: tuple           # normalized declared direction
    axis_point_mm: tuple            # declared point on (or within 0.5 mm of) the axis
    interfaces: list = field(default_factory=list)   # [HingeInterfaceDef]
    basis: str | None = None
    raw: dict = field(default_factory=dict)


@dataclass
class SwingContext:
    """What project._run_requirement keeps of a swing evaluation (no tolerance analysis: tolerance_unsupported)."""
    requirement_id: str
    kind: str = "swing"
    tolerances: list = field(default_factory=list)
    result: dict | None = None
    witnesses: list = field(default_factory=list)
