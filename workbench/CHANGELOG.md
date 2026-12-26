# Changes in the MotionCheck Workbench

The Workbench is an experimental preview. Results of an earlier version are shown as recorded until the check has run once more.

## 0.19.0-preview

Corrected after the first public version: results that change
Run your checks again. Some of these cases passed before and shouldn't have.
- Board checks: play and tolerances count in how far a check looks, and in what can come beside the board's edge. A declared thickness tolerance is applied.
- Board checks: a connector without an exact model no longer passes on a guessed opening. It stays INCONCLUSIVE until the face, the profile and its position are declared.
- Board edge: the check covers the whole thickness of the board, also the outermost 0.02 mm, and a thicker board within its tolerance.
- Mounting and support are answered whenever the project asks for them, also on a board without mounting holes.
- A mounting hole that ends inside the board is no passage for a screw.
- A connector's profile is taken behind the face you declare. A screw head or driver that overlaps a part fails, whatever the band is.
- Board project files: impossible numbers and axes, unknown keys and names that match nothing are refused or named. They no longer pass.
- Board checks: the closest place is searched in the whole play, and every wall that is too close is named. A direction and an amount are given only where they are sure.
- Board checks: a failed connector access says which wall is in the way, where and how much is missing, when that is certain.
- Board checks: a part on the board beside a screw no longer fails from play that moves both.
- A mounting hole with a recess or a slight tilt is measured by its own bore, or makes its check INCONCLUSIVE. It could be left out before.
- The proven gap of a lift-off or slide names the part of the way it holds for.
- An end stop is described by what was measured: reached, not reached, or run into too early.

Corrected after the first public version
- The smallest gap, the pair and the margin of a check belong together, also where the pair that decides has no tolerance.
- Printed intervals hold the true value, also where parts nearly touch, and advised amounts are rounded up. Each check keeps its own amount.
- A damaged result file is explained in words and doesn't stop a report.
- The pages of the `mcecad` command line name no folders.
- A result that the command line lowers to INCONCLUSIVE no longer says "PASS" or "proven >=" anywhere in its file, on its page or in its progress lines. The checker's own words stand under `checker_...`.
- The command line's result file and page call two parts an overlap only where the run recorded one. Parts that touch are said to touch, as in the terminal.
- The claim of a lift-off, slide or hinge names the parts that the check was made against.
- ECAD honours `state` in `[checks.components]`: a part that is absent in that state is named as not checked. The key used to be ignored in silence, so a FAIL against such a part goes away.
- *Save report* says so when a comparison in the file is damaged, instead of ending in an internal error.
- The first page of a trial names a later change of the project too.
- An advised amount includes the tolerances, and the worst case has its own name and place. Where no amount is known to be enough (moves at an angle, parts that slide along each other), none is given.
- The first page of a report keeps the digits of a tiny gap and names every part of the check.
- A declared end stop is named as that, and the proven gap is stated apart from it.
- A slightly tilted mounting hole is counted once, and named as the reason for INCONCLUSIVE.
- A result in which a check is missing or stands twice is malformed.
- Whether two parts overlap or touch is said per check, with that check's own numbers.
- `autoscan confirm` and `project pin` print commands that can be pasted when a folder has a space, and the AutoScan page names files without their folders.
- A move that fails only with its tolerances opens at the pair that decides. The smallest gap as drawn has its own button.
- An open form follows changes from another window. If you have typed something, it asks whose values count.
- If you open another project during *Save and run*, the page says what was saved and that nothing was run.
- After a trial with another STEP file, *Run checks* uses the project's own file again.
- An empty or cut-off STEP file gets a message that says what is wrong and what to do.
- Long words in the list of checks are no longer cut off, button text stays readable, and a board comparison names the hole.

Corrected: a statement that covered more than was checked
- Terminal, pages, comparisons and reports name what a check was made against, from its own record, and what it left out: "not checked: beam, left out in the check". The first page of an
  exported report of a lift-off, slide or hinge had listed every part that was present under *Against*, even one that `obstacles` or `exclude` had kept out and that was in the way. The
  verdicts were right.
- AutoScan no longer says "Your check X asks for ..." of a pair that X leaves out, or whose part is gone in the state of X.
- An ECAD finding names the solids that its check did not look at, with the reason: state, `ignore`, `parts`, declared contact, role.
- A result that the bare command line lowers to INCONCLUSIVE no longer repeats what a PASS would promise ("at any angle", "every part"). Such sentences are labelled as the checker's own
  words, not proven; `claims` moves to `checker_claims`.
- Beside a verdict that is no answer the page shows what was measured, and nothing "to spare".
- A comparison said "did not change" of a part whose volume, size and centre were equal, even when mounts of it had moved. It says so only of the same file now; otherwise it says what is equal,
  and that nobody knows whether a feature moved.

