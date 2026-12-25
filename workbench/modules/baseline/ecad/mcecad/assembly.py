"""The enclosure assembly: STEP solids, selectors, roles and assembly states.

Roles (declared in the project, otherwise inferred and listed with their basis; never silent):

* ``enclosure``    - obstacles: housings, lids, covers, keys, bosses (default for anything not otherwise classified);
* ``board``        - the PCB substrate solid inside the assembly (found by registration or declared);
* ``board_parts``  - solids that represent the KiCad board's components in the MCAD model (excluded from obstacles,
                     compared with the KiCad design);
* ``modules``      - other electronics in the assembly (plug-in modules, daughter boards): checked against the enclosure
                     like components; ``rides_with_board`` modules move with the board during installation;
* ``fasteners``    - screws, nuts, washers (standoffs and spacers are supports and stay ``enclosure``);
* ``ignore``       - reference geometry that is not physical (sight lines, allowances).
"""
from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field

from . import occ

ROLES = ("enclosure", "board", "board_parts", "modules", "fasteners", "ignore")
FASTENER_RX = re.compile(r"(?<![a-z])(screw|bolt|nut|washer|rivet|insert)s?(?![a-z])|\bM[1-6](x|\b)", re.I)


def sanitize(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").lower()


@dataclass
class Assembly:
    files: list
    solids: list = field(default_factory=list)
    role_basis: dict = field(default_factory=dict)

    @classmethod
    def load(cls, paths):
        files = [occ.load_step(p, i) for i, p in enumerate(paths)]
        a = cls(files)
        for f in files:
            for s in f.solids:
                s.index = len(a.solids)
                s.role = ""
                a.solids.append(s)
        return a

    # -------------------------------------------------------------------------------------------------- selectors
    def select(self, pattern: str) -> list:
        """Selector: '@N:' restricts to input file N (1-based); then an exact path, an exact last name, a glob on the
        path or the name, or a case-insensitive comparison of names with punctuation removed."""
        pool = self.solids
        m = re.match(r"@(\d+):(.*)", pattern)
        if m:
            idx = int(m.group(1)) - 1
            pool = [s for s in pool if s.file_index == idx]
            pattern = m.group(2)
        exact = [s for s in pool if s.path == pattern]
        if exact:
            return exact
        named = [s for s in pool if s.name == pattern]
        if named:
            return named
        sub = [s for s in pool if s.path.startswith(pattern + "/")]
        if sub:
            return sub
        glob = [s for s in pool if fnmatch.fnmatchcase(s.path, pattern) or fnmatch.fnmatchcase(s.name, pattern)]
        if glob:
            return glob
        sp = sanitize(pattern)
        return [s for s in pool if sanitize(s.name) == sp or sanitize(s.path) == sp]

    def select_all(self, patterns) -> tuple:
        out, unmatched = [], []
        for p in patterns or []:
            found = self.select(p)
            if not found:
                unmatched.append(p)
            for s in found:
                if s not in out:
                    out.append(s)
        return out, unmatched

    def set_role(self, solids, role, basis):
        for s in solids:
            s.role = role
            s.role_basis = basis

    def by_role(self, *roles):
        return [s for s in self.solids if s.role in roles]

    def roles_table(self):
        return [{"path": s.path, "role": s.role, "basis": s.role_basis, "kind": s.kind,
                 "bbox": [round(v, 4) for v in s.bbox], "volume_mm3": round(s.volume, 4)} for s in self.solids]


def infer_fasteners(asm: Assembly):
    out = []
    for s in asm.solids:
        if s.role:
            continue
        last = s.path.rsplit("/", 2)
        txt = " ".join(last[-2:])
        if FASTENER_RX.search(txt) and not re.search(r"standoff|spacer|boss", txt, re.I):
            s.role = "fasteners"
            s.role_basis = "inferred: name"
            out.append(s)
    return out


def identify_board_parts(asm: Assembly, components: dict, T, board, z_tol=0.25, used=None) -> dict:
    """Match the assembly's solids to KiCad components by geometry: a solid is a board part when it lies over the
    board and its bounding box agrees with one component's bodies (exact models) or sits on the board face inside the
    component's region. Returns {solid path: (ref or None, how)}."""
    import numpy as np
    from . import geom2d as g
    Tinv = np.linalg.inv(T)
    out = {}
    bb_board = board.outline.outer.bbox()
    poly = board.outline.outer.points(0.05)
    t = board.thickness
    regions = {ref: (c, c.region_polygon()) for ref, c in components.items()}
    for s in asm.solids:
        if (s.role and not (s.role == "board_parts" and s.role_basis == "declared")) or s.kind != "solid":
            continue
        corners = [(x, y, z) for x in (s.bbox[0], s.bbox[3]) for y in (s.bbox[1], s.bbox[4]) for z in (s.bbox[2], s.bbox[5])]
        loc = np.array([occ.apply(Tinv, c) for c in corners])
        lo, hi = loc.min(0), loc.max(0)
        cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
        if not (bb_board[0] - 1 <= cx <= bb_board[2] + 1 and bb_board[1] - 1 <= cy <= bb_board[3] + 1):
            continue
        on_top = abs(lo[2] - t) <= z_tol or (lo[2] < t and hi[2] > t + 0.05 and lo[2] > -6)
        on_bot = abs(hi[2]) <= z_tol or (hi[2] > 0 and lo[2] < -0.05 and hi[2] < t + 6)
        if not (on_top or on_bot):
            continue
        best = None
        for ref, (c, reg_poly) in regions.items():
            if c.evidence == "none" or (on_top and not on_bot and c.side != "top") or (on_bot and not on_top and c.side != "bottom"):
                continue
            if c.bodies:
                bb = occ.box_union([b.bbox for b in c.bodies])
                err = max(abs(lo[0] - bb[0]), abs(lo[1] - bb[1]), abs(hi[0] - bb[3]), abs(hi[1] - bb[4]),
                          abs(lo[2] - bb[2]), abs(hi[2] - bb[5]))
                inside = bb[0] - 0.05 <= lo[0] and hi[0] <= bb[3] + 0.05 and bb[1] - 0.05 <= lo[1] and hi[1] <= bb[4] + 0.05
                if err < 0.15 or inside:
                    score = err if err < 0.15 else 0.5 + err
                    if best is None or score < best[0]:
                        best = (score, ref, "bounding box agrees with the KiCad model" if err < 0.15 else
                                "inside the KiCad model's box")
            elif reg_poly and g.point_in_polygon((cx, cy), reg_poly):
                score = 1.0
                if best is None or score < best[0]:
                    best = (score, ref, "over the footprint's region (the KiCad board has no model for it)")
        if best is not None:
            out[s.path] = (best[1], best[2])
        elif g.point_in_polygon((cx, cy), poly) and (abs(lo[2] - t) <= z_tol or abs(hi[2]) <= z_tol):
            out[s.path] = (None, "sits on the board face but matches no KiCad component")
    return out
