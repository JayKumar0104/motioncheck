"""Automatic checks (SPEC section 3). Each module adds findings to the context's collector."""


class Ctx:
    """What every check reads: inventory, profile, pair records, the findings collector and run control."""

    def __init__(self, inv, profile, findings, progress, control, intent=None):
        self.inv, self.profile, self.F = inv, profile, findings
        self.progress, self.control = progress, control
        self.pairs = {}
        self.radius = None
        self.classes = {}            # (i, j) -> interference classification dict
        self.intent = intent or {}
        self.relationships = []
        self.fits = []               # coaxial clearance fits (relationships, not findings)
        self.motion = None
        self.misaligned_holes = set()
        self.misaligned_partners = {}

    def solid(self, i):
        return self.inv.solids[i]
