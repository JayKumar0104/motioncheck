# Known issues

MotionCheck is a preview. A few results hold back a PASS you've earned, some advice is wider than it needs to be, and some things aren't checked at all. Here's what I know about, for Workbench 0.19.0-preview and Core 0.1.4.

**The short version:** run the check again after every change, even if you did exactly what the advice said.

## Board checks

- **Boards with play.** The closest place is the closest one the program found, not a proven worst case. With play in two directions the advised amount can be more than you need, and a wall that has enough room can stay INCONCLUSIVE until it has more. Around corners, in bores and for forked parts you get the place, but no direction or amount.
- **Connectors without an exact model.** Access and plug checks stay INCONCLUSIVE until you give the face, the profile and its position. Connectors that are plugged in from above aren't supported.
- **Judged as drawn.** Board interference and installation leave out the board's play and tolerances.

## Advice you don't get

- **Moves at an angle, and parts that slide along each other.** You mostly get the place without an amount, because none is known to be enough.
- **Parts that overlap.** If it isn't known how deep they overlap, there's no amount either.
- **Lift-off, slide and hinge.** A failure shows you the place but gives no advice, and the report says so.

## Smaller things

- **Curved parts on the command line.** `bin/motioncheck` can't prove a check with a curved part, so its verdict there is INCONCLUSIVE. Use the Workbench for those.
- **Comparing two results.** If a pair without play fails and another one with play got tighter, the comparison can point at the wrong pair. The verdicts and the check's own page are right.
- **Edited result files.** The HTML page of the command line can still show the old overall PASS for a result somebody changed by hand. The Workbench calls it malformed.
- Look at the `mcecad` HTML page before you send it to somebody. An unusual path in a message can still contain folder names.
- A mounting hole that's slightly tilted, or that has a recess at an angle, makes its check INCONCLUSIVE. The reason is given.
- Opening another project while a save is still running: the check is saved where it belongs, but nothing is run. The page says so.
- For up to two seconds after another window saves, an open form can still show the old value.

## Not tried yet

Anything but an Apple silicon Mac and Chromium, very large assemblies, screen readers, and real people who aren't me. What the checks cover, and what they don't, is in [Scope and limits](docs/SCOPE_AND_LIMITS.md).

Found something else? [Open an issue](CONTRIBUTING.md), ideally with a few boxes that show it.
