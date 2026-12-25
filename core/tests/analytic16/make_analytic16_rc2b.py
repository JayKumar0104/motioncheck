"""rc2 addendum 2: the generator (the sealed rc1 generator's functions, pointed at cases16_rc2b.py)."""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cases16_rc2b as C3  # noqa: E402
import make_analytic16 as M  # noqa: E402

M.C = C3

if __name__ == "__main__":
    M.main(sys.argv)
