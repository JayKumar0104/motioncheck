/**
 * Viewer harness (dev only; not part of the app bundle). Run `npx vite` in workbench/web and open
 * http://localhost:5173/src/viewer/dev/harness.html (optional query: ?n=150&s=7&m=3 for the synthetic scene, or
 * ?step=/abs/path.step to load real geometry through the Workbench server, proxied by vite to 127.0.0.1:8765).
 * Exposes window.__viewer, window.__stats(), window.__bench() for automated checks.
 */
import type { EntityRef, Highlight, Marker, Measurement, Motion, PickEvent, SectionState, Selection, ViewerAPI } from "../../contract";
import { decodeMesh } from "../../contract";
import { api } from "../../api";
import { rotation } from "../../poses";
import { createViewer, viewerStats } from "../index";
import { synthScene, boxSolid, type SynthScene } from "./synth";

const q = new URLSearchParams(location.search);
const N = Number(q.get("n") ?? 150);
const S = Number(q.get("s") ?? 7);
const M = Number(q.get("m") ?? 3);

const bar = document.getElementById("bar") as HTMLDivElement;
const view = document.getElementById("view") as HTMLDivElement;
const status = document.getElementById("status") as HTMLDivElement;

let viewer: ViewerAPI = createViewer();
viewer.mount(view);
const STEP = q.get("step");
let modelId = "";
async function loadScene(): Promise<SynthScene> {
  if (!STEP) return synthScene(N, { s: S, m: M });
  const tA = performance.now();
  const info = await api.loadModel([STEP]);
  const tB = performance.now();
  const bundle = await api.mesh(info.model_id);
  const tC = performance.now();
  const meshes = bundle.solids.map(decodeMesh);
  console.log(`[harness] server: load ${(tB - tA).toFixed(0)} ms, mesh fetch ${(tC - tB).toFixed(0)} ms, decode ${(performance.now() - tC).toFixed(0)} ms`);
  modelId = info.model_id;
  const b = info.bbox_mm;
  return { info, meshes, lid: [], hinge: { point: [b[0], b[4], b[5]], axis: [1, 0, 0] } };
}
const t0 = performance.now();
const scene = await loadScene();
const tGen = performance.now() - t0;
viewer.loadModel(scene.info, scene.meshes);
const tLoad = performance.now() - t0 - tGen;
const tris = scene.meshes.reduce((a, m) => a + m.indices.length / 3, 0);
const faces = scene.meshes.reduce((a, m) => a + m.faces.length, 0);
const segs = scene.meshes.reduce((a, m) => a + m.edges.length / 6, 0);
console.log(`[harness] ${scene.meshes.length} solids, ${faces} faces, ${tris} triangles, ${segs} edge segments; gen ${tGen.toFixed(0)} ms, loadModel ${tLoad.toFixed(0)} ms`);

// ------------------------------------------------------------------------------------- state mirrored by the "UI"
let sel: Selection = { solids: [], faces: [] };
let highlights: Highlight[] = [];
let markers: Marker[] = [];
let section: SectionState = { enabled: false, normal: [0, 1, 0], offset_mm: 200, flip: false, cap: true };
let ortho = false;
let edges = true;
let axes = false;
let measuring = false;
let measurePts: [number, number, number][] = [];
let measureRefs: EntityRef[] = [];
let lastHover = "";
let mmpp = 0;
let playing = 0;

