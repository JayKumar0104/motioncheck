# Known issues

MotionCheck is a preview. There are cases where it says PASS and shouldn't, some of its messages say more than they should, and some of its advice is wrong. Here's what I know about, for Workbench 0.19.0-preview and Core 0.1.4.

**The short version:** run the check again after every change, even if you did exactly what the advice said. And read results in the Workbench or its exported report, not in the raw files of the `bin/motioncheck` command line.

## Passes that can be wrong

These came up in testing, on parts where the right answer was already known. Fixes are in the works. Until then, measure these cases yourself.

- **Boards with play (board checks).** A check can miss something that only comes close once the board moves, like a lip just above the board's edge or a wall that's far away as drawn. If you declare play, look at the board in its end positions too.
- **Connectors without an exact 3D model.** The check guesses where the opening is from the outer shape. If the real opening is somewhere else, both PASS and FAIL can be wrong.
- **A missing part next to a screw.** The room for the screwdriver is judged with the screw head's radius, so a part without a 3D model can be in the way of the driver and still pass.
- **Typos and odd numbers in a board project file.** `min_mmm` instead of `min_mm` is ignored, and the required gap becomes 0. A negative tolerance is accepted. `board_thickness_mm` as a tolerance has no effect on the clearance checks. Check the requirement that's shown in the result.
- **A mounting hole that's tilted by a fraction of a degree.** It can be left out of the hole check, and the rest passes. Compare the number of holes in the result with your board.
- **"Proven for the whole way".** For a lift-off or slide, that number only covers the part of the way after the parts have left their seat or guide.

## Advice that can be wrong

- **One-piece enclosures (board checks).** If the walls belong to one solid and the board has play, the advice can point at the wrong wall, and the margin can look better than it is (-0.040 mm shown where -0.090 mm was true). The FAIL itself is right. With walls as separate solids it works.
- **Checks with tolerances.** If a check already fails as drawn, the advised amount leaves the tolerance out. Add it yourself, and if the parts overlap, add the depth of the overlap too. The headline shows the drawn gap; the worse number is under *with tolerances*.
- **Moves at an angle, and parts that slide along each other.** The amount can be too small, or the direction wrong.
- **Lift-off, slide and hinge.** A failure shows you the place but gives no advice. Neither does a failed connector access in the board checks.

## Messages that say too much

- **Parts you left out.** For a lift-off, slide or hinge, the "Claim" in the technical evidence says "every other present solid", even if you excluded some. Go by *Against* and *Not checked*.
- **A declared end stop.** It's listed under *Against* like any other part, and "keeps the room that is needed all the way" doesn't hold for it: the parts touch at the end, as you declared.
- **Curved parts on the command line.** `bin/motioncheck` can't prove a check with a curved part. The verdict correctly says INCONCLUSIVE, but some progress lines and summary lines in the result file still say "PASS" or "proven >=". Don't use those lines.
- **Parts that just touch.** The command line's result file and `report` page can call that an "overlap". The Workbench gets it right.
- **`state` in ECAD's `[checks.components]`.** It isn't supported there, and nothing tells you. The check looks at every wall and then says it skipped some.

## Smaller things

- A move that fails only with its tolerances can open with the 3D view on the wrong pair. The finding beside it names the right one.
- If another window saves the same project, an open form keeps the old values. It won't overwrite the new ones. Use *Reload the project*.
- Opening another project while a save is still running: the check is saved where it belongs, but *Save and run* doesn't run.
- After a trial with another STEP file, *Run checks* keeps using that file until you close and reopen the project.
- The first page of a report rounds to three decimals, so a gap of 0.0003 mm reads 0.000 mm. *What is checked* there can leave out a part.
- A mounting hole that's slightly tilted can also turn a PASS into INCONCLUSIVE.
- *Save report* on a damaged result file can end in an internal error. An edited or incomplete result is never shown as current, but it isn't always called malformed.
- An empty or cut-off STEP file says "bad_request" where it should tell you what to do.
- Three printed commands need quotes around the path, and the HTML pages of the `mcecad` and `autoscan` command lines contain full folder names. Look before you send one to somebody.

## Not tried yet

Anything but an Apple silicon Mac and Chromium, very large assemblies, screen readers, and real people who aren't me. What the checks cover, and what they don't, is in [Scope and limits](docs/SCOPE_AND_LIMITS.md).

Found something else? [Open an issue](CONTRIBUTING.md), ideally with a few boxes that show it.
