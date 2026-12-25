"""Compile once per process, unlink the shared object immediately after loading."""
import ctypes as ct
import subprocess
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np


@lru_cache(maxsize=1)
def library():
    with TemporaryDirectory(prefix="mc-ray-") as tmp:
        dst = tmp + "/ray.so"
        subprocess.run(["c++", "-std=c++17", "-O3", "-fPIC", "-shared",
                        str(Path(__file__).with_suffix(".cpp")), "-o", dst], check=True)
        lib = ct.CDLL(dst)
    ptr, n = ct.c_void_p, ct.c_int
    lib.make.argtypes, lib.make.restype = [ptr, n], ptr
    lib.cast.argtypes, lib.cast.restype = [ptr, ptr, ptr, n, ptr, ptr], None
    lib.release.argtypes, lib.release.restype = [ptr], None
    return lib


class Rays:
    def __init__(self, triangles):
        self.tris = np.ascontiguousarray(triangles, dtype="d")
        self.lib = library()
        self.handle = self.lib.make(self.tris.ctypes.data, len(self.tris))

    def __del__(self):
        if getattr(self, "handle", None):
            self.lib.release(self.handle)

    def __call__(self, origins, directions):
        o = np.ascontiguousarray(origins, dtype="d").reshape(-1, 3)
        d = np.ascontiguousarray(np.broadcast_to(directions, o.shape), dtype="d")
        dist, hit = np.empty(len(o)), np.empty(len(o), dtype="i")
        self.lib.cast(self.handle, o.ctypes.data, d.ctypes.data, len(o), dist.ctypes.data, hit.ctypes.data)
        dist[hit < 0] = np.inf
        return dist, hit
