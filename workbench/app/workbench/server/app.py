"""MotionCheck Workbench HTTP server (phase11/SPEC.md 1, 2). Lead-owned.

Python standard library only (plus the checker's own packages, which the geometry modules import). Binds 127.0.0.1.
Every /api call must carry the per-launch token (header X-MC-Token, or ?token= for /api/file links opened in a new
tab), and the Host header must name 127.0.0.1 or localhost. Together these keep other web pages in the same browser
from driving the server (DNS rebinding, cross-site requests).

Run with bin/motioncheck-app.
"""
from __future__ import annotations

import argparse
import errno
import hashlib
import hmac
import importlib
import json
import mimetypes
import os
import secrets
import socketserver
import sys
import threading
import time
import traceback
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import jobs as jobs_mod

REPO = Path(__file__).resolve().parents[2]
DIST = REPO / "workbench" / "web" / "dist"
APP_HOME = Path(os.environ.get("MOTIONCHECK_APP_HOME", Path.home() / ".motioncheck-app"))
IMPORTS = APP_HOME / "imports"
MAX_UPLOAD = 512 * 1024 * 1024
MAX_JSON_BODY = 16 * 1024 * 1024
LISTABLE = {".step": "step", ".stp": "step", ".toml": "toml", ".json": "json", ".html": "html"}
UPLOADABLE = {".step", ".stp", ".toml", ".json"}
SERVABLE = {".html": "text/html; charset=utf-8", ".json": "application/json", ".step": "application/octet-stream",
            ".stp": "application/octet-stream"}
CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; font-src 'self' data:; worker-src 'self' blob:; frame-ancestors 'self'; "
       "base-uri 'none'; form-action 'none'")



def _package_version():
    import workbench
    return workbench.__version__

class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _module(name):
    """Lane modules are imported lazily, so the server starts (and says what is missing) before every lane lands."""
    try:
        return importlib.import_module(f"workbench.server.{name}")
    except ImportError as e:
        raise ApiError(503, "module_unavailable", f"workbench.server.{name} is not available: {e}")


def _tool_version():
    try:
        from motioncheck import cli  # noqa: F401
        mod = importlib.import_module("motioncheck.project")
        t = mod._tool() if hasattr(mod, "_tool") else {}
        return t.get("version", "?"), t.get("kernel", "?")
    except Exception:  # noqa: BLE001 - informational only
        return "?", "?"


# ------------------------------------------------------------------------------------------------ path policy
def _hidden_component(p: Path) -> bool:
    """True when any component after the home folder is hidden (e.g. ~/.ssh), except the app's own folder."""
    try:
        rel = p.resolve().relative_to(APP_HOME.resolve())
        return any(part.startswith(".") for part in rel.parts)
    except ValueError:
        pass
    return any(part.startswith(".") for part in p.resolve().parts[1:])


def _writable(path, what="write"):
    """phase13/SPEC.md J5: shipped examples and hardware projects are never written by the application. Phase 14
    (visual review F3): a location the user cannot write is refused here with the reason, never as an HTTP 500."""
    from . import workspace
    why = workspace.read_only_reason(path)
    if why:
        raise ApiError(403, "read_only", f"Cannot {what}: {why}")
    q = Path(path)
    while not q.exists() and q.parent != q:
        q = q.parent
    target = q if q.is_dir() else q.parent
    if not os.access(target, os.W_OK) or (not os.access(path, os.W_OK) and Path(path).exists()):
        raise ApiError(403, "read_only", f"Cannot {what}: {Path(path).name} is in a folder this account cannot write "
                                         "(read-only on disk)")


def _with_ro(doc, path):
    from . import workspace
    if isinstance(doc, dict):
        doc["read_only"] = workspace.read_only_reason(path)
    return doc


def _safe_path(raw, *, must_exist=True, kinds=None, snapshot=None) -> Path:
    """The resolved path of a request's path, inside the server's path policy. Phase 17: with a `snapshot`
    (custody.Snapshot) the path is resolved once for the whole request, in that snapshot, under the name the caller
    gave: a link that leads elsewhere later is then a difference, not a second file."""
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise ApiError(400, "bad_path", "a path is required")
    p = Path(os.path.expanduser(raw))
    if not p.is_absolute():
        raise ApiError(400, "bad_path", f"an absolute path is required: {raw}")
    p = p.resolve() if snapshot is None else Path(snapshot.resolve(os.path.expanduser(raw)))
    if _hidden_component(p):
        raise ApiError(403, "hidden_path", f"hidden folders are not served: {p}")
    if must_exist and not p.exists():
        raise ApiError(404, "not_found", f"no such file or folder: {p}")
    if kinds is not None and p.is_file() and p.suffix.lower() not in kinds:
        raise ApiError(415, "bad_kind", f"not a {'/'.join(sorted(kinds))} file: {p.name}")
    return p


# ------------------------------------------------------------------------------------------------ examples
def examples():
    ex = REPO / "workbench" / "examples"
    out = []

    def add(entry):
        files = entry["files"]
        paths = list(files.get("step", [])) + list(files.get("results", [])) + \
            ([files["folder"]] if files.get("folder") else [])
        for k in ("project", "comparison"):
            if files.get(k):
                paths.append(files[k])
        if all(Path(p).exists() for p in paths):
            out.append(entry)

    d = ex / "designer"
    add({"id": "designer", "title": "Designer: module lowered into a bay",
         "description": "Lowered straight down, the module hits a cable clip halfway. In revision B the clip is shorter.",
         "kind": "move",
         "files": {"step": [str(d / "designer_revA.step")], "project": str(d / "designer.toml"),
                   "results": [str(d / "revA.json"), str(d / "revB.json")], "comparison": str(d / "A_to_B.json")}})
    e = ex / "enclosure" / "enclosure"
    add({"id": "enclosure", "title": "Hinged enclosure door",
         "description": "The door opens to 105 degrees. A lug inside catches after 17 degrees; the repaired one turns freely.",
         "kind": "swing",
         "files": {"step": [str(e / "enclosure_source.step")], "project": str(e / "enclosure.toml"),
                   "results": [str(e / n) for n in ("enclosure_source.json", "enclosure_interior.json",
                                                    "enclosure_repaired.json", "enclosure_short_swing.json",
                                                    "enclosure_door_closed.json", "enclosure_axis_off.json",
                                                    "enclosure_no_interface.json")],
                   "comparison": str(e / "enclosure_interior_to_repaired.json")}})
    sp = REPO / "examples" / "phase12" / "sensor_pod"
    add({"id": "sensor_pod", "title": "Sensor pod: two problems to find",
         "description": "A lid rib is 0.2 mm from a connector, and a boss blocks the battery. (Its screws are too long; not checked here.)",
         "kind": "move",
         "files": {"step": [str(sp / "sensor_pod_revA.step")], "project": str(sp / "sensor_pod.toml"), "results": []}})
    fl = REPO / "examples" / "phase13" / "field_logger"
    if (fl / "field_logger_revA.step").exists():
        proj = fl / "field_logger.toml"
        add({"id": "field_logger", "title": "Field logger enclosure",
             "description": "A board, a USB-C socket, a tall capacitor and screws in one housing, with five mistakes to find.",
             "kind": "move",
             "files": {"step": [str(fl / "field_logger_revA.step")], "results": [],
                       **({"project": str(proj)} if proj.exists() else {})}})
    cg = REPO / "examples" / "cartridge"              # Phase 15 (W3 example, W2 catalog entry): synthetic
    if (cg / "cartridge.toml").is_file() and (cg / "cartridge_revA.step").is_file():
        add({"id": "cartridge", "title": "Sensor cartridge",
             "description": "Pulled 50 mm straight out, the cartridge catches on a latch. In revision B the latch is shorter.",
             "kind": "move",
             "files": {"step": [str(cg / "cartridge_revA.step")], "project": str(cg / "cartridge.toml"),
                       "results": []}})
    q = ex / "quickstart"
    add({"id": "quickstart", "title": "Quick example",
         "description": "A lid lifts off its two pads, and a 1.8 mm card goes into a slot that is only 2.0 mm wide.",
         "kind": "lift_off",
         "files": {"step": [str(REPO / "examples" / "quickstart" / "quickstart.step")],
                   "project": str(REPO / "examples" / "quickstart" / "quickstart.toml"),
                   "results": [str(q / "result.json")]}})
    return out


