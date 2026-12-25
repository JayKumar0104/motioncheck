import { expect, it } from "vitest";
import type { Delivery } from "../contract";
import { lastOfAnother, opensWith, ranAt, relation, standing, trialText, whyNone, requirementsOf } from "./trial";

const P = "/w/gw/gw.toml", NOV = "/w/gw/inputs/GW-77_assy_2026-11.step", DEC = "/mail/GW-77_assy_2026-12.step";
const project = (file = NOV, sha = "n") => ({ path: P, inputs: [{ role: "a", file, exists: true }], input_sha256: { a: sha } });
const doc = (file: string, sha: string, name = "20261224T145440105Z-motioncheck.json", of = P) => ({ source: { path: `/w/gw/results/${name}`, sha256: "r", kind: "x" }, project: { name: "gw", file: of }, inputs: [{ slot: 1, role: "a", file, sha256: sha }] });

it("a trial, a file that was taken over since, and the project's own are told apart by their contents, not by their names", () => {
  expect(relation(doc(NOV, "n"), project())).toMatchObject({ kind: "own" });
  expect(relation(doc(DEC, "d"), project())).toMatchObject({ kind: "trial", role: "a", file: DEC, checked: "GW-77_assy_2026-12.step", holds: "GW-77_assy_2026-11.step" });
  expect(relation(doc(DEC, "d"), project("/w/gw/inputs/GW-77_assy_2026-12.step", "d"))).toMatchObject({ kind: "taken" });
  expect(relation(doc("/mail/dec/gw.step", "d"), project("/w/gw/inputs/gw.step", "n"))).toMatchObject({ kind: "trial" }); // every delivery under one name
  expect(relation(doc("/private/tmp/a.step", "n"), project("/tmp/a.step"))).toMatchObject({ kind: "own" });
  expect(relation(doc(DEC, "d", undefined, "/other/x.toml"), project())).toBeNull();
  expect(relation(null, project())).toBeNull();
  expect(relation(doc(DEC, "d"), { ...project(), input_sha256: undefined })).toMatchObject({ kind: "trial" }); // not known to be the same: never called taken over
});
it("only a run that was given another file is a trial; an earlier result of a file that the project held is none", () => {
  const r = relation(doc(DEC, "d"), project());
  expect([standing(r, "revision"), standing(r, "stale"), standing(r, "pending"), standing(r, undefined)]).toEqual(["trial", null, null, null]);
  expect(standing(relation(doc(NOV, "n"), project()), "revision")).toBeNull();
});
it("says what a trial is, without a word that makes a result of this minute look old", () => {
  const now = new Date(Date.UTC(2026, 11, 24, 15, 0)), d = doc(DEC, "d"), at = ranAt(d, now)!;
  expect(at).toMatch(/^today \d\d:54$/);
  const said = trialText(relation(d, project()), "trial", d, now)!;
  expect(said).toBe(`Trial with GW-77_assy_2026-12.step, calculated ${at}. The project holds GW-77_assy_2026-11.step. Guaranteed values come when you make it the project's file.`);
  const taken = trialText(relation(d, project("/w/gw/inputs/GW-77_assy_2026-12.step", "d")), "taken", d, now)!;
  expect(taken).toBe(`GW-77_assy_2026-12.step, calculated ${at}, has the same contents as the project's file. Run the checks for guaranteed values.`);
  // picture 34: beside this sentence stood "guaranteed values come when this is the project's file"
  expect([whyNone("trial"), whyNone(null)]).toEqual(["A trial: guaranteed values come when this is the project's file", null]);
  expect(whyNone("taken")).toBe("The project holds this very file now: run the checks for guaranteed values");
  for (const t of [said, taken]) expect(t).not.toMatch(/stale|earlier|re-run|adopt|not the (file|project)|not current/i);
  const same = doc("/mail/dec/gw.step", "d");
  expect(trialText(relation(same, project("/w/gw/inputs/gw.step", "n")), "trial", same, now)).toMatch(/^Trial with gw\.step from another folder, .* The project holds another file of that name\./);
  expect(trialText(relation(d, project()), null, d, now)).toBeNull();
  expect(ranAt(d, new Date(Date.UTC(2026, 11, 27)))).toMatch(/^Dec 2[45], \d\d:54$/);
  expect(ranAt(doc(DEC, "d", "result.json"), now)).toBeNull(); // no time in the name: none is claimed
});
const run = (result: string, sha: string, o: Partial<Delivery> = {}): Delivery => ({ result, result_sha256: null, verdict: "PASS", finished_at: "2026-12-24T14:53:55.224014+00:00", files: [{ role: "a", name: sha + ".step", sha256: sha }], as_now: false, trial: false, ...o });
it("a run is compared with the last result of another file, never with its own (second cold user, 5)", () => {
  const list = [run("trial-dec", "d", { trial: true }), run("nov-2", "n"), run("nov-1", "n")];
  expect(lastOfAnother(list, "a", "d")?.result).toBe("nov-2");
  expect(lastOfAnother(list, "a", "n")?.result).toBe("trial-dec");
  expect(lastOfAnother([list[0]], "a", "d")).toBeNull();
  expect(lastOfAnother(list, "a", null)).toBeNull();
});
it("a project opens with the newest run of its own file, and names a trial that came after it (second cold user, 4)", () => {
  const nov = run("nov", "n", { as_now: true }), dec = run("dec", "d", { trial: true }), old = run("oct", "o", { trial: true });
  expect(opensWith(["nov", "dec"], [dec, nov])).toEqual({ first: "nov", later: dec });
  expect(opensWith(["dec", "nov"], [dec, nov])).toEqual({ first: "nov", later: dec }); // whatever comes first in the list
  expect(opensWith(["nov", "oct"], [nov, old])).toEqual({ first: "nov", later: null }); // tried before: nothing new
  expect(opensWith(["dec"], [dec])).toEqual({ first: "dec", later: null }); // nothing of its own yet
  expect(opensWith(["x"], [])).toEqual({ first: "x", later: null }); // the server does not say: as before
  expect(opensWith([], [])).toEqual({ first: null, later: null });
  // two projects in one folder share its results: what is of the other one does not open with this one; a project that was moved keeps its own
  const claims = { lo: { status: "foreign_project", place: null }, was: { status: "foreign_project", place: "moved" }, mine: { status: "stale", place: "here" }, old: { status: "foreign_project" } };
  expect(opensWith(["lo"], [], claims)).toEqual({ first: null, later: null });
  expect(opensWith(["lo", "mine"], [], claims).first).toBe("mine");
  expect(opensWith(["was"], [], claims).first).toBe("was");
  expect(opensWith(["old"], [], claims).first).toBe("old"); // a server that does not say it: as before
});

