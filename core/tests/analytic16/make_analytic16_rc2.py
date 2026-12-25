"""Phase 16 rc2 addendum: the generator. Builds the STEP files and motioncheck.core/1 inputs of cases16_rc2.py with the
sealed rc1 generator's own functions (make_analytic16.py, unchanged), only pointing it at the rc2 case table.

usage: <qualified python> -B make_analytic16_rc2.py OUT_DIR [CASE ...]     (refuses an existing OUT_DIR)
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cases16_rc2 as C2  # noqa: E402
import make_analytic16 as M  # noqa: E402

M.C = C2

if __name__ == "__main__":
    M.main(sys.argv)