Corrected: a PASS that was not warranted
- ECAD took the geometry kernel's distances for exact. Between curved parts the kernel can miss the closest place: a ring 0.48 mm from a rod passed a check for 1.0 mm. Such pairs are
  now proven by the Workbench's own search, or the outcome is INCONCLUSIVE (`not_proven`).
- ECAD tried the play of a board only on the pair that is closest at rest. Every near pair is moved now. The proved lower bound of its sweep was the smallest sample; it is a bound now.
- The bare command line (`app/bin/motioncheck`) said PASS where that rests on such a search, or on the kernel's box around a curved part; a tilted ring that collides could get it. The verdict is
  INCONCLUSIVE now, in terminal, pages and result file, with exit 3 and the names of the parts. The checker's own word stands beside it as `checker_verdict`. Checks between flat faces are
  proven as before.
- ECAD judged the play of a board right and named the wrong part: the one that is closest at rest. Title, parts, place, values and advice belong to the pair that decides now, and say at which shift.
  Where the walls are one solid, place and advice can still be those of another wall of it.

Currency
- A confirmation that arrives late no longer brings certified numbers back: a claim says when it was judged, and ages from then.
- *Confirm* names the project's own copy of the scanned STEP, known by the same SHA-256, or refuses and says what to do.
- An input whose bytes changed after the run is STALE; REVISION is a run that was started with another file.
- No printed bound is above what was proven, wherever it stands: terminal, log, pages, table cells and the files that the bare command line writes. It used to be rounded to nearest there
  (0.2024 for 0.2023496, rounded twice). Upper statements are rounded up, except for the upper end of a tolerance interval in the terminal, and there is no "-0.0000".
- A comparison states the verdicts before and after and what isn't established. It credits no repair, claims no confirmed part, and counts nothing as resolved across two project files or two
  sets of requirements. No output credits a fix, the command line included.
- A report takes title, requirements, inputs, reasons and command from the result's own project, or says that it isn't known. Asked for from another project, it used to name that project's
  requirements and command. A moved or copied project file with the same bytes is the same project.
- The command at the foot of a report names its folder, and is called a repetition only for a current result or a trial. Under an old result it used to run the project as it is today.
  A comparison alone is refused as a report, with a sentence.
- The page drops guaranteed values also when the computer's clock is set back, and at once when a suspended tab wakes up. It asks again by itself when one answer got lost.
- An open form belongs to its project. When another project was opened, the form of the former one stayed open, and saving wrote its limit into the new project. The same held for a group, a file
  taken over and a save that ended late.
- A run belongs to its project: another project's bar neither shows nor cancels it. A run that was lost with the server is called lost.
- A project that is opened for the first time doesn't open the result of another project in the same folder.
- A result file whose verdicts don't follow from its own checks is called malformed, imported ones too. An imported one in which a check is missing or stands twice is only called imported.
- Odd documents, a folder in the place of a file, missing or unreadable files and long paths are answered in words, without internal errors.

Findings, comparison and report
- *Export report* writes the result on the screen. When that result was not the project's current one, it used to write the newest current run instead, with a PASS for a design that had failed.
- A report begins with a page in words: which STEP file was checked, what moves, how far and in which direction, against which parts, what is missing and where, and what the verdict covers. The complete record follows.
- What would help is said for every pair that is too close, not for the first one only, and which correction settles which pair. A failed lift-off, slide or hinge gets no advice. A correction promises no PASS: check the changed design.
- Every statement comes from one row of the record, but for three lines: quantity, value, limit, what is missing or to spare, parts, position and place. The room of a screw in its hole used to be held against the
  distance of the board, a smallest gap could carry the place of the first violation, and among several holes a good one could be shown.
- A finding opens at what decides its verdict. The first violation is one step away. A check with tolerances has one verdict, the one with tolerances; how it stands as drawn is said below it.
- "Overlap" is said only where the run recorded one. Parts that touch, or are at most 0.0001 mm apart, are called that.
- A recommended amount for a PASS was tried on every sample: the face was moved by that amount and the check run again. It names its condition, for example both sides of a slot.
- An amount in an advice is worked out to be enough for the place that it names: it counts the band, the tolerances and the registration, and is rounded up. Where no such amount is known, the text says so, in the terminal and in a comparison too. AutoScan and ECAD used to round to nearest, and ECAD left out the tolerances of a failed check.
- ECAD names every obstacle that is too close, with its direction. Where parts overlap it names the gap that has to remain, and no distance to move. It names no move of a mount when the
  board is placed by its own holes and their pattern doesn't fit.
- The advice for a board hole starts from where the hole stands, and names all that the hole needs. An offset of 0.1 mm used to make the advised hole 0.2 mm too small.
- The exported report takes origin, currency and identity from the same claim as the page. A copied result is called a copy of an authentic run.
- A smallest gap is said together with its place, and "the same at every measured position" where it was measured at points.
- A result is never shown beside a model that it was not made for: a file opened by itself, a trial with a later file and the earlier side of a comparison each keep their own verdict.
- A trial with a later file says that it was calculated today and that guaranteed values come when the file is the project's own.
- An exported page names no folder of the computer that it was written on, the pages of `bin/motioncheck` included. The pages of the `mcecad` and `autoscan` command lines still do, and JSON
  results keep their paths.
