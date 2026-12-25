"""The first-cut route table (rc6 allowlist.json, Release.md "How to enforce the boundary"). Default deny.

Enforced three times: at build (build_release.py ships only the files these routes need), at parsing (schema.py
accepts only these check kinds, nothing else), and at dispatch (engine.dispatch refuses any route not listed here,
and refuses a checker result that delivers anything other than exactly the requested checks)."""
from __future__ import annotations

ROUTES = {
    "step.inventory": {"ceiling": "read_only", "claim": "Solids, names, units and hashes of a STEP file"},
    "motion.clearance": {"ceiling": "bounded", "claim": "Named rigid pairs at the CAD pose",
                         "require": ["positive_distance_or_confirmed_interference"]},
    "motion.move": {"ceiling": "bounded", "claim": "Prescribed straight rigid sweep of one body or fixed group",
                    "require": ["unit_vector_ordered_stations", "unbroken_translation", "no_allowed_contacts"]},
    "motion.replay": {"ceiling": "diagnostic", "claim": "Same-kernel re-measurement of named witnesses only",
                      "require": ["all_witnesses_rematched", "same_versions"]},
}
DENIED = ["motion.swing", "motion.slide", "motion.lift_off", "motion.other", "motion.compare", "compare.repair",
          "workbench.*", "stack.*", "fastener.*", "cad.*", "assembly.*", "captive.*", "fit.*", "access.*",
          "selection.*", "export.*", "fdm.*", "dfma.*", "tolerance.*", "unclassified"]
KIND_TO_ROUTE = {"clearance": "motion.clearance", "move": "motion.move"}


def route_of(kind):
    r = KIND_TO_ROUTE.get(kind)
    if r is None or r not in ROUTES:
        return None
    return r


def describe():
    return {"default": "deny", "routes": ROUTES, "denied_examples": DENIED}
