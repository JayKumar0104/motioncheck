# MotionCheck

Check clearances and assembly paths in STEP files. See which parts get in the way, where they meet and how much room you have left.

**Preview · Core 0.1.4 · Workbench 0.19.0 · Apple silicon Mac · [MIT](LICENSE)**

I was designing a case for a GPU thermal tester when I ran into a very specific question. If I needed to replace the Raspberry Pi Pico inside, could I just pull it straight up?

In the assembled model, everything fit. A little over 2 mm into the lift, the Pico’s USB connector caught on the liner around the port. Slide the liner out first and the board clears.

That’s the kind of thing I wanted to catch **before printing the case**. I also wanted to know exactly what was in the way. If the fix is a different assembly order, I’d rather change a line in the instructions than redesign the enclosure.

## See it happen

The included example is a removable sensor cartridge. It fits in the enclosure and it’s clear once it’s out. Try getting it from one position to the other.

![Demo: the sample cartridge is checked, the shield hits a latch boss, and the first violation is shown on the model with the motion plot below](docs/images/demo.gif)

[Watch the full video](docs/demo.mp4)

The connector gets too close to the latch boss about **1.78 mm** into the move. Later, the metal shield hits the boss. The Workbench opens at the collision. Click **First violation** to see the place in the picture, and why those are two different places to look.

In [revision B](core/examples/cartridge/README.md), shortening the boss by 0.8 mm gives the cartridge enough room along the same path.

## Try the Workbench

You’ll need an Apple silicon Mac, native CPython 3.13, a browser with WebGL 2 and about 1.5 GB free during installation. The installer downloads dependencies once. The viewer and checks run locally.

1. Open the `workbench` folder and double-click **Install MotionCheck Workbench.command**.
2. Double-click **MotionCheck Workbench.command**.
3. Choose **Open sample**, then **Run 2 checks**.

The worst problem opens in the 3D view, drawn on the model. **First violation** takes you to where it starts. Rotate it, show only the two parts or cut a section through the gap. The [illustrated walkthrough](docs/WALKTHROUGH.md) takes you through changing the design and comparing exports.

## Bring your own assembly

Export a STEP file with the parts you want to move kept separate. I’d start with one question you already have about the design.

| Question | What to try |
|---|---|
| Can I get a screwdriver to that screw with the lid on? | Put the driver envelope on the screw axis and check its approach. |
| Will the plug fit through the opening all the way to the socket? | Check the insertion path with the plug body included. |
| Can I take out the board without removing the rest of the case? | Select the parts that move together and check the lift in the assembled state. |
| How close does the door come to the frame as it opens? | Define a hinge axis and an opening angle. |
| What should I look at first? | Run AutoScan, inspect a suggestion, then decide whether to turn it into a requirement. |

AutoScan gives you leads. **You choose the requirement.** For example, the software can measure the gap around a USB plug. It can’t know which cable you own or how much clearance you want to leave for your printer.

The Workbench also includes board-to-enclosure checks for KiCad, printability advice and tolerance checks for selected operations. [Exporting STEP](workbench/app/docs/EXPORT_INSTRUCTIONS.md) · [Workbench guide](workbench/app/docs/WORKBENCH.md) · [Examples](examples/README.md)

## Prefer the command line?

Core handles a smaller set of questions. It lists the solids in a STEP file, checks a static clearance or a prescribed straight move, and replays saved results.

From the repository root, using a fresh output directory:

```sh
build=$(mktemp -d)
python3 core/tools/build_release.py "$build/release"
cd "$build"/release/motioncheck-core-*
sh install.sh && . "$HOME/.motioncheck-core/env.sh"
bin/mccore check examples/quickstart/quickstart.core.toml --json "$build/result.json"
bin/mccore replay "$build/result.json" --recheck
```

The sample deliberately fails the clearance check (exit 1). The recheck should agree with that failure (exit 0). Agreement means the result reproduced. The clearance requirement still fails.

## What a result means

- **PASS** means the checked geometry meets the declared requirement over the covered range.
- **FAIL** means the checker found a violation. Look at the parts, position and margin.
- **INCONCLUSIVE** in Workbench or **UNDECIDED** in Core means the checker couldn’t settle the question. Read the reason before changing the design.

This is still a preview. Some messages say more than they should and some advice is off, so run the check again after every change. I keep the list in [Known issues](KNOWN_ISSUES.md).

The models are rigid. Friction, flex, cable bending, screw retention and the feel of a printed button all need other evidence. A clear path in CAD is a good reason to try a prototype. I still want to see the real parts go together.

[Install](docs/INSTALL.md) · [Known issues](KNOWN_ISSUES.md) · [Scope and limits](docs/SCOPE_AND_LIMITS.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [CLI reference](docs/REFERENCE.md) · [Uninstall](docs/UNINSTALL.md) · [Changes](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Builds](docs/REPRODUCIBLE_BUILD.md) · [Security](SECURITY.md) · [Third-party notices](THIRD_PARTY.md)

I used AI extensively while developing MotionCheck.
