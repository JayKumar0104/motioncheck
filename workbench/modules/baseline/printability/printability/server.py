"""Single-user loopback review. One active analysis, no persistent upload or results cache."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import BoundedSemaphore
import mimetypes
import json
import gzip
from urllib.parse import unquote,urlsplit
from .geometry import Part, MAX_BYTES
from .analysis import Review
from .profile import BASE, DEFAULT, PETG

FILES={"/"+f.relative_to(BASE/"web").as_posix():f for f in (BASE/"web").rglob("*") if f.is_file()}
FILES.update({"/samples/"+f.name:f for f in (BASE/"samples").glob("*") if f.suffix in [".step",".stl"]})
FILES["/"]=FILES["/index.html"]
LOCK=BoundedSemaphore(1)


class Handler(BaseHTTPRequestHandler):
    def local(self):
        host=self.headers.get("Host")
        return (host in {f"localhost:{self.server.server_port}",f"127.0.0.1:{self.server.server_port}"}
                and self.headers.get("Origin","http://"+host)=="http://"+host)

    def send(self,code,data,kind="application/json"):
        self.send_response(code)
        if len(data)>30000 and "gzip" in self.headers.get("Accept-Encoding","") and "font" not in kind:
            data=gzip.compress(data,compresslevel=2)
            self.send_header("Content-Encoding","gzip")
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Content-Type",kind)
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.local():
            return self.send_error(403)
        path=urlsplit(self.path).path
        if path=="/petg":
            return self.send(200,json.dumps(PETG).encode())
        if path=="/profile":
            return self.send(200,json.dumps(DEFAULT).encode())
        if path not in FILES:
            return self.send_error(404)
        f=FILES[path]
        self.send(200,f.read_bytes(),mimetypes.guess_type(str(f))[0] or "application/octet-stream")

    def do_POST(self):
        if self.path!="/inspect" or not self.local() or not self.headers.get("X-Review"):
            return self.send_error(403)
        if not LOCK.acquire(False):
            return self.send(409,b'{"error":"Review busy. Try again shortly."}')
        try:
            self.connection.settimeout(45)
            size=int(self.headers["Content-Length"])
            if not 1<=size<=MAX_BYTES:
                raise ValueError("Choose a file up to 32 MiB")
            opt=json.loads(unquote(self.headers["X-Review"]))
            part=Part(opt["name"],self.rfile.read(size),opt.get("units"),opt.get("index",0))
            data=Review(part,float(opt.get("pitch",2))).run(opt.get("profile"),opt.get("weights"),opt.get("cosmetic"))
            self.send(200,json.dumps(data,separators=(",",":"),allow_nan=False).encode())
        except (BrokenPipeError,ConnectionResetError):
            pass
        except Exception as e:
            self.send(422,json.dumps({"error":str(e)[:250] or "Unable to review this geometry"}).encode())
        finally:
            LOCK.release()


def serve(port):
    with ThreadingHTTPServer(("127.0.0.1",port),Handler) as httpd:
        print(f"MotionCheck Printability · http://127.0.0.1:{httpd.server_port}/",flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
