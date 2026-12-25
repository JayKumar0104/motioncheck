"""Phase 17 report custody (contract R1-R3): every moment of an export, every kind of change.

Not a list of known lines: for each way a file can change (tests/_custody17.py `changes`, `request_changes`, ...) the
export is run once for every moment at which the change could happen, and every single answer is judged: a page that
agrees with itself, its record, its headers, the API answer and the disk, or a refusal that leaves nothing that says
"current".

- `EveryLook`: before each file-system call that touches an affected path (all moments that can be told apart), each
  change once for good and once put back at the next look; an explicit selection, the automatic one, requests made
  through links and aliases, an mcdfma result, a run that ends meanwhile, and folders that are moved away.
- `EveryLine` (test_phase17_custody_lines.py): before each executed line of report.build() and report._publish(), one
  change of every target, for good and put back before the next line.
A change between the first look at a file and the publication has to refuse the export, also when it was put back.

WB_P17_FULL=1 runs every change at every line (about four times the time). WB_P17_OUT=FILE keeps the outcome table."""
from __future__ import annotations

import collections
import os
import re
import unittest

from workbench.tests import _custody17 as C


class Schedules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = C.Fixture.get()

    def setUp(self):
        self.addCleanup(self.fx.reset)

    def sweep(self, what, body, change, mode="looks", codes=(), least=2):
        """The change at every moment of the export; all answers judged, all wrong ones reported together."""
        s, st, rep, wrong = C.run(self.fx, body, None, None, mode, codes, change.affects)
        self.assertEqual((st, wrong), (200, []), f"{what}: the export without a change ({rep})")
        points = s.points
        self.assertGreaterEqual(len(points), least, (what, change.name))
        out, bad, kinds = collections.Counter(), [], collections.Counter()
        for at in range(len(points)):
            s, st, rep, wrong = C.run(self.fx, body, change, at, mode, codes, None)
            if not s.fired:
                continue
            out["refused: " + rep["error"]["code"] if st != 200 else
                "current" if rep["claim"]["current"] else "not current"] += 1
            if wrong:
                kinds.update({re.sub(r" [\w./-]+ is \w+ on the page.*|: .*|[({].*", "", w) for w in wrong})
                bad.append(f"  {s.fired} -> {st} {(rep.get('claim') or rep.get('error')).get('status', '')}: {wrong}")
        if os.environ.get("WB_P17_OUT"):
            with open(os.environ["WB_P17_OUT"], "a") as fh:
                fh.write("\t".join(map(str, (mode, what, change.name, len(points), dict(out), f"{len(bad)} wrong",
                                             dict(kinds)))) + "\n")
        self.assertEqual(bad, [], f"{what}, {change.name}: {len(bad)} of {len(points)} moments\n" + "\n".join(bad[:6]))
        return out

    def every(self, items, refusals=0, **kw):
        """`refusals`: at how many moments, at least, the change must have been noticed and refused."""
        for what, body, change in items:
            with self.subTest(what, change=change.name):
                out = self.sweep(what, body, change, **kw)
                self.assertGreaterEqual(sum(n for k, n in out.items() if k.startswith("refused")), refusals, out)


class EveryLook(Schedules):
    def _explicit(self, restore):
        return [(t, self.fx.request(), c) for t, cs in C.changes(self.fx, restore).items() for c in cs]

    def test_a_change_for_good(self):
        self.every(self._explicit(False), refusals=4)    # after the first look, both comparisons with the disk notice

    def test_a_change_that_is_put_back(self):
        self.every(self._explicit(True), refusals=4)

    def test_with_the_automatic_selection(self):
        targets = ("input a (a link)", "result", "run record", "baseline")
        for restore in (False, True):
            cs = C.changes(self.fx, restore)
            self.every([(f"automatic: {t}", self.fx.request(result=None), c) for t in targets for c in cs[t]])

    def test_a_newer_run_appears(self):
        for restore in (False, True):
            for c in C.listing_changes(self.fx, restore):
                self.every([("automatic", self.fx.request(result=None), c), ("explicit", self.fx.request(), c)])

    def test_paths_of_the_request(self):
        for restore in (False, True):
            self.every([(w, b, c) for w, (b, cs) in C.request_changes(self.fx, restore).items() for c in cs])

    def test_an_mcdfma_result(self):
        for restore in (False, True):
            self.every([("DFMA", self.fx.request(dfma=self.fx.D), c) for c in C.dfma_changes(self.fx, restore)])

    def test_a_historical_export(self):
        """Its evidence may differ from the disk, and must then say how: never from one moment to another."""
        good = self.fx.good
        self.fx.toml.write_bytes(self.fx.toml.read_bytes() + b"\n# later\n")        # stale from the start
        self.fx.good = self.fx._state()
        try:
            cs = C.changes(self.fx)
            self.every([(f"historical: {t}", self.fx.request(historical=True), cs[t][0]) for t in cs])
        finally:
            self.fx.good = good

    def test_folders_moved_away(self):
        self.every([("folder", self.fx.request(), c) for c in C.folder_changes(self.fx)])


if __name__ == "__main__":
    unittest.main()
