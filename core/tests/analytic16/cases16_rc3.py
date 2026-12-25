"""Phase 16 rc3 addendum (after review rc2 findings C2, C3, C4 and the plain-replay boundary). Pure
geometry; same conventions as cases16.py. Unit cubes a = [0,1]^3 unless stated.

C2 (a volume below the cutoff bounds no depth): small / large / glide (corner overlaps 0.0009^3 = 7.29e-10 and
0.0011^3 = 1.331e-9 mm3), small rotated.
C3 (contact-resolution events at the end of the stroke): end0..end5 (b at x = 2 + g, a moved +X by 1: final gap g),
pull0..pull5 (b at x = 1 + g, a moved -X by 1: initial gap g), end1 rotated.
C4 (witness source, strict cutoff display, action formatting): pull4 (0.0000003 intrusion), slim (1e-5 overlap
sliding past a feature: witness just above the cutoff), slim2 (2e-5).
"""
from __future__ import annotations

import cases16 as C

R3 = C.R3
A = (0.0, 0.0, 0.0, 1.0, 1.0, 1.0)


def corner(d):
    return (1.0 - d, 1.0 - d, 1.0 - d, 2.0 - d, 2.0 - d, 2.0 - d)


def static(d, frame=None, what=""):
    return {"family": "corner_static", "what": what, "solids": {"a": [A], "b": [corner(d)]},
            "clearance": C.cl("a", "b", 0.004), "frame": frame, "dims": {"d": d}}


def end(g, frame=None):
    return {"family": "end", "what": f"cube moved +X by 1 toward a cube at x = 2 + {g!r}: final gap {g!r}",
            "solids": {"a": [A], "b": [(2.0 + g, 0.0, 0.0, 3.0 + g, 1.0, 1.0)]},
            "move": C.mv("a", ["b"], 0.0, 1.0, 0.004), "frame": frame, "dims": {"g": g}}


def pull(g):
    return {"family": "pull", "what": f"cube pulled -X by 1 away from a cube at x = 1 + {g!r}: initial gap {g!r}",
            "solids": {"a": [A], "b": [(1.0 + g, 0.0, 0.0, 2.0 + g, 1.0, 1.0)]},
            "move": C.mv("a", ["b"], 0.0, 1.0, 0.004, d=(-1.0, 0.0, 0.0)), "frame": None, "dims": {"g": g}}


def slim(depth):
    return {"family": "slim", "what": f"0.02 pad sliding on a rail past a feature overlapping it by {depth!r} in y",
            "solids": {"a": [(0.0, 0.0, 0.0, 0.02, 1.0, 1.0)], "b": [(0.0, -1.0, 0.0, 21.0, 0.0, 1.0)],
                       "c": [(7.123, 1.0 - depth, 0.0, 7.143, 2.0 - depth, 1.0)]},
            "move": C.mv("a", ["b", "c"], 0.0, 20.0, 0.004), "frame": None, "dims": {"depth": depth}}


CASES = {
    "small": static(0.0009, what="review small: corner overlap 0.0009 on each axis (7.29e-10 mm3, below the cutoff)"),
    "large": static(0.0011, what="review large: corner overlap 0.0011 (1.331e-9 mm3, above the cutoff)"),
    "small_r3": static(0.0009, frame=R3, what="small rotated about three axes at ~1111"),
    "glide": {"family": "glide", "what": "review glide: small's cube pulled -X by 0.5",
              "solids": {"a": [A], "b": [corner(0.0009)]}, "move": C.mv("a", ["b"], 0.0, 0.5, 0.004, d=(-1.0, 0.0, 0.0)),
              "frame": None, "dims": {"d": 0.0009}},
    "end0": end(8e-8), "end1": end(1.5e-7), "end2": end(2.3e-7), "end3": end(0.0), "end4": end(-3e-7), "end5": end(-1e-5),
    "end1_r3": end(1.5e-7, frame=R3),
    "pull0": pull(8e-8), "pull1": pull(1.5e-7), "pull2": pull(2.3e-7), "pull3": pull(0.0), "pull4": pull(-3e-7),
    "pull5": pull(-1e-5),
    "slim": slim(1e-5), "slim2": slim(2e-5),
}
