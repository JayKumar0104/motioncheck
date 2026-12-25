/** Phase 19, found by the lead in the first scan walk: "Find possible problems" could be pressed while the model was still being read, and nothing happened.
 * No control that looks usable may do nothing. These tests draw the whole window in its states, collect every button that is really drawn, press each one
 * that is not switched off, and fail when the command behind it refuses. */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { AuthoringDoc } from "../../authoring/types";
import { useAuthoring } from "../../authoring/store";
import { useStore } from "../../store";
import { doc, model } from "../../test/motionFixture";
import { askedScan, useFlow } from "../../workflow/modules";
import { useDfma } from "../../authoring/dfma";
import { old } from "../../test/oldComparison";
import { plainComparison } from "../../workflow/compared";
import { onStart, starts } from "../../workflow/viewerOnly";
import { COMMANDS, runCommand } from "./actions";
import { Workbench } from "./Workbench";

type Props = { children?: unknown; disabled?: boolean; onClick?: (e: unknown) => void; [k: string]: unknown };
const { seen, watch, live } = vi.hoisted(() => {
  const seen = { buttons: [] as unknown[], ran: [] as { id: string; ok: boolean }[] };
  /** notes the properties of every <button> that is really drawn */
  const watch = (m: Record<string, unknown>) => {
    const wrap = (f: unknown) => (type: unknown, props: unknown, ...rest: unknown[]) => {
      if (type === "button") seen.buttons.push(props);
      return (f as (...a: unknown[]) => unknown)(type, props, ...rest);
    };
    return { ...m, ...Object.fromEntries(["jsx", "jsxs", "jsxDEV"].filter((k) => typeof m[k] === "function").map((k) => [k, wrap(m[k])])) };
  };
  /** a page drawn on the server reads the first state of a store; these tests are about the present one */
  const live = (hook: { getState: () => unknown }) => Object.assign((select?: (s: unknown) => unknown) => (select ? select(hook.getState()) : hook.getState()), hook);
  return { seen, watch, live };
});
vi.mock("react/jsx-dev-runtime", async (original) => watch(await original()));
vi.mock("react/jsx-runtime", async (original) => watch(await original()));
vi.mock("react-dom", async (original) => ({ ...(await original<object>()), createPortal: (children: unknown) => children })); // dialogs are drawn in place
vi.mock("./actions", async (original) => {
  const m = await original<typeof import("./actions")>();
  return { ...m, runCommand: (id: string) => { const ok = m.runCommand(id); seen.ran.push({ id, ok }); return ok; } };
});
vi.mock("../../store/store", async (original) => { const m = await original<typeof import("../../store/store")>(); return { ...m, useStore: live(m.useStore) }; });
vi.mock("../../authoring/store", async (original) => { const m = await original<typeof import("../../authoring/store")>(); return { ...m, useAuthoring: live(m.useAuthoring) }; });
vi.mock("../../authoring/dfma", async (original) => { const m = await original<typeof import("../../authoring/dfma")>(); return { ...m, useDfma: live(m.useDfma) }; });
vi.mock("../../workflow/modules", async (original) => { const m = await original<typeof import("../../workflow/modules")>(); return { ...m, useFlow: live(m.useFlow) }; });

