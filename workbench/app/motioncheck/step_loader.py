"""Read a STEP assembly into named solids placed in the assembly frame.

build123d's importer keeps XCAF component labels, but a nested child's
location is relative to its parent. Every leaf solid here is moved by the
product of its ancestors' locations, and the result is cross-checked against
an OCCT explorer pass over the whole assembly (which composes locations
itself) so a placement error cannot pass silently.
"""
from __future__ import annotations

import fnmatch
import hashlib
import re
from dataclasses import dataclass, field

import build123d as bd
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.TopAbs import TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Shape
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps

from .errors import SetupError


@dataclass
class Leaf:
    path: str                 # "parent/child[2]/leaf"
    label: str                # leaf's own label
    ancestors: tuple          # labels of enclosing nodes, outermost first
    shape: TopoDS_Shape       # in the assembly frame
    slot: int = 1             # 1-based position of the STEP file in the rule's assembly list
    file: str = ""
    node: str = ""            # occurrence path, set by the loader (a CAD name may itself contain '#')

    @property
    def node_path(self):
        """Path of the occurrence this solid belongs to (multi-solid parts share it)."""
        return self.node or self.path.split("#", 1)[0]

    def node_chain(self):
        """Every enclosing node path, outermost first, ending with this occurrence."""
        segs = self.node_path.split("/")
        return ["/".join(segs[:i]) for i in range(1, len(segs) + 1)]


@dataclass
class Assembly:
    source: str
    sha256: str
    root_label: str
    leaves: list = field(default_factory=list)
    load_check: dict = field(default_factory=dict)

    files: list = field(default_factory=list)   # [(slot, path, sha256)]
    non_solid: list = field(default_factory=list)   # occurrence paths with faces but no solid (surface bodies)

    def select(self, patterns, *, what="part", single=False):
        """Solids selected by any of `patterns` (see resolve()). With single=True each
        pattern must name exactly one occurrence or assembly node (used for the mover and
        the stop). Raises SetupError, a SystemExit subclass, when a pattern is unusable."""
        if isinstance(patterns, str):
            patterns = [patterns]
        out, seen = [], set()
        for pat in patterns:
            for lf in self.resolve(pat, what=what, single=single):
                if id(lf) not in seen:
                    seen.add(id(lf))
                    out.append(lf)
        return out

    # ---- selectors ------------------------------------------------------------------
    def nodes(self):
        """{(slot, node_path): [leaves]} for every occurrence and enclosing assembly node."""
        idx = {}
        for lf in self.leaves:
            for p in lf.node_chain():
                idx.setdefault((lf.slot, p), []).append(lf)
        return idx

    def selector_for(self, slot, node_path):
        """Shortest selector that names exactly this node: its path, prefixed with @slot:
        when the same path exists in another input file."""
        others = {sl for (sl, p) in self.nodes() if p == node_path and sl != slot}
        return f"@{slot}:{node_path}" if others else node_path

    def resolve(self, pattern, *, what="part", single=False):
        """Resolution order, first hit wins:
          1. "@N:..." restricts to input file N (1-based, in rule order);
          2. exact occurrence path, brackets literal (e.g. "plug[2]", "Carrier/M7");
          3. exact label of an occurrence or assembly node (also matching the importer's
             spelling with ' .()' turned into '_');
          4. glob (*, ?, [...]) against paths and labels.
        A matched assembly node selects every solid inside it."""
        idx = self.nodes()
        slot, pat = None, pattern
        m = re.match(r"^@(\d+):(.*)$", pattern)
        if m:
            slot, pat = int(m.group(1)), m.group(2)
            if not any(sl == slot for sl, _ in idx):
                raise SetupError(f"{what} selector {pattern!r}: there is no input file {slot} "
                                 f"(inputs: {self._file_list()})")
        keys = [k for k in idx if slot is None or k[0] == slot]
        hit = [k for k in keys if k[1] == pat]
        how = "path"
        if not hit:
            labs = {pat, _sanitized(pat)}
            hit = [k for k in keys if _strip_index(k[1].rsplit("/", 1)[-1]) in labs]
            how = "label"
        if not hit and any(ch in pat for ch in "*?["):
            hit = [k for k in keys if fnmatch.fnmatchcase(k[1], pat)
                   or fnmatch.fnmatchcase(_strip_index(k[1].rsplit("/", 1)[-1]), pat)]
            how = "glob"
        if not hit:
            near = sorted({_strip_index(k[1].rsplit("/", 1)[-1]) for k in keys})
            raise SetupError(
                f"{what} {pattern!r} matches no solid in {self._file_list()}",
                next_step=("list the parts with `motioncheck parts " + " ".join(f for _, f, _ in self.files)
                           + "` and copy a selector. If the part is not in this export (for example the "
                           "plug boot), export it as its own STEP in the same frame and add it to "
                           "assembly = [...]."),
                candidates=[{"label": n} for n in near[:40]])
        # keep only the outermost matched nodes (a node selects its whole subtree)
        hit = sorted(set(hit), key=lambda k: (k[0], k[1].count("/"), k[1]))
        top = [k for k in hit if not any(o[0] == k[0] and k[1].startswith(o[1] + "/") for o in hit if o != k)]
        if single and len(top) > 1:
            cands = [{"selector": self.selector_for(sl, p), "slot": sl, "bbox_mm": _node_bbox(idx[(sl, p)])}
                     for sl, p in top[:20]]
            raise SetupError(
                f"{what} {pattern!r} is ambiguous: it matches {len(top)} occurrences (by {how})",
                next_step=("copy the exact selector of the one you mean from `motioncheck parts`; "
                           "occurrence indices like [2] come from the export order and can change "
                           "when the CAD file is re-exported"),
                candidates=cands)
        out = []
        for k in top:
            out.extend(idx[k])
        return out

    def _file_list(self):
        return ", ".join(f"[{sl}] {f}" for sl, f, _ in self.files) or self.source