function wire(v: ViewerAPI): void {
  v.on("pick", (e: PickEvent) => {
    if (measuring && e.point_mm) {
      measurePts.push(e.point_mm);
      markers = [...markers, { id: `m${markers.length}`, xyz_mm: e.point_mm, kind: "measure", label: measurePts.length === 1 ? "A" : "B" }];
      v.showMarkers(markers);
      if (e.solid) measureRefs.push(e.alt && e.face_index ? { solid: e.solid, face_index: e.face_index } : { solid: e.solid });
      if (measurePts.length === 2 && modelId && measureRefs.length === 2) {
        const [ra, rb] = measureRefs;
        measurePts = [];
        measureRefs = [];
        api.measure(modelId, ra, rb).then((m) => {
          console.log(`[harness] exact distance ${m.distance_mm} mm (${m.method})`);
          v.showMeasurement(m);
        }, (err) => console.error("[harness] measure failed", err));
        return;
      }
      if (measurePts.length === 2) {
        measureRefs = [];
        const [a, b] = measurePts;
        const m: Measurement = {
          distance_mm: Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]),
          point_a_mm: a,
          point_b_mm: b,
          a: { solid: "?" },
          b: { solid: "?" },
          posed: false,
          exact: true,
          method: "harness (display points)",
          note: "",
        };
        v.showMeasurement(m);
        measurePts = [];
      }
      return;
    }
    if (e.button !== 0) return;
    if (!e.solid) {
      sel = { solids: [], faces: [] };
    } else if (e.alt && e.face_index) {
      const f = { solid: e.solid, face_index: e.face_index };
      sel = e.ctrl || e.meta ? { solids: sel.solids, faces: [...sel.faces, f] } : { solids: [], faces: [f] };
    } else {
      sel = e.ctrl || e.meta ? { solids: [...new Set([...sel.solids, e.solid])], faces: sel.faces } : { solids: [e.solid], faces: [] };
    }
    v.setSelection(sel);
  });
  v.on("dblpick", (e) => {
    if (e.solid) v.fit([e.solid]);
    else v.fit();
  });
  v.on("hover", (e) => {
    lastHover = e.solid ? `${e.solid.split("/").pop()} f${e.face_index ?? "-"} @ ${e.point_mm?.map((c) => c.toFixed(2)).join(", ")}` : "-";
  });
  v.on("camera", (e) => {
    mmpp = e.mm_per_px;
  });
}
wire(viewer);

// ------------------------------------------------------------------------------------- toolbar
function btn(label: string, fn: (b: HTMLButtonElement) => void, title = ""): HTMLButtonElement {
  const b = document.createElement("button");
  b.textContent = label;
  b.title = title;
  b.onclick = () => fn(b);
  bar.appendChild(b);
  return b;
}
function sep(): void {
  const d = document.createElement("div");
  d.className = "sep";
  bar.appendChild(d);
}

