"""phase12/SPEC.md 1 I2, 8: an unhandled exception exits 4 (internal error), never 1 (FAIL), and writes no result."""
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


class InternalErrorExitCode(unittest.TestCase):
    def _run(self, inject):
        code = textwrap.dedent(f"""
            import runpy, sys
            sys.argv = ['motioncheck'] + {inject[0]!r}
            import motioncheck.{inject[1]} as m
            def boom(*a, **k):
                raise RuntimeError('injected crash')
            setattr(m, {inject[2]!r}, boom)
            runpy.run_module('motioncheck', run_name='__main__')
        """)
        env = dict(os.environ, PYTHONPATH=ROOT)
        return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=ROOT,
                              timeout=300)

    def test_crash_exits_4_without_result(self):
        out = os.path.join(tempfile.mkdtemp(prefix="mc-exit4-"), "r.json")
        p = self._run((["project", "check", os.path.join(ROOT, "examples/quickstart/quickstart.toml"), "--out", out],
                       "project", "_run_project"))
        self.assertEqual(p.returncode, 4, p.stderr[-2000:])
        self.assertIn("internal error (exit 4)", p.stderr)
        self.assertFalse(os.path.exists(out))

    def test_crash_in_parts_exits_4(self):
        p = self._run((["parts", os.path.join(ROOT, "examples/quickstart/quickstart.step")], "cli", "cmd_parts"))
        self.assertEqual(p.returncode, 4, p.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
