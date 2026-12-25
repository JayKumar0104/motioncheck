# Changes in motioncheck-core

The project is experimental: input, output and decisions may change between versions, and a result can be replayed only with the version
that wrote it.

## 0.1.4

- Replay agrees with a clean result whatever the project is called, and with one whose part is the first of several solids of a component. It used to call both changed.
- Replay refuses a static check whose record holds a pair that the check did not ask for, also when the reasons were edited to fit.
- Whole numbers in a result are refused exactly when no double holds them.
- Documented as a limit: a component with several solids gets no PASS (`docs/SCOPE.md`).
- A tilted ring that left the ±2000 mm could still pass, because the geometry kernel's box for it is up to 2 % too small. The core now makes a box that's sure to hold the
  solid, for every solid in the file and at both ends of a stroke. If it can't, there's no PASS and the reason names the solid.
- Plain `replay` agreed with a checker record that nobody could've written: a part's alias in place of its solid, an empty row, another requirement beside a pair, a library without a
  name. It now checks the form of the whole record, and `check` takes nothing from one that isn't in form. What plain replay doesn't judge is listed in `docs/DATA_MODEL.md`, section 3.
- When the core doesn't use the checker's record of a check, or there isn't one, the result says so for every decision (`checker_note`, and `checker:` in the report): which
  solid it's about, what the checker said, and that the measurement is the core's own. Replay repeats it. A FAIL of a later solid (`part#1`) used to give only the violation.
- An UNDECIDED check of a component with several solids now says to export its bodies as components of their own, or joined to one solid. It used to say "run the check again
  and report the input", but this limit comes again with every run.

## 0.1.3

Replay
- `replay --recheck` could agree with a changed record: every text lost what looked like a temporary folder before it was compared, also in a project name, a basis or a
  note. Now both results are compared as wholes, character by character. Only the places of a table (times, date, nonce, the run's own folder, digests of what names it)
  are excepted, each held to its form (`docs/DATA_MODEL.md`, section 3). The report says apart what was compared for identity, what as numbers, and what was excepted.
- Replay says for the pose that is measured again whether it lies in the stroke: inside, outside, or not to be distinguished at the 9 recorded decimals. Before, it said so of
  the station rounded to 6 decimals only.
- A clean result agrees also when one of its parts was found by its solid (`select = "part#1"`). Not every hint of the checker names the project file, and replay asked for it.
- A result with a decimal that no double holds as it is written (`0.100000000000000009`, `-1e-999`), or a whole number like that (`-0`, 350 digits), is refused (exit 2). It was read as the nearest double and agreed.
- A library that only one of the two runs had loaded is excepted only when it is recorded as a file name and a SHA-256; an empty name or a missing digest is a difference.
- A record whose folder is exchanged at every place, with its digests made anew, is what a run in that folder writes, and agrees. For custody keep the SHA-256 of the file.

Input
- A Python that is not CPython 3.13 is refused in words (exit 5); an old one ended with a usage error of its own and exit 2.
- An input that the checker itself refuses, such as a rigid group with parts from two STEP files, is refused input (exit 2). It ended with exit 1, which means FAIL.

Installation
- `install.sh` and `uninstall.sh`: a private environment from hash-locked packages.

## 0.1.2

Decisions and evidence
- Between solids with curved faces the core searches the closest place itself and claims only what it proves, for a pose or for a whole
  stroke. The geometry kernel can miss that place there; between flat faces and straight edges its distance is a closed form and is used.
- The distance between two solids is 0 as soon as they share a point, also when one lies wholly inside the other.
- One stroke, one set of decision lines: every station is measured at a pose inside the declared closed stroke, and compared with the
  exact decimals of the input.
- A STEP file is refused when something in it would be passed over: bodies the importer cannot read, parts without a place, surface
  bodies beside solids, parts kept in other files. Solids that are seen not to be valid are refused by name.

Replay
- Plain `replay` holds the checker's record against itself; `replay --recheck` runs the frozen problem again and compares the whole record.

Command line
- Every destination that cannot be written safely is refused before anything is evaluated; existing files are never overwritten.

## 0.1.1

- Sliding contact, near contact and small overlaps are told apart by stated resolution limits; the first event of a move is reported only
  when everything before it is excluded.
- Input numbers are used exactly as written; numbers with more digits than a double holds are refused.

## 0.1.0

- First version: STEP inventory, static clearance, straight translation, replay of witnesses.
