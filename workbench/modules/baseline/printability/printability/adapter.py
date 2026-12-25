"""Standalone adapter for Phase 13 MeshBundle wire data. No Workbench imports or writes."""
from base64 import b64decode
import hashlib
import numpy as np
from .geometry import Part,MAX_TRIANGLES
from .analysis import Review


def review_bundle(bundle, solid_key, profile=None, priorities=None, cosmetic=None):
    """Use exactly the triangles being displayed. Do not infer STEP analytic parameters."""
    solids = [s for s in bundle["solids"] if s["key"]==solid_key]
    if not bundle["model_id"] or len(solids)!=1:
        raise ValueError("Need one identified solid in a current model")
    solid=solids[0]
    pos = np.frombuffer(b64decode(solid["positions"],validate=True),"<f4").reshape(-1,3)
    indices = np.frombuffer(b64decode(solid["indices"],validate=True),"<u4")
    if not len(indices) or len(indices)>3*MAX_TRIANGLES or indices.max()>=len(pos):
        raise ValueError("Invalid MeshBundle indices")
    face = np.zeros(len(indices)//3,dtype=int)
    start = 0
    for k,r in enumerate(solid["faces"],1):
        n=r["count"]
        if r["face_index"]!=k or start!=r["start"] or n<=0 or n%3:
            raise ValueError("Broken face ordering or range")
        face[start//3:(start+n)//3]=k
        start+=n
    if start!=len(indices):
        raise ValueError("Unmapped triangles")
    t=pos[indices].astype("d").reshape(-1,3,3)
    part=Part.__new__(Part)
    part._init("Workbench.mesh",t.tobytes(),0,t,dict(units="Workbench mm",sourceFace=face,
        parts=[solid_key],model_id=bundle["model_id"],solidKey=solid_key))
    result=Review(part).run(profile,priorities,cosmetic)
    result["binding"]=hashlib.sha256(repr((result["binding"],bundle["model_id"],solid_key)).encode()).hexdigest()
    return {"channel":"printability.advisories","model_id":bundle["model_id"],"key":solid_key,
            "report":result}


def focus(event,current_model_id,pose_key,finding_index):
    if event["model_id"]!=current_model_id:
        raise ValueError("Stale model")
    r=next(v for v in event["report"]["poses"] if v["key"]==pose_key)
    f=r["findings"][finding_index]
    return dict(key=event["key"],face_index=f["face"],point_mm=f["point"],build_rows=r["frame"])
