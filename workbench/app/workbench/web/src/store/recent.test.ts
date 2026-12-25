/** Phase 19, browser review B9: after ten runs "Open recent" held ten equal lines, "plates.step: PASS, as recorded", and the project was pushed out. */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../api";
import { addRecent, loadServerRecent, useStore } from "./index";
import { placeOf, tidyRecent } from "./recent";
import type { RecentItem } from "./store";

const P = "/work/a/G13_plates/G13_plates.toml";
const run = (i: number, verdict = "PASS", dir = "/work/a/G13_plates/results"): RecentItem => ({ path: `${dir}/2026-${i}-motioncheck.json`, kind: "result", at: i, exists: true, label: `plates.step: ${verdict}, as recorded` });
const project: RecentItem = { path: P, kind: "project", at: 0, exists: true, label: "G13 plates" };
beforeEach(() => {
  vi.stubGlobal("localStorage", { getItem: () => null, setItem: () => undefined, removeItem: () => undefined });
  vi.spyOn(api, "recentAdd").mockResolvedValue({});
  vi.spyOn(api, "recentClear").mockResolvedValue({});
  useStore.setState({ recent: [] });
});
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const paths = () => useStore.getState().recent.map((r) => r.path);

it("many runs of one project are one line, the newest, and the project stays", () => {
  addRecent(P, "project", "G13 plates");
  for (let i = 1; i <= 40; i++) addRecent(run(i).path, "result", i % 2 ? run(i).label : run(i, "FAIL").label);
  expect(paths()).toEqual([run(40).path, P]);
  expect(vi.mocked(api.recentClear)).toHaveBeenCalledTimes(39); // the server keeps the same list, so that it does not lose the project either
});
it("results of other projects, of another design and of no known design keep their lines", () => {
  const other = run(3, "PASS", "/work/a/latch/results"), rod: RecentItem = { ...run(4), label: "rod.step: PASS, as recorded" };
  const bare: RecentItem = { path: "/work/a/G13_plates/results/x.json", kind: "result", at: 5, exists: true }, bare2 = { ...bare, path: "/work/a/G13_plates/results/y.json" };
  expect(tidyRecent([run(2), other, rod, bare, bare2, project, run(1)])).toEqual([run(2), other, rod, bare, bare2, project]);
});
it("a file that is gone does not stand for one that is there", () => {
  expect(tidyRecent([{ ...run(2), exists: false }, run(1)])).toEqual([run(1)]);
  expect(tidyRecent([{ ...run(2), exists: false }])).toHaveLength(1);
});
it("a list that was kept before this rule loads and is put in order, with what the server knows", async () => {
  useStore.setState({ recent: [...Array.from({ length: 13 }, (_, i) => run(30 - i)), project] });
  vi.spyOn(api, "recent").mockResolvedValue({ items: Array.from({ length: 13 }, (_, i) => ({ path: run(30 - i).path, kind: "result", at: "", exists: true, read_only: false })) } as never);
  await loadServerRecent();
  expect(paths()).toEqual([run(30).path, P]);
});
it("a result says which project it is of, by its folder", () => {
  expect(placeOf(run(1))).toBe("Newest result of G13_plates");
  expect(placeOf({ ...run(1), path: "/work/a/Downloads/r.json" })).toBeNull();
  expect(placeOf(project)).toBeNull();
});
