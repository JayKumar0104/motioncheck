"""Typed failures of the experimental core. Each maps to one documented exit status (README "Exit status")."""
from __future__ import annotations

EXIT = {"PASS": 0, "FAIL": 1, "INPUT_REFUSED": 2, "UNDECIDED": 3, "INTERNAL_ERROR": 4, "RUNTIME_REFUSED": 5}


class CoreError(Exception):
    code = "core_error"
    exit = EXIT["INTERNAL_ERROR"]

    def __init__(self, message, *, reasons=None, observed=None, code=None):
        super().__init__(message)
        self.message = message
        self.reasons = list(reasons or [])
        self.observed = observed
        if code:
            self.code = code

    def to_json(self):
        return {"code": self.code, "message": self.message, "reasons": self.reasons}


class InputRefused(CoreError):
    """The input was refused before any evaluation (schema, allowlist, identity, obstacles, files). Exit 2."""
    code = "input_refused"
    exit = EXIT["INPUT_REFUSED"]


class RuntimeRefused(CoreError):
    """The interpreter, packages, native artifacts, manifest or numerical preflight do not qualify. Exit 5."""
    code = "runtime_refused"
    exit = EXIT["RUNTIME_REFUSED"]
