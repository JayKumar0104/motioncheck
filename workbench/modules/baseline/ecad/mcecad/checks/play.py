"""The board in its declared play: which wall does a body come closest to, at which shift, and how close?

The play (`board_position_mm`) is a box in the frame of the board through which the board may shift. An enclosure of one solid has many walls, and which of them has to give way, in which direction and by
how much is a question for each of them: so every face of the obstacle that is near enough is looked at by itself. From the middle of the box, its corners and the middles of its edges and sides
the body is moved toward the closest point of the face, until that brings nothing more. (Between two convex bodies the distance is a convex function of the shift, and every start leads to the
closest place.) Each value is a distance measured at a shift, so it is reached. That nothing in the play is closer is NOT proven by this: it is the closest place that was found, and whoever uses it
has to say so. A PASS never rests on it (base.judge and base.tolerance_cells)."""
from __future__ import annotations

import itertools
from dataclasses import dataclass, replace

import numpy as np

from .. import occ

TOUCH = 1e-6            # mm: closer than this is a contact
SURE = 1e-5             # mm: how exact the plane between the two has to fit the two closest points
SAME = 1e-7             # mm: distances that differ by less are the same


@dataclass
class Place:
    """The closest place of a moving body and one wall. `gap`: the least one found in the play, `shift`: of the board (assembly frame), where that is; `rest`: the distance of the two as drawn. `d`: the two
    points at the shift `at`, `way`: the unit vector from the body to the wall there, `drawn`: the gap along it as drawn. `at` is `shift`, except where they meet: two points that are one have no
    direction, so it is taken from another shift, and `gap` is below zero by how much they overlap along it. `sure`: a plane across `way` lies between the whole body and the wall as drawn, `drawn`
    apart from each other: only then the wall can be told to give way along it, and by how much. Around a corner, in a bore or between the legs of a fork there is no such plane."""
    d: object
    at: tuple
    way: tuple | None
    drawn: float
    gap: float
    shift: tuple
    face: object = None
    rest: float = 0.0
    sure: bool = True


class Play:
    def __init__(self, ctx, moves=True, also=()):
        """`moves` False: the two stand still to each other (both on the board). `also`: shifts (assembly frame) at which something is known to be close."""
        _, t = ctx.placement_vec()
        self.R, self.t = np.array(ctx.T[:3, :3], float), np.array(t, float) * bool(moves)
        self.reach = np.abs(self.R) @ self.t                                       # how far it goes along the axes of the assembly
        self.starts = [np.array(c) for c in itertools.product(*((0.0, -x, x) if x else (0.0,) for x in self.t))] + [
            np.clip(self.R.T @ np.array(s, float), -self.t, self.t) for s in also if moves]

    def loses(self, way):
        """How much a gap along `way` can lose."""
        return float(np.abs(self.R.T @ np.array(way, float)) @ self.t)

    def extreme(self, way):
        """The shortest shift that goes as far along `way` as the play lets it."""
        v = self.R.T @ np.array(way, float)
        return self.asm(np.where(np.abs(v) <= SAME, 0.0, np.sign(v) * self.t))

    def asm(self, s):
        return tuple(float(x) + 0.0 for x in self.R @ np.array(s, float))

    def box(self, b):
        return tuple(b[k] - self.reach[k] for k in range(3)) + tuple(b[k + 3] + self.reach[k] for k in range(3))


def shifted(shape, s):
    return occ.moved(shape, occ.mat_translate(s)) if any(s) else shape


def direction(d):
    v = np.array(d.p2, float) - np.array(d.p1, float)
    return v / np.linalg.norm(v)


def between(moving, wall, way):
    """How far apart the two are along `way`: from the last point of the body to the first of the wall (below zero: no plane across it lies between them)."""
    x = np.array(way, float)
    y = np.cross(x, np.eye(3)[int(np.argmin(np.abs(x)))])
    y /= np.linalg.norm(y)
    M = np.eye(4)
    M[:3, :3] = np.array([x, y, np.cross(x, y)])
    return occ.bbox_tight(occ.moved(wall, M))[0] - occ.bbox_tight(occ.moved(moving, M))[3]


def apart(whole, wall, way):
    """Does a plane across `way` lie between everything that moves and the wall? Only then the wall can give way along it without running into another part of the same thing."""
    return whole is None or between(whole, wall, way) >= -SURE