const blank = [useStore.getState(), useAuthoring.getState(), useFlow.getState()] as const;
const P = "/work/pod/pod.toml", STEP = "/work/pod/pod.step";
const check = (id: string) => ({ ref: "r:" + id, container: "requirement", id, form: "clearance", title: id, summary: id, editable: true, spec: null });
const own = (o: object = {}) => ({ path: P, sha256: "0", text: "", name: "pod", inputs: [{ role: "a", file: STEP, exists: true }], parts: [], groups: [], states: [], procedures: [], checks: [check("a"), check("b")], preserved: [], parse_error: null, read_only: null, dfma: null, ...o }) as unknown as AuthoringDoc;
const project = { path: P, name: "pod", inputs: [{ role: "a", file: STEP, exists: true }], requirements: [], procedures: [] } as never;
const shape = () => ({ model: { key: "m", files: [STEP], info: model(["@1:plug", "@1:boss"]), meshes: [] }, viewerStatus: "ready" as const, modelLoading: null });
const result = () => { const d = doc(); d.findings = [d.findings[0], { ...d.findings[0], id: "second", operation: "second" }]; return { docs: [d], activeDocPath: d.source.path, activeFindingId: d.findings[0].id, activeMotionId: d.motions[0].id, motionValue: 1.78, rightTab: "findings" as const, dockTab: "motion" as const, layout: { ...blank[0].layout, dockCollapsed: false } }; };
const set = (s: object, a: object = {}) => { useStore.setState(s as never); useAuthoring.setState(a as never); };
const STATES: Record<string, () => void> = {
  "nothing open": () => undefined,
  "a STEP file is being read": () => set({ modelLoading: "pod.step" }),
  "a STEP file without a project": () => set(shape()),
  "a project whose model is still being read": () => set({ project, modelLoading: "pod.step" }, { doc: own() }),
  "a project that is still being read itself": () => set({ project, modelLoading: "pod.step" }),
  "a project without checks, model still being read": () => set({ project, modelLoading: "pod.step" }, { doc: own({ checks: [] }) }),
  "a project without checks": () => set({ project, ...shape() }, { doc: own({ checks: [] }) }),
  "a project with checks": () => set({ project, ...shape() }, { doc: own() }),
  "a project that is read-only": () => set({ project, ...shape() }, { doc: own({ read_only: "a shipped sample" }) }),
  "a project without a STEP file": () => set({ project: { ...(project as object), inputs: [] } }, { doc: own({ inputs: [] }) }),
  "a project, server gone": () => set({ project, ...shape(), connection: "lost" }, { doc: own() }),
  "a project, only for looking": () => set({ project, ...shape(), health: { version: "0", tool_version: "0", token_ok: true, mode: "viewer_only", viewer_only: { reason: "no result channel", note: "" } } }, { doc: own() }),
  "the checks are running": () => set({ project, ...shape(), jobs: [{ id: "j", kind: "project_check", state: "running", request: { kind: "project_check", project: P }, outputs: {}, elapsed_s: 1 }] }, { doc: own() }),
  "a finding": () => set({ project, ...shape(), ...result() }, { doc: own() }),
  "a finding whose model is still being read": () => set({ project, ...result(), modelLoading: "pod.step" }, { doc: own() }),
  "a finding without a 3D view": () => set({ ...shape(), ...result(), viewerStatus: "unavailable", viewerError: "no WebGL" }),
  "the list of findings": () => set({ project, ...shape(), ...result(), activeFindingId: null }, { doc: own() }),
  "the project page": () => set({ project, ...shape(), rightTab: "project" }, { doc: own() }),
};
function put(state: string) {
  useStore.setState(blank[0], true);
  useAuthoring.setState(blank[1], true);
  useFlow.setState(blank[2], true);
  useDfma.setState(noFasteners, true);
  (STATES[state] ?? STARTING[state])();
}
// ---- every place from which a job or a report is started (audit of rc2: the scan, ECAD and Printability looked usable on a server that only shows)
const noFasteners = useDfma.getState();
const RUN = "/work/pod/results/20261224T145440105Z-motioncheck.json";
const available = { autoscan: { available: true }, ecad: { available: true }, printability: { available: true } };
const panel = (module: "autoscan" | "ecad" | "printability", more: object = {}) => { set({ project, ...shape(), rightTab: "guide" }, { doc: own() }); useFlow.setState({ module, step: 1, availability: available, ...more } as never); };
/** a run of this project with another file, compared with the one before */
const trial = (more: object = {}) => {
  const d = { ...doc(), project: { name: "pod", file: P } }, t = { ...d, source: { ...d.source, path: RUN }, inputs: [{ slot: 1, role: "a", file: "/mail/b.step", sha256: "b" }], comparison: plainComparison(old({ after: { inputs: [{ slot: 1, file: "/mail/b.step", sha256: "b" }], verdict: "PASS" } })) };
  set({ project, model: { ...shape().model, files: ["/mail/b.step"], info: { ...shape().model.info, files: [{ slot: 1, path: "/mail/b.step", sha256: "b", units: [], solids: 2 }] } }, viewerStatus: "ready", docs: [t, { ...d, source: { ...d.source, path: "/work/pod/results/earlier.json" } }], activeDocPath: RUN, activeFindingId: t.findings[0].id, rightTab: "findings", dockTab: "compare", layout: { ...blank[0].layout, dockCollapsed: false },
    stale: { [RUN]: { stale: true, reasons: [], assessment: { status: "revision", reasons: [] }, checkedAt: Date.now() } }, ...more }, { doc: own() });
};
const STARTING: Record<string, () => void> = {
  "a project with its checks": () => STATES["a project with checks"](),
  "a finding of it": () => STATES["a finding"](),
  "the list of its findings": () => { const r = result(); set({ project, ...shape(), ...r, activeFindingId: null, docReports: { [r.activeDocPath]: null } }, { doc: own() }); },
  "its page": () => STATES["the project page"](),
  "a form that is complete": () => set({ project, ...shape(), rightTab: "editor" }, { doc: own(), editor: { on: { form: 1, path: P, sha256: "0", was: null }, spec: { form: "clearance", id: "c", basis: null, parts: { parts: [{ solid: "@1:plug" }], against: [{ solid: "@1:boss" }] }, values: {}, faces: {} }, replace: null, dirty: true, preview: { problems: [], roles: {}, notes: [], anchors: [], diff: "", validation: { status: "ok" } }, error: null, busy: false, saving: false, pick: null, t: 0, playing: false, showToml: false } }),
  "a trial with its comparison": () => trial(),
  "the report of a trial is asked for": () => trial({ trialExport: true }),
  "another STEP file beside the project": () => set({ project: { ...(project as object), requirements: [{ id: "a", kind: "clearance" }] }, ...shape(), stepChoice: ["/mail/other.step"] }, { doc: own() }),
  "two results are to be compared": () => { const d = doc(), r = { ...d, source: { ...d.source, kind: "motioncheck.project_result" } }; set({ docs: [r, { ...r, source: { ...r.source, path: "/work/second.json" } }], compareDialogOpen: true }); },
  "a finished job": () => set({ project, ...shape(), dockTab: "jobs", layout: { ...blank[0].layout, dockCollapsed: false }, selectedJobId: "j", jobs: [{ id: "j", kind: "project_check", state: "done", verdict: "PASS", argv: [], log_tail: "", cwd: "/w", request: { kind: "project_check", project: P }, outputs: { result: RUN }, elapsed_s: 1 }] }, { doc: own() }),
  "suggestions that were just saved as checks": () => panel("autoscan", { step: 3, confirmed: { project: P, count: 1 } }),
  "the scan": () => panel("autoscan"),
  "the board and its enclosure": () => panel("ecad", { board: "/w/board.toml" }),
  "a print": () => panel("printability", { solid: "@1:plug" }),
  "fasteners": () => { set({ project, ...shape(), rightTab: "fasteners" }, { doc: own({ dfma: "/work/pod/pod.dfma.toml" }) }); useDfma.setState({ doc: { path: "/work/pod/pod.dfma.toml", exists: true, joints: {}, screws: {}, inventory: [], fdm: {} } as never }); },
};
const ONLY_SHOWS = { version: "0", tool_version: "0", token_ok: true, mode: "viewer_only", viewer_only: { reason: "no result channel", note: "" } } as never;
const words = (x: unknown): string => (typeof x === "string" || typeof x === "number" ? String(x) : Array.isArray(x) ? x.map(words).join("") : x && typeof x === "object" && "props" in x ? words((x.props as Props).children) : "");
const nameOf = (p: Props) => (p["aria-label"] as string) || words(p.children) || "(no name)";
const off = (p: Props) => !!p.disabled || p["aria-disabled"] === true || p["aria-disabled"] === "true";
const draw = (): Props[] => {
  seen.buttons.length = 0;
  const html = renderToStaticMarkup(<Workbench />);
  expect(html).not.toContain("application error");
  return [...seen.buttons] as Props[];
};
const press = (p: Props) => {
  seen.ran.length = 0;
  const here = { getBoundingClientRect: () => ({ left: 0, bottom: 0, width: 0, height: 0 }) };
  try {
    p.onClick?.({ preventDefault: () => undefined, stopPropagation: () => undefined, currentTarget: here, target: here, clientX: 0, clientY: 0 });
  } catch {
    // no document here; what the command table said is recorded already
  }
  return [...seen.ran];
};
beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  vi.stubGlobal("window", { innerWidth: 1440, innerHeight: 900, addEventListener: () => undefined, removeEventListener: () => undefined, confirm: () => false, open: () => null });
  vi.stubGlobal("fetch", () => new Promise(() => undefined));
  vi.stubGlobal("document", { body: null, activeElement: null, querySelector: () => null, addEventListener: () => undefined, removeEventListener: () => undefined });
});
afterEach(() => {
  put("nothing open");
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const reached = new Set<string>();
it.each(Object.keys(STATES))("every button that can be pressed does something: %s", (state) => {
  put(state);
  const n = draw().length;
  const silent: string[] = [];
  for (let i = 0; i < n; i++) {
    put(state); // each one from the same state
    const p = draw()[i];
    if (off(p) || !p.onClick) continue;
    for (const r of press(p)) {
      reached.add(r.id);
      if (!r.ok) silent.push(`${nameOf(p)} (${r.id})`);
    }
  }
  expect(silent).toEqual([]);
});
it("the walk above has pressed the buttons that stand for commands", () => {
  for (const id of ["tool-autoscan", "run-check", "finding-next", "finding-prev", "fit", "section", "measure", "reset-view", "shortcuts", "about"]) expect([...reached], id).toContain(id);
});
it("Find possible problems, pressed before the model has arrived, is not lost", () => {
  put("a project whose model is still being read");
  const b = draw().find((p) => nameOf(p) === "Find possible problems")!;
  expect(off(b)).toBe(false);
  press(b);
  expect(useStore.getState().rightTab).toBe("guide");
  expect(useFlow.getState()).toMatchObject({ module: "autoscan", autostart: true });
});
it("the scan that was asked for waits for the model, starts once, and never starts later for another file", () => {
  const reading = { ready: false, unavailable: false, loading: true, refused: true, good: false };
  expect(askedScan(reading)).toBe("wait");
  expect(askedScan({ ...reading, loading: false, refused: false, ready: true })).toBe("start");
  expect(askedScan({ ...reading, loading: false, refused: false, ready: true, good: true })).toBe("show"); // the scan of these files is there already
  expect(askedScan({ ...reading, loading: false })).toBe("drop"); // the file could not be read
  expect(askedScan({ ...reading, unavailable: true })).toBe("drop"); // the module is missing
  expect(askedScan({ ...reading, loading: false, refused: false })).toBe("wait"); // the module has not answered yet
});
it("a refusal is said in words, once", () => {
  put("a project whose model is still being read");
  expect([runCommand("section"), runCommand("section")]).toEqual([false, false]); // as from the keyboard
  expect(useStore.getState().toasts.map((t) => t.message)).toEqual(["Section: The model is still being read"]);
});
it("buttons take their reason from the command: runCommand itself is called only where the reason is shown or said", () => {
  const files = import.meta.glob("../../**/*.{ts,tsx}", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
  const callers = Object.keys(files).filter((f) => !/\.test\./.test(f) && /\brunCommand\(/.test(files[f].replace(/export function runCommand\(/, ""))).map((f) => f.split("/").pop());
  // the menus and the view's menus show the reason, the keyboard says it, useCommand hands it to the button
  expect(callers.sort()).toEqual(["MenuBar.tsx", "ViewToolbar.tsx", "keyboard.ts", "useCommand.ts"]);
});

/** the names of the buttons that lead to a job, in a state of the window; `offs` gets the reason of each button that is switched off */
function starters(state: string, health: unknown, offs = new Map<string, string>()): { starts: string[]; whats: string[] } {
  const found: string[] = [], whats: string[] = [];
  const go = () => { put(state); useStore.setState({ health } as never); };
  go();
  const n = draw().length;
  for (let i = 0; i < n; i++) {
    go();
    const p = draw()[i];
    if (off(p)) offs.set(nameOf(p), String(p["data-tip"] ?? p.title ?? ""));
    if (off(p) || !p.onClick) continue;
    const heard: string[] = [], quiet = onStart((what) => void heard.push(what));
    press(p);
    if (useFlow.getState().autostart) heard.push("autoscan, when the model is there");
    quiet();
    if (heard.length) found.push(nameOf(p)), whats.push(...heard);
  }
  return { starts: [...new Set(found)], whats };
}
const heardOf = new Set<string>();
it.each(Object.keys(STARTING))("on a server that only shows, every button that starts something is off and says why: %s", (state) => {
  const full = starters(state, { ...(ONLY_SHOWS as object), mode: "full", viewer_only: null });
  expect(full.starts.length, "this state has to show such a button, or it tests nothing").toBeGreaterThan(0);
  full.whats.forEach((w) => heardOf.add(w));
  const offs = new Map<string, string>();
  expect(starters(state, ONLY_SHOWS, offs).starts).toEqual([]);
  for (const name of full.starts) expect([name, offs.get(name)]).toEqual([name, expect.stringContaining("Viewer-only: no result channel")]);
});
it("the states above reach every kind of job that has a button", () => {
  expect([...heardOf].sort()).toEqual(["autoscan review", "autoscan, when the model is there", "compare", "dfma check", "dfma fdm", "ecad review", "ecad scene", "printability review", "project check", "report"]);
});
it("a command that starts something is marked so, and off on a server that only shows", () => {
  const go = () => { put("a finding of it"); useStore.setState({ health: { mode: "full" } } as never); };
  for (const c of COMMANDS) {
    go();
    if (c.unavailable(useStore.getState())) continue;
    const heard: string[] = [], quiet = onStart((w) => void heard.push(w));
    try { c.run(); } catch { /* no document here */ }
    if (useFlow.getState().autostart || (useStore.getState().rightTab === "guide" && useFlow.getState().module !== "autoscan")) heard.push("a module");
    quiet();
    expect([c.id, !!c.job]).toEqual([c.id, heard.length > 0]);
  }
  put("a finding of it");
  useStore.setState({ health: ONLY_SHOWS });
  for (const c of COMMANDS.filter((x) => x.job || x.id === "compare")) expect([c.id, c.unavailable(useStore.getState())]).toEqual([c.id, "Viewer-only: no result channel"]);
  for (const id of ["open", "measure", "section", "fit", "tool-suggest"]) expect([id, COMMANDS.find((c) => c.id === id)!.unavailable(useStore.getState())]).toEqual([id, null]); // looking and measuring go on
});
it("in the sources, too: whatever calls a function that starts something is such a button", () => {
  const files = import.meta.glob("../../**/*.tsx", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
  const START = /\b(exportReport|makeReport|takeOverAndRun|checkRevision|startRevision|runCompare|startJob|runDfma|saveSelection|runModule|loadScene|saveAndRun|runVerification|runProjectCheck)\(/g;
  const missed: string[] = [];
  let calls = 0;
  for (const [f, text] of Object.entries(files)) {
    if (/\.test\./.test(f)) continue;
    for (const m of text.matchAll(START)) {
      calls++;
      const before = text.slice(0, m.index), tag = before.slice(before.lastIndexOf("<", before.lastIndexOf("onClick"))), kind = /^<(\w+)/.exec(tag)?.[1] ?? "";
      const locked = ["JobButton", "JobIconButton"].includes(kind) || /viewerOnly|revise\.disabledReason/.test(tag);
      // the scan panel has one function behind its buttons, which are off as long as it is not ready (`unavailable` begins with the lock)
      if (!locked && !(/Guide\.tsx$/.test(f) && /const ready = !unavailable/.test(text) && /const unavailable =\s+viewerOnly \|\|/.test(text))) missed.push(`${f}: ${m[1]} in <${kind}>`);
    }
  }
  expect(calls).toBeGreaterThan(12);
  expect(missed).toEqual([]);
});
it("no request that starts something leaves the page of a server that only shows, whoever asks", async () => {
  const sent: string[] = [];
  vi.stubGlobal("fetch", async (url: string, o: { method: string }) => (sent.push(`${o.method} ${url}`), { ok: true, status: 200, text: async () => "{}", json: async () => ({}) }));
  const { api } = await import("../../api"), { client } = await import("../../workflow/api");
  const ask: (() => Promise<unknown>)[] = [() => api.runJob({ kind: "report", result: "/r" }), () => api.reportBundle({ project: "/p" }), () => client.start("ecad", {}), () => client.scene("/p"), () => client.bundle("m", "s", "", new AbortController().signal), () => client.bundleFile("/b", "s")];
  useStore.setState({ health: ONLY_SHOWS });
  for (const a of ask) await expect(Promise.resolve().then(a)).rejects.toThrow(/Viewer-only: no result channel/);
  await api.jobs();
  await api.units("mm", "1");
  expect(sent).toEqual(["GET /api/jobs", "POST /api/units"]);
  useStore.setState({ health: { mode: "full" } as never });
  for (const a of ask) await a();
  expect(sent.slice(2).every((x) => starts(...(x.split(" ") as [string, string])))).toBe(true);
  expect(sent.length).toBe(2 + ask.length);
});
