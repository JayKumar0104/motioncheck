"""Phase 17 report custody: one change of every target before each executed line of report.build() and report._publish(), for
good and put back before the next line. The other half of test_phase17_custody_schedules.py, which says what must hold; a
module of its own so that the two can run at the same time.

WB_P17_FULL=1 runs every change at every line (about four times the time)."""
from __future__ import annotations

import os
import unittest

from workbench.tests import _custody17 as C
from workbench.tests import test_phase17_custody_schedules as S


class EveryLine(S.Schedules):
    def test_every_line_of_build_and_publish(self):
        from workbench.server import report
        full = os.environ.get("WB_P17_FULL") == "1"
        codes = {report.build.__code__, report._publish.__code__}
        for restore in (False, True):
            items = [(t, self.fx.request(), c) for t, cs in C.changes(self.fx, restore).items()
                     for i, c in enumerate(cs) if full or i == 0 or (i == 1 and t == "input a (a link)" and not restore)]
            items += [(w, b, cs[0]) for w, (b, cs) in list(C.request_changes(self.fx, restore).items())[:5 if full else 1]]
            self.every(items, refusals=60, mode="lines", codes=codes, least=120)


if __name__ == "__main__":
    unittest.main()
