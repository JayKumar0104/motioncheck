# Where does the cartridge get stuck?

The cartridge fits inside its enclosure. It also clears the enclosure once it’s fully out. The interesting part is the trip between those two positions.

## 1. Open a working copy

![The Open sample button on the start screen](images/start.png)

Click **Open sample** or press Enter. You can change your copy without touching the original files.

![The sensor cartridge and its two requirements](images/sample.png)

Drag to rotate, scroll to zoom and use 0 through 6 for standard views. Everything is in the menus, and **?** lists the shortcuts.

## 2. Find the first problem

Choose **Run 2 checks**. While it works you can go on looking at the model, or cancel it.

![Running the two checks](images/running.png)

The finding opens when the run finishes, at its worst place: the shield can runs into the latch boss. The two parts involved stay solid while the rest of the assembly fades. Now click **First violation**.

![Connector passing the latch boss at roughly 1.78 mm of travel](images/first-failure.png)

Try switching between **First violation** and **No gap left**, beside the numbers or in the plot.

- **First violation** takes you to the connector. It gets closer than the required 0.30 mm to the latch boss.
- **No gap left** takes you back to where the shield can actually hits that boss. In a check where the parts never touch, this button is called **Smallest measured gap**.

If I’d stopped at the connector, I might have made just enough room for it and still ended up with a stuck cartridge. **What would help** lists both places, each with its own amount. Nobody has tried those amounts, so check the whole path again after a change.

## 3. Find a gap in a different assembly

Open **Sensor pod** and choose **Find possible problems**. That runs AutoScan, which points out places worth a look. You decide which ones matter.

![AutoScan groups possible issues](images/scan.png)

Select the connector under the lid. It’s hard to see from the outside.

![Connector located inside the housing](images/located.png)

Choose **Section here** to see the gap.

![Section through the connector and lid](images/section.png)

## 4. Decide how much space you need

Choose **Confirm as a requirement…**. The scan assumed 0.30 mm for this gap. The pod already has a check for the same two parts, and it asks for 0.50 mm. So the suggestion says it’s weaker, and it isn’t ticked.

![A suggestion that is weaker than the project’s own check](images/proposal.png)

I leave it that way. Where a pair has no check yet, tick the suggestion, record why you need that gap, click **Validate and preview**, then save. Confirmed checks go into a new project beside the original.

Now click **Run checks** and select **connector_to_lid** in the list.

![A measured gap of 0.200 mm against a 0.500 mm requirement](images/checked.png)

Here the lid clears the connector by 0.20 mm. We asked for 0.50 mm, so we’re short by 0.30 mm even though the parts don’t touch.

## 5. Check a revision

Make the change in CAD and export a second STEP file. In the finding, choose **Check a revised STEP…** and select that file. It’s checked right away against the same requirements, and both results stand side by side, pair by pair: the gap before, the gap now and what is required. **Next revision…** does the same again.

![Comparing the original and revised exports](images/compare.png)

The second file is a **trial**. Its verdict and gaps are real, but guaranteed values only come once the file belongs to the project. **Make it the project’s file and run** does both, and compares the result with the last different file. The program doesn’t confirm repairs: it compares two results.

**Save report** beside the comparison writes a dated HTML snapshot. It records the files and their hashes. Opening the report later won’t check whether those files have changed. **File → Export report…** does the same for whatever result is on the screen. A trial says so at the top, and so does a result that isn’t current.

![Dated comparison report](images/report.png)

## 6. Start with your own STEP file

Choose **New project… → Choose STEP… → Create project**. Whatever was open before is closed, so you start clean. Creating the project first keeps the scan tied to the project copy. Pick the question that fits, for example **Is there enough room between two parts as drawn?**, then the two parts, the gap you need and your reason. The gap as it is now shows up on the model before you run anything. That’s a preview, not a verdict. **Save and run** does the rest.

![Setting a minimum clearance between a battery pack and a connector](images/own-part.png)

A reload restores an unsaved form. If the result says **STALE** or **CHANGED ON DISK**, check which files are open and rerun. **Viewer-only** means you can still inspect and measure the model, but the checker can’t run on this connection. See [troubleshooting](TROUBLESHOOTING.md) for setup issues.

The screenshots use synthetic models and example requirements in Chromium with software WebGL at 1440 × 900. The account name is shown as “demo”.
