import { afterEach, describe, expect, it, vi } from "vitest";
import type { Health } from "../contract";
import { useStore } from "../store/store";
import { client } from "./api";
import { runModule, useFlow } from "./modules";

const base: Health = { app: "a", version: "v", tool_version: "t", kernel: "k", python: "3.13", token_ok: true };

describe("module jobs in viewer-only mode (Phase 16 rc2, W3)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    useStore.setState({ health: null });
  });
  it.each(["autoscan", "ecad", "printability"] as const)("%s is never submitted and says why", async (name) => {
    useStore.setState({ health: { ...base, mode: "viewer_only", viewer_only: { reason: "no channel", note: "n" } } });
    const start = vi.spyOn(client, "start");
    const bundle = vi.spyOn(client, "bundle");
    await runModule(name, "x", name === "printability" ? { model_id: "m", solid: "s" } : { files: ["x.step"], project: "p" });
    expect(start).not.toHaveBeenCalled();
    expect(bundle).not.toHaveBeenCalled();
    expect(useFlow.getState().runs[name]).toMatchObject({ phase: "unavailable", message: "Viewer-only: no channel" });
  });
  it("runs again when the server is in full mode", async () => {
    useStore.setState({ health: { ...base, mode: "full", viewer_only: null } });
    const start = vi.spyOn(client, "start").mockResolvedValue({ state: "error", reason: "adapter detail" });
    await runModule("ecad", "y", { project: "p" });
    expect(start).toHaveBeenCalledOnce();
  });
});
