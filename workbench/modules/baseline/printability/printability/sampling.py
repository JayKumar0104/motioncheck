"""Bounded, adaptive surface probing and feature extraction in the source frame."""
import numpy as np
from .geometry import components, groups
from .rays import Rays


def cells(part, pitch=2., budget=135000):
    # Independent longest-edge bisection keeps each cell inside exactly one source triangle.
    t, src = part.t.copy(), np.arange(len(part.t))
    for _ in range(12):
        if len(t) >= budget:
            break
        edge_lengths = np.linalg.norm(t-np.roll(t,-1,axis=1),axis=2)
        longest = edge_lengths.max(1)
        cross = lengths(np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]))
        # A long sliver gets one sample per at most 4 target lengths unless
        # the total budget intervenes. Always report actual, not requested size.
        ids = np.flatnonzero((longest > pitch) & ((cross > .25*pitch*pitch) | (longest > 4*pitch)))
        if not len(ids):
            break
        if len(ids) > budget-len(t):
            ids = ids[np.argsort(-longest[ids],kind="stable")[:budget-len(t)]]
        ei = edge_lengths[ids].argmax(1)
        a,b,c = [t[ids, (ei+i)%3] for i in range(3)]
        m = (a+b)*.5
        t[ids] = np.stack((a,m,c),axis=1)
        t = np.concatenate([t,np.stack((m,b,c),axis=1)])
        src = np.r_[src,src[ids]]
    return t, src


def lengths(x):
    return np.linalg.norm(x,axis=-1)


class Samples:
    def __init__(self, p, pitch=2):
        if not .1 <= pitch <= 20:
            raise ValueError("Target probe pitch must be 0.1 to 20 mm")
        self.rays = Rays(p.t)
        self.cells,self.src = cells(p,pitch)
        self.xyz = self.cells.mean(1)
        self.n = p.normal[self.src]
        self.spacing = lengths(self.cells-np.roll(self.cells,1,axis=1)).max(1)
        self.area = lengths(np.cross(self.cells[:,1]-self.cells[:,0],self.cells[:,2]-self.cells[:,0]))*.5
        if p.usable:
            dist,hit = self.rays(self.xyz,-self.n)
            self.opposition = -(p.normal[hit]*self.n).sum(1)
            dist[(self.opposition < .75) | (hit<0)] = np.inf
        else:
            dist = np.full(len(self.xyz),np.inf)
            self.opposition = np.zeros(len(dist))
        self.dist = dist
        valid = np.isfinite(dist)
        self.corners = self.corner_depths(p) if p.usable else None
        self.coverage = dict(target=pitch, maxEdge=float(self.spacing.max()),
           p95Edge=float(np.percentile(self.spacing,95)), cells=len(dist), valid=int(valid.sum()),
           areaPercent=100*self.area[valid].sum()/self.area.sum(),
           method="Inward normal to first surface, opposing cosine ≥ 0.75. One centroid per cell.",
           uncertainty="No guaranteed error bound. Corners, oblique exits, curvature and missed strips bias local width. "
                       "Edge size reports spatial resolution, not ± accuracy. " +
                       ("STEP target chord 0.025 mm per skin, not a tolerance." if "deflection" in p.info
                        else "Source mesh chord error unknown."))

    def corner_depths(self,p):
        a,b = p.adj.T
        dot = (p.normal[a]*p.normal[b]).sum(1)
        concave = (p.normal[a]*(p.centers[b]-p.centers[a])).sum(1)>1e-7
        keep = (dot>-.5)&(dot<.9)&concave
        ea,eb = p.vertices[p.edge[keep]].transpose(1,0,2)
        center = (ea+eb)/2
        inward = -p.normal[a[keep]]-p.normal[b[keep]]
        inward /= lengths(inward)[:,None]
        dist,hit = self.rays(center,inward)
        opposition = (p.normal[hit]*inward).sum(1)
        dist[(hit<0)|(opposition<.75)] = np.inf
        return dict(dist=dist,cos=opposition,center=center,inward=inward,hit=hit,edge=eb-ea,
                    pair=p.adj[keep])

    def corner_probes(self,z,limit):
        c=self.corners
        size=lengths(c["edge"])
        take=np.flatnonzero((c["dist"]<limit-1e-6)&(size>.025)&(abs(c["edge"]@z)>.995*size))
        for j in take[np.argsort(c["dist"][take])][:24]:
            origin=c["center"][j]
            yield dict(mm=float(c["dist"][j]),triangle=int(c["pair"][j,0]),
                ids=[*c["pair"][j].tolist(),int(c["hit"][j])],
                origin=origin.tolist(),end=(origin+c["dist"][j]*c["inward"][j]).tolist(),
                edge=float(size[j]),exitCosine=float(c["cos"][j]),
                uncertainty="One bisector ray at the midpoint of this edge. Along-edge changes can be missed. "+
                    self.coverage["uncertainty"])

    def minimum(self, mask):
        idx = np.flatnonzero(mask & np.isfinite(self.dist))
        return int(idx[self.dist[idx].argmin()]) if len(idx) else None

    def probe(self, i):
        if i is None or not np.isfinite(self.dist[i]):
            return None
        return dict(mm=float(self.dist[i]), cell=int(i), triangle=int(self.src[i]),
             origin=self.xyz[i].tolist(), end=(self.xyz[i]-self.n[i]*self.dist[i]).tolist(),
             edge=float(self.spacing[i]), exitCosine=float(self.opposition[i]),
             uncertainty=self.coverage["uncertainty"])