# ------------------------------------------------------------------------------------------------ handler
#: a request, or a file that it names, with a list where a name belongs, or without a field. It does not say that nothing was done: that is not known here
ODD_VALUE = ("this request, or a file that it names, holds a value of another kind than expected here, or lacks one. The server's log "
             "has the details")
#: what a path can be instead of the file that was expected: (error, status, code, words)
FILE_TROUBLE = ((IsADirectoryError, 400, "not_a_file", "this is a folder, and a file is expected here"),
                (NotADirectoryError, 400, "not_found", "a folder on this path is a file"),
                (FileNotFoundError, 404, "not_found", "there is no such file"),
                (PermissionError, 403, "not_readable", "the Mac does not allow this file to be read or written"))


class Handler(BaseHTTPRequestHandler):
    server_version = "MotionCheckWorkbench/0.1"
    protocol_version = "HTTP/1.1"

    # quiet access log; errors still go to stderr
    def log_message(self, fmt, *args):
        if getattr(self.server, "verbose", False):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    # ---- plumbing
    def _send(self, status, body: bytes, ctype: str, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        if getattr(self, "close_connection", False):
            # visual review F4: a connection the server will close is announced, so no client reuses it
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, status=200):
        body = json.dumps(obj, allow_nan=False, separators=(",", ":")).encode()
        self._send(status, body, "application/json", {"Cache-Control": "no-store"})

    def _error(self, status, code, message):
        # an error may leave part of the request body unread: never reuse this connection
        self.close_connection = True
        self._json({"error": {"code": code, "message": message}}, status)

    def _host_ok(self):
        host = (self.headers.get("Host") or "").strip().lower()
        if host.startswith("["):
            name = host.split("]")[0] + "]"
        else:
            name = host.rsplit(":", 1)[0] if ":" in host else host
        return name in ("127.0.0.1", "localhost")

    def _token_ok(self, query):
        want = self.server.token
        got = self.headers.get("X-MC-Token") or ""
        if not got and self.path.startswith("/api/file"):
            got = (query.get("token") or [""])[0]
        return bool(got) and hmac.compare_digest(got.encode(), want.encode())

    def _drain_body(self):
        """Phase 14 (visual review F4): every POST body is consumed exactly once, before routing, so a route that does
        not need its body (a cancel) never leaves bytes that the next request on a keep-alive connection would parse."""
        if getattr(self, "_raw_body", None) is not None:
            return self._raw_body
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n > MAX_JSON_BODY:
            self._raw_body = b""
            self.close_connection = True
            raise ApiError(413, "too_large", "request body too large")
        self._raw_body = self.rfile.read(n) if n > 0 else b""
        return self._raw_body

    def _body_json(self):
        raw = self._drain_body()
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError(400, "bad_json", "the request body is not JSON")

    # ---- verbs
    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._error(405, "method", "method not allowed")

    do_DELETE = do_PATCH = do_PUT

    def do_OPTIONS(self):
        # No CORS: the app is same-origin. A preflight from another origin gets no allow headers.
        self._send(204, b"", "text/plain")

    def _dispatch(self, method):
        url = urlparse(self.path)
        query = parse_qs(url.query)
        path = url.path
        if not self._host_ok():
            return self._error(421, "bad_host", "the Host header must be 127.0.0.1 or localhost")
        try:
            if path.startswith("/api/"):
                self._raw_body = None
                if method == "POST" and not path.startswith("/api/fs/upload"):
                    self._drain_body()                    # F4: always consumed (uploads stream their own body)
                if not self._token_ok(query):
                    return self._error(403, "bad_token", "missing or wrong session token")
                return self._api(method, path, query)
            if method != "GET":
                return self._error(405, "method", "method not allowed")
            return self._static(path)
        except ApiError as e:
            return self._error(e.status, e.code, e.message)
        except SystemExit as e:  # motioncheck.errors.SetupError subclasses SystemExit
            msg = getattr(e, "message", None) or str(e)
            nxt = getattr(e, "next_step", None)
            return self._error(400, getattr(e, "reason_code", "setup_error"), msg + (f" Next step: {nxt}" if nxt else ""))
        except (LookupError, TypeError, AttributeError) as e:
            if type(e) is LookupError:                    # raised here on purpose, with a sentence of its own
                return self._error(400, "bad_request", str(e))
            traceback.print_exc()                         # Python's own words ("unhashable type: 'dict'") are for the log (review of rc2)
            return self._error(400, "bad_request", ODD_VALUE)
        except ValueError as e:
            return self._error(400, "bad_request", str(e))
        except (BrokenPipeError, ConnectionResetError):   # whoever asked is gone: nobody to answer
            return None
        except OSError as e:
            if e.errno == errno.ENAMETOOLONG:
                return self._error(400, "name_too_long", "a file or folder name in this path is too long for this Mac (255 bytes at most): "
                                                         "use a shorter name")
            traceback.print_exc()                         # the path and Python's words are for the log
            for kind, status, code, say in FILE_TROUBLE:
                if isinstance(e, kind):
                    return self._error(status, code, say)
            return self._error(500, "internal_error", "a file could not be read or written: " + (e.strerror or "the system gave no reason"))
        except Exception as e:  # noqa: BLE001 - reported as an internal error, never as a result
            traceback.print_exc()
            return self._error(500, "internal_error", f"{type(e).__name__}: {e}")

    # ---- static files (the built app)
    def _static(self, path):
        if path in ("", "/"):
            path = "/index.html"
        rel = unquote(path).lstrip("/")
        f = (DIST / rel).resolve()
        if not str(f).startswith(str(DIST.resolve())) or not f.is_file():
            f = DIST / "index.html"
        if not f.is_file():
            body = (b"<!doctype html><meta charset=utf-8><title>MotionCheck Workbench</title>"
                    b"<pre>The app is not built: run `npm install && npm run build` in workbench/web.</pre>")
            return self._send(503, body, "text/html; charset=utf-8")
        data = f.read_bytes()
        if f.name == "index.html":
            data = data.replace(b"__MC_TOKEN__", self.server.token.encode())
            return self._send(200, data, "text/html; charset=utf-8",
                              {"Cache-Control": "no-store", "Content-Security-Policy": CSP})
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if f.suffix == ".js":
            ctype = "text/javascript; charset=utf-8"
        cache = "public, max-age=31536000, immutable" if "/assets/" in str(f) else "no-cache"
        return self._send(200, data, ctype, {"Cache-Control": cache})

    # ---- API
    def _api(self, method, path, query):
        q1 = {k: v[0] for k, v in query.items()}
        parts = [unquote(p) for p in path.split("/")[2:]]   # after /api/
        route = (method, parts[0] if parts else "")
        srv = self.server

        # Phase 16 (W3): without a qualified result channel the app is viewer-only: these surfaces refuse (503
        # viewer_only, with the reason) before anything is created; every job-producing route (checker jobs of every
        # kind and every module adapter's job routes, rc2) re-probes the channel first (probe before each job)
        from .channel import is_job_route, is_status_route
        if is_job_route(method, parts) or is_status_route(method, parts):
            ch = self._channel()
            if is_job_route(method, parts):
                ch.probe()
            why = ch.viewer_only_reason()
            if why:
                from .channel import VIEWER_ONLY_NOTE
                raise ApiError(503, "viewer_only", f"{VIEWER_ONLY_NOTE} Reason: {why}")
        if route == ("POST", "channel") and parts[1:] == ["probe"]:
            ch = self._channel()
            ch.probe()
            return self._json(self._mode())
        if route == ("GET", "health"):
            ver, kernel = srv.tool_info
            from .workspace import READ_ONLY_ROOTS
            return self._json({"app": "MotionCheck Workbench", "version": srv.app_version,
                               "read_only_folders": READ_ONLY_ROOTS.to_json(),
                               "package_version": _package_version(), "tool_version": ver,
                               "kernel": kernel, "python": sys.version.split()[0], "token_ok": True,
                               "started_at": srv.started_at, "home": str(Path.home()), "runs_folder": str(jobs_mod.RUNS_ROOT), **self._mode()})
        if route == ("GET", "examples"):
            return self._json(examples())
        if route == ("GET", "fs") and parts[1:] == ["list"]:
            return self._json(self._fs_list(q1.get("path")))
        if route == ("POST", "fs") and parts[1:] == ["upload"]:
            return self._json(self._upload())
        if route == ("POST", "model") and parts[1:] == ["load"]:
            body = self._body_json()
            files = body.get("files")
            if not isinstance(files, list) or not files or not all(isinstance(x, str) for x in files):
                raise ApiError(400, "bad_request", "files: a non-empty list of STEP paths is required")
            paths = [str(_safe_path(x, kinds={".step", ".stp"})) for x in files]
            return self._json(_module("geometry").load_model(paths))
        if route == ("GET", "model") and len(parts) == 3 and parts[2] == "mesh":
            return self._json(_module("geometry").mesh_bundle(parts[1]))
        if route == ("GET", "model") and len(parts) == 3 and parts[2] == "face":
            try:
                fi = int(q1.get("face_index", ""))
            except ValueError:
                raise ApiError(400, "bad_request", "face_index must be an integer")
            return self._json(_module("geometry").face_info(parts[1], q1.get("solid", ""), fi))
        if route == ("POST", "measure"):
            b = self._body_json()
            return self._json(_module("measure").distance(b.get("model_id"), b.get("a"), b.get("b"), b.get("poses")))
        if route == ("POST", "probe"):
            b = self._body_json()
            return self._json(_module("measure").probe(b.get("model_id"), b.get("motion"), b.get("moving"),
                                                       b.get("against"), b.get("values"), b.get("present"),
                                                       b.get("poses")))
        if route == ("POST", "evidence") and parts[1:] == ["load"]:
            b = self._body_json()
            snap = _module("custody").Snapshot()            # Phase 17: the document and its claim, one snapshot
            p = _safe_path(b.get("path"), kinds={".json"}, snapshot=snap)
            O = _module("ownership")
            data, err = O.read_snapshot(str(p), snap)
            if err:
                raise ApiError(404 if err["code"] == "missing" else 400, err["code"], err["message"])
            proj = self._project_arg(b)
            c = O.claim(str(p), project=proj, generation=b.get("generation"), runtime=self._runtime(), snapshot=snap,
                        _data=data)
            proof = c.pop("proof", None)
            if proj and isinstance(c.get("project"), dict):
                c["project"]["requested"] = proj
            if self._channel().viewer_only_reason():                # Phase 16 (W3): viewer-only shows no current status
                c = _module("channel").withheld_claim(c, self._channel().viewer_only_reason())
            # Phase 18: certificates for a current result alone. The page also gets the document without them, for the moment the
            # claim says something else: what is certified is decided here, and not a second time in the page
            load = lambda current: _module("evidence").load_evidence_bytes(str(p), data, origin=c["origin"], proof=proof, current=current)  # noqa: E731
            return self._json({"document": load(True if c["current"] else c["status"]), "claim": c,   # one snapshot
                               "withheld": load("not confirmed as current") if c["current"] else None})
        if route == ("POST", "claim"):
            # Phase 14 P1 (contracts/RESULT_OWNERSHIP.md): the claim of the bytes now on disk, for the project the
            # caller selected and the digest it displays; never 500 for file content
            b = self._body_json()
            p = _safe_path(b.get("path"), kinds={".json"}, must_exist=False)
            proj = self._project_arg(b)
            return self._json(_module("ownership").claim(str(p), project=proj, expect_sha256=b.get("sha256"),
                                                         generation=b.get("generation"), runtime=self._runtime()))
        if route == ("GET", "project"):
            p = _safe_path(q1.get("path"), kinds={".toml"})
            return self._json(_module("projects").summarize(str(p)))
        if route == ("POST", "jobs") and len(parts) == 1:
            body = self._body_json()
            if isinstance(body, dict) and isinstance(body.get("out"), str) and body["out"]:
                _writable(body["out"], "write the run's result there")
            elif isinstance(body, dict) and body.get("kind") == "project_check" and isinstance(body.get("project"), str) \
                    and os.path.isfile(body["project"]):
                # visual review F3: the default destination (the project's results folder) must be writable; a missing
                # project is left to the job builder (400 bad_job)
                pj = _safe_path(body["project"], kinds={".toml"})
                _writable(pj.parent / "results" / "x.json", "write the run's result into the project's results folder")
            try:
                job = srv.runner.submit(body)
            except jobs_mod.JobError as e:
                raise ApiError(400, "bad_job", str(e))
            return self._json(job.to_dict())
        if route == ("POST", "jobs") and len(parts) == 3 and parts[2] == "cancel":
            j = srv.runner.cancel(parts[1])
            if j is None:
                raise ApiError(404, "not_found", f"no job {parts[1]}")
            c = j.get("cancel") or {}
            if c.get("accepted") is False:      # Phase 16 rc2 (W4): a final, distinct answer; nothing was changed
                raise ApiError(409, "cancel_too_late" if c.get("code") == "cancel_too_late" else "not_cancellable",
                               c.get("message") or "the job cannot be cancelled")
            return self._json(j)
        if route == ("POST", "preflight") and parts[1:] == ["destination"]:     # Phase 15 W2: read-only pre-run check
            b = self._body_json()
            if not isinstance(b, dict) or not (b.get("project") or b.get("out")):
                raise ApiError(400, "bad_request", "project or out is required")
            pj = str(_safe_path(b["project"], kinds={".toml"})) if b.get("project") else None
            out = str(_safe_path(b["out"], must_exist=False)) if b.get("out") else None
            return self._json(_module("preflight").destination(pj, out, viewer_only=self._channel().viewer_only_reason()))
        if route == ("POST", "stale"):
            # compatibility shim (Phase 14): built on the claim for project results; one read, never 500
            b = self._body_json()
            p = _safe_path(b.get("path"), kinds={".json"})
            pr = self._project_arg(b)
            c = _module("ownership").claim(str(p), project=pr, expect_sha256=b.get("sha256"),
                                           generation=b.get("generation"), runtime=self._runtime())
            if c.get("kind") == "motioncheck.project_result" or c.get("status") in ("malformed", "unavailable"):
                stale = None if c["status"] in ("malformed", "unavailable") else c["status"] != "current"
                return self._json({"stale": stale, "reasons": [r["message"] for r in c["reasons"]],
                                   "checked": [{"file": i["file"], "what": f"input {i['role']}", "recorded": i["recorded"],
                                                "now": i["now"]} for i in c.get("inputs") or []],
                                   "revision": c["status"] == "revision",
                                   "provenance": {"status": c["origin"] if c["origin"] != "unreadable" else "altered",
                                                  "why": next((r["message"] for r in c["reasons"]
                                                               if r["status"] in ("altered", "imported")), None)},
                                   "claim": c})
            try:
                out = jobs_mod.staleness(str(p), pr)
            except Exception as e:  # noqa: BLE001 - status lookups never fail with 500 (rc6 W1)
                out = {"stale": None, "reasons": [f"status unavailable: {type(e).__name__}"], "checked": []}
            out["claim"] = c
            return self._json(out)
        if route == ("GET", "jobs") and len(parts) == 1:
            return self._json(srv.runner.list())
        if route == ("GET", "jobs") and len(parts) == 2:
            j = srv.runner.get(parts[1])
            if j is None:
                raise ApiError(404, "not_found", f"no job {parts[1]}")
            return self._json(j)
        # ---- phase 12: requirement authoring (phase12/SPEC.md 2, 3) ------------------------------------------
        if route == ("POST", "authoring") and parts[1:] == ["new"]:
            b = self._body_json()
            A = _module("authoring")
            folder = _safe_path(b.get("folder"), must_exist=False)
            _writable(folder, "create a project there")
            steps = [str(_safe_path(x, kinds={".step", ".stp"})) for x in (b.get("steps") or [])]
            try:
                path = A.new_project(str(folder), b.get("name"), steps, copy_inputs=b.get("copy_inputs", True))
            except A.AuthoringError as e:
                raise ApiError(400, e.code, str(e))
            return self._json(_with_ro(A.open_document(path), path))
        if route == ("GET", "authoring") and parts[1:] == ["doc"]:
            A = _module("authoring")
            p = _safe_path(q1.get("path"), kinds={".toml"})
            return self._json(_with_ro(A.open_document(str(p)), p))
        if route == ("POST", "authoring") and parts[1:] == ["apply"]:
            b = self._body_json()
            A = _module("authoring")
            p = _safe_path(b.get("path"), kinds={".toml"})
            if b.get("commit"):
                _writable(p, "save the project")
            model = None
            if b.get("model_id"):
                try:
                    model = _module("geometry").get_model(b["model_id"])
                except LookupError as e:
                    raise ApiError(404, "unknown_model", str(e))
            try:
                return self._json(A.apply(str(p), b.get("action") or {}, base_sha256=b.get("base_sha256"),
                                          model=model, commit=bool(b.get("commit"))))
            except A.AuthoringError as e:
                # Phase 19: a preview of a form that is not complete is asked for with every key; its answer is a sentence, not a failed request
                if not b.get("commit") and e.code != "conflict":
                    return self._json({"refused": e.to_json()})
                return self._json({"error": e.to_json()}, status=409 if e.code == "conflict" else 422)
        # ---- phase 12: DFMA (phase12/SPEC.md 5) ---------------------------------------------------------------
        if route == ("GET", "dfma") and parts[1:] == ["status"]:
            return self._json(_module("dfma").status())
        if route == ("POST", "dfma") and parts[1:] == ["result"]:
            b = self._body_json()
            p = _safe_path(b.get("path"), kinds={".json"})
            D = _module("dfma")
            try:
                return self._json(D.load_result(str(p)))
            except D.DfmaError as e:
                raise ApiError(422, e.code, str(e))
        if route == ("GET", "dfma") and parts[1:] == ["doc"]:
            p = _safe_path(q1.get("path"), must_exist=False, kinds={".toml"})
            return self._json(_module("dfma").open_sidecar(str(p)))
        if route == ("POST", "dfma") and parts[1:] == ["profile"]:
            b = self._body_json()
            D = _module("dfma")
            try:
                pr = D.profile(b.get("model_id"), b.get("solid"))
            except (LookupError, ValueError, RuntimeError) as e:
                raise ApiError(422, "profile_failed", f"no fastener stack along this solid: {e}")
            return self._json({"profile": pr, "proposal": D.propose_joint(pr)})
        if route == ("POST", "dfma") and parts[1:] == ["apply"]:
            b = self._body_json()
            D = _module("dfma")
            p = _safe_path(b.get("path"), must_exist=False, kinds={".toml"})
            if b.get("commit"):
                _writable(p, "save the fastener file")
            pp = str(_safe_path(b["project_path"], kinds={".toml"})) if b.get("project_path") else None
            try:
                return self._json(D.apply(str(p), b.get("action") or {}, project_path=pp,
                                          base_sha256=b.get("base_sha256"), commit=bool(b.get("commit"))))
            except D.DfmaError as e:
                return self._json({"error": {"code": e.code, "message": str(e)}}, status=422)
        if route == ("POST", "dfma") and parts[1:] == ["selection"]:
            b = self._body_json()
            D = _module("dfma")
            p = _safe_path(b.get("path"), kinds={".toml"})
            if b.get("commit"):
                _writable(p, "save the selection file")
            try:
                return self._json(D.write_selection(str(p), b.get("selection") or {}, commit=bool(b.get("commit"))))
            except D.DfmaError as e:
                return self._json({"error": {"code": e.code, "message": str(e)}}, status=422)
        # ---- phase 12: feature recognition (lane C) and report export ----------------------------------------
        if route == ("POST", "features"):
            b = self._body_json()
            F = _module("features")
            try:
                rep = F.recognize(b.get("model_id"), budget_s=float(b.get("budget_s") or 120.0))
            except LookupError as e:
                raise ApiError(404, "unknown_model", str(e))
            rep = dict(rep)
            rep["suggestions"] = F.suggest(rep)
            return self._json(rep)
        if route == ("GET", "authoring") and parts[1:] == ["deliveries"]:     # Phase 19: which files this project was checked with
            p = _safe_path(q1.get("path"), kinds={".toml"})
            return self._json({"deliveries": _module("deliveries").deliveries(str(p))})
        if route == ("GET", "authoring") and parts[1:] == ["results"]:
            p = _safe_path(q1.get("path"), kinds={".toml"})
            return self._json(_module("report").latest_results(str(p), runtime=self._runtime()))   # audit B03
        if route == ("POST", "report") and parts[1:] == ["bundle"]:
            # Phase 14 (rc6 W2): the report states the claim of exactly the selected result snapshot for the selected
            # project. Without an explicit result only a `current` owned run of this project may be the main result;
            # a newer file in results/ never displaces it. A historical export is explicit and labelled.
            # Phase 17: every path of the request is resolved once, in the snapshot the report is made from, so a link
            # or folder alias the caller named is one of the paths that must still lead to the same file at the end
            b = self._body_json()
            R = _module("report")
            snap = R.new_snapshot()
            try:
                p = _safe_path(b.get("project"), kinds={".toml"}, snapshot=snap)
                _writable(p, "write a report into this project's results folder")
                res = [str(_safe_path(x, kinds={".json"}, snapshot=snap)) for x in (b.get("results") or [])]
                if b.get("result"):
                    res = [str(_safe_path(b["result"], kinds={".json"}, snapshot=snap))] + res
                dfr = [str(_safe_path(x, kinds={".json"}, snapshot=snap)) for x in (b.get("dfma_results") or [])] or None
                # recheck N02: the historical exception is opted into only by a literal JSON true
                if "historical" in b and not isinstance(b.get("historical"), bool):
                    raise ApiError(400, "bad_request", "historical must be true or false (JSON boolean)")
                return self._json(R.build(str(p), res, dfr, runtime=self._runtime(), snapshot=snap,
                                          expect_sha256=b.get("result_sha256"), historical=b.get("historical") is True))
            except FileExistsError as e:
                raise ApiError(409, "exists", str(e))
            except R.ReportRefused as e:              # Phase 16 W1: custody could not be established; nothing vouches
                raise ApiError(409, e.code, str(e))
            finally:
                snap.close()
        # ---- phase 13: restricted tolerance calculator (phase13/SPEC.md S6); never a verdict (J1, J2) -----------
        if route[1] == "stacks":
            return self._stacks(method, parts[1:], q1)
        if route[1] == "modules":
            return self._modules(method, parts[1:], q1)
        # ---- phase 13: working copies, recent projects, rigid groups ----------------------------------------------
        if route == ("POST", "examples") and parts[1:] == ["copy"]:
            b = self._body_json()
            W = _module("workspace")
            try:
                return self._json(W.copy_example(b.get("id"), examples()))
            except W.WorkspaceError as e:
                raise ApiError(400, e.code, str(e))
        if route == ("POST", "projects") and parts[1:] == ["copy"]:
            b = self._body_json()
            W = _module("workspace")
            p = _safe_path(b.get("path"), kinds={".toml"})
            try:
                return self._json(W.copy_project(str(p)))
            except W.WorkspaceError as e:
                raise ApiError(400, e.code, str(e))
        if route == ("GET", "recent"):
            return self._json(_module("workspace").recent_list())
        if route == ("POST", "recent"):
            b = self._body_json()
            W = _module("workspace")
            if b.get("clear"):
                return self._json(W.recent_clear(b.get("path")))
            p = _safe_path(b.get("path"), must_exist=True)
            return self._json(W.recent_add(str(p), b.get("kind") or "project", b.get("name")))
        if route == ("POST", "units"):
            b = self._body_json()
            from .units import UnitError, convert
            try:
                v, txt = convert(b.get("kind", "length"), b.get("text"))
            except UnitError as e:
                raise ApiError(400, "bad_unit", str(e))
            return self._json({"value": v, "entry": txt})
        if route == ("GET", "file"):
            p = _safe_path(q1.get("path"), kinds=set(SERVABLE))
            if not p.is_file():
                raise ApiError(404, "not_found", f"not a file: {p}")
            ctype = SERVABLE[p.suffix.lower()]
            extra = {"Cache-Control": "no-store"}
            try:
                body = p.read_bytes()                 # audit A06: one read; the bytes checked are the bytes served
            except PermissionError:
                raise ApiError(403, "not_readable", f"{p.name} cannot be opened: permission denied. (A report that is still being "
                                                    "written, or was interrupted, looks like this: nothing was published)")
            if p.suffix.lower() == ".html":
                R = _module("report")
                if not R.is_claim_stamped_bytes(p, body):
                    raise ApiError(409, "unstamped_html",
                                   f"{p.name} is not a Workbench report with an ownership claim (for example the "
                                   "checker's raw page, which prints fix rows without the result's provenance): export "
                                   "a report from the Workbench instead")
                if R.is_legacy_current(body):
                    raise ApiError(409, "legacy_report_wording",
                                   f"{p.name} was written by an earlier Workbench and states, undated, that it is "
                                   "current: it is not served. Export the report again (new reports are dated "
                                   "snapshots)")
                # Phase 16 (review rc3 W1/W2): the body is exactly the recorded bytes (served digest = record digest);
                # what is known now about the page travels in dated headers, never inside the page
                extra.update(R.live_headers(R.live_status(body, runtime=self._runtime(), served_path=str(p))))
                extra["X-MC-Report-SHA256"] = hashlib.sha256(body).hexdigest()
            if p.suffix.lower() == ".html":
                # generated reports are self-contained pages; keep them from calling back into the API
                extra["Content-Security-Policy"] = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; " \
                                                   "script-src 'unsafe-inline'; font-src data:"
            return self._send(200, body, ctype, extra)
        raise ApiError(404, "not_found", f"no route {method} {path}")

    # ---- Phase 14 P3: module adapters (advisory / module-specific; never a verdict) -----------------------------
    _PATH_KEYS = {"files": {".step", ".stp", ".stl", ".3mf"}, "step": {".step", ".stp"}, "project": {".toml"},
                  "board": {".kicad_pcb"}, "path": None, "scan": {".json"}, "result": {".json"},
                  "requirements": {".yaml", ".yml", ".json", ".toml"}}

    def _module_paths(self, body):
        """Apply the server's path policy (absolute, no hidden folders, existing, right kind) to every path in a
        module request; refuse output destinations inside read-only roots."""
        if not isinstance(body, dict):
            raise ApiError(400, "bad_request", "the request must be a JSON object")
        out = dict(body)
        for k, kinds in self._PATH_KEYS.items():
            v = body.get(k)
            if v is None:
                continue
            if isinstance(v, list):
                out[k] = [str(_safe_path(x, kinds=kinds)) for x in v]
            elif isinstance(v, str):
                out[k] = str(_safe_path(v, kinds=kinds))
            else:
                raise ApiError(400, "bad_request", f"{k}: a path or a list of paths is required")
        if isinstance(body.get("out"), str) and body["out"]:
            out["out"] = str(_safe_path(body["out"], must_exist=False))
            _writable(out["out"], "write the module's output there")
        return out

    def _modules(self, method, sub, q1):
        from .modules import api as M
        from .modules.base import ModuleError
        try:
            if method == "GET" and sub == ["status"]:
                return self._json(M.status())
            if method == "GET" and len(sub) == 2 and sub[0] == "jobs":
                return self._json(M.get(sub[1]))
            if method == "POST" and len(sub) == 3 and sub[0] == "jobs" and sub[2] == "cancel":
                return self._json(M.cancel(sub[1]))
            if method == "POST" and len(sub) == 2 and sub[1] == "jobs":
                return self._json(M.submit(sub[0], self._module_paths(self._body_json())))
            if method == "POST" and len(sub) == 2 and sub[1] == "review":
                b = self._body_json()
                p = _safe_path(b.get("path"), kinds={".json"})
                return self._json(M.review(sub[0], str(p)))
            if method == "GET" and sub == ["autoscan", "against"]:      # Phase 19: suggestions beside the project's own checks; reads only
                b = self._module_paths({"scan": q1.get("scan"), "project": q1.get("project")})
                if not b["scan"] or not b["project"]:
                    raise ApiError(400, "bad_request", "scan and project are required")
                return self._json(M.autoscan_against(b["scan"], b["project"]))
            if method == "POST" and sub == ["autoscan", "confirm"]:
                raw = self._body_json()
                if not isinstance(raw, dict):
                    raise ApiError(400, "bad_request", "the request must be a JSON object")
                dest = {k: raw.get(k) for k in ("project", "intent") if raw.get(k) is not None}
                b = self._module_paths({k: v for k, v in raw.items() if k not in dest})
                for k, v in dest.items():           # destinations may not exist yet; never inside a read-only root
                    dp = _safe_path(v, must_exist=False, kinds={".toml", ".json"})
                    _writable(dp, f"write the confirmed {k} there")
                    b[k] = str(dp)
                return self._json(M.autoscan_confirm(b.get("scan"), project=b.get("project"), ids=b.get("ids"),
                                                     reason=b.get("reason"), edits=b.get("edits"),
                                                     commit=bool(b.get("commit")), intent=b.get("intent"),
                                                     by=b.get("by"),
                                                     expect_draft_sha256=b.get("expect_draft_sha256")))
            if method == "POST" and sub == ["ecad", "scene"]:
                b = self._module_paths(self._body_json())
                return self._json(M.ecad_scene(b.get("project"), result=b.get("result")))
            if method == "POST" and sub == ["printability", "review_bundle"]:
                b = self._body_json()
                job = M.printability_review_bundle(
                    model_id=b.get("model_id"), solid=b.get("solid"), profile=b.get("profile"),
                    priorities=b.get("priorities"), cosmetic=b.get("cosmetic"))
                rv = job.get("review") if isinstance(job, dict) else None
                if not isinstance(rv, dict):        # visual review F2: the route answers with the review itself
                    return self._json({"error": {"code": "module_error", "message": (job or {}).get("reason") or
                                                 "the Printability review did not complete"}}, status=422)
                return self._json(dict(rv, model_id=b.get("model_id"), solid=b.get("solid"),
                                       job_id=job.get("job_id")))
        except ModuleError as e:
            return self._json({"error": {"code": getattr(e, "code", "module_error"), "message": str(e)}}, status=422)
        except LookupError as e:
            raise ApiError(404, "not_found", str(e))
        raise ApiError(404, "not_found", f"no route {method} /api/modules/{'/'.join(sub)}")

    def _channel(self):
        """Phase 16 (W3): this server's result channel (a server object without one uses the process-wide state)."""
        from . import channel
        return getattr(self.server, "channel", None) or channel.default()

    def _mode(self):
        from .channel import VIEWER_ONLY_NOTE
        ch = self._channel()
        why = ch.viewer_only_reason()
        return {"mode": "viewer_only" if why else "full",
                "viewer_only": {"reason": why, "note": VIEWER_ONLY_NOTE} if why else None,
                "result_channel": ch.to_json(), "transport": getattr(self.server, "transport", "in-memory")}

    def _runtime(self):
        ver, kernel = self.server.tool_info
        if ver in (None, "?") or kernel in (None, "?"):
            return None
        if self._channel().viewer_only_reason():
            return None                 # Phase 16 (W3): viewer-only: no claim computed here may read current
        return {"version": ver, "kernel": kernel, "python": jobs_mod.CHILD_PYTHON}     # audit A03

    def _project_arg(self, b):
        pr = b.get("project") if isinstance(b, dict) else None
        if not pr:
            return None
        return str(_safe_path(pr, kinds={".toml"}, must_exist=False))

    def _stacks(self, method, sub, q1):
        S = _module("stackcalc.service")
        try:
            if method == "GET" and sub == ["list"]:
                folder = _safe_path(q1.get("folder"), must_exist=True)
                return self._json(_with_ro(S.list_stacks(str(folder)), folder))
            if method == "GET" and sub == ["doc"]:
                p = _safe_path(q1.get("path"), kinds={".toml"})
                return self._json(_with_ro(S.doc(str(p)), p))
            if method == "GET" and sub == ["authority"]:
                return self._json(S.authority())
            if method == "POST" and sub == ["compute"]:
                b = self._body_json()
                if isinstance(b.get("text"), str):
                    out = S.compute(b["text"], stem=b.get("stem"))
                    out["text"] = b["text"]
                    return self._json(out)
                return self._json(S.compute_model(b.get("model") or {}, b.get("path")))
            if method == "POST" and sub == ["save"]:
                b = self._body_json()
                p = _safe_path(b.get("path"), must_exist=False, kinds={".toml"})
                _writable(p, "save the stack")
                rd = b.get("repair_drop")
                if rd is not None and not (isinstance(rd, list) and all(isinstance(x, str) for x in rd)):
                    raise ApiError(400, "bad_request", "repair_drop: a list of key paths")
                return self._json(S.save(str(p), b.get("model") or {}, base_sha256=b.get("base_sha256"),
                                         repair_drop=rd))
            if method == "POST" and sub == ["new"]:
                b = self._body_json()
                folder = _safe_path(b.get("folder"), must_exist=True)
                _writable(folder, "create a stack there")
                return self._json(S.new_stack(str(folder), b.get("id"), b.get("title")))
            if method == "POST" and sub == ["delete"]:
                b = self._body_json()
                p = _safe_path(b.get("path"), kinds={".toml"})
                _writable(p, "delete the stack")
                return self._json(S.delete(str(p)))
            if method == "POST" and sub == ["record"]:
                b = self._body_json()
                p = _safe_path(b.get("path"), kinds={".toml"})
                _writable(p, "record a calculation for this stack")
                return self._json(S.record(str(p)))
        except S.StackError as e:
            status = 409 if e.code in ("conflict", "exists") else 422
            return self._json({"error": {"code": e.code, "message": str(e)}}, status=status)
        except (OSError, UnicodeDecodeError) as e:
            raise ApiError(422, "unreadable", f"cannot read the stack: {e}")
        raise ApiError(404, "not_found", f"no route {method} /api/stacks/{'/'.join(sub)}")

    def _fs_list(self, raw):
        p = _safe_path(raw or str(Path.home()), must_exist=True)      # a designer's files are there, not among our samples
        if p.is_file():
            p = p.parent
        entries = []
        try:
            it = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
        except PermissionError:
            raise ApiError(403, "forbidden", f"cannot list {p}")
        for c in it:
            if c.name.startswith("."):
                continue
            try:
                st = c.stat()
            except OSError:
                continue
            if c.is_dir():
                kind = "dir"
            else:
                kind = LISTABLE.get(c.suffix.lower())
                if kind is None:
                    continue
            entries.append({"name": c.name, "path": str(c), "kind": kind, "size": st.st_size, "mtime": st.st_mtime})
        parent = str(p.parent) if p.parent != p else None
        return {"path": str(p), "parent": parent, "entries": entries[:2000],
                "places": [{"name": n, "path": str(q)} for n, q in (
                    ("Home", Path.home()), ("Desktop", Path.home() / "Desktop"), ("Documents", Path.home() / "Documents"),
                    ("Downloads", Path.home() / "Downloads"), ("My projects", APP_HOME / "projects"),
                    ("Samples", REPO / "workbench" / "examples"), ("Results of runs", jobs_mod.RUNS_ROOT)) if q.is_dir()]}

    def _upload(self):
        name = unquote(self.headers.get("X-Filename") or "")
        name = os.path.basename(name).strip()
        if not name or name.startswith(".") or "\x00" in name:
            raise ApiError(400, "bad_name", "X-Filename: a plain file name is required")
        if Path(name).suffix.lower() not in UPLOADABLE:
            raise ApiError(415, "bad_kind", f"only {'/'.join(sorted(UPLOADABLE))} files are accepted")
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            raise ApiError(400, "empty", "empty upload")
        if n > MAX_UPLOAD:
            raise ApiError(413, "too_large", f"uploads are limited to {MAX_UPLOAD // (1024 * 1024)} MB")
        h = hashlib.sha256()
        tmp = IMPORTS / f".incoming-{secrets.token_hex(6)}"
        IMPORTS.mkdir(parents=True, exist_ok=True)
        left = n
        with open(tmp, "wb") as fh:
            while left > 0:
                chunk = self.rfile.read(min(1 << 20, left))
                if not chunk:
                    break
                h.update(chunk)
                fh.write(chunk)
                left -= len(chunk)
        if left:
            tmp.unlink(missing_ok=True)
            raise ApiError(400, "short_upload", "the upload ended early")
        digest = h.hexdigest()
        dest_dir = IMPORTS / digest[:12]
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / name
        if dest.exists():
            tmp.unlink(missing_ok=True)
        else:
            os.replace(tmp, dest)
        return {"path": str(dest), "sha256": digest}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def server_close(self):
        # Phase 14: module jobs run in their own process sessions; they stop with the server (no orphans)
        try:
            from .modules import api as _mods
            _mods.shutdown()
        except Exception:  # noqa: BLE001 - closing must not fail
            pass
        super().server_close()

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError, TimeoutError)):
            return   # the browser went away mid-request
        super().handle_error(request, client_address)