def touched(moving, fixed):
    """[point] of every flat place of `fixed` that `moving` touches from outside as drawn; what is one face, or two pieces of one, is one place."""
    out = []
    for f in _near(fixed, occ.bbox(moving), 10 * TOUCH):
        n = occ.planar_faces(f)
        if not n:
            continue
        d, way = occ.distance(moving, f, prove=False), tuple(-float(c) for c in n[0][2])
        if d.value > TOUCH or between(moving, f, way) < -SURE:
            continue
        if not any(np.dot(way, w) > 1 - 1e-12 and abs(np.dot(way, np.array(d.p2) - np.array(p))) <= 10 * TOUCH and occ.distance(f, g, prove=False).value <= TOUCH for p, w, g in out):
            out.append((tuple(float(c) for c in d.p2), way, f))
    return [x[0] for x in out]


def _along(at, best, play, order):
    """Two curved bodies: the way to the closest point leads there slower and slower, and can stop on the way. So each axis of the play is searched by itself once more (golden section)."""
    g = (5 ** 0.5 - 1) / 2
    for _ in range(2):
        for k in range(3):
            if not play.t[k] or best[0] <= TOUCH:
                continue
            lo, hi, c = -float(play.t[k]), float(play.t[k]), np.array(best[1])

            def on(x):
                s = c.copy()
                s[k] = x
                return at(s)
            a, b = hi - g * (hi - lo), lo + g * (hi - lo)
            x, y = on(a), on(b)
            for _ in range(24):
                if x[0] <= y[0]:
                    hi, b, y = b, a, x
                    a = hi - g * (hi - lo)
                    x = on(a)
                else:
                    lo, a, x = a, b, y
                    b = lo + g * (hi - lo)
                    y = on(b)
            best = min(best, x, y, key=order)
    return best


def _closest(play, moving, wall, enough, curved=True, whole=None, asked=0.0):
    """The Place of one wall; None when the two touch as drawn, or are `enough` apart. The kernel's distances, not yet proven."""
    known = {}

    def at(s):
        key = tuple(float(x) + 0.0 for x in np.clip(np.round(np.array(s, float), 9), -play.t, play.t))         # (rounded first: a rounded shift can lie outside the play)
        if key not in known:
            known[key] = occ.distance(shifted(moving, play.asm(key)), wall, prove=False)
        return known[key].value, key

    def order(x):
        return round(x[0], 7), sum(c * c for c in x[1])                            # of equal places the one that is shifted least
    rest = at((0.0, 0.0, 0.0))
    if rest[0] <= TOUCH or rest[0] >= enough:
        return None
    starts, first = list(play.starts), play.R.T @ direction(known[rest[1]])
    for s in play.starts:
        over = float(first @ s)
        if over > rest[0]:                                                         # a body can go through a thin wall and be apart from it again behind it: look where they meet, too
            starts.append(s * (rest[0] / over))
    best = min((at(s) for s in starts), key=order)
    for s in starts:
        now = at(s)
        for _ in range(16):
            if now[0] <= TOUCH:
                break
            c, d = np.array(now[1]), known[now[1]]
            v = play.R.T @ (np.array(d.p2, float) - np.array(d.p1, float))
            still = np.abs(v) <= SAME * max(1.0, now[0])
            far = np.sign(v) * play.t
            new = min(at(np.clip(c + v, -play.t, play.t)), at(np.where(still, c, far)), at(np.where(still, 0.0, far)),
                      *(at(np.clip(c + k * v, -play.t, play.t)) for k in ((4, 16, 64) if curved else ())), key=order)
            if order(new) >= order(now):
                break
            now = new
        best = min(best, now, key=order)
        if best[0] <= TOUCH:
            break
    if curved and TOUCH < best[0] < asked:
        best = _along(at, best, play, order)

    def place(key):
        d = known[key]
        way = direction(d)
        drawn = d.value + float((play.R.T @ way) @ np.array(key))
        return Place(d, play.asm(key), tuple(float(x) for x in way), drawn, d.value, play.asm(key), wall, rest[0], between(moving, wall, way) >= drawn - SURE and apart(whole, wall, way))
    if best[0] > TOUCH:
        return place(best[1])
    # They meet in the play. By how much is told by a plane that lies between them as drawn; of the ones that were seen the one along which the least is missing.
    ways = {}
    for d in known.values():
        if d.value > TOUCH:
            way = direction(d)
            ways.setdefault(tuple(round(float(c), 9) for c in way), (d, way))
    some = [(between(moving, wall, way), d, way) for d, way in ways.values()]
    some = [(far - play.loses(way), far, d, way) for far, d, way in some if far > TOUCH and far - play.loses(way) <= TOUCH and apart(whole, wall, way)]
    if some:
        gap, far, d, way = max(some, key=lambda x: round(x[0], 7))
        key = next(k for k, e in known.items() if e is d)
        if abs(d.value + float((play.R.T @ way) @ np.array(key)) - far) <= SURE:
            return Place(d, play.asm(key), tuple(float(x) for x in way), far, gap, play.asm(best[1]), wall, rest[0])
    return Place(known[best[1]], play.asm(best[1]), None, rest[0], 0.0, play.asm(best[1]), wall, rest[0], False)