def _node_bbox(leaves):
    b = Bnd_Box()
    for lf in leaves:
        BRepBndLib.Add_s(lf.shape, b, False)
    return [round(v, 3) for v in limits(b)]


def _sanitized(pat: str) -> str:
    """build123d's STEP importer maps ' ', '.', '(' and ')' in product names to '_'
    (e.g. 'Pico header 62.0' -> 'Pico_header_62_0'), and path segments spell '/' as '_';
    accept the original spelling too."""
    return re.sub(r"[ .()/]", "_", pat)


def _strip_index(s: str) -> str:
    """'Standoff[2]' -> 'Standoff'; a name such as 'Bracket_[left]' is kept whole."""
    return re.sub(r"\[\d+\]$", "", s)


def bbox(shape, gap=0.0):
    b = Bnd_Box()
    BRepBndLib.Add_s(shape, b, False)
    if gap:
        b.Enlarge(gap)
    return b


def limits(b):
    """(xmin, ymin, zmin, xmax, ymax, zmax) of a Bnd_Box (OCP 8 no longer wraps Get())."""
    lo, hi = b.CornerMin(), b.CornerMax()
    return (lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z())


def bbox_tuple(shape):
    return tuple(round(v, 4) for v in limits(bbox(shape)))


def load_step(path: str, slot: int = 1) -> Assembly:
    try:
        with open(path, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
    except OSError as e:
        raise SetupError(f"cannot read STEP file {path}: {e.strerror}",
                         next_step="check the path in assembly = [...] (relative paths are relative to the rule file)")
    try:
        root = bd.import_step(path)
    except Exception as e:  # noqa: BLE001 - any importer failure is reported, never ignored
        raise SetupError(f"STEP import failed for {path}: {e}", code="evaluation_failure",
                         next_step="re-export the file as STEP AP214/AP242 with named bodies")
    try:
        root_shape = root.wrapped
    except AssertionError:          # build123d: an empty Compound has no wrapped shape
        root_shape = None
    if root_shape is None:
        raise SetupError(f"{path} holds no shape at all (an empty STEP export)",
                         next_step="export the bodies or the whole design again as STEP AP214/AP242")
    asm = Assembly(source=str(path), sha256=digest, root_label=str(root.label or ""),
                   files=[(slot, str(path), digest)])

    def walk(node, loc: TopLoc_Location, trail: list[str], anc: tuple):
        kids = list(getattr(node, "children", ()) or ())
        if not kids:
            for k, sol in enumerate(_solids(node.wrapped)):
                name = trail[-1] if trail else (node.label or "solid")
                leaf_path = occ = "/".join(trail) if trail else name
                if k:
                    leaf_path = f"{leaf_path}#{k}"
                # (the STEP file is `path`; an earlier version shadowed it here and stored the
                # solid's path as its file)
                asm.leaves.append(Leaf(path=leaf_path, label=str(node.label or name), ancestors=anc,
                                       shape=sol.Moved(loc), slot=slot, file=str(path), node=occ))
            if not _solids(node.wrapped) and _has_faces(node.wrapped):
                asm.non_solid.append("/".join(trail) if trail else str(node.label or "unnamed"))
            return
        here = loc.Multiplied(node.wrapped.Location()) if trail else loc
        counts, seen = {}, {}
        for ch in kids:
            counts[ch.label] = counts.get(ch.label, 0) + 1
        for ch in kids:
            lab = str(ch.label or "unnamed").replace("/", "_")   # '/' separates path segments
            seen[lab] = seen.get(lab, 0) + 1
            seg = lab if counts[ch.label] == 1 else f"{lab}[{seen[lab]}]"
            # child.wrapped already carries its own location relative to the parent
            walk(ch, here, trail + [seg], anc + ((_strip_index(trail[-1]),) if trail else ()))

    # The root compound's own location (normally identity) applies to everything.
    walk(root, root.wrapped.Location(), [], ())
    asm.load_check = _cross_check(root.wrapped, asm.leaves)
    asm.load_check["non_solid_occurrences"] = list(asm.non_solid)
    return asm


def _solids(shape):
    out = []
    if shape.ShapeType() == TopAbs_SOLID:
        return [shape]
    e = TopExp_Explorer(shape, TopAbs_SOLID)
    while e.More():
        out.append(e.Current())
        e.Next()
    return out


def _has_faces(shape):
    from OCP.TopAbs import TopAbs_FACE
    return TopExp_Explorer(shape, TopAbs_FACE).More()


def _volume(shape):
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, p)
    return p.Mass()


