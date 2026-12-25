"""For tests that need inputs which are not part of every tree: they are skipped with the exact missing path, and nothing else is ever
turned into a skip. No test of this repository needs it now; a test that depends on material of your own can use it."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def missing(*rels):
    return [r for r in rels if not os.path.exists(os.path.join(ROOT, r))]


def why(m):
    return "not in this tree: " + ", ".join(m[:3])


def history(*rels):
    """Decorator: skip the test or class unless every named path exists under the app root."""
    m = missing(*rels)
    return unittest.skipIf(bool(m), why(m))


def require_history(*rels):
    """For setUpModule/setUpClass: raise SkipTest unless every named path exists."""
    m = missing(*rels)
    if m:
        raise unittest.SkipTest(why(m))


def have(*rels):
    return not missing(*rels)
