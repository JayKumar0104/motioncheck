/**
 * Store → viewer. Subscribes to the store outside React and pushes only what changed, so a slider never re-renders the
 * React tree to move the scene. Viewer → store goes through the event handlers wired in Viewport.tsx.
 */
import type { SectionState, Vec3, ViewerAPI } from "../contract";
import { color } from "../theme";
import { activeFinding, activeMotion, comparisonDoc, docBinding, effectiveHidden, log, posesNow, solidKeys, useStore, viewedEvent, type WorkbenchState } from "./store";
import { comparisonFiles, findingSolids, solidNamer } from "./logic";
import { answers, askedFor } from "../workflow/statement";
import { innerParts } from "../workflow/journey";

/** The file whose changed parts lie over the later one. */
const earlierFile = (s: WorkbenchState): string => comparisonFiles(comparisonDoc(s)?.comparison ?? ({ before: {}, after: {} } as never), "before").map((f) => f.split("/").pop()).join(" + ") || "the earlier file";

const AXES: Vec3[] = [
  [1, 0, 0],
  [0, 1, 0],
  [0, 0, 1],
];

/** A label on the model has room for about 30 characters; the full name is beside the finding. The end stays: it often tells two parts apart. */
export const shortName = (n: string): string => (n.length > 30 ? `${n.slice(0, 18)}…${n.slice(-10)}` : n);

