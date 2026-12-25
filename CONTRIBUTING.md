# Contributing

MotionCheck is experimental and under the [MIT license](LICENSE). For anything bigger than a small fix, open an issue first so we don't both build the same thing. What I already know about is in [Known issues](KNOWN_ISSUES.md).

## Reporting a problem

- **Something breaks or confuses**: the issue form *Bug*. Give the version, the command or the steps, the exact message.
- **A number or a verdict is wrong**: the issue form *Wrong result*. Give your own calculation, not only a feeling.
- **Never attach a confidential design.** Reduce the problem to a few boxes and cylinders in a new STEP file that you may share. Results and reports
  contain the paths of your files: look through them first.
- A security problem: [SECURITY.md](SECURITY.md), not an issue.

## Changing something

1. `sh tools/ci_local.sh scan files pins build tools` needs only Python. With the CAD packages (`sh workbench/install.sh`), run the test modules that your
   change touches: `python3 tools/run_tests.py workbench test_jobs`. [docs/MAINTAINERS.md](docs/MAINTAINERS.md) lists every command.
2. Write the expected answer of a new example or test down before the program computes it, with the calculation. Never change an expected value
   because the program disagrees; find out who is wrong.
3. Keep words apart: *measured* is one pose, *proven* holds for all; a sample is never a bound; INCONCLUSIVE is not a kind of PASS; agreement of a
   replay is not a proof.
4. The exit codes are a contract: 0 PASS, 1 FAIL, 3 undecided, 4 internal error, 5 (core) refused runtime. 2 is refused input in the core; the checker
   behind the Workbench uses it for misuse of the command line, and 3 for an input or a rule that cannot be checked and for a PASS that it measured and could not prove. An error never looks like a verdict.
5. The checker's modules, the kernel's version and the lock files are pinned on purpose (docs/MAINTAINERS.md, "The checker").
6. Only files that you wrote, or whose origin and license you name. No private designs, names, paths or keys: `tools/scan_public.py` looks for them.
