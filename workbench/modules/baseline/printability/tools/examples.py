"""Original electronics tray and independent metrology shapes. All coordinates in mm."""
from build123d import (Box, Cylinder, Pos, Rot, Axis, Align, fillet, export_step, export_stl)
from pathlib import Path

C = (Align.CENTER,Align.CENTER,Align.MIN)

def box(x,y,z,a,b,c):
    return Pos(x,y,z)*Box(a,b,c,align=C)

def cyl(x,y,z,r,h):
    return Pos(x,y,z)*Cylinder(r,h,align=C)

def rounded(x,y,z,a,b,c,r):
    obj = box(x,y,z,a,b,c)
    return fillet(obj.edges().filter_by(Axis.Z),r)

def tray(revised=False):
    # Open sensor hub, USB port, paired vents and four PCB screw posts.
    s = rounded(0,0,0,84,54,18,5)-rounded(0,0,2,79.2,49.2,19,3)
    s -= box(-13,-26,5, 9 if revised else 18,7,7)
    if revised:
        s -= box(-13,-26,11,9,7,8)
    for x in [-32,32]:
        for y in [-18,18]:
            r = 3.4 if revised or x<0 else 2.1
            s = (s+cyl(x,y,2,r,10))-cyl(x,y,3,1.5,10)
    # Internal guide rails, shallow raised polarity marker and flexible locator.
    for y in [-11,11]:
        s += box(2,y,2,32,1.4 if revised else .56,7)
    w,h = (1.0,.6) if revised else (.32,.14)
    s += box(1,0,2,8,w,h)+box(1,0,2,w,8,h)
    s += cyl(22,0,2,1.8 if revised else .72,10 if revised else 15)
    for x in range(3,28,5):
        s -= rounded(x,-26,7,2.6,8,13 if revised else 7,1)
    if not revised:
        s -= Pos(-20,22,10)*Rot(90,0,0)*Cylinder(3.0,14)
    else:
        s -= cyl(-19,0,-1,3,5)
    return s.clean()

def coupon():
    s = box(0,0,0,50,24,2)
    for i,w in enumerate([.4,.6,.8,1,1.2]):
        s += box(-20+i*5,0,2,w,14,4)
    for i,d in enumerate([2,3,4]):
        s -= cyl(6+i*7,0,-1,d/2,5)
    return s.clean()

def fixtures():
    return {
        "wall":box(0,0,0,24,.6,10),
        "bridge":box(0,0,6,18,8,2)+box(-7.5,0,0,3,8,6)+box(7.5,0,0,3,8,6),
        "ledge":box(0,0,6,18,8,2)+box(-7.5,0,0,3,8,6),
        "cavity":box(0,0,0,18,16,14)-box(0,0,2,14,12,10),
        "fillet":rounded(0,0,0,16,12,6,2),
        "boss":cyl(0,0,0,2.1,9)-cyl(0,0,-1,1.5,11),
        "hole":box(0,0,0,18,8,12)-Pos(0,0,6)*Rot(90,0,0)*Cylinder(2,15),
        "tower":box(0,0,0,3,3,36),
        "relief":box(0,0,0,20,14,2)+box(0,0,2,.3,8,.13),
        "slope":Rot(0,30,0)*box(0,0,0,24,8,4),
    }

if __name__ == "__main__":
    out = Path(__file__).resolve().parents[1]/"samples"
    out.mkdir(exist_ok=True)
    for label,obj in [("Hub-A",tray()),("Hub-B",tray(True)),("Calibration",coupon())]:
        assert obj.is_valid and len(obj.solids()) == 1
        export_step(obj, str(out/(label+".step")))
        export_stl(obj, str(out/(label+".stl")),tolerance=.015,angular_tolerance=.12)