export function connectViewer(v: ViewerAPI): () => void {
  const last = new Map<string, unknown[]>();
  const failed = new Set<string>();

  /** True when any dependency changed since the last call for `key` (all deps are compared by identity). */
  const changed = (key: string, deps: unknown[]): boolean => {
    const prev = last.get(key);
    if (prev && prev.length === deps.length && prev.every((d, i) => d === deps[i])) return false;
    last.set(key, deps);
    return true;
  };

  const call = (what: string, fn: () => void) => {
    try {
      fn();
    } catch (e) {
      console.error(`viewer.${what}:`, e);
      if (!failed.has(what)) {
        failed.add(what);
        log("error", `Viewer ${what} failed: ${e instanceof Error ? e.message : String(e)}`);
      }
    }
  };

  const sync = (s: WorkbenchState) => {
    if (changed("model", [s.model])) {
      for (const k of [...last.keys()]) if (k !== "model") last.delete(k);
      call("loadModel", () => {
        if (s.model) {
          v.loadModel(s.model.info, s.model.meshes);
          v.fit();
        } else v.clearModel();
      });
    }
    if (changed("projection", [s.projection])) call("setProjection", () => v.setProjection(s.projection));
    if (changed("axes", [s.axes])) call("setAxesVisible", () => v.setAxesVisible(s.axes));
    if (changed("edges", [s.edges])) call("setEdgesVisible", () => v.setEdgesVisible(s.edges));
    if (!s.model) return;

    const { keys } = solidKeys(s);
    if (changed("visibility", [s.hidden, s.scene])) {
      const hidden = effectiveHidden(s);
      const shown = keys.filter((k) => !hidden.has(k));
      call("setVisibility", () => {
        if (shown.length) v.setVisibility(shown, true);
        if (hidden.size) v.setVisibility([...hidden], false);
      });
    }
    if (changed("isolate", [s.isolated])) call("isolate", () => v.isolate(s.isolated));
    // phase 13 (A3, F2): the editor's or the list's check focus; else the active finding's parts when "ghost" is on
    const af = activeFinding(s);
    const findingFocus =
      !s.preview?.focus && af && s.ghostOthers ? findingSolids(af, activeMotion(s)).filter((k) => keys.includes(k)) : null;
    const located = !s.preview?.focus && s.ghostOthers && !s.section.enabled ? s.located : null; // a cut shows the inside itself
    const focus =
      s.preview?.focus && s.preview.focus.length
        ? s.preview.focus
        : findingFocus && findingFocus.length
          ? findingFocus
          : (located?.focus ?? null);
    // Phase 18: of a gap between parts at rest the larger one is see-through, too: the smaller is often inside or under it
    const resting = !s.preview?.focus && findingFocus && findingFocus.length > 1 && !activeMotion(s) && !s.section.enabled;
    // the two parts of the event in view are solid; what else moves with them is there, but quiet, and everything else is a ghost
    const pair = !s.preview && findingFocus?.length && activeMotion(s) ? (viewedEvent(s)?.pair.filter((k) => keys.includes(k)) ?? []) : [];
    const quiet = pair.length === 2 && !s.section.enabled ? new Set(findingFocus!.filter((k) => !pair.includes(k))) : null;
    const primary = resting ? innerParts(findingFocus, s.model.info) : (s.preview?.primary ?? located?.primary ?? null);
    const excluded = s.preview?.excluded ?? null;
    if (changed("opacity", [s.opacity, focus?.join("|") ?? null, excluded, primary?.join("|") ?? null, quiet ? [...quiet].join("|") : null])) {
      call("setOpacity", () => {
        // phase 13 (A3): a focused check keeps its own solids opaque and ghosts the rest (display only)
        const inFocus = focus ? new Set(focus) : null;
        const excl = excluded ? new Set(excluded) : null;
        const prim = primary && primary.length ? new Set(primary) : null;
        const groups = new Map<number, string[]>();
        for (const k of keys) {
          let o = s.opacity[k] ?? 1;
          if (inFocus) {
            if (!inFocus.has(k)) o = Math.min(o, excl?.has(k) ? 0.05 : 0.12);
            else if (quiet?.has(k)) o = Math.min(o, 0.34);
            else if (prim && !prim.has(k)) o = 0.34;   // counterpart: an outline to see through, so that the first part keeps its colour behind it
            else o = Math.max(o, 0.92);
          }
          groups.set(o, [...(groups.get(o) ?? []), k]);
        }
        for (const [o, ks] of groups) v.setOpacity(ks, o);
      });
    }
    if (changed("measuring", [s.measureMode])) call("setMeasuring", () => v.setMeasuring?.(s.measureMode));
    if (changed("selection", [s.selection])) call("setSelection", () => v.setSelection(s.selection));
    const pv = s.preview;      // phase 12: the editor's display-only preview overrides poses, axis and adds highlights
    if (changed("highlight", [s.highlights, pv?.highlights]))
      call("highlight", () => v.highlight(pv ? [...s.highlights, ...pv.highlights] : s.highlights));
    const motion = activeMotion(s);
    if (changed("pose", [motion, motion ? s.motionValue : null, s.scene, pv?.poses]))
      call("setPose", () => v.setPose(pv ? { ...posesNow(s), ...pv.poses } : posesNow(s)));
    if (changed("motionAxis", [motion, pv?.motion])) call("showMotionAxis", () => v.showMotionAxis(pv?.motion ?? motion));
    // the gap of the finding stands on the model as a dimension with what is needed; the marker of the same place would only repeat it
    const own = s.measurement && s.poseMeasure?.measurement === s.measurement ? s.poseMeasure.pair : null;
    const dim = pv ? (pv.gap?.measurement ?? null) : s.measurement;
    const needs = pv ? (pv.gap?.needs ?? null) : own && af && answers(af) ? askedFor(af, motion, own, viewedEvent(s), s.motionValue) : null;
    if (changed("markers", [own ? null : s.markers])) call("showMarkers", () => v.showMarkers(own ? [] : s.markers));
    const scan = !pv && !af ? (s.located?.gap ?? null) : null;
    const kind = pv ? "preview" : scan ? "scan" : null;
    if (changed("measurement", [scan ?? dim, needs, kind])) call("showMeasurement", () => v.showMeasurement(scan ?? dim, needs, kind));
    // the two parts of a suggestion have their names, too
    const suggested = !pv && !af && s.located?.focus.length === 2 ? s.located.focus : null;
    const named = suggested ? suggested : pv?.gap ? [pv.gap.measurement.a.solid, pv.gap.measurement.b.solid] : !af || !docBinding(s).ok || s.preview ? [] : (viewedEvent(s)?.pair ?? own ?? []).filter((k) => keys.includes(k));
    const roleOf = (key: string, i: number) => (pv ? undefined : s.highlights.find((h) => h.solid === key && h.face_index === undefined)?.role) ?? (i ? "obstacle" : "moving");
    if (changed("names", [named.map((k, i) => k + roleOf(k, i)).join("|")])) {
      const nameOf = solidNamer(s.model.info.solids);
      call("setNames", () => v.setNames?.(named.map((key, i) => ({ key, text: shortName(nameOf(key)), color: { moving: color.moving, base: color.base }[roleOf(key, i) as string] ?? color.obstacle }))));
    }
    if (changed("ghosts", [pv?.ghosts ?? null])) call("setGhosts", () => v.setGhosts?.(pv?.ghosts ?? null));
    if (changed("overlay", [s.overlay]))
      call("setOverlay", () =>
        v.setOverlay(s.overlay && s.overlay.length ? s.overlay : null, {
          color: color.overlay,
          opacity: 0.35,
          label: `${earlierFile(s)}, before`,
        }),
      );
    if (changed("section", [s.section])) {
      const sec: SectionState = {
        enabled: s.section.enabled,
        normal: AXES[s.section.axis],
        offset_mm: s.section.offset_mm,
        flip: s.section.flip,
        cap: true,
      };
      call("setSection", () => v.setSection(sec));
    }
  };

  sync(useStore.getState());
  return useStore.subscribe(sync);
}
