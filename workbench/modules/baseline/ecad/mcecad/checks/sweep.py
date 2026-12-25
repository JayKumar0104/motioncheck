"""Certified straight-line sweeps (installation, extraction, plug insertion).

A unit-speed translation changes the distance between two rigid bodies by at most 1 mm per mm of travel, so two exact
distances f(a), f(b) bound every pose between them: f >= (f(a) + f(b) - (b - a)) / 2. Intervals are refined until that
bound proves the requirement, an evaluated pose violates it (a witness), or the budget runs out (unresolved). Bounding
boxes swept over an interval give a cheaper lower bound that settles distant pairs without any evaluation.
Sampling never certifies by itself: every certified interval is covered by the bound.

Between curved parts the kernel's distances are no proof (mcecad.proof). They serve as a first look there: the whole stroke of such a pair is
then asked once more, in one question, and only that answer certifies it or shows a violation.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import numpy as np

from .. import occ, proof


@dataclass
class PairResult:
    moving: str
    obstacle: str
    evidence: str
    certified: bool = False
    witness: dict | None = None          # first violating pose: {"s", "distance", "p1", "p2"}
    unresolved: list = field(default_factory=list)
    min_seen: float = math.inf           # the smallest evaluated distance: the least distance of the stroke is this or smaller
    min_at: float | None = None
    evaluations: int = 0
    box_bound: float | None = None       # lower bound from swept bounding boxes when no evaluation was needed
    lower: float | None = None           # no pose of the stroke is closer than this; None: a part of it was not settled
    why: str = ""                        # why nothing is proven of the stroke, where the parts are curved


@dataclass
class SweepResult:
    pairs: list = field(default_factory=list)
    seconds: float = 0.0
    evaluations: int = 0
    exhausted: bool = False


def _swept_box(bb, d, a, b):
    b1 = occ.box_translate(bb, tuple(a * x for x in d))
    b2 = occ.box_translate(bb, tuple(b * x for x in d))
    return occ.box_union([b1, b2])


def _held_against_a_proof(pr, shape, obstacle, d, s0, s1, req, band):
    """What the search above says of a pair stands when both are flat and none lies in the other. Of a curved pair the proof decides."""
    if pr.witness is not None:
        at = occ.distance(occ.moved(shape, occ.mat_translate(tuple(pr.witness["s"] * d))), obstacle)
        if at.real and at.value < req - band:
            pr.witness.update(distance=at.value, p1=at.p1, p2=at.p2)
            return
        pr.witness = None                                              # a contact that the kernel saw where there is none
    lower, closer, pr.why = proof.stroke(shape, obstacle, tuple(d), s0, s1, req + band)
    if lower == math.inf:                                              # flat, and none inside the other
        return
    if closer is not None and closer["distance"] < req - band:
        pr.witness, pr.certified, pr.lower = closer, False, None
    elif lower is not None and lower >= req + band:
        pr.certified, pr.lower, pr.unresolved = True, lower, []
    else:
        pr.certified, pr.lower, pr.unresolved = False, lower, pr.unresolved or [(s0, s1)]
        pr.why = pr.why or f"two points {closer['distance']:.4f} mm apart, within the band"


def sweep(moving, obstacles, direction, s0, s1, req, band=0.005, resolution=0.002, pair_budget=300,
          time_budget=600.0) -> SweepResult:
    """moving: [(label, shape, evidence)]; obstacles: [StepSolid]; the moving shapes translate by s*direction for s
    in [s0, s1]. Returns per-pair certification, first violation witness, or unresolved intervals."""
    t0 = time.time()
    d = np.array(direction, float)
    d /= np.linalg.norm(d)
    out = SweepResult()
    for label, shape, ev in moving:
        bb = occ.bbox(shape)
        for ob in obstacles:
            pr = PairResult(label, ob.path, ev)
            bdist = occ.box_distance(_swept_box(bb, d, s0, s1), ob.bbox)
            if bdist >= req + band:
                pr.certified = True
                pr.box_bound = pr.lower = bdist
                out.pairs.append(pr)
                continue
            cache = {}
            # crop the obstacle to the swept region plus a margin m: min(d_cropped, m) is a 1-Lipschitz lower bound of
            # the true distance and equals it whenever it is below m (points outside the crop are at least m away)
            margin = req + band + 1.0
            region = _swept_box(bb, d, s0, s1)
            region = (region[0] - margin, region[1] - margin, region[2] - margin, region[3] + margin,
                      region[4] + margin, region[5] + margin)
            target = occ.crop(ob.shape, region)

            class _Far:
                def __init__(self, v):
                    self.value, self.p1, self.p2 = v, None, None

            def f(s):
                if s not in cache:
                    if target is None:
                        r = _Far(margin)
                    else:
                        sh = occ.moved(shape, occ.mat_translate(tuple(s * d)))
                        r = occ.distance(sh, target, prove=False)
                        if r.value > margin:
                            r = _Far(margin)
                    cache[s] = r
                    pr.evaluations += 1
                    if r.value < pr.min_seen:
                        pr.min_seen, pr.min_at = r.value, s
                return cache[s]
            # intervals are explored left first (the stack pops the left half first), so the first violating pose
            # found at an interval's left end is the earliest one: everything before it is already settled
            stack, lower = [(s0, s1)], math.inf
            while stack:
                if time.time() - t0 > time_budget:
                    out.exhausted = True
                    pr.unresolved += [(lo, hi) for lo, hi in stack]
                    break
                a, b = stack.pop()
                apart = occ.box_distance(_swept_box(bb, d, a, b), ob.bbox)
                if apart >= req + band:
                    lower = min(lower, apart)
                    continue
                fa = f(a)
                if fa.value < req - band:
                    pr.witness = {"s": a, "distance": fa.value, "p1": fa.p1, "p2": fa.p2}
                    break
                fb = f(b)
                if fb.value < req - band:
                    if b - a <= resolution:
                        pr.witness = {"s": b, "distance": fb.value, "p1": fb.p1, "p2": fb.p2}
                        break
                    mid = (a + b) / 2
                    stack.append((mid, b))
                    stack.append((a, mid))
                    continue
                lb = (fa.value + fb.value - (b - a)) / 2
                if lb >= req + band:
                    lower = min(lower, lb)
                    continue
                if b - a <= resolution or pr.evaluations >= pair_budget:
                    lower = min(lower, max(lb, 0.0))
                    pr.unresolved.append((a, b))
                    continue
                mid = (a + b) / 2
                stack.append((mid, b))
                stack.append((a, mid))
            pr.certified = pr.witness is None and not pr.unresolved
            pr.lower = None if stack or pr.witness is not None else lower
            _held_against_a_proof(pr, shape, ob.shape, d, s0, s1, req, band)
            out.evaluations += pr.evaluations
            out.pairs.append(pr)
    out.seconds = round(time.time() - t0, 3)
    return out
