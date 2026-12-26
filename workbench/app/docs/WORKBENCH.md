# MotionCheck Workbench: the CAD engineering validation application (preview)

**Limits (read first).** This preview issues no verified fix, no calculator authority, no DFMA integration,
selection or export, and no manufacturing approval. A requirement that failed and now passes reads "Fail to pass, as
recorded": evidence to review, never a confirmed repair. The Workbench decides nothing itself:
**every verdict it shows is copied from a result file written by `bin/motioncheck`** (the only source of engineering
verdicts here), and the result's JSON path is in the tooltip. A CURRENT status is live and dated in the app only;
exported reports are dated snapshots.

**What the live workflow does.** The Workbench is a local browser application over the MotionCheck checker. Start from
your own STEP assembly: create the engineering checks graphically, run real verification, see failures on the
geometry, revise the CAD, re-check and compare the revisions, and export a dated report. No Python and no hand-edited
configuration file. Fastener diagnostics (DFMA) are off: their engine is quarantined and not part of this package.

**The checker's own wording.** Result files, those of earlier versions above all, hold statements such as "verified fix" or "confirmed binding" about a
requirement that passes in the newer result. The window shows none of them: of a comparison it takes the verdicts, the numbers and the names, and writes its own sentences.

**Start here:** the section "From a STEP file to a revised design" below walks through the whole workflow.

## Launch

```sh
bin/motioncheck-app            # prints the URL (http://127.0.0.1:8765/) and opens the browser; Ctrl-C stops it
bin/motioncheck-app --no-open --port 8800
```

It needs a Python with build123d 0.13.0 and OCP 8.0.1.1: `install.sh` beside the `app/` folder makes that environment and remembers it (docs/INSTALL.md).
Another one is chosen once with `bin/motioncheck-app --python ~/mc-venv/bin/python`; `MOTIONCHECK_PYTHON` still wins when set. On macOS, the top-level `MotionCheck Workbench.command` (preview app home) or `bin/MotionCheck Workbench.command`
(default app home) can be double-clicked. It adds no Python package. The web app is prebuilt in `workbench/web/dist`, so Node is needed only to rebuild it (see
Development below).

**Local only.**
- The server listens on 127.0.0.1 only.
- Every API call carries a per-launch token, and requests naming another host are refused.
- Nothing is uploaded off the machine.
- Files dropped into the window are copied to `<app home>/imports/`, and runs started from the app write to
  `<app home>/runs/` (app home: see "Start" below). Input files are never overwritten.

## Start, the designer flow and what to know

**Start.** Double-click `MotionCheck Workbench.command` in the Workbench folder (the folder that holds `app/`,
`modules/` and `MODULES_PIN.sha256`), or run it from Terminal from any folder; paths with spaces work:

```sh
"/path/to/MotionCheck Workbench/MotionCheck Workbench.command" --python /path/to/venv/bin/python   # first time
"/path/to/MotionCheck Workbench/MotionCheck Workbench.command"                                     # afterwards
```

- **Python.** The installer makes one and remembers it. There is no built-in fallback: without the installer, choose a CPython 3.13 with build123d 0.13.0 and OCP 8.0.1.1 once with
  `--python` (on a double-click the window asks for the path; drag the `python` file into it). `MOTIONCHECK_PYTHON`,
  when set, always wins. Without either, every launcher stops with exit 3 and says how to choose one.
- **App home.** The launcher keeps all state (the remembered Python, imports, working copies of examples,
  runs, recent files, the run-record key) in `~/.motioncheck-workbench-preview`, never in `~/.motioncheck-app`. Set
  `MOTIONCHECK_APP_HOME` to use another folder. `app/bin/motioncheck-app` alone uses `~/.motioncheck-app`.
- The server listens on 127.0.0.1 only; Ctrl-C (or closing the window) stops it.

**The designer flow.** With nothing selected, the panel at the right says what to do next: open a STEP file or a sample (samples open as working
copies) → *Create a project* → *Add the first check*, by the question it answers → *Run checks* → the first finding opens by itself → *Check a revised
STEP…*. *Find possible problems* (AutoScan) is an advisory way in: you decide which of its suggestions becomes a check, with a reason.
Only the checker issues verdicts. Samples with known answers: Designer (module into a bay), Hinged enclosure door,
Sensor cartridge (`examples/cartridge`: rev A FAIL, rev B PASS), Sensor pod, Field logger, Quick example.

**What to know**
- **A run starts at once when nothing is in the way.** Before every run the server says whether the results folder exists and can be written, and the page
  looks at the saved project (is the open check saved, was the file changed outside, is it still the project you want). When all of it is in order the
  run starts; otherwise a dialog gives the reason. *Check → Run with options…* always shows the dialog, with the files, the folder, the earlier result
  to compare with, and *As drawn only*. The server still refuses an unwritable destination at submission.
- **Locate and Section.** *Section here* cuts across an axis chosen from the located parts (a recorded witness pair
  stays in the cut; two separated parts stay side by side) and labels it (*Section here · Z*); *Cut normal X / Y / Z*
  chooses another. A cut belongs to the step it was made in: changing step or module clears it.
- **Unsaved edits.** An unsaved requirement edit (or stack draft) reads *unsaved changes* beside the project's name, from the
  first typed character; opening another project or example, or closing the project, asks first. An open form belongs to the project and to the check
  that it was opened for: it closes when another project opens, and is never saved into that one, also when both have a check of the same name. When
  the project's file was changed in another window, a form in which nothing was typed takes the new
  values by itself within two seconds. Otherwise the form says what the file has and what you typed, and asks: *Show the saved values*, or *Keep what I typed*. *Save* is
  off until then. Nothing is overwritten.
- **Keyboard.** Every control shows a focus ring; Tab follows the screen from the menus on. In the menus the arrow keys move, a letter goes to the
  next entry that begins with it, and an entry that cannot run says why. Escape leaves one thing at a time: the dialog (focus returns to what opened it), the
  tool, the cut, the selection, the finding. Cmd-Z brings back hidden, isolated and see-through parts, and takes back changes in an open check.
- **One chip for what is known.** The verdict of the open result and whether it counts now (*current*, *as recorded*, *stale*, *trial* …). A click opens the
  date of the last confirmation, the reasons, the single verdicts and the other open results.
