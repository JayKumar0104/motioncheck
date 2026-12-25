# MotionCheck Workbench 0.19.0-preview

**Experimental preview, MIT license.** A local application for macOS on Apple silicon: open a STEP assembly, define
clearances and motions on the geometry, run the MotionCheck checker, look at failures, compare a revised export and save a dated report. It
runs in the browser, listens on 127.0.0.1 only and uploads nothing.

## Install and start

1. Double-click **Install MotionCheck Workbench.command** (needs CPython 3.13; about 220 MB are downloaded once from pypi.org).
2. Double-click **MotionCheck Workbench.command**. Ctrl-C in its window stops it.
3. Choose an example, or **New project** and your STEP file.

Details, the Terminal commands and what to do when something is missing: `app/docs/INSTALL.md`. To remove it: **Uninstall MotionCheck
Workbench.command**; it never deletes projects.

## The way through

Open a project or example → locate a finding on the geometry → inspect it (first event and limiting case are shown separately, "as
recorded") → confirm part identities (a human attestation that the tool cannot authenticate) → check → revise the CAD → run again. A result
is "current" only when this Workbench's own run wrote it, at its own path, for the same project, inputs (by path and bytes) and runtime;
copies, imports and edited files are shown as not current.

Synthetic examples: designer A/B, sensor cartridge A/B, hinged enclosure, sensor pod, field logger, quick example.

## Not in this preview

Verified-fix claims (a comparison shows two results as recorded and confirms no repair), calculator authority, DFMA integration, selection and
export (quarantined; the engine is not included), purchasing and manufacturing approval. AutoScan and Printability advise, ECAD checks board
and mounting requirements of its own; none of them is a verdict on an assembly. A scan that cannot finish ends PARTIAL.

## Known limits

- One platform: Darwin arm64, CPython 3.13, the pinned packages. Tested in Chromium only.
- The recorded results of the examples are historical: they are never shown as current, and the folder they name is a neutral one.
- A check writes its result into a pipe that the server holds and publishes itself; without such a channel the application is viewer-only
  (`app/docs/WORKBENCH.md`; `app/tools/host_check.py` checks a host).
- The Workbench shows the checker's own record: its first violation is the first pose below minimum - band (the motioncheck-core command
  line reports the first pose below its FAIL line instead). And it counts a common volume as an overlap above 0.001 mm³, motioncheck-core above
  0.000000001 mm³.
- Module sources are pinned (`MODULES_PIN.sha256`, compared before every module job); a changed module is unavailable.

What is known to be wrong, and how to get around it: `KNOWN_ISSUES.md`.

The build id and the SHA-256 of every file are in `MANIFEST.json`. Documentation: `app/docs/WORKBENCH.md` (the application),
`app/docs/CAPABILITIES.md` (what a verdict covers), `app/README.md` (the checker). Changes: `CHANGELOG.md`. Third-party parts:
`THIRD_PARTY_NOTICES.md`.
