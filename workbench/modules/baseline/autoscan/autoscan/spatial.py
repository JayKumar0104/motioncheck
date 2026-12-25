"""Broad phase (SPEC 7): sort-and-sweep over conservative boxes.

Boxes come from BRepBndLib.Add (enlarged by shape tolerances), so they contain their shapes: a pair rejected here
is farther apart than the query radius for certain. The sweep runs along the axis with the largest spread of box
centres; inner tests are vectorised. Cost O(n log n + k) for k reported pairs.
"""
from __future__ import annotations

import numpy as np


def box_gaps(box, boxes):
    """Euclidean gaps from one box to many (n x 6 array)."""
    d = np.maximum(0.0, np.maximum(boxes[:, :3] - box[3:], box[:3] - boxes[:, 3:]))
    return np.sqrt(np.sum(d * d, axis=1))


def candidate_pairs(boxes, radius, skip=None):
    """[(i, j, gap)] with i < j and box gap <= radius, in (i, j) order. skip(i, j) -> True drops a pair."""
    boxes = np.asarray(boxes, dtype=float).reshape(-1, 6)
    n = len(boxes)
    if n < 2:
        return []
    centres = (boxes[:, :3] + boxes[:, 3:]) / 2.0
    ax = int(np.argmax(centres.max(axis=0) - centres.min(axis=0)))
    order = np.argsort(boxes[:, ax], kind="stable")
    lo = boxes[order, ax]
    out = []
    for a in range(n):
        i = int(order[a])
        hi_i = boxes[i, ax + 3] + radius
        b_end = int(np.searchsorted(lo, hi_i, side="right"))
        if b_end <= a + 1:
            continue
        js = order[a + 1:b_end]
        g = box_gaps(boxes[i], boxes[js])
        for j, gap in zip(js[g <= radius], g[g <= radius]):
            p, q = (i, int(j)) if i < j else (int(j), i)
            if skip is not None and skip(p, q):
                continue
            out.append((p, q, float(gap)))
    out.sort()
    return out


def nearest_by_box(i, boxes, exclude, k=4):
    """Up to k solids nearest to solid i by box gap, excluding the indices in `exclude`."""
    boxes = np.asarray(boxes, dtype=float).reshape(-1, 6)
    g = box_gaps(boxes[i], boxes)
    idx = [int(j) for j in np.argsort(g, kind="stable") if int(j) not in exclude and int(j) != i]
    return [(j, float(g[j])) for j in idx[:k]]
