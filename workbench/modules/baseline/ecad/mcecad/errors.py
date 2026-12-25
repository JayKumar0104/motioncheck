"""Exceptions and exit codes.

Exit codes (same meaning as MotionCheck): 0 PASS, 1 FAIL, 2 command line misuse or unreadable input, 3 INCONCLUSIVE or a
setup error (a result JSON is still written when possible), 4 internal error. A setup or internal error is never success.
"""


class McEcadError(Exception):
    """Base class."""


class InputError(McEcadError):
    """An input file cannot be read or is not in a supported format (exit 2)."""


class SetupError(McEcadError):
    """The project cannot be checked as written (exit 3, never PASS)."""

    def __init__(self, message, code="setup_error"):
        super().__init__(message)
        self.code = code


EXIT = {"PASS": 0, "FAIL": 1, "USAGE": 2, "INCONCLUSIVE": 3, "SETUP": 3, "ERROR": 4}