def rounds(p):
    """STEP cylindrical surfaces, or fitted near-complete circular mesh bands."""
    detected = []
    def add(ids,axis,center,r,source):
        n = p.normal[ids]
        offsets = p.centers[ids]-center
        radial = offsets - (offsets@axis)[:,None]*axis
        sign = np.median((n*radial).sum(1))
        z = (p.t[ids]-center)@axis
        detected.append(dict(ids=ids,axis=axis,center=center,radius=float(r),inner=bool(sign<0),
                              source=source,mid=center+axis*(z.max()+z.min())/2, length=float(np.ptp(z))))
    if "kinds" in p.info:
        for c in p.cylinders:
            ind = np.flatnonzero(p.face == c["face"])
            if len(ind) and c["sweep"] >= 1.8*np.pi:
                add(ind,c["axis"],c["center"],c["radius"],"CAD cylinder")
        return detected
    for axis in np.eye(3):
        transverse = np.where(axis==0)[0]
        vertical = abs(p.normal@axis)<1.e-4
        a,b = p.adj.T
        keep = vertical[a]&vertical[b]&((p.normal[a]*p.normal[b]).sum(1)>.84)
        for ids in groups(components(len(p.t),p.adj[keep]),minimum=16):
            pts = p.t[ids].reshape(-1,3)[:,transverse]
            mean = pts.mean(0)
            xy = pts-mean
            sol = np.linalg.lstsq(np.c_[2*xy,np.ones(len(xy))],(xy*xy).sum(1),rcond=None)[0]
            xy -= sol[:2]
            radii = lengths(xy)
            r = radii.mean()
            angles = np.sort(np.arctan2(xy[:,1],xy[:,0]))
            if r < .02 or np.ptp(radii)>max(.002,r*.002) or np.diff(np.r_[angles,angles[0]+2*np.pi]).max()>.59:
                continue
            center = np.zeros(3)
            center[transverse] = mean+sol[:2]
            add(ids,axis,center,r,"mesh circle fit")
            detected[-1].update(step=float(r*np.diff(np.r_[angles,angles[0]+2*np.pi]).max()),
                                residual=float(np.max(abs(radii-r))))
    return detected


def annulus(hole, cylinders):
    choices = []
    for c in cylinders:
        if c["inner"] or c["radius"]<=hole["radius"] or abs(c["axis"]@hole["axis"])<.99999:
            continue
        delta = c["mid"]-hole["mid"]
        axial = delta@hole["axis"]
        if lengths(delta-axial*hole["axis"])>.003 or abs(axial)>=(c["length"]+hole["length"])*.5-.01:
            continue
        choices.append(c)
    return min(choices,key=lambda c:c["radius"],default=None)


