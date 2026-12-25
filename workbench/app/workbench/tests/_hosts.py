"""Servers for tests, on hosts that allow binding 127.0.0.1 and on hosts that do not (Phase 17).

Where a sandbox profile denies loopback `app.make_server` ends the process with its reason. In a fixture that ended the
whole test module: no result, not even a skip. So

- a test that speaks HTTP to a server asks `need_loopback()` first and is skipped there, with the reason;
- a test that calls `app.Handler` itself needs the server's attributes and no socket: `handler_server()` works everywhere;
- a test that starts a sandbox of its own asks `need_sandbox()`: macOS refuses one inside another."""
from __future__ import annotations

import socket
import subprocess
import unittest
from unittest import mock


def need_loopback():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
    except PermissionError as e:
        raise unittest.SkipTest(f"classified: this host denies binding 127.0.0.1 ({e.strerror})") from None


def need_sandbox():
    try:
        p = subprocess.run(["sandbox-exec", "-p", "(version 1)(allow default)", "/usr/bin/true"], capture_output=True,
                           text=True)
        why = p.stderr.strip() if p.returncode else None
    except OSError as e:
        why = str(e)
    if why is not None:
        raise unittest.SkipTest(f"classified: no sandbox can be started on this host ({why[:120]})")


class _NoSocket:
    """Stands where the listening server stands in make_server, which sets the same attributes on it."""
    server_address = ("127.0.0.1", 0)

    def __init__(self, *args):
        pass

    def server_close(self):
        pass


def handler_server(token):
    from workbench.server import app
    with mock.patch.object(app, "Server", _NoSocket):
        return app.make_server(port=0, token=token)
