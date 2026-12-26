# For maintainers

Everything below runs on macOS on Apple silicon with CPython 3.13. `PY` is the Python with the CAD packages, for example
`~/.motioncheck-workbench-preview/venv/bin/python`; the scripts find the installers' environments by themselves.

## Layout

```
core/        motioncheck-core: mccore/ (the program), vendor/motioncheck/ (21 pinned checker modules), tests/, tools/, docs/, examples/
workbench/   app/motioncheck (the whole checker), app/workbench (server, web client, recorded example results, tests), modules/baseline (AutoScan, ECAD,
             Printability), launchers, installer
tools/       everything that concerns the repository; tools/tests tests them
```

`contents.py` and `closest.py` are the same file in `core/mccore` and in `workbench/app/workbench/server`; the 21 checker modules are the same in
`core/vendor` and `workbench/app`. The build compares them.

## Every day

| task | command |
|---|---|
| all fast and all CAD checks | `sh tools/ci_local.sh` |
| only what needs no CAD packages | `sh tools/ci_local.sh scan files pins build tools` |
| one suite, or some of its modules | `python3 tools/run_tests.py workbench test_stackcalc test_jobs` (`--list`, `--jobs N`, `--python PY`) |
| start the Workbench from the sources | `"workbench/MotionCheck Workbench.command"`; it calls itself a development tree |
| start the core from the sources | build it first; or `MCCORE_CHECKER_ROOT=$PWD/core/vendor core/bin/mccore ...` for a try |
| build both products | `python3 tools/build_all.py ../build` |
| check or renew the web client | `python3 tools/web_build.py --check` / `--update` |
| work on the web client | in a copy of `workbench/app/workbench/web`: `npm ci`, `npm run dev`, with the server started by `app/bin/motioncheck-app --no-open --port 8765 --dev-token devtoken` |
| look for private content | `python3 tools/scan_public.py --terms ~/my-private-terms.txt` |

The suites are long: `core` and `workbench` take half an hour or more each on eight cores, `checker` and the modules some minutes. Run the modules
that your change touches, and the whole suites before a release.

After a change of

- a **file name**, or a new file: `python3 tools/public_files.py write`, and read the difference of `tools/public_files.txt`;
- a **module** in `workbench/modules/baseline`, or an example that has a hash list: `python3 tools/update_pins.py`;
- the **web client's sources or packages**: `python3 tools/web_build.py --update`;
- an **example or the checker**: `python3 tools/make_example_results.py --python PY`, which records the shipped results again and puts a neutral
  folder in the place of the one they were made in.

## The checker

`core/release/CHECKER_PINS.json` fixes the 21 vendored modules by SHA-256, and the core refuses others. They are not edited in passing: a change of
the checker's code needs its own tests, the core's numerical controls and analytic suites (`sh tools/ci_local.sh core-full`), and new pins. What was
edited for this repository, two docstrings, is in [CHECKER_PROVENANCE.md](CHECKER_PROVENANCE.md) with the proof that the code is the same.

The same holds for `core/mccore/RUNTIME_PIN.json` (the native libraries) and for the lock files: a new version of build123d or of the kernel is
a new qualification, not an update.

## A release

1. Set the versions: `core/mccore/__init__.py` (and the places that name it: `grep -rn '0\.1\.3' core --include='*.md' --include='*.py'`),
   `VERSION` in `tools/build_workbench.py`, the first lines of `workbench/README.md`, both `CHANGELOG.md`.
2. `sh tools/ci_local.sh`, then `sh tools/ci_local.sh web install core-full`. Everything has to pass, and nothing may be NOT RUN.
3. `python3 tools/scan_public.py --terms FILE` with your own list of names that must not appear.
4. `python3 tools/build_all.py ../release`; note `SHA256SUMS`. Build it on a second Mac and compare the build ids
   ([REPRODUCIBLE_BUILD.md](REPRODUCIBLE_BUILD.md)).
5. Try the zips as a user on an account without any of this: install, first example, uninstall (`app/tools/host_check.py`).
6. Look at the pages in a browser. Nothing here checks how they look.

## Hosted checks

`.github/workflows/ci.yml` (push and pull request) and `heavy.yml` (by hand) call `tools/ci_local.sh` and nothing else. What the test
results here rest on is the script, run on a Mac. Permissions are `contents: read`; the actions are pinned by commit. The commits were read
with `git ls-remote --tags https://github.com/actions/...` on 2026-12-23. To renew one: read the new tag's commit in the same way, look at the
action's changes, and change the hash together with its comment.

**A push checks only a part:** builds, the web client, the quick start, the application's start and the checker's own tests. The tests of the core, the
application's server, AutoScan, ECAD, printability and the modules run by hand (*Actions > long checks*), or on your Mac with `sh tools/ci_local.sh core
workbench modules ecad autoscan printability`. Run them before a release and after a change to any of these. GitHub's Macs have no KiCad, so ten ECAD tests
that need KiCad's 3D models are skipped there and run only where KiCad 10 is installed.

A step that cannot run is reported as NOT RUN and fails the job (exit 3); skipped tests are counted apart and listed with their reasons.

## Names in the sources

Comments, file names and test names carry labels such as `Phase 16`, `rc2`, `C3`, `P10-E1` or "lane". They belong to the record of the
development, which is not in this repository. Nothing depends on them; new code does not need them.
