"""`motioncheck-app --stdio` (Phase 16 rc2): the Workbench API over the server process's own stdin and stdout.

For hosts that deny every socket bind (loopback and Unix-domain), so a harness or the host check can still drive the
ordinary installed app with real jobs. No socket, no path is opened for the transport: the parent writes requests to
the child's stdin pipe and reads responses from its stdout pipe (inherited descriptors). A browser cannot use it.

Framing, both directions: b"MCWB1" + 4-byte big-endian length + one complete HTTP/1.1 message. Each request is
answered by exactly one response frame, in order (one request at a time; jobs still run in their own worker threads
and child processes, so polling works). The request goes through the same Handler as every other transport: the
per-launch token and the Host check apply unchanged. At start the server keeps private duplicates of descriptors 0 and
1 for the frames and points 0 at /dev/null and 1 at stderr, so nothing else the process prints can corrupt a frame.
End of input stops the server.
"""
from __future__ import annotations

import io
import os
import struct
import sys

MAGIC = b"MCWB1"
MAX_FRAME = 64 * 1024 * 1024


def write_frame(fh, payload: bytes):
    fh.write(MAGIC + struct.pack(">I", len(payload)) + payload)
    fh.flush()


def read_frame(fh):
    """One frame's payload, or None at a clean end of input. Raises ValueError on a malformed frame."""
    head = _read_exact(fh, len(MAGIC) + 4)
    if head is None:
        return None
    if head[:len(MAGIC)] != MAGIC:
        raise ValueError("not a Workbench stdio frame")
    (n,) = struct.unpack(">I", head[len(MAGIC):])
    if n > MAX_FRAME:
        raise ValueError(f"frame of {n} bytes exceeds {MAX_FRAME}")
    body = _read_exact(fh, n)
    if body is None:
        raise ValueError("input ended inside a frame")
    return body


def _read_exact(fh, n):
    buf = b""
    while len(buf) < n:
        b = fh.read(n - len(buf))
        if not b:
            if not buf:
                return None
            raise ValueError("input ended inside a frame")
        buf += b
    return buf


class _Conn:
    """The request handler's connection: reads the request bytes, collects the response bytes."""

    def __init__(self, data):
        self.data, self.out = data, bytearray()

    def makefile(self, mode="rb", *a, **k):
        return io.BytesIO(self.data)

    def sendall(self, b):
        self.out += bytes(b)

    def settimeout(self, *a):
        pass

    def setsockopt(self, *a):
        pass

    def close(self):
        pass


class StdioServer:
    """Stands where the listening server stands in make_server (the same attributes are set on it)."""

    server_address = ("stdio", 0)

    def __init__(self, inp=None, out=None):
        if inp is None or out is None:
            inp = os.fdopen(os.dup(0), "rb", buffering=0)
            out = os.fdopen(os.dup(1), "wb")
            fd = os.open(os.devnull, os.O_RDONLY)
            os.dup2(fd, 0)
            os.close(fd)
            sys.stdout.flush()
            os.dup2(2, 1)                    # stray prints go to stderr, never into a frame
        self.inp, self.out = inp, out
        self.stopped = False

    def handle(self, request: bytes) -> bytes:
        from .app import Handler
        c = _Conn(request)
        try:
            Handler(c, ("stdio", 0), self)
        except Exception as e:  # noqa: BLE001 - a broken request is answered, never fatal
            body = f'{{"error": {{"code": "internal_error", "message": "{type(e).__name__}"}}}}'.encode()
            return (b"HTTP/1.1 500 Internal Server Error\r\nContent-Type: application/json\r\nContent-Length: "
                    + str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n" + body)
        return bytes(c.out)

    def serve_forever(self, poll_interval=None):
        while not self.stopped:
            try:
                req = read_frame(self.inp)
            except ValueError as e:
                print(f"motioncheck-app --stdio: {e}; stopping", file=sys.stderr)
                return
            if req is None:
                return
            write_frame(self.out, self.handle(req))

    def shutdown(self):
        self.stopped = True

    def server_close(self):
        try:
            from .modules import api as _mods
            _mods.shutdown()
        except Exception:  # noqa: BLE001 - closing must not fail
            pass
        for fh in (self.inp, self.out):          # Phase 17: the two frame streams are this server's own; nobody else
            try:                                  # closes them (they were left to the interpreter's exit)
                fh.close()
            except OSError:                       # the parent is gone: nothing to flush to
                pass
