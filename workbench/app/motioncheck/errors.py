"""Typed failures. Both end a run with a structured INCONCLUSIVE result and exit 3 rather
than a traceback, so a broken input can never look like a PASS and always leaves JSON."""


class SetupError(SystemExit):
    """The rule or the inputs cannot be checked as written: bad numbers, a name that matches
    nothing or several things, an empty pair set, an unreadable STEP. Subclasses SystemExit
    so older callers that caught SystemExit from the loader keep working."""

    def __init__(self, message, *, next_step=None, candidates=None, code="setup_error", detail=None):
        super().__init__(message)
        self.message = message
        self.next_step = next_step
        self.candidates = candidates or []
        self.reason_code = code
        self.detail = detail        # optional {key: value} merged into as_reason() (phase 6: e.g. "cycle")

    def as_reason(self):
        r = {"code": self.reason_code, "message": self.message}
        if self.next_step:
            r["next_step"] = self.next_step
        if self.candidates:
            r["candidates"] = self.candidates
        for k, v in (getattr(self, "detail", None) or {}).items():
            r.setdefault(k, v)
        return r


class EvaluationError(Exception):
    """A geometry query failed (distance, Boolean, support extent). The pair it belongs to
    becomes INCONCLUSIVE; a definite FAIL elsewhere still stands."""

    def __init__(self, message, *, pair=None, s=None):
        super().__init__(message)
        self.message = message
        self.pair = pair
        self.s = s