def _cross_check(root_shape, leaves):
    """Compare leaf placements with OCCT's own location composition: every named solid must
    pair one-to-one with a solid from an OCCT explorer pass with the same bounding box
    (1e-3 mm) and volume (1e-6 relative). One-to-one, so equal boxes cannot be reused."""
    ref = []
    e = TopExp_Explorer(root_shape, TopAbs_SOLID)
    while e.More():
        ref.append((bbox_tuple(e.Current()), _volume(e.Current())))
        e.Next()
    mine = [(bbox_tuple(lf.shape), _volume(lf.shape)) for lf in leaves]

    def close(a, b):
        return (all(abs(x - y) <= 1e-3 for x, y in zip(a[0], b[0]))
                and abs(a[1] - b[1]) <= 1e-6 * max(1.0, abs(a[1])))

    used = [False] * len(ref)
    unmatched = 0
    for m in mine:
        for i, r in enumerate(ref):
            if not used[i] and close(m, r):
                used[i] = True
                break
        else:
            unmatched += 1
    return {"solids_in_step": len(ref), "named_leaves": len(mine),
            "leaves_not_matching_occt_placement": unmatched,
            "ok": len(ref) == len(mine) and unmatched == 0}


def load_steps(paths) -> Assembly:
    """Load one or more STEP files as one scene (e.g. an assembly plus a separately
    modelled moving body). Each file keeps its own placement cross-check."""
    if isinstance(paths, str):
        return load_step(paths)
    if not paths:
        raise SetupError("assembly = [] lists no STEP file")
    parts = [load_step(p, slot=i) for i, p in enumerate(paths, 1)]
    if len(parts) == 1:
        return parts[0]
    merged = Assembly(source=" + ".join(a.source for a in parts),
                      sha256=" + ".join(a.sha256 for a in parts),
                      root_label=" + ".join(a.root_label for a in parts),
                      files=[f for a in parts for f in a.files])
    for a in parts:
        merged.leaves.extend(a.leaves)
        merged.non_solid.extend(f"@{a.files[0][0]}:{p}" for p in a.non_solid)
    merged.load_check = {"ok": all(a.load_check["ok"] for a in parts),
                         "files": [{"file": a.source, "sha256": a.sha256, **a.load_check} for a in parts]}
    return merged
