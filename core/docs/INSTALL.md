# Installing motioncheck-core 0.1.4 (experimental)

motioncheck-core runs on **one qualified platform** and refuses every other runtime with exit 5. Install takes a few
minutes (about 220 MB of wheels are downloaded once).

## Prerequisites

| prerequisite | why |
|---|---|
| **macOS on Apple silicon** (Darwin arm64) | the only validated platform |
| **CPython 3.13 for arm64** (tested: 3.13.9), with `venv` and `pip` | the interpreter is part of the qualified runtime; 3.12, 3.14, x86_64/Rosetta and other implementations are refused |
| **network access to `https://pypi.org` and `https://files.pythonhosted.org`** | pip downloads the 67 locked wheels; every file is checked against the SHA-256 in `requirements-lock.txt` |
| `unzip`, `sh` (part of macOS) | to extract the release and run the launcher |

Nothing else is installed system-wide; nothing third-party ships in the release (see `THIRD_PARTY_NOTICES.md`).

## Install with the script

In the unpacked release folder:

```sh
sh install.sh --check      # is this Mac suitable? creates nothing
sh install.sh              # makes ~/.motioncheck-core/venv from requirements-lock.txt, then runs the self test
. "$HOME/.motioncheck-core/env.sh"      # in each new Terminal window: names that Python for bin/mccore
```

The script changes nothing outside `~/.motioncheck-core` and can be run again at any time. `sh uninstall.sh` shows what it would
remove; `sh uninstall.sh --yes` removes it. The next section does the same by hand.

## Install by hand

Use any CPython 3.13 arm64 executable in place of `python3.13` (for example a python.org or Homebrew 3.13, or an
Anaconda 3.13). Keep the virtual environment and your output files **outside** the release folder: the release
verifies its own file list before every command, and any extra file inside it is refused (exit 5).

```sh
# 0. check the interpreter: must print "Darwin arm64 3.13"
python3.13 -c 'import platform, sys; print(platform.system(), platform.machine(), "%d.%d" % sys.version_info[:2])'

# 1. extract the release (or use a folder built with tools/build_release.py, see "From a source checkout")
unzip motioncheck-core-0.1.4.zip
cd motioncheck-core-0.1.4

# 2. a new virtual environment outside the release folder, then the hash-locked dependencies from PyPI only
python3.13 -m venv "$HOME/mccore-venv"
"$HOME/mccore-venv/bin/python" -m pip install --require-hashes --only-binary=:all: \
    --index-url https://pypi.org/simple -r requirements-lock.txt

# 3. name the interpreter explicitly (there is no fallback) and qualify the runtime
export MCCORE_PYTHON="$HOME/mccore-venv/bin/python"
bin/mccore version        # exit 0: version, build id, command set
bin/mccore selftest       # exit 0: runtime qualified, 97 native artifacts pinned, numerical preflight

# 4. the quick start (output files go outside the release folder; existing files are never overwritten)
mkdir -p "$HOME/mccore-results"
bin/mccore check examples/quickstart/quickstart.core.toml --json "$HOME/mccore-results/quickstart.json"   # exit 1: FAIL
bin/mccore replay "$HOME/mccore-results/quickstart.json"                                                    # exit 0
```

`bin/mccore` can be run from any working directory (`/path/to/motioncheck-core-0.1.4/bin/mccore ...`).

## What each refusal means

### During `pip install`

| message | meaning | what to do |
|---|---|---|
| `THESE PACKAGES DO NOT MATCH THE HASHES FROM THE REQUIREMENTS FILE` | a downloaded file is not the wheel that was tested (corrupted download, proxy rewrite, or a changed upload) | do not install it; retry on a clean network; report it |
| `Could not find a version that satisfies the requirement ...` (with `--only-binary=:all:`) | no locked wheel for this interpreter: not CPython 3.13, or not arm64 | use a CPython 3.13 arm64 interpreter |
| `Hashes are required in --require-hashes mode` | a requirement without a hash (an edited lock file) | use the shipped `requirements-lock.txt` unchanged |
| connection errors, timeouts, `Max retries exceeded` | no access to pypi.org / files.pythonhosted.org | a network problem, not a product failure; retry with network access |

### From `bin/mccore` (exit status)

| exit | meaning |
|---|---|
| 0 | PASS (check) / every witness agrees (replay) / command succeeded |
| 1 | FAIL: a violation was demonstrated (check) / a witness disagrees (replay) |
| 2 | input refused before evaluation: schema or TOML error, unknown keys, missing or changed STEP file, an unconfirmed identity, **or the `--json` destination already exists** (nothing is evaluated, nothing is written) |
| 3 | UNDECIDED (check) / a witness cannot be replayed (replay) |
| 4 | internal error (never a verdict) |
| 5 | runtime refused: see below |

Exit 5 messages:

- `set MCCORE_PYTHON to the qualified interpreter`: `MCCORE_PYTHON` is unset or not executable.
- `unqualified runtime: interpreter ... is not the validated CPython 3.13`: wrong Python version or implementation.
- `unqualified runtime: <package> <version or missing> is not the validated ...`: `build123d`, `cadquery-ocp-novtk`
  or `numpy` is missing or has another version; reinstall from `requirements-lock.txt` into a **new** venv.
- `locked dependency NAME==VER is not installed` / `installed as X`: an environment that does not match
  `requirements-lock.txt` exactly (a package removed, upgraded or downgraded); reinstall into a **new** venv.
- `a second OCP provider is installed`: `cadquery-ocp` (or another `OCP`) is installed next to
  `cadquery-ocp-novtk`; exactly one provider is allowed. Use a venv made only from the lock.
- `native artifact ... differs from the pinned build`: a native library differs from `mccore/RUNTIME_PIN.json`.
- `the installed files do not match the build manifest: <file>, +<extra>`: a shipped file was changed or removed,
  or an extra file exists inside the release folder (`+name`). Typical causes: a venv or an output file inside the
  folder (a Finder `.DS_Store`, the `._*` files of volumes without attributes and `__pycache__` are ignored). Remove the extra file, or extract the zip again.
- `numerical preflight failed`: the kernel does not reproduce known exact answers on this machine.

## From a source checkout

A source checkout has no `MANIFEST.json`. Build a release folder first (stdlib only, any Python 3):

```sh
python3 tools/build_release.py ../mccore-build --zip    # ../mccore-build/motioncheck-core-0.1.4/ and .zip
```

The build refuses paths and content that must never ship (absolute user paths, hidden files, caches, environments, nested archives, symlinks, unpinned checker modules) and prints the
build id; building the same tree again, or building from the extracted zip, gives the same build id.

Local CI-equivalent (build, self-hosting rebuild, manifest, selftest, unit tests, examples,
numerical controls): `sh tools/ci_local.sh "$MCCORE_PYTHON" ../mccore-ci`.

## Verifying the install gate yourself

`tests/install/cold_install.sh ZIP WORKDIR` repeats the release's cold-install gate: two clean extractions into
paths with spaces, new venvs, an empty HOME and an empty pip cache, the hash-locked install from pypi.org, the
examples, the unit tests and every documented refusal. It needs `MC_BASE_PYTHON` (a CPython 3.13 arm64) and
optionally `MC_WRONG_PYTHON` (another Python) and `MC_ALT_PYTHON` (an interpreter with another OCP provider).