- A comparison is made pair by pair and says "Fail to pass, as recorded".
- A suggestion of AutoScan that is weaker than the project's own check for the same parts says so and isn't ticked.
- A new project starts clean: no file, result or hidden part of what was open before comes along.

Interface
- One bar with menus and shortcuts, one tree on the left, one inspector on the right that follows what is selected.
- A finding shows its two parts at the pose concerned with the gap drawn between them, what is there and what is needed, and leads to the first violation and to the smallest gap.
- The view has named tools: fit, orient, hide, isolate, section, measure, reset; undo brings hidden parts back.
- Choosing another part no longer replaces a group in silence: the form asks whether to add it, to move only this one, or to keep the group.
- Several parts can be made a group from the form of a check. A button that cannot be used says why.
- A check is previewed on the model before it runs: direction, travel and the closest pair at sampled positions. A preview is no verdict.
- The gap plot tells apart what was measured, what is guaranteed between measured positions, and what is required.
- Without WebGL the findings, numbers, plot and reports still work.
- `app/tools/host_check.py` opens the sample on the new page and looks at *Run checks*; a test holds its words against the shipped page.

## 0.18.0-preview

Certified values
- No certified number is above what was proven any more. The checker rounds its records to nearest, and the Workbench passed them on: a margin could read up to 0.0000008 mm
  too high, a line of the job log up to 0.00005 mm, an entry of the check list up to 0.0004 mm. Each rounding and the kernel's documented uncertainty are now taken off, and
  the result is rounded down once, at the end. Measured values are rounded as before and are never called certified.
- Certified numbers are shown for a current result alone. When the project or a STEP file has changed since, or the result is another project's, they are withheld with
  the reason, in historical reports too, and on the page as soon as it knows, or when the server has not confirmed the result for 15 seconds. The measured values stay, as recorded.
  This holds for the words of a reason and for the bound of a pair that was left out ("at least"), too: nothing was measured there.
- The job log certifies nothing: where the checker printed a proven number it reads "(see the finding)". The log file and the result file keep the checker's own words
  and say, or are said beside them, to be source data.
- Fixes: no field of the interface credits one while verified-fix claims are off. The claim says `fix_eligible` when every ownership check holds, the comparison lists
  `recorded_fixes`, and `credit` is false; a program could read "verified" there before.

First run and everyday use
- One start: *Open sample* makes a copy of your own. The next step stands in the Guide; a finished check opens the first finding that did not pass.
- A reload keeps the open files and an unsaved form. Files can be dropped anywhere. Cmd-S saves, `?` lists the keys.
- Reasons are readable at 1024 x 700; texts have a contrast of at least 4.5 : 1; errors say what to do.
- *Section here* cuts both parts: a plane exactly in a face drew edges that no part has. This concerns the picture only.
- An exported report says which result it is about; the result on screen can be saved from *Compare*.

Known
- *Confirm* after a scan made before *Create project from STEP* names the scanned file itself, not the project's copy. The preview shows the path; scan again after creating
  the project to use the copy.
- A confirmed requirement records the account name of who confirmed it, also in reports.

Installation
- `install.sh` and `uninstall.sh`, also as files to double-click: a private environment from hash-locked packages; projects are never removed.
- Folders that the Workbench must not write into are listed in `<app home>/read_only_folders.txt`, which replaces a list in the source.
- The module launchers use the Python of the installer or `MOTIONCHECK_PYTHON` and say so when there is none.

## 0.17.0-preview

What is shown
- The clearance plot, its legend, the certified bound and the highlighted parts belong to the pair they are named for. A result without a
  curve for its limiting pair says so.
- Certified values are shown only for unchanged results of this Workbench's own runs; for any other file they read "withheld" with the reason.
- The plot's green line is a lower bound at every point, and 0 where nothing is proven.
- Values that are only upper bounds carry "≤" or "more than".

What "current" rests on
- Every check runs a second time while a referee proves what the geometry kernel says about curved parts. A PASS that the second run does not
  confirm is shown as recorded, never as current.
- The project, its STEP files, the baseline, the lock file and the checker's own files are watched while a check runs; a change ends the run
  with an error that names the file.
- A STEP file with bodies that the importer cannot read, or with parts without a place, is never the basis of a current result.

Reports
- A report comes from one reading of its files, and is refused when one of them changes meanwhile.

## 0.16.0-preview

- Results reach the Workbench through an inherited descriptor; without one the application is viewer-only.
- `app/tools/host_check.py` checks a Mac with synthetic files.

## 0.15.0-preview

- Destination check before a run, sections through a located pair, unsaved-edit warnings, reconnect after a lost server.

Earlier previews are not recorded here.