it("the requirements are those of the project that the result names, never of the open one (audit of rc2, W3)", () => {
  const d = (file?: string, name?: string, sha256?: string) => ({ project: file || name ? { file, name, sha256 } : undefined }) as never;
  const own = { name: "lamp", other: false, moved: false };
  expect(requirementsOf(d("/w/lamp/lamp.toml", "lamp"), { path: "/w/lamp/lamp.toml" })).toEqual(own);
  expect(requirementsOf(d(["", "private", "var", "x", "lamp.toml"].join("/"), "lamp"), { path: ["", "var", "x", "lamp.toml"].join("/") })).toEqual(own); // one place, two spellings
  expect(requirementsOf(d("/w/lamp/lamp.toml", "lamp", "1"), { path: "/w/cartridge/cartridge.toml", sha256: "2" })).toEqual({ ...own, other: true });
  expect(requirementsOf(d("/w/lamp/lamp.toml"), null)).toEqual(own);
  expect(requirementsOf(d(), { path: "/w/a.toml" })).toEqual({ name: null, other: true, moved: false }); // a result that names none is not of the open one
  // the same file in another place is the same project, as the reports have it; without both digests nobody knows, and it counts as another one
  expect(requirementsOf(d("/former/lamp.toml", "lamp", "1"), { path: "/now/lamp.toml", sha256: "1" })).toEqual({ ...own, moved: true });
  expect(requirementsOf(d("/former/lamp.toml", "lamp"), { path: "/now/lamp.toml", sha256: null })).toEqual({ ...own, other: true });
  expect(requirementsOf(d("/former/lamp.toml", "lamp", "1"), { path: "/now/lamp.toml" })).toEqual({ ...own, other: true });
  expect(requirementsOf(d("/w/lamp.toml", "lamp", "1"), { path: "/w/lamp.toml", sha256: "2" })).toEqual(own); // edited since: still that project; the claim says that it changed
});