for (const v of ["iso", "front", "back", "left", "right", "top", "bottom"] as const) btn(v, () => viewer.viewStandard(v));
btn("fit", () => viewer.fit());
btn("fit sel", () => viewer.fit(sel.solids.length ? sel.solids : undefined));
btn("ortho", (b) => {
  ortho = !ortho;
  viewer.setProjection(ortho ? "orthographic" : "perspective");
  b.classList.toggle("on", ortho);
});
sep();
btn("edges", (b) => {
  edges = !edges;
  viewer.setEdgesVisible(edges);
  b.classList.toggle("on", !edges);
});
btn("axes", (b) => {
  axes = !axes;
  viewer.setAxesVisible(axes);
  b.classList.toggle("on", axes);
});
sep();
btn("hide sel", () => viewer.setVisibility(sel.solids, false));
btn("isolate sel", () => viewer.isolate(sel.solids));
btn("un-isolate", () => viewer.isolate(null));
btn("show all", () => viewer.showAll());
btn("transp sel", () => viewer.setOpacity(sel.solids, 0.3));
btn("opaque all", () => viewer.setOpacity(scene.meshes.map((m) => m.key), 1));
sep();
const secBtn = btn("section", (b) => {
  section = { ...section, enabled: !section.enabled };
  viewer.setSection(section);
  b.classList.toggle("on", section.enabled);
});
void secBtn;
const range = document.createElement("input");
range.type = "range";
range.min = String(scene.info.bbox_mm[1]);
range.max = String(scene.info.bbox_mm[4]);
range.step = "0.5";
range.value = String(section.offset_mm);
range.oninput = () => {
  section = { ...section, offset_mm: Number(range.value) };
  viewer.setSection(section);
};
bar.appendChild(range);
btn("flip", () => {
  section = { ...section, flip: !section.flip };
  viewer.setSection(section);
});
btn("cap", (b) => {
  section = { ...section, cap: !section.cap };
  viewer.setSection(section);
  b.classList.toggle("on", !section.cap);
});
btn("nX", () => {
  section = { ...section, normal: [1, 0, 0], offset_mm: (scene.info.bbox_mm[0] + scene.info.bbox_mm[3]) / 2 };
  viewer.setSection(section);
});
btn("nZ", () => {
  section = { ...section, normal: [0, 0, 1], offset_mm: 30 };
  viewer.setSection(section);
});
sep();
btn("highlight", () => {
  const k = scene.meshes.map((m) => m.key);
  highlights = [
    { solid: k[1], role: "moving" },
    { solid: k[2], role: "base" },
    { solid: k[3], role: "obstacle" },
    { solid: k[4], role: "changed" },
    { solid: k[5], face_index: 3, role: "fail" },
    { solid: k[5], face_index: 4, role: "limiting" },
    { solid: k[1], face_index: 100, role: "fail" },
    { solid: k[3], face_index: 50, role: "limiting" },
  ];
  viewer.highlight(highlights);
});
btn("clear hl", () => {
  highlights = [];
  viewer.highlight([]);
});
btn("lid play", (b) => {
  if (playing) {
    cancelAnimationFrame(playing);
    playing = 0;
    b.classList.remove("on");
    return;
  }
  b.classList.add("on");
  const start = performance.now();
  const frames: number[] = [];
  let last = start;
  const step = (now: number) => {
    frames.push(now - last);
    last = now;
    const deg = 55 * (0.5 - 0.5 * Math.cos(((now - start) / 2000) * Math.PI * 2));
    const m = rotation(scene.hinge.point, scene.hinge.axis, deg);
    viewer.setPose(Object.fromEntries(scene.lid.map((k) => [k, m])));
    playing = requestAnimationFrame(step);
    if (frames.length % 120 === 0) {
      const recent = frames.slice(-120);
      console.log(`[harness] playback: mean frame interval ${(recent.reduce((a, b) => a + b, 0) / recent.length).toFixed(2)} ms`);
    }
  };
  playing = requestAnimationFrame(step);
});
btn("CAD pose", () => viewer.setPose({}));
const rotMotion: Motion = {
  id: "m1",
  finding_id: "f1",
  kind: "rotation",
  moving: scene.lid,
  rotation: { axis_point_mm: scene.hinge.point, axis_direction: scene.hinge.axis, from_deg: 0, to_deg: 55 },
  param: { name: "theta", unit: "deg", min: 0, max: 55, convention: "" },
  tracks: { certified: [], sampled: [] },
  witness_poses: [],
};
const linMotion: Motion = {
  id: "m2",
  finding_id: "f2",
  kind: "translation",
  moving: [scene.meshes[Math.min(6, scene.meshes.length - 1)].key],
  translation: { direction: [0, 0, 1], from_mm: 0, to_mm: 80 },
  param: { name: "s", unit: "mm", min: 0, max: 80, convention: "" },
  tracks: { certified: [], sampled: [] },
  witness_poses: [],
};
btn("axis rot", () => viewer.showMotionAxis(rotMotion));
btn("axis lin", () => viewer.showMotionAxis(linMotion));
btn("axis off", () => viewer.showMotionAxis(null));
sep();
btn("measure", (b) => {
  measuring = !measuring;
  measurePts = [];
  measureRefs = [];
  b.classList.toggle("on", measuring);
});
btn("markers", () => {
  const bb = scene.info.bbox_mm;
  markers = [
    { id: "a", xyz_mm: [bb[0] + 40, bb[1] + 40, 40], kind: "failure", label: "first failure 17.205734°" },
    { id: "b", xyz_mm: [bb[3] - 60, bb[1] + 80, 30], kind: "limiting", label: "limiting pair" },
    { id: "c", xyz_mm: [(bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, 60], kind: "where" },
    { id: "d", xyz_mm: [bb[0] + 100, bb[4] - 100, 20], kind: "probe", label: "probe" },
  ];
  viewer.showMarkers(markers);
});
btn("clear ann", () => {
  markers = [];
  viewer.showMarkers([]);
  viewer.showMeasurement(null);
});
btn("ghost", (b) => {
  const on = !b.classList.contains("on");
  b.classList.toggle("on", on);
  if (!on) return viewer.setOverlay(null);
  viewer.setOverlay([boxSolid("@1:/ghost", [30, 30, 0], [80, 75, 70], 3, 1), boxSolid("@1:/ghost2", [120, 20, 0], [150, 50, 30], 2, 1)], { label: "before" });
});
sep();
btn("screenshot", () => {
  const url = viewer.screenshot();
  const w = window.open();
  if (w) w.document.write(`<img src="${url}" style="max-width:100%">`);
  console.log(`[harness] screenshot ${url.length} chars`);
});
btn("remount", () => {
  viewer.dispose();
  viewer.mount(view);
});
btn("new viewer", () => {
  viewer.dispose();
  viewer = createViewer();
  viewer.mount(view);
  wire(viewer);
  viewer.loadModel(scene.info, scene.meshes);
  (window as unknown as { __viewer: ViewerAPI }).__viewer = viewer;
});

// ------------------------------------------------------------------------------------- status + bench
function tick(): void {
  const s = viewerStats(viewer);
  status.textContent = [
    `${scene.meshes.length} solids / ${faces} faces / ${(tris / 1000).toFixed(0)}k tris / ${(segs / 1000).toFixed(0)}k edge segs`,
    `load ${tLoad.toFixed(0)} ms`,
    s ? `frame ${s.lastFrameMs.toFixed(2)} ms (cpu)` : "",
    s ? `pick ${s.lastPickMs.toFixed(2)} ms` : "",
    s ? `calls ${s.drawCalls}` : "",
    s ? `frames ${s.frames}` : "",
    `${mmpp.toFixed(4)} mm/px`,
    `hover ${lastHover}`,
  ].join("   ");
  setTimeout(tick, 250);
}
tick();

/** Orbit for `n` frames via synthetic pointer drags and pick at random points; returns timings. */
async function bench(n = 120): Promise<Record<string, number>> {
  const s = viewerStats(viewer);
  const canvas = view.querySelector("canvas") as HTMLCanvasElement;
  const r = canvas.getBoundingClientRect();
  const cx = r.left + r.width / 2;
  const cy = r.top + r.height / 2;
  const ev = (type: string, x: number, y: number, buttons = 1) =>
    canvas.dispatchEvent(new PointerEvent(type, { clientX: x, clientY: y, button: 0, buttons, pointerId: 1, bubbles: true }));
  ev("pointerdown", cx, cy);
  const intervals: number[] = [];
  const cpu: number[] = [];
  let last = performance.now();
  for (let i = 0; i < n; i++) {
    ev("pointermove", cx + 10 + i * 3, cy + Math.sin(i / 10) * 20);
    await new Promise((res) => requestAnimationFrame(() => res(null)));
    const now = performance.now();
    intervals.push(now - last);
    last = now;
    if (s) cpu.push(s.lastFrameMs);
  }
  ev("pointerup", cx + 10 + n * 3, cy, 0);
  // picks
  const picks: number[] = [];
  for (let i = 0; i < 200; i++) {
    const x = r.left + Math.random() * r.width;
    const y = r.top + Math.random() * r.height;
    ev("pointerdown", x, y);
    const t = performance.now();
    ev("pointerup", x, y, 0);
    picks.push(performance.now() - t);
  }
  const mean = (a: number[]) => a.reduce((x, y) => x + y, 0) / Math.max(a.length, 1);
  const p95 = (a: number[]) => [...a].sort((x, y) => x - y)[Math.floor(a.length * 0.95)] ?? 0;
  const out = {
    frameIntervalMeanMs: mean(intervals.slice(5)),
    frameIntervalP95Ms: p95(intervals.slice(5)),
    renderCpuMeanMs: mean(cpu.slice(5)),
    pickMeanMs: mean(picks),
    pickP95Ms: p95(picks),
    drawCalls: s?.drawCalls ?? 0,
    loadModelMs: tLoad,
  };
  console.log("[harness] bench", JSON.stringify(out));
  return out;
}

/** Load another STEP through the server the way the app does: loadModel() then fit() in the same tick. */
async function loadStep(path: string): Promise<string[]> {
  const info = await api.loadModel([path]);
  const meshes = (await api.mesh(info.model_id)).solids.map(decodeMesh);
  viewer.loadModel(info, meshes);
  viewer.fit();
  return meshes.map((m) => m.key);
}

Object.assign(window as object, {
  __loadStep: loadStep,
  __viewer: viewer,
  __stats: () => viewerStats(viewer),
  __bench: bench,
  __scene: scene,
});
