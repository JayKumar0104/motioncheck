"""Print pose comparisons. Findings are spatial advisories, never checker outcomes."""
import base64
import hashlib
import json
import numpy as np
from . import VERSION
from .sampling import Samples, rounds, annulus, bed_openings, roofs, towers, access
from .profile import validated, rank, WEIGHTS


def encode(array, dtype):
    return base64.b64encode(np.asarray(array,dtype=dtype).tobytes()).decode("ascii")


def frames(p):
    # Proper rotations. Rows transform a source point into build coordinates.
    for i,key in enumerate("ZXY"):
        d = np.eye(3)[(i+2)%3]
        for sign in (1,-1):
            z = d*sign
            x = np.eye(3)[i]
            yield ("+" if sign>0 else "−")+key, np.array([x,np.cross(z,x),z])
    areas = np.bincount(p.patch,weights=p.area)
    selected = []
    for j in np.argsort(-areas)[:25]:
        if areas[j]<p.area.sum()*.012:
            break
        n = -p.normal[np.flatnonzero(p.patch==j)[0]]
        if abs(n).max()>.998 or any(n@v>.998 for v in selected):
            continue
        x = np.cross(np.eye(3)[np.argmin(abs(n))],n)
        x /= np.linalg.norm(x)
        selected.append(n)
        yield f"Seat {len(selected)}",np.array([x,np.cross(n,x),n])
        if len(selected)==2:
            break


def settings(p,s,profile,cylinders):
    q = profile
    shared = []
    if not p.usable:
        shared.append(("integrity","Mesh needs review","Open edges, winding, volume, degenerate triangles or an invalid solid prevent reliable material queries.",
                      "Repair the source or re-export a single closed solid. Directional metrics are provisional.", "Topology"))
    if q["layer"] > q["nozzle"]*.8 or not .85*q["nozzle"] <= q["width"] <= 1.6*q["nozzle"]:
        shared.append(("process","Check line settings",f'Layer {q["layer"]} mm and width {q["width"]} mm on a {q["nozzle"]} mm nozzle.',
                       "Check the material preset. Review band is layer ≤ 80% and width 85–160% of nozzle.","Assumption"))
    return shared