class UnixServer(socketserver.ThreadingUnixStreamServer):
    """Phase 16 (W3): the same Handler on a Unix-domain socket, for hosts where binding 127.0.0.1 is denied (an API
    transport for harnesses and the host runner; a browser cannot reach it). The socket file is created 0600 in a
    folder the caller chose, never over an existing file, and removed when the server closes."""
    daemon_threads = True

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError, TimeoutError)):
            return
        super().handle_error(request, client_address)

    def server_bind(self):
        if os.path.lexists(self.server_address):
            raise SystemExit(f"--unix-socket: {self.server_address} exists; choose a new path")
        old = os.umask(0o177)
        try:
            super().server_bind()
        finally:
            os.umask(old)

    def get_request(self):
        sock, _ = self.socket.accept()
        return sock, ("unix", 0)

    def server_close(self):
        try:
            from .modules import api as _mods
            _mods.shutdown()
        except Exception:  # noqa: BLE001 - closing must not fail
            pass
        super().server_close()
        try:
            os.unlink(self.server_address)
        except OSError:
            pass


class TransportDenied(SystemExit):
    """The host denies the requested transport (a sandbox profile): nothing can be served that way."""


class LoopbackDenied(TransportDenied):
    """Binding 127.0.0.1 is denied on this host (a sandbox profile): nothing can be served over loopback."""


