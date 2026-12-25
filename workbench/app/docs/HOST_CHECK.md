# Supported-host check: `app/tools/host_check.py`

A self-contained integration runner, shipped with the Workbench, that tells you whether the real job path works on
*this* Mac, with *this* Python, under *these* restrictions. It uses synthetic fixtures only (the shipped sensor
cartridge example: rev A defective, rev B working) and never touches your own projects or `~/.motioncheck-*`.

```sh
# this Mac as it is
python3 "/path/to/MotionCheck-Workbench-preview/app/tools/host_check.py" \
    --python /path/to/venv/bin/python --out ~/host-check-normal --executed-by "your name or role"

# the same app under a sandbox profile that adds restrictions (macOS sandbox-exec; a profile may only restrict)
python3 ".../app/tools/host_check.py" --python /path/to/venv/bin/python --out ~/host-check-restricted \
    --sandbox-profile restricted.sb --executed-by "your name or role"
```

`--work FOLDER` is where the temporary run folder is made. It must not be inside a hidden folder (the Workbench
refuses to serve hidden paths by design, so steps would fail for the wrong reason); by default the runner uses the
system temp folder when it is ordinary, else `/tmp`, and it refuses a hidden `--work`. A refusal of the runner's own
folder by the app's path policy is reported as `unavailable` for that step, never as a failure of what it tests.

`--python` is the interpreter the Workbench should use (CPython 3.13 with build123d 0.13.0 and OCP 8.0.1.1;
INSTALL.md section 1). The runner itself needs only a Python 3.9 or newer standard library (`/usr/bin/python3`
works). It takes about two minutes.

## What it does

It starts the ordinary installed app (`MotionCheck Workbench.command` beside `app/`, otherwise `app/bin/motioncheck-app`)
in a new temporary HOME from a neutral working folder, records its process ID, and drives it through its own HTTP API:

| step | passes when |
|---|---|
| launch | the app serves on 127.0.0.1; or, when binding 127.0.0.1 is denied, the plain launch refuses with exit 3 and one clear line, and the same app then serves its API on a Unix socket (`--unix-socket`, a short path relative to the app's folder); or, when that bind is denied too (exit 3, one clear line), over its own stdin/stdout (`--stdio`, no socket) |
| health | mode `full`; result channel qualified (method `inherited-descriptor`) |
| fixtures | a working copy of the cartridge example; a second project file naming the rev B STEP |
| job_a_fail | rev A: done FAIL; result published; its claim is current for the bytes on disk |
| job_b_pass | rev B against baseline A: done PASS; current |
| compare | A -> B comparison: done, no ERROR, comparison file published |
| cancel_queued_and_running | a queued and a running check are cancelled: no verdict, no result file, no run record |
| stale_results | a result edited after its job is not current; a project edited after the run makes its result not current; restoring the bytes restores current |
| report_ownership | a report is exported and served; a copied report is refused or served as a dated snapshot; a moved result is not current |
| wrong_results | B's result claimed for project A is not current (foreign project); A's file holding B's bytes is not current |
| webgl | a headless Chromium (Playwright's, else Google Chrome; `--browser`) loads the shipped web app, opens the cartridge, and the WebGL canvas has a live context and non-blank pixels (capture `webgl_canvas.png`) |
| unavailable_transport | the app is restarted with a simulated result-channel failure (`MOTIONCHECK_WB_CHANNEL_PROBE=fail`): health says `viewer_only` with the reason; jobs, comparisons, module jobs (AutoScan, ECAD, Printability, ECAD scene, face review), claims, stale checks and report export answer 503 `viewer_only`; examples, model load and evidence load still work (the claim is withheld); in the browser the viewer-only banner shows and Run is disabled with the reason (capture `viewer_only_page.png`) |

Output in `--out`: `host_check.json` (every step with details), `host_check.txt` (one line per step), the app's
server logs, and the captures. Exit codes: **0** every step passed; **1** a step failed; **2** none failed but some
could not run (each says why: e.g. no browser can reach a Unix-socket server); **9** the runner could not start.

The app and the browser run in their own process groups and are stopped by their PIDs; a final sweep stops only
processes whose command line carries the run's unique token. The last line of `host_check.txt` says how many it found;
on a host that does not let processes be listed it says that they were not counted. The temporary folder is removed
unless `--keep`.

## Reading the result

- `--executed-by` is copied into the summary. A run by the people who built the software is implementer execution;
  only a run you perform (or a harness you wrote) is independent evidence for your host.
- A restricted host where loopback binding is denied cannot show the browser UI at all; the runner then exercises the
  job path over a Unix socket (or, when that bind is denied too, over the app's stdin/stdout) and reports WebGL as
  `unavailable` (exit 2). That is the expected outcome there.
- Never expected: an enabled job surface that ends ERROR without saying why. A job that cannot get its result
  through the channel ends ERROR with the reason, and the app turns viewer-only.

## The result channel and viewer-only mode

See WORKBENCH.md, "Result channel and viewer-only mode".