class Review:
    def __init__(self, part, pitch=2):
        self.part = part
        self.s = Samples(part,pitch)
        self.cylinders = rounds(part)

    def run(self, profile=None, weights=None, cosmetic=None, display=True):
        p,s = self.part,self.s
        q = validated(profile)
        tags = sorted(set(cosmetic or []))
        if not all(type(i)==int and i in p.face for i in tags) or len(tags)>100:
            raise ValueError("Select up to 100 current face IDs")
        faces = np.isin(p.face,tags)
        base = settings(p,s,q,self.cylinders)
        poses = [self.pose(k,r,q,faces,base,display) for k,r in frames(p)]
        w = {**WEIGHTS,**(weights or {})}
        ranked = rank(poses,w)
        result = dict(schema="motioncheck.printability/1",version=VERSION,authority="advisory",
             part=p.info,profile=q,weights=w,cosmetic=tags,coverage=s.coverage,poses=ranked,
             minimum=s.probe(s.minimum(np.ones(len(s.src),dtype=bool))))
        bind = [p.info["sha256"],p.mapping,p.info["index"],q,w,tags,s.coverage,VERSION]
        result["binding"] = hashlib.sha256(json.dumps(bind,sort_keys=True).encode()).hexdigest()
        if display:
            result["display"] = dict(triangles=encode(p.t,"<f4"),face=encode(p.face,"<u4"),
                cells=encode(s.cells,"<f4"),source=encode(s.src,"<u4"),edge=encode(s.spacing,"<f4"),
                thickness=encode(np.where(np.isfinite(s.dist),s.dist,-1),"<f4"))
        return result

    def pose(self,key,frame,q,cosmetic,base,display):
        p,s = self.part,self.s
        x,y,z = frame
        coords = p.t@frame.T
        low,high = coords.min((0,1)),coords.max((0,1))
        dims = high-low
        dot = np.clip(p.normal@z,-1,1)
        bed = (coords[:,:,2].max(1) < low[2]+1e-5) & (dot<-.99999)
        contact = p.area[bed].sum()
        angle = np.rad2deg(np.arcsin(-dot))
        down = (angle > q["angle"]+.1) & ~bed
        span,axis,ends = roofs(p,s,frame,bed,q["layer"])
        bridging = np.isfinite(span)
        exposure = float(np.sum(np.maximum(-dot[down],0)*p.area[down]))
        other = down[s.src] & ~bridging
        support = np.zeros(len(s.src),dtype="u1")
        support[other]=1
        support[bridging]=2
        support[bed[s.src]]=3
        risk = cosmetic & (bed | down)
        findings = []
        def add(code,title,detail,action,method="Heuristic",ids=None,i=None,level="warning",**kwargs):
            ids = np.unique(ids).astype(int) if ids is not None else np.empty(0,int)
            if i is not None:
                t = int(s.src[i])
                point = s.xyz[i]
            elif len(ids):
                t = int(ids[p.area[ids].argmax()])
                point = p.centers[t]
            else:
                t = None
                point = (p.lo+p.hi)*.5
            f = dict(code=code,title=title,detail=detail,action=action,method=method,level=level,
                count=len(ids),triangle=t,face=int(p.face[t]) if t is not None else None,
                point=point.tolist(),**kwargs)
            if display:
                f["ids"] = encode(ids,"<u4")
            findings.append(f)
        for item in base:
            add(*item)
        limits = np.array([q["bedX"],q["bedY"],q["bedZ"]])
        fits = bool(np.all(dims<=limits+1e-6))
        if not fits:
            offender = int(np.argmax(dims-limits))
            far = np.flatnonzero(coords[:,:,offender].max(1)>low[offender]+limits[offender])
            add("volume","Build volume exceeded",
                f'{"XYZ"[offender]} extent {dims[offender]:.3f} mm exceeds {limits[offender]:g} mm in this pose.',
                "Rotate, split the part or specify another build volume.","Mesh bounds",far,level="violation")
        if contact < q["contact"]:
            add("contact","Limited bed contact",f'{contact:.2f} mm² coplanar vs {q["contact"]:g} mm² review threshold.',
                "Seat a broader flat face or evaluate a brim in the slicer.","Mesh area",np.flatnonzero(bed))
        if p.usable:
            side = abs(s.n@z)<.5
            wall = side & (s.dist<q["wall"]-1e-6)
            # Separate standing skins from shallow marking strokes when identifying a wall witness.
            substantial = np.ptp(coords[:,:,2],axis=1)[s.src] >= 2*q["layer"]
            small = side & (s.dist<q["width"]-1e-6)
            first = side & (s.xyz@z-low[2] < q["layer"]+1e-6) & (s.dist<q["firstWidth"]-1e-6)
            thin_z = (abs(s.n@z)>.9999) & (s.dist<q["layer"]*2-1e-6)
            for code,title,mask,limit,action in [
              ("wall","Thin walls & ribs",wall,q["wall"],"Thicken locally or add a return. Inspect actual wall paths at the marked location."),
              ("first","Fine first-layer detail",first,q["firstWidth"],"Check the first-layer preview for missing strokes. Widen the marking or move it off the bed."),
              ("detail","Fine strokes & details",small,q["width"],"Widen the stroke or rib beyond a line width. Check thin-wall handling in the slicer."),
              ("layers","Thin horizontal skin",thin_z,2*q["layer"],"Allow at least two layers or choose a smaller layer height.")]:
                i=s.minimum(mask & substantial) if code=='wall' else None
                if i is None:
                    i=s.minimum(mask)
                if i is not None:
                    add(code,title,f'≈ {s.dist[i]:.3f} mm at the marker vs {limit:.3f} mm guide. {int(mask.sum())} probes below it.',
                        action,"Sampled",np.unique(s.src[mask]),i,probe=s.probe(i))
                    if display:
                        findings[-1]["cells"] = encode(np.flatnonzero(mask),"<u4")
            for probe in s.corner_probes(z,q["wall"]):
                add("corner","Thin inside corner",f'≈ {probe["mm"]:.3f} mm on the corner bisector vs {q["wall"]:.3f} mm wall guide.',
                    "Move the pocket inward, add local stock or blunt the internal point. Check the mating part first.",
                    "Edge midpoint",probe["ids"],probe=probe)
                findings[-1].update(triangle=probe["triangle"],face=int(p.face[probe["triangle"]]),point=probe["origin"])
            # Shallow relief detection by Z span of an upright side, independent of backing thickness.
            ext = np.ptp(coords[:,:,2],axis=1)
            tiny = (abs(dot)<.02)&(ext>.025)&(ext<q["layer"]*2-1e-6)
            upright = np.flatnonzero(tiny)
            if len(upright):
                # Reject short triangulation fragments on taller coplanar faces.
                top = np.full(len(dot),-np.inf)
                bottom = np.full(len(dot),np.inf)
                np.maximum.at(top,p.patch,coords[:,:,2].max(1))
                np.minimum.at(bottom,p.patch,coords[:,:,2].min(1))
                relief = (top-bottom)[p.patch]
                upright = upright[relief[upright]<q["layer"]*2-1e-6]
                if len(upright):
                    shortest=upright[relief[upright].argmin()]
                    cell=int(np.flatnonzero(s.src==shortest)[0])
                    add("relief","Shallow relief or lettering",
                        f'Short upright patches rise as little as {relief[upright].min():.3f} mm. Two layers span {2*q["layer"]:.3f} mm.',
                        "Raise embossed text or deepen recesses. Confirm the layer preview retains the shape.",
                        "Heuristic",upright,cell)
            caps = np.flatnonzero(dot>.99999)
            islands = []
            if len(caps):
                top_ids = np.unique(p.patch[caps])
                # Require a perimeter of exiting vertical sides around a small horizontal patch.
                a,b = p.adj.T
                steps = np.r_[np.c_[a,b],np.c_[b,a]]
                steps = steps[(dot[steps[:,0]]>.99999)&(abs(dot[steps[:,1]])<.2)]
                patches = p.patch[steps[:,0]]
                area = np.bincount(p.patch,weights=p.area)
                for j in top_ids[area[top_ids] < (q["width"]*2)**2]:
                    side_ids = steps[patches==j,1]
                    if len(side_ids)<3:
                        continue
                    cap = np.flatnonzero(p.patch==j)
                    size = np.ptp(coords[cap].reshape(-1,3),axis=0)[:2]
                    if max(size)<2*q["width"] and min(size)<q["width"] and (coords[cap,:,2].max()-coords[side_ids,:,2].min())>.025:
                        islands.append(cap)
                if islands:
                    add("island","Small isolated tips",f'{len(islands)} small horizontal caps narrower than one line in at least one bed axis.',
                        "Enlarge the tip or merge it into a nearby rib. Check the last few toolpath layers.",
                        "Heuristic",np.concatenate(islands))
            posts = towers(p,frame,low[2],q["aspect"])
            if posts:
                ratio,ids,rise,width = posts[0]
                add("slender","Slender feature",f'{len(posts)} cap candidates. Tallest ratio {ratio:.1f}× from {rise:.2f} mm rise over {width:.2f} mm cap width.',
                    "Widen the foot, brace the post or reduce its upright length.",ids=ids)
            holes = bed_openings(p,bed,frame)
            if holes:
                influence = ("Spread is unknown." if q["spread"] is None else
                             f'Your spread scenario consumes {2*q["spread"]:.3f} mm across opposite edges.')
                add("foot","First-layer openings",f'{len(holes)} inner bed contours. {influence}',
                    "Check existing lead-ins. Compare a flared entrance with a calibration coupon before changing fit.",
                    "Mesh contours",np.concatenate(holes))
            if (p.vol<0).any():
                voids = np.flatnonzero(p.vol<0)
                ids = np.flatnonzero(np.isin(p.shell,voids))
                add("cavity","Closed internal shell",f'{len(voids)} inward shell(s), {abs(p.vol[voids].sum()):.2f} mm³ signed void magnitude.',
                    "Section the cavity. Provide support removal access or split the housing. Check shell winding.",
                    "Shell topology",ids)
            blocked = access(p,s,np.flatnonzero(down[s.src]))
            if len(blocked):
                add("access","Restricted support access",f'{len(blocked)} underside probes lack a clear outward ray in the tested directions.',
                    "Inspect with a section. Reorient, add an opening or design a self-supporting roof.",
                    "26-direction test",s.src[blocked],blocked[0])
        if other.any():
            ids = np.unique(s.src[other])
            j = np.flatnonzero(other)
            i = j[s.area[j].argmax()]
            add("overhang","Unsupported faces",
                f'{s.area[other].sum():.1f} mm² surface beyond {q["angle"]:g}° from vertical without a detected two-sided span.',
                "Turn the face upward or replace the shelf with a chamfer. Check support access.",
                "Facet normals",ids,i)
        bridge = float(span[bridging].max()) if bridging.any() else 0.
        if bridging.any():
            i = np.flatnonzero(bridging)[span[bridging].argmax()]
            direction = frame[axis[i]]
            points = [(s.xyz[i]-ends[i,0]*direction).tolist(),(s.xyz[i]+ends[i,1]*direction).tolist()]
            add("bridge","Bridge span",f'≈ {bridge:.2f} mm longest sampled shorter span vs {q["bridge"]:g} mm guide.',
                "Inspect strand direction and anchoring. Shorten the opening, use an arch or rotate the roof.",
                "Sampled bearings",s.src[bridging],i,level="warning" if bridge>q["bridge"]+1e-6 else "note",line=points)
        bore_cost=0.
        for h in self.cylinders:
            if not h["inner"]:
                continue
            ids,diam = h["ids"], 2*h["radius"]
            tilt = float(np.degrees(np.arccos(np.clip(abs(h["axis"]@z),0,1))))
            bore_cost += np.sin(np.radians(tilt))**2
            method = h["source"]
            prefix = "≈ " if method.startswith("mesh") else ""
            if tilt > 30:
                add("hole","Horizontal bore" if tilt>85 else "Inclined bore",
                    f'{prefix}Ø{diam:.2f} mm · axis {tilt:.1f}° from build up. The crown may flatten.',
                    "Orient the axis vertically or use a teardrop crown. Gauge the printed opening.",method,ids)
            if diam < q["hole"]:
                add("small_hole","Small hole",f'{prefix}Ø{diam:.3f} mm below {q["hole"]:g} mm guide.',
                    "Gauge the bore on a coupon or allow for a finishing operation.",method,ids)
            outer = annulus(h,self.cylinders)
            if outer:
                gap = outer["radius"]-h["radius"]
                if gap<q["boss"]-1e-6:
                    cad = method=="CAD cylinder"
                    detail = "CAD radii, axial overlap only"
                    if not cad:
                        step=max(h["step"],outer["step"])
                        error=max(h["residual"],outer["residual"])
                        detail=(f'Ring fit · max arc step {step:.3f} mm, max radial residual {error:.5f} mm. '
                                'Source chord error unknown. Interrupted walls and offset axes can bias this.')
                    add("boss","Thin screw boss",f'{prefix}{gap:.3f} mm radial difference vs {q["boss"]:g} mm boss guide.',
                        "Increase the post diameter or add gussets. Confirm fastener clearance and surrounding material.",
                        method,np.r_[ids,outer["ids"]], radial=gap,
                        radialBasis=detail)
            elif p.usable:
                i = s.minimum(np.isin(s.src,ids))
                if i is not None and s.dist[i]<q["boss"]-1e-6:
                    add("skin","Thin bore surround",f'≈ {s.dist[i]:.3f} mm radial probe vs {q["boss"]:g} mm guide.',
                        "Move the bore away from the free edge or reinforce the wall.","Sampled",ids,i,probe=s.probe(i))
        if risk.any():
            add("cosmetic","Finish at risk",f'{p.area[risk].sum():.2f} mm² of marked faces on the bed or beyond the overhang limit.',
                "Compare orientations with the marked surface facing up.","Declared",np.flatnonzero(risk))
        row = dict(key=key,frame=frame.tolist(),low=low.tolist(),size=dims.tolist(),fits=fits,
            height=float(dims[2]),contact=float(contact),exposure=exposure,bridge=bridge,holes=float(bore_cost),
            cosmetic=float(p.area[risk].sum()),findings=findings)
        if display:
            row["support"] = encode(support,"u1")
        return row
