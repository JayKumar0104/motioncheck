"""Runs last (alphabetical): every module process this suite started is gone, and the registry stops cleanly."""
from __future__ import annotations

import time
import unittest

import support as S
from workbench.server.modules import api


class ZZNoOrphans(unittest.TestCase):
    def test_no_module_process_left(self):
        jobs = list(api.registry().jobs.values())
        api.shutdown()
        time.sleep(0.5)
        started = [j for j in jobs if j.pid]
        self.assertTrue(started, "the suite started module processes")
        for j in started:
            self.assertTrue(j.done.is_set(), j.id)
            self.assertFalse(S.pid_alive(j.pid), f"{j.module} job {j.id} pid {j.pid} still alive")
            self.assertEqual(S.group_members(j.pid), [], f"{j.module} job {j.id}: process group not empty")
        left = S.processes_mentioning(str(S.APP_HOME))
        if left is None:
            self.skipTest(f"classified: processes cannot be listed on this host. The groups of the {len(started)} jobs "
                          "started here are empty (asked of the kernel); whether anything else is left is not known")
        self.assertEqual(left, [], "processes still running with this suite's app home in their command line")


if __name__ == "__main__":
    unittest.main()
