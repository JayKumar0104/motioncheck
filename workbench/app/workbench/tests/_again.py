"""A job that ends with "a volume came and went in an instant ... Run the check again" (server/watch.py, UNTOLD) says nothing about
what a test wants to know: another program mounted a volume at that moment, or test_phase17_watch did, beside this one. The
tests do what the message says."""
from __future__ import annotations


def again(run):
    """The finished job (a dict) that `run` submits and waits for; once more as long as somebody else's volume was in the way."""
    from workbench.server.watch import UNTOLD
    while True:
        g = run()
        if UNTOLD not in (g.get("error_reason") or ""):
            return g