- **Small windows.** From 1024 x 700 on everything has its place; in smaller windows, and at 200% zoom, the tree and the inspector share one side.
- **Connection.** If the server stops answering, a banner says so and every open result reads *not re-verified*, as recorded
  (never current), and nothing certified is on the page; its tip says "not re-verified since <time>" (the last time the server confirmed it).
  A *current* result is dated in its chip: "verified current at <time> by this Workbench". When the same server answers
  again, results are re-claimed. When a restarted server
  answers (new launch, new session token), the page reloads itself and reopens the same model, project and results;
  each is judged again by the new server. A confirmation is as old as the server's look at the files: an answer that was held up for more than
  15 seconds confirms nothing.
- **Missing or altered evidence.** A result file removed or changed on disk reads *UNAVAILABLE* or *CHANGED ON DISK*
  (re-checked when the window regains focus), never current.
- **Numbers.** Measured values and their limit share one number of decimals, enough that different values never
  print alike (a 0.199999 mm measurement is never shown as the 0.200 mm limit). The first page of an exported report has three decimals:
  there a gap of 0.0003 mm reads 0.000, and two close values can look alike. ECAD board coordinates read
  *X 61.600 · Y −42.000 · Z 0.000 mm* (board frame). An ECAD reason that repeats the title is printed once.
- **AutoScan on rotated slides.** AutoScan tries straight moves along at most 14 candidate directions; in-plane sliding
  of a planar contact is not one of them. When a "potentially trapped" item (C11) involves a planar contact whose
  sliding direction is oblique to the world axes (a rotated drawer or rail), the Workbench shows it as coverage:
  *Not assessed: in-plane sliding of a rotated slide is not a candidate direction*, with the untried directions. It
  is never presented as a trap. AutoScan's own result file is unchanged; a scan stopped early stays PARTIAL (exit 5).
- **Module results stay with their model.** ECAD overlays attach only to the model holding the review's own
  enclosure file (same SHA-256, one matching solid); Printability reviews only to the same model, solid and profile.
  Anything else is withheld with the reason. *Printability → Review a saved MeshBundle file* lists the keys in the
  file; a key that names several solids is refused by the module ("ambiguous mapping"), with no review. A saved
  bundle's review is never drawn on the open model.
- Paths under your home folder are shown as `~/…`.

## First run and everyday use

- **Start.** Until a file has been opened, the start panel has one blue button: *Open sample*. It opens the sensor cartridge as
  your own copy; *Run 2 checks* leads to the first finding. Afterwards the panel starts with
  *Open STEP…* and lists the recent files. Every sample opens as a copy; *files* beside its name opens the shipped STEP,
  project and recorded results for viewing. A STEP file or a result can be dropped anywhere in the window.
- **Scan.** *Tools → Find possible problems*, or the button in the next step. What it lists is drawn dashed, with a lamp: suggestions, never verdicts. A located item shows its parts solid, the largest one see-through
  and the others faint (X turns that off). *Section here* cuts 0.02 mm beside the marked point when the point is at the
  very end of a part, so that both parts are cut. *Confirm as a requirement…* goes to its proposal, with the proposed values in
  plain text; a reason and a preview are still needed before anything is saved.
- **Check.** While a check runs, the panel at the right says what it does now, with the time and *Cancel check*; the full log is under *View → Panels → Jobs*. When it
  ends, the first check that did not pass is opened, a movement at its worst measured place; a run with a baseline also opens the comparison.
  When all checks passed, the panel says what that covers and what it does not.
- **Revise.** *Check a revised STEP…* is in the finding: choose the file, and it is checked and compared. *Next revision…* beside the comparison goes on from
  there: each revision is compared with the one before it.
- **Report.** *Save report* beside the comparison writes a page for the result on screen; a trial is called one, and the page asks first whether you want the file as the project's own. *File →
  Export report* does the same: it is always about the result on screen, and a result that is not current is headed *As recorded, not current*. With no
  result on screen there is nothing to export.
- **Reload.** After a reload of the page the same model, project and results are open again, each judged again, and an unsaved
  requirement form is open again with its values. It is kept in this browser tab only, until it is saved or cancelled; the
  project file is not written. (A tolerance stack draft is not kept: the browser asks before the page is left.)
- **Keys.** `?` or *Shortcuts* in the status bar lists the keyboard and mouse shortcuts. Cmd-S saves the open requirement.
- **Errors** say what happened and what to do, except for an empty or cut-off STEP file, where "bad_request" stands in the place of the advice; the server's own words are in the Log. If the files of AutoScan, ECAD or
  Printability are missing, their panel says how to get them back; opening, measuring, requirements and checks work without them.

## Working copies, groups and what counts as current

- **Examples open as working copies.** The launcher's example title copies the example into
  `<app home>/projects/<id>-<time>/`; runs, saves, stacks and reports go there. Shipped examples and the
  folders that you mark as read-only (see below) are never written: the server refuses every write into them, and a project opened
  there shows **Read-only · Make a working copy**. The chips under *files* (results, project, STEP) open the shipped files
  for viewing. Recent projects are kept by the server and marked *missing* or *read-only*.
- **Rigid groups.** Select two or more parts (Cmd/Ctrl-click in the view or the tree) and press **G**, or
  **Edit → Group parts…**, and tick what belongs together. In a form, choosing another moving part asks what becomes of the one that
  stands there: move both together, add it to the group, move only the new one, or keep it as it was. Nothing is replaced by itself, and the form and its
  preview name every part that moves. **Change its parts…** in the menu of a group opens the same list of ticks. A group moves as one body in straight moves, rotations, lift-offs and slides.
  A group in use cannot be deleted (its users are listed); groups are never renamed.
- **Picks from the tree.** While a form waits for a part, clicking a part in the tree answers it exactly like
  a click in the view.
- **Focus.** Editing a check, or clicking it in the checks list, draws its parts by role (the moving or measured parts
  opaque, counterparts half transparent) and ghosts everything else, so a part inside a housing stays visible. The eye
  button in the editor turns it off. "every other part = N solids" shows what a star role covers (hover to highlight).
