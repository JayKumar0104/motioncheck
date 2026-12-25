"""Phase 17: the geometry kernel runs on one thread (mccore/runtime.py one_kernel_thread).

The checker asks the pinned kernel for distances on all its threads. On one hard input the kernel then crashed now and then
(it had written into memory that was already freed), and which of several equally near points it named depended on which
thread finished first. With one thread neither was seen.

Run with the qualified interpreter: <python> -B -m unittest discover -s tests"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
QUICK = ROOT / "examples" / "quickstart" / "quickstart.core.toml"

CODE = """import json, sys
sys.path.insert(0, sys.argv[1])
from mccore import bootstrap
bootstrap.install()
from OCP.OSD import OSD_ThreadPool
before = OSD_ThreadPool.DefaultPool_s(int(sys.argv[2])).NbThreads()
from mccore import engine, schema
r = engine.evaluate(schema.parse(sys.argv[3]))
print("SEEN " + json.dumps([before, OSD_ThreadPool.DefaultPool_s().NbThreads(), r["runtime"]["kernel_threads"], r["overall"]]))
"""


class OneKernelThread(unittest.TestCase):
    def test_whatever_the_pool_was_before(self):
        env = dict(os.environ)
        if not (ROOT / "MANIFEST.json").is_file():
            env["MCCORE_CHECKER_ROOT"] = str(ROOT / "vendor")
        for threads in (1, 4):
            with self.subTest(threads):
                p = subprocess.run([sys.executable, "-B", "-c", CODE, str(ROOT), str(threads), str(QUICK)],
                                   capture_output=True, text=True, env=env, timeout=600)
                seen = [line[5:] for line in p.stdout.splitlines() if line.startswith("SEEN ")]
                self.assertEqual([json.loads(x) for x in seen], [[threads, 1, 1, "FAIL"]], p.stderr[-800:])


if __name__ == "__main__":
    unittest.main()
