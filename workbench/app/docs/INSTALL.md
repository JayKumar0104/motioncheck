# Install and start the MotionCheck Workbench

One setup is supported: macOS on Apple silicon with CPython 3.13 and the pinned packages. Nothing is downloaded when the Workbench runs, and
nothing leaves the machine.

## 1. Install

1. Unpack the whole Workbench folder anywhere; spaces in the path are fine. Keep its files together.
2. If this Mac has no CPython 3.13, install it from <https://www.python.org/downloads/macos/> or with `brew install python@3.13`.
3. Double-click **Install MotionCheck Workbench.command**, or in Terminal:

```sh
cd "/path/to/MotionCheck-Workbench-preview"
sh install.sh --check      # is this Mac suitable? creates nothing
sh install.sh
```

The installer checks the Mac and its Python first and says what is missing. Then it makes a private Python environment in
`~/.motioncheck-workbench-preview/venv` from `app/requirements-lock.txt` (exact versions, every file checked against its SHA-256, from
pypi.org) and remembers it for the launcher. It needs about 1.5 GB of free space while it runs. It touches no other Python, and it can be
run again at any time: a complete environment is kept, an incomplete one is made anew. Without a network: `sh install.sh --wheels FOLDER`.

If you already have an environment with exactly these packages (motioncheck-core's, for example), you can use it instead: start the
Workbench once with `--python /path/to/venv/bin/python`.

If macOS refuses to open a `.command` file after unpacking, right-click it and choose **Open** once. If it is not executable:
`chmod +x *.command app/bin/*`.

## 2. Start

Double-click **MotionCheck Workbench.command**, or run it in Terminal from any folder. The browser opens; Ctrl-C in the window stops the
Workbench. The first start after an installation takes about half a minute, later ones a few seconds.

- The Workbench listens on 127.0.0.1 only.
- Its own folder is `~/.motioncheck-workbench-preview` (another one: `MOTIONCHECK_APP_HOME`): the environment, working copies of examples in
  `projects/`, imported files, runs, recent files.
- Keep your projects in ordinary folders. Hidden folders are not served.
- Which Python runs: `MOTIONCHECK_PYTHON` if it is set, else the remembered one. Without either, every launcher stops with exit 3 and says
  what to do.
- The start-up lines say whether the result channel is qualified. `VIEWER-ONLY` means that checks and module jobs cannot run on this Mac
  (WORKBENCH.md, "Result channel and viewer-only mode").
- Folders that the Workbench must never write into: WORKBENCH.md, "Read-only folders".

## 3. Check this Mac

```sh
python3 "/path/to/MotionCheck-Workbench-preview/app/tools/host_check.py" \
    --python ~/.motioncheck-workbench-preview/venv/bin/python --out ~/host-check
```

It runs real checks, a comparison, cancellations and ownership checks on a synthetic example in a temporary home, plus a WebGL check in a
headless browser, and exits 0 when every step passed (HOST_CHECK.md).

## 4. The checker from the command line (optional)

```sh
cd "/path/to/MotionCheck-Workbench-preview/app"
bin/motioncheck --version
examples/quickstart/run.sh                     # about 10 s; prints "quick example: as expected"
```

The quick example lifts a lid off two pads (PASS) and lowers a 1.8 mm card into a 2.0 mm slot (FAIL: the rails are 0.1 mm away and 0.2 mm is
asked for; the first verified violation is at s = -5.166 mm). `examples/designer/run.sh` (about 20 s) shows a FAIL, the repair of the CAD and
the second check. For your own files start with `bin/motioncheck doctor your.step` and `bin/motioncheck parts your.step`; README.md goes on
from there. Exit codes: 0 PASS, 1 FAIL, 3 INCONCLUSIVE (also setup problems, and a PASS with curved parts, which this command line cannot prove), 2 misuse, 4 internal error (no verdict).

## 5. Uninstall

Double-click **Uninstall MotionCheck Workbench.command**, or `sh uninstall.sh`. It lists what it would remove (the private environment and the
note that names it) and what it keeps (projects, imports, results), and removes nothing until you say so (`--yes` in Terminal). Then move the
Workbench folder to the Trash.
