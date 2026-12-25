"""Certified lower bounds: from the number that the checker recorded to one that is never above the truth (Phase 18, D23 W1).

The checker calculates a bound and then rounds it to nearest, to 6 decimals or, for a pair that it left out, to 4; it subtracts the
floor and rounds once more; and it prints the result with 4 decimals. Every one of these steps can make a lower bound too high.
Here each is taken off with its worst case, in exact decimals, and what is left is rounded down once, at the end:

    record - half a step - what the kernel may be wrong by - floor, then down to the decimals that are shown

What the kernel may be wrong by (Kernel) follows from what the second run of the check says (referee.py, prove.py):
- flat faces and straight edges: FLAT. closest.py found none of 9651 pairs wrong by more than 4.3e-10 mm; the rest covers the
  arithmetic with doubles on coordinates of up to some metres, and a floor that is written with more digits than a double has;
- a curved part: what the referee lets pass as confirmed (referee.agree);
- where the referee had another answer and the checks came out the same (prove.CLOSE): that, and how far a proof may stay below
  the closest place that was found (closest.TOL_MM);
- boxes: nothing. The kernel makes each 1e-7 mm larger than its shape on every side. But the box of a ring or a free-form shape
  may be smaller than the shape by referee.BOX_MM on every side: BOX, for the gap of two of them.
What it takes from the kernel beside these (common volumes, sections) has no such number, and none is claimed (CAPABILITIES.md).

Pure Python. The Workbench's server reads this file by its text (server/bounds.py), for its adapter, report and jobs; the command line passes all that it
prints and writes as a page through `said` (words.py: nothing there came from a second run, so curved parts are assumed). The window has its own copy of
`text` (web/src/format.ts, fmtLower)."""
from __future__ import annotations

import re
import math
from decimal import ROUND_CEILING, ROUND_FLOOR, Context, Decimal

SIX = Decimal("0.0000005")          # half a step of a number with 6 decimals: distances, stations, bounds and margins
FOUR = Decimal("0.00005")           # ... with 4: the bound of a pair that was left out, and every number in a text of the checker
FLAT = Decimal("1e-9")
CURVED, CURVED_PER_MM = Decimal("2e-7"), Decimal("5e-9")                     # referee.agree
OTHER = Decimal("1.2e-5")           # prove.CLOSE and closest.TOL_MM
BOX = Decimal("3.5e-5")             # 2 * referee.BOX_MM along each of three axes: 3.47e-5
_DOWN = Context(prec=400, rounding=ROUND_FLOOR)                              # exact for every double with 6 decimals


def dec(x):
    """The decimal that a number was written as: a float stands for the shortest text that reads as the same float."""
    return x if isinstance(x, Decimal) else Decimal(x if isinstance(x, str) else repr(float(x)))


def least(record, *off):
    """What a recorded lower bound proves: the record less everything that may have been added to it. An exact Decimal."""
    x = dec(record)
    for o in off:
        x = _DOWN.subtract(x, dec(o))
    return x


def down(x, places=6):
    """The largest number with this many decimals that is not above x, as a float."""
    return float(dec(x).quantize(Decimal(1).scaleb(-places), context=_DOWN)) + 0.0


def text(x, places=6):
    """The same as a text, without zeros at the end."""
    s = f"{dec(x).quantize(Decimal(1).scaleb(-places), context=_DOWN):f}"
    s = s.rstrip("0").rstrip(".") if "." in s else s
    return "0" if s == "-0" else s


def plain(x):
    """A number as it was written, in full ({:g} has 6 digits, and rounds to nearest)."""
    return f"{dec(x).normalize():f}"


def again(floor):
    """What the second rounding of a margin (bound less floor, to 6 decimals) can add: nothing when the floor has no more than 6."""
    if floor is None:
        return SIX
    return Decimal(0) if dec(floor).normalize().as_tuple().exponent >= -6 else SIX