def _near(shape, box, reach):
    boxes, some = occ.face_boxes(shape), occ.faces(shape)
    return some if len(boxes) != len(some) else [f for f, b in zip(some, boxes) if occ.box_distance(box, tuple(b)) <= reach]


def _from_behind(d, solids):
    """Does the way to the second point end inside the obstacle? Then it is the far side of a wall, which has nothing to give way."""
    p = np.array(d.p2, float) - min(1e-3, d.value / 2) * direction(d)
    return any(occ.classify(s, tuple(p)) == "in" for s in solids)


def _square(face, way):
    """Is it a flat face that `way` meets at a right angle? Then it is closest over an area, though the kernel may name a point of that on its edge."""
    n = occ.planar_faces(face)
    return bool(n) and abs(abs(float(np.dot(n[0][2], way))) - 1) <= 1e-12


def drawn_alone(play, moving, fixed, d, whole=None):
    """The Place of the closest place as drawn, `d` (proven), by itself."""
    way = tuple(float(c) for c in direction(d))
    return Place(d, (0.0, 0.0, 0.0), way, d.value, d.value - play.loses(way), play.extreme(way), None, d.value, between(moving, fixed, way) >= d.value - 1e-4 and apart(whole, fixed, way))


def places(ctx, moving, fixed, d, enough, moves=True, also=(), whole=None, asked=0.0):
    """[Place] of every wall of `fixed` that is closer to `moving` than `enough` as drawn, the one that comes closest in the play first. `d`: the occ.Dist of the two as drawn. A wall is a face
    that is itself the closest: neither one that only shares its edge with a closer one nor the far side of a wall. `whole`: everything that moves with `moving`; `asked`: what has to remain at every shift. Faces that the body touches or cuts as drawn are not among them."""
    play = Play(ctx, moves, also)
    some, solids = _near(fixed, play.box(occ.bbox(moving)), enough), occ.solids(fixed)
    bent = not all(occ.flat(f) for f in occ.faces(moving))
    out = []
    for f in some:
        x = _closest(play, moving, f, enough, bent or not occ.flat(f), whole, asked)
        if x is None:
            continue
        if x.way is not None:
            if _from_behind(x.d, solids):
                continue
            body, dot = shifted(moving, x.at), occ.vertex(x.d.p2)
            if x.gap > TOUCH and not _square(f, x.way) and any(g is not f and occ.distance(dot, g, prove=False).value <= TOUCH and occ.distance(body, g, prove=False).value < x.d.value - SAME for g in some):
                continue                                                            # (a face that they meet is never left out for one that is only closer elsewhere)
        mine = [f]
        for y, faces in [] if x.way is None else list(out):                              # (one plane in two pieces that meet is one wall; of faces that share the place the one with a plane)
            if y.way is not None and np.dot(x.way, y.way) > 1 - 1e-12 and abs(np.dot(x.way, np.array(x.d.p2) - np.array(y.d.p2))) <= 10 * TOUCH and any(
                    occ.distance(a, b, prove=False).value <= TOUCH for a in mine for b in faces):
                out.remove((y, faces))
                mine += faces
                x = x if x.gap < y.gap - SAME or x.sure and not y.sure and x.gap <= y.gap + SAME else y
        out.append((x, mine))
    out = [x for x, _faces in out]
    if d.value > TOUCH and not any(x.rest <= d.value + 10 * TOUCH for x in out) and not any(
            TOUCH < occ.distance(moving, f, prove=False).value <= d.value + 10 * TOUCH for f in some):
        out.append(drawn_alone(play, moving, fixed, d, whole))                             # beside curved faces the kernel can miss the closest place, or see a contact where there is none
    return sorted(out, key=lambda x: (round(x.gap, 7), round(x.drawn, 7), tuple(round(c, 6) for c in x.way or ())))