def make_server(port=8765, token=None, verbose=False, unix_socket=None, stdio=False):
    host = "127.0.0.1"
    last = None
    if stdio:                          # Phase 16 rc2: the API over this process's own stdin/stdout (no socket)
        from .stdio import StdioServer
        srv = StdioServer()
        srv.transport = "stdio"
    elif unix_socket:
        try:
            srv = UnixServer(str(unix_socket), Handler)
        except PermissionError as e:
            raise TransportDenied(f"binding a Unix socket is denied on this host ({e}). Nothing is served. A harness "
                                  "can drive the API over this process's own stdin/stdout instead: --stdio "
                                  "(docs/WORKBENCH.md, viewer-only mode)") from None
        except OSError as e:               # too long (103 bytes on macOS), in use, or in a folder that does not exist
            raise TransportDenied(f"cannot serve on the Unix socket {unix_socket}: {e}. Nothing is served. Choose a short path (at most 103 "
                                  "bytes) in an existing folder, where no file of that name is") from None
        srv.transport = "unix"
    else:
        denied = 0
        tried = ([port] if port else []) + list(range(8765, 8800))
        for p in tried:
            try:
                srv = Server((host, p), Handler)
                break
            except PermissionError as e:
                last = e
                denied += 1
            except OSError as e:
                last = e
        else:
            if denied == len(tried):
                raise LoopbackDenied(f"loopback serving is impossible on this host: binding {host} was denied ({last}). "
                                     "Nothing is served. A harness can reach the API over a Unix socket instead: "
                                     "--unix-socket /path/to/new.sock, or over stdin/stdout: --stdio "
                                     "(docs/WORKBENCH.md, viewer-only mode)")
            raise SystemExit(f"no free port on {host} between 8765 and 8799 ({last})")
        srv.transport = "loopback"
    import workbench
    srv.token = token or secrets.token_urlsafe(24)
    srv.verbose = verbose
    # QA F17: the preview's build version (VERSION, written by the release build) is the version shown; the Python
    # package version stays available as package_version
    from . import checker
    checker.start()                         # Phase 17: from here on, this server runs what its files are now
    srv.app_version = f"{workbench.__version__} (development tree)" if checker.unreleased() else \
        "of an unknown release (its MANIFEST.json is missing or unreadable)"
    mf = REPO.parent / "MANIFEST.json"
    if mf.is_file():
        try:
            srv.app_version = str(json.loads(mf.read_text("utf-8"))["version"])
        except (ValueError, KeyError, OSError):
            pass
    srv.started_at = time.time()
    srv.tool_info = _tool_version()
    # Phase 16 (W3): probe the result channel at start; without a qualified channel the app runs viewer-only
    from . import channel as channel_mod
    srv.channel = channel_mod.default()
    srv.channel.probe()
    srv.runner = jobs_mod.JobRunner(channel=srv.channel)
    # Phase 14 (contracts/MODULE_ADAPTERS.md): modules run on this server's own validated interpreter and checker;
    # the module sources and their pin are configured explicitly by the launcher (MC_MODULES_ROOT, MC_MODULES_PIN),
    # never guessed: without them every module reads `unavailable` with the reason.
    os.environ.setdefault("MOTIONCHECK_PYTHON", jobs_mod.CHILD_PYTHON)
    os.environ.setdefault("MOTIONCHECK_REPO", str(REPO))
    from .workspace import READ_ONLY_ROOTS         # the user's own list is not copied here: it may change while the server runs
    os.environ.setdefault("MC_READONLY_ROOTS", os.pathsep.join(str(r) for r, _ in READ_ONLY_ROOTS.fixed))
    return srv


