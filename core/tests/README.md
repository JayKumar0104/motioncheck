# Tests of motioncheck-core

`python3 tools/run_tests.py core` in the repository, or in a release: `"$MCCORE_PYTHON" -B -m unittest discover -s tests`.

| file or folder | what |
|---|---|
| `test_core.py`, `test_phase16_*.py`, `test_phase17_*.py` (and later ones) | unit and command-line tests |
| `run_examples.py`, `expected/` | the examples, compared with answers that were written down first |
| `run_c4.py`, `fixtures/make_gauges.py` | 114 controls of numerical consistency |
| `analytic/`, `analytic16/`, `analytic17/` | scenes with exact answers, derived in `derive*.py` before the program ran on them |
| `install/cold_install.sh` | installs a release zip from nothing and tries every documented refusal; needs pypi.org |

**Sealed answers.** `SEAL*.txt` hold the SHA-256 of the answer files at the time when they were written, before the program ran. The runners compare them.
An answer is never changed because the program disagrees: `ERRATA*` and `ADJUDICATIONS*` hold the corrections, each with its derivation. In this
repository the names of reviewers were taken out of the texts of some answer files; the seals name the earlier hashes, too, and every number is the
same.

Labels such as "Phase 16", "rc2" or "C3" belong to the record of the development, which is not in this repository.
