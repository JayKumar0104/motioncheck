import { describe, expect, it } from "vitest";
import type { Health } from "../contract";
import { viewerOnlyDisabled, viewerOnlyReason } from "./viewerOnly";

const base: Health = { app: "a", version: "v", tool_version: "t", kernel: "k", python: "3.13", token_ok: true };

describe("viewer-only mode (Phase 16 W3)", () => {
  it("is off without health, on an older server and in full mode", () => {
    expect(viewerOnlyReason(null)).toBeNull();
    expect(viewerOnlyReason(base)).toBeNull();
    expect(viewerOnlyDisabled({ ...base, mode: "full", viewer_only: null })).toBeNull();
  });
  it("states the server's reason on every disabled surface", () => {
    const h: Health = { ...base, mode: "viewer_only", viewer_only: { reason: "probe received no bytes", note: "n" } };
    expect(viewerOnlyReason(h)).toBe("probe received no bytes");
    expect(viewerOnlyDisabled(h)).toBe("Viewer-only: probe received no bytes");
  });
  it("never reads as available when the reason is missing", () => {
    expect(viewerOnlyDisabled({ ...base, mode: "viewer_only" })).toMatch(/^Viewer-only: /);
  });
});
