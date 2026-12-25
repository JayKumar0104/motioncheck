# Installation

| needed | why |
|---|---|
| macOS on Apple silicon (arm64), Terminal not under Rosetta | the geometry kernel was tested there and nowhere else |
| CPython 3.13 for arm64, with `venv` and `pip` | every other version is refused |
| 1.5 GB of free space while installing, 0.8 GB after | build123d, Open CASCADE and what they need |
| pypi.org and files.pythonhosted.org, once | 67 packages, about 220 MB; every file is checked against its SHA-256 |
| a current browser with WebGL 2 | tested in Chromium |
| `c++` (the macOS command-line tools), for the Printability page alone | its first analysis compiles a small library; without it the rest works |

Node, Homebrew, administrator rights and an account are not needed.

## The Workbench

From a release zip or from this repository, it is the same: the folder with `install.sh` in it.

```sh
sh workbench/install.sh --check                  # is this Mac suitable? creates nothing
sh workbench/install.sh                          # or double-click "Install MotionCheck Workbench.command"
"workbench/MotionCheck Workbench.command"        # or double-click it
```

The installer makes `~/.motioncheck-workbench-preview/venv` and notes it for the launcher. Options: `--python PATH` (which CPython 3.13),
`--prefix FOLDER` (another place), `--wheels FOLDER` (no network). It can be run again at any time. Everything else about using it:
[workbench/app/docs/INSTALL.md](../workbench/app/docs/INSTALL.md).

## The core

The core runs from a release folder only: it compares every file of its folder with its manifest before each command.

```sh
python3 core/tools/build_release.py ../mccore-build          # from the repository; or unpack a release zip
cd ../mccore-build/motioncheck-core-*
sh install.sh                                                 # makes ~/.motioncheck-core/venv, then runs the self test
. "$HOME/.motioncheck-core/env.sh"                            # in each new Terminal window
bin/mccore version
```

More, and the same by hand: [core/docs/INSTALL.md](../core/docs/INSTALL.md).

## One environment for both

The two lock files name the same packages. After installing one product, the other can use its environment:
`"workbench/MotionCheck Workbench.command" --python ~/.motioncheck-core/venv/bin/python` (remembered), or
`export MCCORE_PYTHON=~/.motioncheck-workbench-preview/venv/bin/python`. The uninstaller of the first product then takes it away from both.
