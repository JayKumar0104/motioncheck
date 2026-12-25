import { expect, it } from "vitest";
import { startFolders } from "./FileDialog";

it("the chooser starts in the folder that was used last, and falls back to the server's own only when there is none (second cold user, 9)", () => {
  expect(startFolders(undefined, "/mail/dec")).toEqual(["/mail/dec", undefined]);
  expect(startFolders("/named", "/mail/dec")).toEqual(["/named", "/mail/dec", undefined]);
  expect(startFolders("/same", "/same")).toEqual(["/same", undefined]);
  expect(startFolders(undefined, null)).toEqual([undefined]);
});
