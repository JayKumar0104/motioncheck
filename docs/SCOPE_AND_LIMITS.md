# Scope and limits

Read this before you rely on a result.

## What a verdict is about

The exported STEP solids, rigid and in their drawn places, moved only as declared, against limits that you declared. Not the part that comes out
of a machine.

- **PASS**: proven for the whole declared motion or range, never by sampling alone. Without the Workbench, `bin/motioncheck` cannot prove a check with a curved part:
  there the verdict is INCONCLUSIVE (exit code 3), in the output, on the pages and in the result file, and the checker's own word, PASS, stands beside it as such.
- **FAIL**: at least one pose violates the limit; the result holds it, and it can be measured again.
- **INCONCLUSIVE / UNDECIDED**: neither. The reason is given. Treat it as an open question.

Who confirmed that a solid is the intended part is a statement by a person; no tool can check it. An obstacle that is not in the file is not an
obstacle.

## Workbench

Each row of what a check covers, and when it cannot decide: [CAPABILITIES.md](../workbench/app/docs/CAPABILITIES.md). In short:

- static clearances, straight motions, tool access, plug mating along X, Y or Z, board holes, lift-off, sliding on up to three plane guides,
  rotation about one fixed axis, procedures of such steps, worst-case tolerance ranges;
- results are current only for the files, the checker and the run they came from, and only a current result shows certified values;
- the result file of a run is the checker's own record, with bounds rounded to nearest (about 0.0001 mm too high at worst): source data, not
  certificates. The log, the terminal, every page and the files that the bare command line writes round bounds down; the findings and reports of the
  Workbench take the rounding off;
- a comparison sets two recorded verdicts side by side and verifies no repair; results of two project files count nothing as resolved;
- a report that is asked for in one project about a result of another takes everything from the result's own project. A moved or copied project file with
  the same bytes is the same project;
- switched off or absent: verified-fix claims, calculator authority (tolerance stacks are calculations, not verdicts), DFMA (quarantined, not
  included), purchasing and manufacturing approval;
- AutoScan and Printability give advice. ECAD answers its own board and mounting requirements; that is not a verdict on the assembly.

Known limits of a check:

- A check speaks only of the parts that it was made against, and names the ones that it left out. An insertion or a plug outside of a procedure names the left-out parts that the project
  names, and gives the others as a number. A gap at rest and a board name their own sides; what else was there is not recorded, and the result doesn't say it.
- Left-out parts stand in the order of the file, not by nearness: no distance to them is measured. Short lines stop at 12, in the window at 8, and give the number of the others.
- A comparison and `reexport` tell parts apart by volume, size and centre of mass. A feature that moves without changing these three isn't noticed, and they say so. The checks themselves
  measure the new geometry and aren't concerned.
- When a volume (a disk image, a stick) comes and goes on the Mac during a check or a scan, the run can end without a result. Run it again.

What is known to be wrong, and how to get around it, is in [Known issues](../KNOWN_ISSUES.md).

Known limits of the page:

- A comparison knows only the parts that its checks name, and says which. Any other part can have changed without being mentioned.
- The suggestions of a scan can become checks of a new project. They are not merged into a check that you already have; a weaker one is marked and not ticked.
- An amount in an advice is about one place of two parts, on the assumption that nothing else changes. Whether another place is just as close, like the other side of a slot, and whether there is room for the change, isn't checked: run the check again after it. No amount is given for hinges and for parts that overlap in ECAD; for holes and tolerances it is about the hole alone.
- At 1024 x 700 the section bar covers part of the view cube, and long tables scroll inside their panel. The view can open a finding from another side than last time.
- *Section here* opens close to the gap, where not every part carries its name; *Fit* shows the whole section. A cut face has the same hatching for every part.
- A report names no folder of your computer. It does hold what you typed: names of parts, reasons, who confirmed. Part of a folder's name can remain if you typed one with a semicolon into a reason. Read a report before you send it.
- A report has no picture of the model.
- Tried with a headless Chromium only: no other browser, no graphics card, no screen reader, no assembly of more than a few dozen parts, no trial with people.

## Core

Static clearance and straight translation, inside a numerical domain that was tested (coordinates up to 2000 mm, strokes up to 500 mm, limits
up to 50 mm). Outside it no PASS is possible: [core/docs/SCOPE.md](../core/docs/SCOPE.md). Every solid of the file has to lie inside for certain, also
one that no check names; one with a surface that nobody can bound costs the PASS, and the reason names it.
Plain `replay` holds a result against its own record. A record that was changed in all related places at once passes it; `replay --recheck` measures again
and finds that.
A part that consists of several solids under one name (`part`, `part#1`) is measured but gets no PASS: join them, or export each under a name of its own.

## The geometry kernel

Distances come from Open CASCADE. Between flat faces and straight edges they are closed forms. For everything else the kernel searches for the
closest place and can miss it; the core and the Workbench therefore prove such places themselves, and what they cannot prove they do not claim.
Volumes in common, sections and the reading of STEP files rest on the kernel alone. A result that is reproduced on the same kernel shows that
it is reproducible, not that it is right.

## Tested where

macOS on Apple silicon, CPython 3.13.9, build123d 0.13.0, cadquery-ocp-novtk 8.0.1.1.0, Chromium. Tests, controls and examples are synthetic. No
statement is made about other platforms, about other versions, or about an amount of use in practice.