def roofs(p,s,frame,bed,layer):
    # Check two bearings just below a flat underside, and require roof continuity above it.
    x,y,z = frame
    flat = (p.normal@z < -.99999) & ~bed
    ids = np.flatnonzero(flat[s.src])
    spans = np.full(len(s.xyz),np.inf)
    direction = np.zeros(len(s.xyz),dtype=int)
    ends = np.zeros((len(s.xyz),2))
    if len(ids) and p.usable:
        delta = min(.5*layer,.12)
        for k,axis in enumerate((x,y)):
            pairs = []
            for sign in (-1,1):
                reach,idx = s.rays(s.xyz[ids]-delta*z,axis*sign)
                ceiling,_ = s.rays(s.xyz[ids]+.002*z,axis*sign)
                bearing = ((p.normal[idx]@axis)*sign < -.25) & (ceiling+.003>=reach) & (idx>=0)
                pairs.append(np.where(bearing,reach,np.inf))
            width = pairs[0]+pairs[1]
            use = width < spans[ids]
            take = ids[use]
            spans[take] = width[use]
            ends[take] = np.stack(pairs,axis=1)[use]
            direction[take] = k
    return spans, direction, ends


def bed_openings(p,bed,frame):
    """Find positively wound inner boundaries viewed from above a downward bed face."""
    if not bed.any():
        return []
    ids = np.flatnonzero(bed)
    ind = p.ind[ids]
    edges = np.stack([ind,np.roll(ind,-1,axis=1)],axis=-1).reshape(-1,2)
    _,idx,count = np.unique(np.sort(edges,axis=1),axis=0,return_index=True,return_counts=True)
    edge_ids = idx[count==1]
    contour = edges[edge_ids]
    labels = components(len(p.vertices),contour)[contour[:,0]]
    a,b = (p.vertices[contour]@frame[:2].T).transpose(1,0,2)
    areas = .5*(a[:,0]*b[:,1]-a[:,1]*b[:,0])
    return [np.unique(ids[edge_ids[g]//3]) for g in groups(labels,3) if areas[g].sum()>.001]


def towers(p,frame,bed_z,aspect):
    # Estimate exposed height from cap-adjacent side faces, excluding nearby shorter steps.
    n = p.normal@frame[2]
    a,b = p.adj.T
    links = np.r_[np.c_[a,b],np.c_[b,a]]
    links = links[(n[links[:,0]]>.99999)&(abs(n[links[:,1]])<.2)]
    result = []
    if len(links):
        for group in groups(p.patch[links[:,0]]):
            cap = np.flatnonzero(p.patch == p.patch[links[group[0],0]])
            pts = p.t[cap].reshape(-1,3) @ frame.T
            width = max(.0001,np.ptp(pts[:,:2],axis=0).min())
            walls = links[group,1]
            rise = pts[:,2].max() - max(bed_z,np.median((p.t[walls]@frame[2]).min(1)))
            if rise >= 2 and rise/width > aspect:
                result.append((rise/width, cap, rise, width))
    return sorted(result, key=lambda x:-x[0])


def access(p,s,idx):
    """No straight extraction direction in a sparse outward hemisphere is only an indicator."""
    ids = idx[np.argsort(-s.area[idx])[:4000]]
    if not len(ids):
        return ids
    pts = s.xyz[ids] + .0005*s.n[ids]
    blocked = np.ones(len(ids),dtype=bool)
    for v in np.array(np.meshgrid(*([[-1.,0.,1.]]*3))).reshape(3,-1).T:
        if np.any(v):
            v = v/np.linalg.norm(v)
            check = np.flatnonzero(blocked & (s.n[ids]@v > .08))
            if len(check):
                _,hit = s.rays(pts[check],v)
                blocked[check[hit<0]] = False
    return ids[blocked]