- **Why not PASS.** Findings are grouped (display only; verdicts are the checker's): *demonstrated failure* (FAIL),
  *incomplete proof*, *unsupported condition*, *missing evidence* (INCONCLUSIVE by reason code), *execution error*.
- **Look at a finding**: **Section here** (a plane through the reported point, the camera looking
  at the cut), **Only these parts**, **View → Fade parts that are not involved** (X), and the same requirement's before/after
  from an open comparison. **Locate event**, under each recorded event with points and a distance, goes to that event's pose and draws the
  checker's two points with its own number.
- **Only this Workbench's own runs are current.** Every result a Workbench run writes gets a signed run record
  (`<result>.run.json`, a key private to this installation). A result without one is **IMPORTED** (for example one
  from the command line, another machine or a shipped example). A result whose bytes or record do not match is
  **ALTERED**. A result that contradicts itself or its project (an input or a check that is missing or recorded twice, a
  verdict that is not what its checks give, a comparison that is not the one with its baseline) is **MALFORMED**, also
  with a genuine run record. The Workbench asks this of every result that it opens, also of an imported one, with one exception: an imported result in which a check is missing or recorded twice is only called IMPORTED. `bin/motioncheck report` on the command line does not, and prints the
  verdicts that the file states. Each is shown as recorded: an orange chip in the top bar, a banner over Findings, and
  verdicts in a neutral colour that say "as recorded". The same happens whenever the server has not confirmed the
  result as current in the last seconds, for example when a file is missing or the connection is lost. It is never
  presented as the project's current verification. Reopening a project shows its newest verified run. Re-run the check to
  get a current verdict. Comparisons follow the same rule. No comparison confirms a repair, also not one between two of this
  Workbench's own runs: a requirement that now passes reads "Fail to pass, as recorded".
  Of a part a comparison says "did not change" only when both results used the same file, byte for byte. With another file it compares the
  volume, the size and the centre: where they are equal it says so, and that nobody knows whether a feature moved.
- **The files must stay what they are while a check runs.** The Workbench watches the project, its STEP files, a baseline
  and the lock file (`NAME.lock.json`) from before the run until after it: the files themselves and every folder and
  link on their paths. If one of them is replaced, renamed, redirected or written to in that time, even if everything
  is put back, the run ends as ERROR, names the file and publishes no result: run the check again. Labels, tags,
  permissions, dates and other files in the same folders do not matter. (One exception: when a disk image or another volume
  comes and goes within moments while something is written into a folder on such a path, the two cannot be told apart, and the
  run ends the same way.) Files that cannot be watched (a network folder, for example) can be checked,
  but the result is never current and says why. Results of earlier Workbench versions, which did not watch, are not current
  either: run the check once more. A lock file that changes after the run makes its results stale.
- **The checker must stay what it is, too.** The files that compute a result (`app/motioncheck`, what starts it, and the part that
  looks for what the checker does not see) are watched like the others during a run, and a result is current only while they are
  the ones that computed it. The Workbench itself must be whole as well: if anything that runs here is not as the release wrote it,
  or if its `MANIFEST.json` is missing, nothing is current until the release is installed again, and the reasons name the files.
  If files changed while the Workbench was starting or running, for example because a new release was unpacked over it, restart it. (Keep the
  Workbench on a local disk: on a network folder its files cannot be watched, and nothing it computes is current.) The Workbench and its checks run with the
  chosen Python and the packages installed there, and ignore `PYTHONPATH`, the user's own site-packages and cached bytecode in this folder. Of this environment
  the path and the versions are compared, not every file.
- **Nothing in a STEP file is passed over silently.** The checker sees the solids that its importer hands over, and it does
  not mention the rest: parts kept in other STEP files (an assembly saved as several files), bodies of a kind the importer
  does not read or that no part has, a use of a part without a place, and surface bodies beside the solids of a part. The model
  warnings name them. A check of such a file runs and shows its verdict, but the result is never current: export the assembly as
  one STEP file, with every body as an ordinary solid, every part with its place, and without references to other files or
  documents (that one of them is only a drawing cannot be told for certain). The same holds for components that no check
  covers because they have no solid: a skeleton, an origin, a keep-out surface, a part exported as a wireframe. Leave them out of the export, or use
  motioncheck-core, where `[ignore]` names them with a reason. A file with records that cannot be read as they are written
  (a broken reference, a number used twice, more of a file after its end mark) is not opened at all: the importer would lose a body or
  draw a part where it is not. Neither is a file with bodies that are only a mesh, which have no exact surfaces to measure. Each
  new file is looked at in a process of its own first, so a file that crashes the importer does not end the Workbench. (While a
  large assembly is then loaded for the view, the Workbench does not answer: 16 s for 5000 parts on a busy Mac.) What your project
  itself leaves out is another matter: a solid that no check names is not checked. `obstacles = "*"` takes every other solid of
  the state; with a list of `obstacles`, or with `exclude`, the result of a motion names the parts that were there and were left
  out: "not checked: beam, left out in the check". A short line names the first ones (12, in the window 8) and the number of the others. The full list is
  in the exported report under *What each check was made against*, and in the terminal's text without `--brief`. The parts stand
  in the order of the file, not by nearness: a result holds no distance of a part that the check did not look at. A gap at rest
  names its two sides, and does not record what else was there.
- **Every check runs twice.** Between curved parts, plain pins and holes included, the checker's kernel only looks for the closest place and can
  miss it: a lid that cut into the grip of a moulded cover was a PASS. So the same checker runs a second time while the job is still running, with
  a referee that proves what the kernel says about curved parts and counts anew what lies inside a part (a second for most checks, half a
  minute for a hinge, some minutes at most; *Cancel* works; the job's log says when it begins and what came of it). When a PASS cannot be
  proven, a FAIL is none, or a solid is seen not to be a valid one, the result is shown as recorded and never as current, and the reason says
  what the second run found. When only a value differs, the check shows its distances as upper bounds and nothing certified
  (`CAPABILITIES.md` has the table). *Measure* finds and proves the closest place of curved parts itself: "exact" is proven, "no two are
  closer than" says how far the proof got.
- **Stacks workspace** (top-left switch, or `\`): restricted worst-case tolerance stacks (next section).

## Read-only folders

The Workbench never writes into the folders that you list in `<app home>/read_only_folders.txt`, for example a released design or the
folder of a supplier. Make the file with any text editor (plain text, UTF-8), one folder per line:

```
# lines that begin with # are comments
/Volumes/Archive/released designs
~/CAD/bracket rev C | released, change only through a new revision
```

`~/` is your home folder; the text after ` | ` is shown when a write is refused. The file is looked at on every write, so a change counts at
once. A folder that is not there, a disk that is not mounted for example, is protected as soon as it is. A line that names no absolute folder
is reported in the start-up lines and by `GET /api/health`; the other lines still count. While the file cannot be read at all, the
Workbench writes nowhere and says why. For a single start, `MC_READONLY_ROOTS=/one/folder:/another` adds folders without the file.

## Tolerance stacks (restricted calculation)

A stack is a chain of dimensions that vary independently within evidenced ranges, combined with signs (and rational
coefficients) into one quantity that must stay above a minimum, or below a maximum. Stacks live in the project folder
(`stacks/<id>.stack.toml`, plain text, schema `motioncheck.stack/1`).

1. **Stacks** (top left) -> **New stack** (title; the file id follows).
2. **Requirement**: *value >= minimum* or *value <= maximum*, the limit, the band delta (explicit, at least 0.005 mm),
   and the source of the limit (kind, reference, revision).
3. **Chain**: **+ Dimension** for each link around the loop. Set the sign (click + / -), the nominal, and the range as
   *± tol*, *+/- dev* or *limits* (allowances such as 0 to 0.15). Values without a unit take the display unit; every
   stored value keeps its unit (mm, um, in, thou). Each dimension needs evidence: drawing, datasheet, requirement,
   process allowance, measurement (with its uncertainty, which widens the interval) or an *assumption* (unverified:
   an assumption on a worst-case limit makes the outcome *open*). **+ Constant** adds a fixed length with its source.
4. The right pane recomputes every edit exactly (rationals, never floating point): the worst-case value, the signed
   margin, the outcome (*clears* if margin >= +delta, *violates* if margin < -delta, else *open*), the witness corner,
   the controlling dimensions with their share of the variation and the margin per unit change, and the nominal and
   best values. Edits are a draft (labelled, with "draft vs saved"); **Save** (Cmd-S) writes the file and keeps the
   previous text in `history/`. A range edited without its evidence being updated is flagged **check**.
5. **Independent check**: a second, separately written reader rebuilds the stack and finds the worst case by
   enumerating every corner of the box; any disagreement withholds the outcome. More than 16 varying dimensions is
   refused (no outcome).
6. **Record calculation** writes a dated record (input text and hash, calculator and policy hashes, a nonce) to
   `results/`. Reopening always recomputes; the record is shown as *matches*, *STALE* or *FOREIGN*, never as the
   current outcome.

**Calculation only.** The calculator's verification authority is disabled pending review
(`workbench/server/stack_status.json`, fail-closed). Outcomes are drawn in a neutral style, never as PASS/FAIL, and
never reach the top-bar verdict, Findings, Compare or the report. No purchasing, manufacturing approval
or export follows. Not in scope: statistical (RSS) stacks, correlated dimensions (model one shared dimension used by
several terms), min/max expressions, geometry from CAD, thread engagement or strength.

## Keyboard

`?` lists every key; the menus show them, too. The most useful ones: `F` fit, `0` to `6` standard views, `H` hide, `I` isolate, Shift-`H` show all, Cmd-Z undo,
`S` section, `M` measure, `R` reset the view, `X` fade what is not involved, `J` first violation, `W` the place with the least room, `[` and `]` previous and next finding, Space and the
arrow keys for the movement, Cmd-Return run the checks, Cmd-S save, Cmd-K find a command, `\` tolerance stacks.

## From a STEP file to a revised design

1. **Launch** `bin/motioncheck-app` (one command; the browser opens).
2. **New project.** **File → New project from STEP…** (or the start panel). Give a name, a folder and your STEP
   export. The Workbench creates the project folder: `NAME.toml` (the MotionCheck project), `inputs/` (your STEP,
   copied, never modified), `results/` (every run) and `history/` (the previous text of every saved file; for an
   existing project opened in place, `results/` and `history/` are created when first needed). Nothing
   is uploaded; everything stays on this machine.
3. **Recognize features.** **Tools → Suggest checks from holes, hinges and slides…** Holes (through, blind, counterbored, countersunk), hole groups,
   screws, PCB mounting patterns, hinge and slide candidates and contact surfaces are recognized from the exact B-rep,
   each with a confidence (`definite`, `probable`, `ambiguous`) and its reasons. **Show** highlights the geometry.
   **Create check…** opens the matching form with the geometry filled in. A suggestion is inferred geometry, never
   engineering intent: you enter the floors and limits and save it yourself.
4. **Create a clearance requirement.** **+** beside *Checks* → **Minimum clearance**. Choose the parts with
   **Pick** (click in the view or the tree) or from the list. Enter the required gap with a unit (`0.5`, `0.5 mm`, `20 thou`, `0.02 in`; stored in mm) and why.
   The line at the bottom says when the form is complete: MotionCheck's own project loader looks at every change. *More* has the name, the exact change in the
   project file and what is rarely needed. **Save** writes the project file, **Save and run** runs all checks as well.
5. **Create a motion requirement.** **+** → **Straight insertion / removal** (or **Fixed-axis rotation**,
   **Screw / tool access**, **Seated contact: lift-off**, **Sliding contact**). Pick the moving part; set the direction
   with the axis buttons or **From a face** (a cylinder's axis; for a plane, the outward normal of a face of the moving
   part, or the reversed normal of a face of any other part, since travel goes into it: pick the moving part first,
   then look at the arrow and use **Turn round** if needed); several parts that move together are a group: choose the next part and take **Move both together** or **Add it to the group**, or use Edit → Group parts;
   choose **Out** (starts where the part is drawn) or
   **In** (ends there) and type the travel. Faces for seats, hinges, guides and tool
   datums are picked as faces: the Workbench computes a point well inside each face and the checker's own resolver
   must bind exactly the picked face, or the save is refused. **The preview** shows the way as an arrow, the
   moving parts at its end as ghosts, and the gap at 25 positions, measured now. Nothing is said between them, and it is no verdict: only the run is. Where curved
   parts are involved and the closest place is not proven, it says so. What touches by declaration (a hinge's pin, a seat, a guide) is left out of it.
6. **Define a fastener stack (quarantined).** In this preview DFMA integration, selection and export are off: the
   Fasteners panel only writes the sidecar and shows uncertified diagnostics. **Tools → Fasteners…** → **Screw specification** (size, thread type, head,
   length ± tolerance, diameters, and the source of the values), then **New joint from a screw**: choose the modelled
   screw; the stack along its axis is measured (head seat, clamped layers, female part) and proposed for you to
   confirm; enter the requirements (e.g. minimum bottom clearance) and their source. This writes `NAME.dfma.toml`.
   **The DFMA engine is QUARANTINED and not part of this distribution**: an independent audit (2026-12-13) returned HOLD after finding false
   PASS results for obstructed screw passages, spinning captive nuts, missing requirements, wrong geometry selection
   and hardware selection. Where the engine is present, **Run diagnostics** in the Fasteners panel shows its results only as "UNCERTIFIED ·
   engine X": they issue no engineering PASS, no verified fix, no purchasing recommendation and no manufacturing approval,
   and hardware comparison is disabled. Certified clearance and tool access come from MotionCheck checks (step 5). For a countersunk screw, set **Length is** to *overall* and give dk theoretical
   and the head angle. Dimensions you leave out (unthreaded length, incomplete point) are unknown to the engine and
   leave the checks that need them INCONCLUSIVE, never PASS. A joint needs a modelled screw in the STEP; for an
   assembly whose screws are not modelled, write the joint by hand in `NAME.dfma.toml` (mcdfma's format) and open it
   here.
7. **Run.** **Run checks** runs `bin/motioncheck` on the saved project.
   Progress and **Cancel check** are at the right and in the top bar. A cancelled run has no verdict; a crash is
   ERROR (exit 4), never FAIL or PASS. **As drawn only** (Run with options…) skips the tolerance analysis (faster). Where the
   project declares a tolerance, such a result is shown as recorded and never as the project's current verification, because it
   says nothing about the tolerance (`tolerance_skipped`).
8. **Find the failure.** The tree shows each check with its verdict. A finding says in one sentence what happens and where on the way, then
   how much there is at the place on screen, how much is required and what is missing. These numbers are always of one row of the result: a value stands beside its own limit, its own parts and its own
   place. A board on its mounts is asked for several things, and each is named: the room for the screw in its hole, the offset, the tilt, the gap under the board. What has an upper limit reads "at most", and
   what is over it is "too much". Below the sentence stands which parts the check looked at, from the record of the run, and which it left out: "Against lbase and lip. Not checked: beam, left out in the check." A PASS says nothing about a part that
   is left out; the note under a result that passed names it again, and so does the list of checks ("not against beam"). A check without an answer (INCONCLUSIVE, ERROR, not run) says what you can do next, except for a board whose holes don't match in number; its number has no "to spare" and no "missing", because it was
   measured and is no answer. A check with tolerances has one verdict, PASS only when it holds with them; below it stand its halves in words: "as drawn: meets the limit", "with tolerances: does not meet the limit". Each half opens by itself, with its own numbers; the plot shows the drawn parts and says so. **Technical evidence**, folded under it, lists everything that was compared, row by row, and has the reason codes, the engineering margin
   (required, measured, remaining, certified margin, band, limiting parts), the poses, the faces, the place in the result file and the command that measures it again. The
   certified margin is the least margin the checker proved over every pair of the check. It is left out when a pair has no
   proven bound or the check did not pass; a bound that holds for one pair only is named with that pair. Certified values
   (margins, the guaranteed gap in the plot, "proved clear") are shown only for a **current** result: one that a run of this Workbench wrote, that is
   unchanged since, and whose project and STEP files are still the ones that were checked. For any other file, a result from the
   command line, a copy or an edited one, and as soon as a file of the project has changed, you see what was measured, as
   recorded, and **withheld** with the reason where something certified would be: run the check in the Workbench to get it. The page
   does the same when the server has not confirmed the result for 15 seconds, or cannot be reached. For a
   move or a static check the Workbench also works the certified margin out again from the result's own record (every pair that
   was checked, each with evaluated poses over the whole stroke that prove its bound), and withholds it when that does not add
   up. A certified number is never above the true value. The checker rounds to nearest: distances and margins to 6 decimals, the bound of
   a pair that it left out, because the two parts stay far apart, to 4, and the numbers in its texts ("proven >= ...") to 4 once more. So
   the Workbench takes off what each rounding and the geometry kernel can have added, and rounds down once, at the end: a certified
   margin is mostly 0.000001 mm below the recorded one, that of a pair that was left out 0.00005 mm, a number in a text up to
   0.0001 mm. With parts that are not flat it is up to 0.00002 mm more, with free-form ones that were left out 0.000035 mm. *Measured* and
   *remaining* are ordinary numbers, rounded to nearest. When every pair was left out nothing was measured, and *remaining, at least* is
   a certified number, too. The log of a job is its history and certifies nothing: where the checker printed a proven number it reads
   "(see the finding)".
   **The files of a run are source data, not certificates.** The result file (JSON) keeps every word and number as the
   checker wrote them, because it is known by its SHA-256. What it calls "proved" or "certified" is rounded to nearest and can
   be above what was proven by the amounts just named. Whoever reads it with a program of their own has to take that off, or use the
   findings and reports of the Workbench, which do. In `log.txt` these numbers are rounded down.
9. **Look at the place.** The two parts of the place on screen are solid and named, what else moves with them is quiet, everything else fades, and the gap between them is
   drawn as a dimension with what is needed. It is measured at that position when the parts have come to rest; the text says whether it is proven to be exact. Only a gap between two parts is measured like
   this: for a screw in its hole or the gap under a board the place is marked, and the numbers are the run's. At a place without a recorded number the limit is named only where it is known: a lift-off asks for less near its seat. **First violation** (or
   *First contact*, when the parts meet there) and **Smallest measured gap** (**No gap left**, when the parts overlap there) go to the two places worth looking at; a failed
   movement opens at the place that decides: where the row of the result lies that has the verdict. For a move that fails only with its tolerances, that is the pair of the tolerance case. A gap that passes beside a failure, of other parts or at another place, is called **Smallest gap elsewhere**; **Section here** cuts through the gap.
   A distance that reads 0 is called an overlap only when the run has found a common volume, or one part inside the other. Otherwise it says "touching, or at most 0.0001 mm apart": up to that distance the
   checker speaks of a contact and writes 0. Where the parts overlap, no missing distance is given: how far two parts are inside each other is not a gap that was measured. What the run recorded is
   named: the common volume (sampled), what is missing over the whole stretch, and the amount that a PASS needs. **What would help** has a suggestion for each
   pair that violates the requirement, and says which pair has none. After a failed lift-off, slide or hinge there is no such list, and the report says so. The amount is worked out for a PASS, and its sentence says
   what it is made of: what is missing, and what the proof costs. It is for the one face that is named: in a slot the other side can be just as close.
   Where that is not known, the amount only reaches the
   minimum, and the page says that a PASS needs more. Nobody has tried any of them. The checker's own, smaller amount is in the technical evidence.
10. **Save and reopen.** Every save is immediate. Reopen the project (File → Open recent): its newest
    results open with it, marked **STALE** if the project or a STEP file changed since they were written.
11. **Check a revision.** **Check a revised STEP…** in the finding: choose the export. It is checked against the same requirements and compared with the result on
    screen. Such a run is a **trial**: a full calculation of that file, without guaranteed values until the file belongs to the project. **Make it the project's file and
    run** does all of it: the file is copied into `inputs/`, the requirements stay unchanged, and the checks run again, compared with the last result of another
    file. The project's page (click the
    project's name) keeps a note, "Tried last", with **Make it the project's file**, which takes the file over without a run, and **Drop it**. *Run checks* uses the project's own file either way. When a project is opened again its own newest result comes first, and a later trial is named beside it. A STEP file that is opened with **Open…** while a
    project is open is asked about: by itself (the project is closed), or as a revised file of the project.
12. **Compare.** The same requirement stands side by side, before and after, with the room on each side, as recorded: a requirement
    that now passes reads "Fail to pass, as recorded"; the program does not confirm repairs. Below it stands every pair that failed before or fails after,
    and the pair with the smallest measured gap: the gap before, after, and what is required, both values when the requirement was changed. A board on its mounts is told by what decided on each side, with its own limit; under the pairs, what the comparison leaves open. Between the measured positions of a way the gap can be smaller. A difference is given within one pair only. A
    lowered floor or a shortened stroke is a changed requirement: that is said before anything else, the two verdicts are not held against each other, and nothing counts as resolved. The same
    holds for two results of different projects, and when a comparison does not record whether project and requirement are the same.
13. **Export a report.** File → **Export report…** writes one offline HTML page to `results/`, called by the design, the answer and the
    time, for example `lamp_revB FAIL 2026-12-24 0655.html`. It is made to be mailed: it names files by their way from the project's
    folder or by their name alone, and no folder of your computer, in its hidden parts neither. (The signed record beside it,
    `….html.claim.json`, holds full paths: keep it here.) Its title names the STEP file that was checked. The first page is for a reader who does not know the program: per check what moves, which way and how far, against which
    parts, the required gap with your reason, the smallest gap found with its pair and place, what is missing and between which
    positions, what the checker says would help, and what the answer does not cover. "Less than required from about ..." is where the
    gap is below the requirement; the checker itself reports a violation from its band (0.005 mm) below that. "Proven for the whole way" is less than
    the smallest measured gap because the gap between two measured positions could be smaller than at both. A result that is not current
    is headed *As recorded, not current*, with the reason, the file that was checked and the one that the project held, and nothing
    proven. A trial with another file (*Check a revised STEP…*) is headed as a trial: a complete calculation of that file. The *Complete record* follows: verdicts with JSON
    paths, margins, the comparison, fastener diagnostics (quarantined, uncertified), advisories on their own axis, and
    the evidence files, each with the SHA-256 the run recorded and the SHA-256 on disk when the page was written. The
    page is a dated snapshot: the record opens with "Snapshot written <UTC>: result <file> sha256 <digest>, verdict <X>; at the
    time of writing ..." and never says that it is current now (a result that was current reads *WAS CURRENT WHEN
    WRITTEN*; an automatic selection reads "selected automatically: the newest owned run that was this project's
    current verification when this snapshot was written, <UTC>"; comparison notes are dated too). A comparison
    is printed as two recorded verdicts with what is not established: the program does not confirm repairs. Title and command are those of
    the result's own project, also when the page is asked for in another one; where the result does not name it, no command is printed. Copies, saved pages and pages opened
    without the Workbench read the same. The Workbench serves a report only when its signed record vouches for exactly
    the bytes on disk, and serves exactly those bytes; whether its result is still current is shown in the Workbench
    itself. Everything on a page comes from one reading of the files. An export is refused, with nothing published,
    when the result is no longer the version on screen, or when anything happens to the project, its lock file, an input, the
    result, its run record, its baseline or a fastener file between the first look at it and the publication of the page: an
    edit, a replaced or renamed file, a redirected link or folder alias on the path that the project, the result or you named,
    also when it is put back at once. Nobody can open the page before it is complete (it has no permissions until then; one that
    an ended Workbench left unfinished stays like that and can be deleted). From then on it is watched in the same way, too, and
    its bytes and the date of its last write have to be those of the export. Its record is watched and compared as well.
    Publication is the one moment at which the system is asked for the last time and has nothing to report; what happens
    later shows in the Workbench, not on the page. A file that is not there (a lock file, for example) is watched through its
    folder: something written into that folder meanwhile refuses the export, too. Close what is still writing these files and
    export again. If the files cannot be watched (a network folder), a result is never current, and the page says that they
    were only compared before and after. In the table, "≤" marks a measured value that is
    only an upper bound. All numbers of a row, and the parts or the hole beside them, belong to one measurement; of parts that overlap, the remaining margin is
    minus the required gap and the depth together, with "<" where the check gives no depth.

**The files are plain engine input.** `NAME.toml` runs unchanged on the command line: in the folder `app`, `bin/motioncheck project check "$FOLDER/NAME.toml"`, with FOLDER set to the folder of the file. (Opened here, such
a result shows its measured values as recorded, and none as certified. A check with curved parts that found no violation is INCONCLUSIVE there, with exit code 3, because the second run that proves it is
missing.) `NAME.dfma.toml` is kept beside it and nothing in this package runs it. Existing project files open in place: checks the forms do not
cover (USB mating, tolerances, levels, variation tables) are listed as **kept exactly as written** and are written back
unchanged, and comments survive in every block you do not edit.

**Rules the editor keeps**: it writes exactly the values you enter; missing values are errors,
not defaults (the only defaults are the checker's own: band 0.005 mm, obstacles "every other part"); a part pick
becomes an alias with the checker's selector and must resolve to exactly the picked solid; a face pick must re-resolve
to the picked face; units are converted exactly (1 in = 25.4 mm); every save re-parses the new text and must equal the
intended document.

**Seated contact on faceted parts.** A lift-off seat can declare `support = "region"`: the
declared base faces become a planar support region, so a part resting on them through many small facets is not
reported as undeclared contact, while contacts off the region, penetration and ambiguous boundaries stay strict.
Switching an existing requirement to a region is a changed requirement.

## The workspace

| region | what it holds |
|---|---|
| top | the menus (every command is there), the project with its save state (folder in the tooltip), one chip for the verdict and whether it counts now, *Run checks* |
| left | one tree: the parts of the STEP file (search with `/`, hide, isolate), groups of parts that move together, the checks with their last verdict. What is picked in the view is marked here, and the other way round |
| view | the model, and its tools by name: Select, Fit, Orient, Hide, Isolate, Show all, Section, Measure, Reset. The line at its lower edge names the position on screen; a position that the checker did not evaluate is called an interpolated pose |
| right | the inspector. It follows the selection: a part, a face, a measurement, a check, a finding, the project, an opened tool; with nothing selected, the next step |
| below the view | only while there is something to show: the movement with its gap plot, or the comparison of two revisions. *Jobs* and *Log* open here from the menus |
| bottom | one line: what the mouse does now or what is selected, the position under the pointer, the state of the local server |

Without WebGL, or when the browser takes the graphics away, the place of the view says so; checks, findings with their numbers, the plot, comparisons and reports go on.

## The engineering loop

1. **Open.** Choose an example in the launcher, Open (Cmd-O), or drop a STEP, project TOML or result JSON on the
   window. A result opens its own input STEP files, and its project when the file still exists.
2. **Investigate a failure.** Click a finding. The scene switches to the state the operation was evaluated in: removed
   solids are hidden, and posed solids (such as a door held open) are posed. The playhead jumps to the first failure,
   else the worst evaluated pose, else the start. The moving part is blue, the part it meets orange (other parts that move
   along are a quieter blue), and the failing or limiting faces are highlighted. The camera turns to where the gap between them can be seen. Parts, faces, marker and the measured pair change with the event you go to.
3. **Step through the motion.** Space plays and pauses. The arrow keys step, J goes to the first violation, and W to
   the place with the least room. The line over the plot names one pair and gives only that pair's figures. The plot is a slider, and the position can be typed.
4. **Measure.** Press M and click two parts, or two faces. Or use *Measure here* for the
   finding's pair at the position on screen. Every distance is measured on the STEP solids at the pose shown: between flat faces and
   straight edges by the kernel (`BRepExtrema_DistShapeShape`), for curved parts by a search of the Workbench's own, which says
   "exact" only for what it has proven.
5. **Correct the CAD** in your CAD tool, then export the revision.
6. **Re-check.** *Check a revised STEP…*. The run's verdict, exit code and log appear in Jobs, and the comparison opens when it finishes.
7. **Compare and detect regressions.** Compare shows each requirement before and after, as recorded: what failed and passes now, what passed and fails now, and the
   gap of every pair concerned. *Before* shows the earlier file with its own result: verdicts,
   numbers, mark and plot are all of that file. *After* shows the later one with its own. *Both* lays the earlier shape of the changed
   parts over the later file; the verdicts and numbers are the later one's, and its name stands beside them.

## Reading the motion evidence

The gap plot has three names for three things, and never mixes them (*Help → How to read the gap plot*).

| name | what it is | what it is not |
|---|---|---|
| **measured** (points; open squares for the pair of the first violation) | distances that the checker measured at single positions, from the result JSON. Between curved parts its kernel can miss the closest place; when the second run found that, they are marked as upper bounds | a statement about what lies between two points: they are never joined |
| **guaranteed at least** (the filled area) | the certified lower bound of the tightest pair. Between two measured positions the gap can be smaller than at both; the area shows what is proven there | the gap itself, or a bound for any other pair. Only a current result has it |
| **required** (the dashed line) | the gap that the check asks of the tightest pair. For a lift-off it begins where the lower limit near the seat ends | a limit for the way near the seat, where parts are asked for different gaps |
| **too close, overlap, not settled** (striped stretches) | what the result JSON states for that part of the way; the strip under the plot also has *proved clear* and declared contact, each with its JSON path. For a file that is not an unchanged run of this Workbench they are *as recorded* | anything the app computed |
| **measured now** (cyan) | distances measured on request along the way, as *Measure* does | a proof, or an input to any verdict |

The line above the plot reads out the position under the pointer, else the one on screen: measured (only where something was measured), guaranteed, required, missing. *Table* has the
same numbers as text. The stripes differ, so the plot can be read without colour.

**The strip.** One row for the whole check, and a thin one for a stage that says something else.
- **Operation row:** a proved-clear interval appears here only when it holds for every pair the operation evaluates.
- **Stage rows:** stage intervals, such as a lift-off's near-seat stretch, hold only for that stage's pairs.
- **Failures everywhere:** violations, interference and unproved stretches always appear on the row of the whole check.
- **Conditional PASS:** a PASS whose prerequisite was not credited is drawn hatched and labelled "PASS (conditional)",
  with the unmet prerequisite named.

**The plot.** It shows clearance against travel or angle where the result holds samples, which is straight-line motions.
- **Other motions:** swings, slides and lifts record verdicts and intervals, not curves. Their plot has only the stretches until
  you choose *Measure along the way*.
- **Which pair:** the points and the guaranteed area belong to the tightest pair (the result calls it limiting), which is named above the plot. If another
  pair is too close first, it is drawn with open squares and named too; all other pairs are faint. The green bound carries the name of its pair, says nothing about any
  other pair, and is not drawn where another pair violates the requirement. If the result has no curve for the limiting pair, the plot says why and draws no other curve in its place.
- **The upper edge of the area is a lower bound at every point.** It joins what the evaluated poses prove, reaches 0 where nothing is proven,
  and is drawn 0.000001 mm below the recorded values (its tooltip has the exact number), because the result rounds stations and distances
  to 6 decimals. The upper edge of the line is the bound. Where the record ends
  before the stroke does, the line ends there, and its tooltip says so. (The chart in the page of `bin/motioncheck report` draws the same line,
  and none where a curved part is involved.)
- **Small dashes, "more than ..." in the *Key*:** the checker measures a pair exactly only up to its requirement plus the band plus the search
  margin (1 mm). A larger recorded value says only that the parts are farther apart, so the plot shows "more than 1.305 mm", not a clearance. To
  learn the distance itself, use *Measure here*.
- **Defaults:** the plot opens near the requirement; *Every gap* is in the menu beside *Measure here*. **Key** explains each line and area.

## Display geometry

- **Meshes are for display and picking only.** How far the mesh can be from the real surfaces is in the tooltip of *mm* in the bottom line.
- **Numbers** come from the STEP bodies, never from the mesh. A distance is called exact only when that is proven; between curved parts it can be the closest place found, and then says so.
- **Face numbering:** a face's number is the checker's `face_index`, 1-based in TopExp_Explorer order. A result's
  face reference therefore highlights the face the checker named.
- **Datum faces** are the one exception: they are reported from 0 in the JSON, and the app converts them.

## Result channel and viewer-only mode

**How a check's result reaches the Workbench.** The server creates a pipe and starts a Workbench-owned child
(`python -m workbench.server.channel`) with the pipe's write end as an *inherited descriptor*. For the app's own
checker the child runs the pinned `motioncheck` package in its own process (same interpreter, same arguments) and
hands the checker's one write of its result to that descriptor; no result file is created anywhere and nothing reopens
`/dev/fd/N` (some sandboxed hosts deny that). The server keeps exactly the bytes it received, publishes them at the
destination itself (never overwriting) and binds the run record to them. A job's log says so on its second line.

**Probe.** At start and before every check or comparison the server spawns the same child in probe mode; it must
deliver a fresh nonce through the inherited descriptor, and the pinned checker must resolve inside this app tree.
The start-up line prints `result channel: qualified (inherited-descriptor, ...)`.

**Viewer-only.** Without a qualified channel the app runs viewer-only, and says so: the start-up line prints
`VIEWER-ONLY: ...` with the reason, `GET /api/health` answers `"mode": "viewer_only"` with the reason, the browser shows
a *Viewer-only* row under the top bar, and *Run checks*, *Check a revised STEP…*, *Compare*, *Export report* and every module run (AutoScan, board
fit, face review, MeshBundle review, ECAD scene) are disabled with the reason, and so is every other button that would start one of them, such as *Save and run*. Before anything is created, the API
refuses every job-producing route: checker jobs of every kind (`POST /api/jobs`), module jobs
(`POST /api/modules/{autoscan,ecad,printability}/jobs`, `POST /api/modules/ecad/scene`,
`POST /api/modules/printability/review_bundle`), and also `POST /api/claim`, `POST /api/stale` and
`POST /api/report/bundle`, with `503 {"error": {"code": "viewer_only", ...}}`; a result opened for inspection carries a withheld claim (never
current). Opening models, projects and results, inspecting findings, measuring and the motion view keep working.
`POST /api/channel/probe` probes again (a successful probe, or a job submission whose probe succeeds, returns the app to
full mode). A queued check whose pre-start probe fails ends ERROR with that reason; no checker is started.
`MOTIONCHECK_WB_CHANNEL_PROBE=fail` simulates an unavailable channel (for tests and the host check).

**Cancelling.** A queued or running check can be cancelled until the run reaches its commit point (the child has
exited and the server starts classifying and publishing its result). An accepted cancel always ends CANCELLED: no
verdict, nothing published, no run record, never current. After the commit point a cancel is refused, finally and
distinctly, with `409 cancel_too_late` (nothing changes; the job ends with its own result); a cancel of a job that has
already ended answers `409 not_cancellable`. Every job reports `cancellable`.

**Loopback denied.** When binding 127.0.0.1 is denied, `bin/motioncheck-app` exits 3 with "loopback serving is
impossible on this host" (nothing is served; a browser cannot be used there). For harnesses,
`--unix-socket /path/to/new.sock` serves the same API (token and Host checks included) on a Unix socket created 0600;
when binding a Unix socket is denied too it exits 3 with "binding a Unix socket is denied on this host", and `--stdio`
serves the same API over the process's own stdin/stdout (length-framed HTTP messages, one at a time; no socket).

**Checking a host.** `app/tools/host_check.py` runs the whole job path on synthetic fixtures (HOST_CHECK.md).

## Limits

- The app never edits CAD files. Project files are edited only through the forms (or by hand); every save keeps the previous text in `history/`.
- Bodies without a solid are listed and warned about, not drawn: the checker does not keep their shapes.
- A tool approach's declared envelope (`@env:NAME`) is not a STEP solid. It is named in the motion header, and probes
  and pose measurements are disabled for it.
- Comparison parts are matched to geometry by the selectors the results record. A standalone comparison whose result
  files are gone falls back to matching names, and says so.
- Tested in Chrome on macOS, at window sizes from 1024x700 to 1920x1080.

## Development

```sh
cd workbench/web && npm ci               # once, in a build copy: React 19, three.js, zustand, Vite, TypeScript
npm run build && npm test                # tsc -b, vite build (workbench/web/dist, which bin/motioncheck-app serves), vitest
npm run dev                              # optional: Vite dev server on :5173, proxying /api to a server started with
                                         #   bin/motioncheck-app --no-open --port 8765 --dev-token devtoken
bin/py -m unittest workbench.tests.test_app       # one server test module; all of them: tools/run_tests.py workbench in the repository
python3 tools/host_check.py --python PY  # the supported-host job path on synthetic fixtures (docs/HOST_CHECK.md)
```