class Kernel:
    """What the kernel's part in the numbers of one result may be. `proof`: what its run record says of the second run. Without one
    (only a caller that vouches for the document itself) curved parts are assumed, and no box of a free-form shape."""

    def __init__(self, proof=None):
        n = proof.get("again") if isinstance(proof, dict) else None
        n = n if isinstance(n, dict) else None
        self.other = n is not None and n.get("another_answer") != 0
        self.flat = n is not None and n.get("measured_again") == 0 and not self.other
        self.box = BOX if n is not None and n.get("free_form") != 0 else Decimal(0)

    def distance(self, reach):
        """Of a distance; `reach`: the largest one that the bound can rest on."""
        if self.flat:
            return FLAT
        return CURVED + CURVED_PER_MM * abs(dec(reach)) + (OTHER if self.other else 0)


# n/a: a comparison with a side that has none; inf: a search that found nothing in its reach
_NUMBER = r"(?:n/a|[+-]?inf\b|[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?![\d.]*\d))"
# Every sentence of the checker and of this server that calls a number proven. tests/test_phase19_sentences.py reads all of their sources, and
# fails when one has a sentence that is neither among these nor in its list of those that prove no number.
_SAID = re.compile(r"(?<!not )(\bprove[nd](?:: | over the whole (?:range|stroke): | )(?:margin )?(?:>=|≥) |\bproved bound |(?:certified |\()lower bound |"
                   r"certified bound of |poses prove |certified margin of the result's pairs \(|minimum lies in \[|"
                   r"bounding-box bound |margin lies between |by bounding box(?:[:,] margin| >=) |limiting: None, margin |without evaluation \(bound |pruned \(>= )"
                   rf"({_NUMBER})(?:( -> )({_NUMBER}))?", re.I)
_AT_MOST = re.compile(rf"(certificate allows at most )({_NUMBER})", re.I)       # an upper bound: it is rounded the other way


def said(words, kernel, coarse=True):
    """A text of the checker, with every number that it calls proven no higher than what was. With 5 or 6 decimals it is the record; with
    fewer it can be the record, printed with 4: of a margin, that was rounded, too. `coarse`: may a record have 4 decimals itself?
    A distance (the checker prints margins with their sign, or says so) is never proven below 0."""
    def lower(lead, number):
        if number == "n/a" or number.lower().endswith("inf"):
            return number
        x, signed = dec(number), number[0] in "+-"
        steps = (SIX,) if x.as_tuple().exponent < -4 else (FOUR, SIX, FOUR if coarse else SIX)
        x = least(x, *steps, kernel.distance(100), kernel.box)
        s = text(x if signed or "margin" in lead.lower() or lead.lower() == "proved bound " else max(x, 0))
        return "+" + s if number[0] == "+" and s[0] != "-" else s
    if not isinstance(words, str):
        return words
    words = _SAID.sub(lambda m: m[1] + lower(m[1], m[2]) + (m[3] + lower(m[1], m[4]) if m[3] else ""), words)
    return _AT_MOST.sub(lambda m: m[1] + (m[2] if m[2][-1] in "af" else plain(dec(m[2]) + FOUR)), words)


# ---- a bound as text: the one place for it (independent review of rc2, W2). Every page, cell, heading, summary, log line and written file takes a bound from here, or from
# `said`, which reads the sentences of the pinned modules. Lower bounds go down and upper ones up, by what the record may hide, and to the decimals shown; a number below zero
# is floored like any other (-0.00004 is at least -0.0001), and there is no "-0.0000".
_UP = Context(prec=400, rounding=ROUND_CEILING)


def line_off(cap, kernel):
    """How far the certified line runs below the recorded poses: their distances and their stations are both rounded."""
    return 2 * SIX + kernel.distance(cap)