def main(argv=None):
    ap = argparse.ArgumentParser(prog="motioncheck-app", description="MotionCheck Workbench: the local application.")
    ap.add_argument("--port", type=int, default=8765, help="port on 127.0.0.1 (default 8765; the next free one if taken)")
    ap.add_argument("--no-open", action="store_true", help="do not open the browser")
    ap.add_argument("--dev-token", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--verbose", action="store_true", help="log every request")
    ap.add_argument("--unix-socket", default=None, metavar="PATH",
                    help="serve the API on a new Unix-domain socket at PATH instead of 127.0.0.1 (for hosts that deny "
                         "loopback binding; a browser cannot use it; implies --no-open)")
    ap.add_argument("--stdio", action="store_true",
                    help="serve the API over this process's own stdin/stdout (length-framed HTTP messages; for hosts "
                         "that deny every socket bind; a browser cannot use it; implies --no-open)")
    args = ap.parse_args(argv)
    if not (DIST / "index.html").is_file():
        print("warning: workbench/web/dist is missing; run `npm install && npm run build` in workbench/web",
              file=sys.stderr)
    try:
        srv = make_server(args.port, args.dev_token, args.verbose, unix_socket=args.unix_socket, stdio=args.stdio)
    except TransportDenied as e:
        print(f"motioncheck-app: {e}", file=sys.stderr)
        return 3
    out = sys.stdout
    if args.stdio:
        args.no_open = True
        url = "stdio"
        out = sys.stderr                        # stdout carries the framed responses only
    elif args.unix_socket:
        args.no_open = True
        url = f"unix:{args.unix_socket}"
    else:
        url = f"http://127.0.0.1:{srv.server_address[1]}/"
    ver, kernel = srv.tool_info
    print(f"MotionCheck Workbench {srv.app_version} (checker {ver}, {kernel}, Python {sys.version.split()[0]})", file=out)
    print(f"  {url}", file=out)
    where = {"stdio": "  local only (this process's stdin/stdout); results and runs under",
             "unix": "  local only (Unix socket, owner-only); results and runs under"}.get(
        srv.transport, "  local only (127.0.0.1); results and runs under")
    print(where, APP_HOME, file=out)
    from .workspace import READ_ONLY_ROOTS
    ro = READ_ONLY_ROOTS.to_json()
    if ro["folders"]:
        print(f"  read-only for the Workbench: {ro['folders']} folders of {ro['file']}", file=out)
    for problem in ro["problems"]:
        print(f"  READ-ONLY FOLDERS, please correct: {problem}", file=out)
    ch = srv.channel.to_json()
    if ch["qualified"]:
        print(f"  result channel: qualified ({ch['method']}, probed in {ch['seconds']} s)", file=out)
    else:
        print(f"  VIEWER-ONLY: no qualified result channel ({ch['reason']}); checks, comparisons, module jobs, current "
              "status and report export are disabled", file=out)
    print("  Ctrl-C stops the server" if not args.stdio else "  end of stdin stops the server", file=out)
    out.flush()
    try:
        from .modules import api as _mods
        _mods.stop_on_signals()          # module jobs stop with the server (SIGTERM/SIGHUP)
    except Exception:  # noqa: BLE001
        pass
    if not args.no_open:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
