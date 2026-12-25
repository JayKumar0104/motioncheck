"""Server guards (phase11/SPEC.md 0.9): token, Host header, path policy, static app, error mapping."""
import http.client
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

from workbench.server import app
from workbench.tests import _hosts


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _hosts.need_loopback()
        cls.srv = app.make_server(port=0, token="testtoken")
        cls.port = cls.srv.server_address[1]
        cls.t = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.t.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def req(self, method, path, body=None, token="testtoken", host=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = dict(headers or {})
        if token is not None:
            h["X-MC-Token"] = token
        if host is not None:
            h["Host"] = host
        data = json.dumps(body).encode() if body is not None else None
        if data is not None:
            h["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        try:
            return r.status, json.loads(raw) if raw else None, r
        except json.JSONDecodeError:
            return r.status, raw, r

    def test_binds_loopback(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")

    def test_token(self):
        self.assertEqual(self.req("GET", "/api/health")[0], 200)
        self.assertEqual(self.req("GET", "/api/health", token=None)[0], 403)
        self.assertEqual(self.req("GET", "/api/health", token="wrong")[0], 403)

    def test_host(self):
        self.assertEqual(self.req("GET", "/api/health", host="evil.example:80")[0], 421)
        self.assertEqual(self.req("GET", "/", host="evil.example")[0], 421)
        self.assertEqual(self.req("GET", "/api/health", host=f"localhost:{self.port}")[0], 200)

    def test_file_policy(self):
        home = str(Path.home())
        for p in (f"{home}/.ssh/id_rsa", f"{home}/.zshrc", "/etc/passwd", "relative/x.html",
                  f"{app.REPO}/workbench/examples/../../.venv-cadclaw/x.json"):
            st, body, _ = self.req("GET", "/api/file?path=" + p)
            self.assertIn(st, (400, 403, 404, 415), (p, st, body))
        # token in the query works for /api/file only
        st, _, _ = self.req("GET", "/api/file?token=testtoken&path=" + str(app.REPO / "README.md"), token=None)
        self.assertEqual(st, 415)
        st, _, _ = self.req("GET", "/api/health?token=testtoken", token=None)
        self.assertEqual(st, 403)

    def test_file_serves_json(self):
        d = tempfile.mkdtemp()
        f = Path(d) / "x.json"
        f.write_text('{"a": 1}')
        st, body, r = self.req("GET", "/api/file?path=" + str(f))
        self.assertEqual(st, 200)
        self.assertEqual(body, {"a": 1})

    def test_unknown_route_and_bad_json(self):
        self.assertEqual(self.req("GET", "/api/nope")[0], 404)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("POST", "/api/evidence/load", body=b"{bad", headers={"X-MC-Token": "testtoken"})
        self.assertEqual(c.getresponse().status, 400)
        c.close()

    def test_bad_job_is_400(self):
        st, body, _ = self.req("POST", "/api/jobs", {"kind": "project_check", "project": "/nonexistent.toml"})
        self.assertEqual(st, 400)
        self.assertEqual(body["error"]["code"], "bad_job")

    def test_fs_list_hides_dotfiles(self):
        st, body, _ = self.req("GET", "/api/fs/list?path=" + str(app.REPO))
        self.assertEqual(st, 200)
        names = {e["name"] for e in body["entries"]}
        self.assertNotIn(".venv-cadclaw", names)
        self.assertIn("workbench", names)
        self.assertEqual(self.req("GET", "/api/fs/list?path=" + str(Path.home() / ".ssh"))[0], 403)

    def test_upload_policy(self):
        os.environ.setdefault("MOTIONCHECK_APP_HOME", tempfile.mkdtemp())
        st, body, _ = self.req("POST", "/api/fs/upload", headers={"X-Filename": "evil.sh", "Content-Length": "3"})
        self.assertIn(st, (400, 415))

    def test_index_has_token_and_csp(self):
        if not (app.DIST / "index.html").is_file():
            self.skipTest("web app not built")
        st, body, r = self.req("GET", "/", token=None)
        self.assertEqual(st, 200)
        self.assertIn(b"testtoken", body)
        self.assertIn("default-src 'self'", r.getheader("Content-Security-Policy"))


if __name__ == "__main__":
    unittest.main()