def certified_line(profile, cap, kernel=None):
    """What the evaluated poses of one pair prove between them, as a line to draw: [[station, bound], ...], straight from
    point to point, and nowhere above the proof.

    The rule is the checker's: with 1 mm of travel a distance changes by 1 mm at most, and distances up to `cap` are exact. So a
    pose with the distance f proves f - |x - a| around it. A plain drawing of it is above that in two
    ways. Stations and distances are recorded with 6 decimals, two half steps together (review rc2, W-P: 4.4e-7 mm). And where
    two such cones end at 0 before they meet, it draws one straight line from the pose to the middle of that gap: 0.1 mm too high
    half way, for poses with 0.2 mm that are 0.8 mm apart. Here each distance is taken `line_off` lower, and a cone ends at 0
    where it does."""
    off = line_off(cap, kernel or Kernel())
    low = [(a, max(0.0, float(least(min(f, cap), off)))) for a, f in profile]
    pts = []
    for (a, fa), (b, fb) in zip(low, low[1:]):
        pts.append((a, fa))
        if fa + fb >= b - a:
            x = min(max((a + b + fa - fb) / 2, a), b)
            pts.append((x, max(0.0, max(fa - (x - a), fb - (b - x)))))
        else:
            pts += [(a + fa, 0.0), (b - fb, 0.0)]
    return [[float(a), float(b)] for a, b in pts + low[-1:]]


def pixels(line, to_x, to_y, slope):
    """A line that claims a lower bound, in the coordinates of a drawing whose y runs down: every vertex is moved toward the safe side by what the rounding of its
    coordinates (thousandths) can lift it. `slope`: the most that the line can rise in y for one unit of x."""
    return " ".join(f"{to_x(s):.3f},{math.ceil((to_y(d) + 0.0005 * slope) * 1000) / 1000:.3f}" for s, d in line)


def _shown(x, places, context, sign):
    q = x.quantize(Decimal(1).scaleb(-places), context=context)
    return f"{abs(q) if q == 0 else q:{'+' if sign else ''}.{places}f}"


def floor_text(x, places=4, sign=False):
    """x with this many decimals, never above it. For a number from which everything was taken off already."""
    return _shown(dec(x), places, _DOWN, sign)


def ceil_text(x, places=4, sign=False):
    """... never below it."""
    return _shown(dec(x), places, _UP, sign)


def lower(record, kernel=None):
    """What a recorded lower bound proves, when nothing else is known of it: a record with four decimals or fewer can be that of a pair which was left out."""
    x, k = dec(record), kernel or Kernel()
    return least(x, FOUR if x.as_tuple().exponent >= -4 else SIX, SIX, k.distance(100), k.box)


def lower_text(record, places=4, sign=False, kernel=None):
    """A recorded lower bound, as it is shown: in a cell, under a heading "proven >=", in a field."""
    return floor_text(lower(record, kernel), places, sign)


def upper_text(record, places=4, sign=False):
    """A recorded number that is an upper bound ("<=", "at most"), as it is shown: the record can be too low by the same roundings."""
    return ceil_text(_UP.add(_UP.add(dec(record), SIX), SIX), places, sign)


_BELOW = re.compile(r"(?<![\w.])-0\.(0{3,})(?!\d)( mm)?")


def no_zero_below(text):
    """"-0.0000": a number below zero that its decimals cannot show. Said in words; in a point, with two decimals, the sign goes."""
    text = _BELOW.sub(lambda m: f"below 0 by less than 0.{'0' * (len(m[1]) - 1)}1{m[2] or ''}", text)
    return re.sub(r"(?<![\w.])-(0\.0{1,2})(?!\d)", r"\1", text)


def unsaid(words, instead="(see the finding)"):
    """The same text without these numbers: of a run of which nobody knows yet, or never will, whether they are proven."""
    if not isinstance(words, str):
        return words
    return _AT_MOST.sub(lambda m: m[1] + instead, _SAID.sub(lambda m: m[1] + instead + (m[3] + instead if m[3] else ""), words))
