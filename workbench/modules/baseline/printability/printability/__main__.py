import argparse
import json
from pathlib import Path
from .analysis import Review
from .geometry import Part

def main():
    ap=argparse.ArgumentParser(prog="printability")
    subs=ap.add_subparsers(dest="task",required=True)
    server=subs.add_parser("serve")
    server.add_argument("--port",type=int,default=8976)
    check=subs.add_parser("inspect")
    check.add_argument("file",type=Path)
    check.add_argument("--units",choices=["mm","cm","in","m"])
    check.add_argument("--index",type=int,default=0)
    check.add_argument("--pitch",type=float,default=2)
    check.add_argument("--profile",type=Path)
    check.add_argument("--weights",type=json.loads)
    check.add_argument("--cosmetic",type=int,nargs="*")
    check.add_argument("--display",action="store_true")
    args=ap.parse_args()
    if args.task=="serve":
        from .server import serve
        serve(args.port)
    else:
        part=Part(args.file.name,args.file.read_bytes(),args.units,args.index)
        data=Review(part,args.pitch).run(json.loads(args.profile.read_text()) if args.profile else None,
                                        args.weights,args.cosmetic,args.display)
        print(json.dumps(data,allow_nan=False,indent=2))

if __name__=="__main__":
    main()
