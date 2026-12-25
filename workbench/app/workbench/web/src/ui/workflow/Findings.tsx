import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowLeft, ChevronLeft, ChevronRight, Crosshair, Scissors } from "lucide-react";
import {
  clearFindingState,
  fitKeys,
  focusPoint,
  setSection,
  setSelection,
  useStore,
  viewStandard,
  viewStandardAt,
} from "../../store";
import { display, faceSelection, groupsFor, keyboard, point, type Issue, type Group, priorityLabel, outcomeText, outcomeReasons, shiftText } from "../../workflow/logic";
import { cutThrough, facesExtent, innerParts } from "../../workflow/journey";
import type { Measurement } from "../../contract";
import { useModelNames } from "../lib/names";
import { priorityWord, scanWords } from "../../workflow/logic";
import { AXIS_NAMES, detailLines, fmtBoardXY, fmtEvidence, fmtTogether, sectionAxis, type Axis, homeText } from "../../workflow/product";

/** Phase 15: the camera looks along the section normal at the cut (X: from the right, Y: from the back, Z: from the
 * top), so the cut face is seen square on. */
export const VIEW_FOR_AXIS = ["right", "back", "top"] as const;
export function autoAxis(
  solids: string[],
  points: unknown[],
  info: { solids: { key: string; bbox_mm?: number[] }[] } | null | undefined,
): Axis {
  const boxes = solids.map((k) => info?.solids.find((s) => s.key === k)?.bbox_mm).filter((b): b is number[] => !!b);
  return sectionAxis(points.filter(point), boxes);
}
/** X / Y / Z choice of the section normal: the automatic axis is marked; the user may choose another. */
export function AxisChoice({ value, auto, set }: { value: Axis; auto: Axis; set: (a: Axis | null) => void }) {
  return (
    <span className="wf-axis" role="group" aria-label="Section normal">
      <small>Cut across</small>
      {AXIS_NAMES.map((n, i) => (
        <button
          key={n}
          aria-pressed={value === i}
          data-tip={i === auto ? "Chosen from the located parts" : "Cut across " + n}
          onClick={() => set(i === auto ? null : (i as Axis))}
        >
          {n}
          {i === auto ? " · auto" : ""}
        </button>
      ))}
    </span>
  );
}

function Pages({ page, total, set }: { page: number; total: number; set: (p: number) => void }) {
  if (total <= 1) return null;
  return (
    <div className="wf-row">
      <button aria-label="Previous page" disabled={!page} onClick={() => set(page - 1)}>
        <ChevronLeft />
      </button>
      <span>
        Page {page + 1} / {total}
      </span>
      <button aria-label="Next page" disabled={page + 1 >= total} onClick={() => set(page + 1)}>
        <ChevronRight />
      </button>
    </div>
  );
}
function Bucket({ group, open }: { group: ReturnType<typeof groupsFor>[number]; open: (f: Issue) => void }) {
  const [page, set] = useState(0);
  const [expanded, toggle] = useState(false);
  // Phase 18: a group of one is the item itself, not one more thing to unfold
  if (group.items.length === 1) {
    const f = group.items[0];
    return (
      <button className="wf-issue wf-issue--one" onClick={() => open(f)}>
        <span>
          {scanWords(f.title || group.title)}
          {outcomeText(f.module_outcome) && <small>module-specific {outcomeText(f.module_outcome)}</small>}
        </span>
        <ChevronRight aria-hidden />
      </button>
    );
  }
  return (
    <details open={expanded} onToggle={(e) => toggle(e.currentTarget.open)}>
      <summary>
        {scanWords(group.title)} <b>{group.items.length}</b>
      </summary>
      {expanded && (
        <>
          {group.items.slice(page * 10, page * 10 + 10).map((f) => (
            <button key={f.id} className="wf-issue" onClick={() => open(f)}>
              <small>
                {f.id} {outcomeText(f.module_outcome) && " · module-specific " + outcomeText(f.module_outcome)}
              </small>
              {scanWords(f.title || f.what_happened)}
            </button>
          ))}
          <Pages page={page} set={set} total={Math.ceil(group.items.length / 10)} />
        </>
      )}
    </details>
  );
}
/** The distance that a suggestion states between its two parts. */
const itemDistance = (f: Issue): number | null => {
  const v = (f.measured ?? []).find((m) => /distance/.test(m.name) && typeof m.value === "number" && m.unit === "mm")?.value;
  return typeof v === "number" ? v : null;
};
/** The gap of a suggestion between two parts, as the scan measured it, when it gives both points of that very value. */
export function itemGap(f: Issue, solids: string[]): Measurement | null {
  const pts = (f.where as { points_mm?: unknown[] } | undefined)?.points_mm;
  const d = itemDistance(f);
  if (solids.length !== 2 || !Array.isArray(pts) || pts.length !== 2 || !pts.every(point) || d === null) return null;
  const [a, b] = pts as [number, number, number][];
  if (Math.abs(Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) - d) > 1e-3) return null;
  return { a: { solid: solids[0] }, b: { solid: solids[1] }, point_a_mm: a, point_b_mm: b, distance_mm: d } as Measurement;
}
export function Findings({
  items,
  groups = [],
  blocked,
  checker,
  events,
  rerun,
  next,
  propose,
  known,
  scan = false,
  partial = false,
}: {
  items: Issue[];
  groups?: Group[];
  blocked?: string;
  checker?: (f: Issue) => void;
  events?: (f: Issue) => ReactNode;
  rerun: ReactNode;
  next?: ReactNode;
  /** Phase 18: for an item with a proposed requirement, the way to it */
  propose?: (f: Issue) => (() => void) | null;
  /** what the project asks for between these parts already, in the server's words; weaker: the suggestion asks for less */
  known?: (f: Issue) => { say: string[]; weaker: boolean };
  /** suggestions of the scan: their gap is drawn as a suggestion */
  scan?: boolean;
  partial?: boolean;
}) {
  const [filter, search] = useState(""),
    [page, set] = useState(0),
    [id, pick] = useState(""),
    [axisChoice, chooseAxis] = useState<Axis | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const overlay = useRef<ReturnType<typeof useStore.getState>["highlights"] | null>(null);
  useEffect(
    () => () => {
      const state = useStore.getState();
      if (overlay.current && state.highlights === overlay.current) {
        useStore.setState({ markers: [], highlights: [], located: null });
        if (state.section.enabled) {
          setSection({ enabled: false });
          viewStandard("iso"); // Phase 18: without the cut the camera would stand inside the parts
        }
      }
      overlay.current = null;
    },
    [blocked],
  );
  const trigger = useRef<HTMLElement | null>(null);
  const model = useStore((s) => s.model);
  const preview = useStore((s) => s.preview);
  const section = useStore((s) => s.section.enabled);
  const selected = items.find((f) => f.id === id);
  const buckets = groupsFor(items, groups, filter);
  function reason(f: Issue) {
    if (blocked) return blocked;
    if (!model || preview) return "Load matching CAD and close any editing preview to locate.";
    const mapped = faceSelection(f.where ?? {}, model.meshes);
    if (!mapped)
      return (f.where?.solids ?? []).some((k) => !model.meshes.some((m) => m.key === k))
        ? "These parts are not in the open model (another file, revision or instance). Overlay withheld."
        : "Ambiguous solid or face. Overlay withheld.";
    if (!mapped.solids.length && !point(f.where?.point_mm)) return "No CAD location supplied.";
  }
  /** The cut for an item: its normal (the automatic one, or the user's choice) and the plane's place (Phase 18: through both parts). */
  function cutFor(f: Issue, chosen: Axis | null = null): { axis: Axis; offset: number } {
    const located = faceSelection(f.where ?? {}, model?.meshes ?? []);
    const solids = located?.solids ?? f.where?.solids ?? [];
    const prefer = autoAxis(
      solids,
      [f.where?.point_mm, ...(((f.where as { points_mm?: unknown[] } | undefined)?.points_mm) ?? [])],
      model?.info,
    );
    const xyz = f.where?.point_mm;
    if (!point(xyz)) return { axis: chosen ?? prefer, offset: 0 };
    const parts = solids.flatMap((key) => {
      const faces = located?.faces.filter((x) => x.solid === key).map((x) => x.face_index) ?? [];
      const e = facesExtent(model?.meshes.find((m) => m.key === key), faces) ?? model?.info.solids.find((s) => s.key === key)?.bbox_mm;
      return e ? [e] : [];
    });
    return cutThrough(xyz, prefer, parts, chosen);
  }
  const axisFor = (f: Issue) => cutFor(f).axis;
  function locate(f: Issue, cut = false, axis: Axis | null = null) {
    if (reason(f) || !model) return;
    const selection = faceSelection(f.where ?? {}, model.meshes)!;
    const xyz = f.where?.point_mm;
    if (checker) checker(f);
    else {
      clearFindingState();
      useStore.setState({
        markers: point(xyz) && !shiftText(f.where, nameOf) ? [{ id: "review", xyz_mm: xyz, kind: "where" }] : [],
        // two parts of a suggestion are told apart like those of a finding: the first blue, the other brown
        highlights: [
          ...(scan && selection.solids.length === 2
            ? selection.solids.map((solid, i) => ({ solid, role: i ? ("obstacle" as const) : ("moving" as const) }))
            : selection.faces.map((face) => ({ ...face, role: "limiting" as const }))),
        ],
        overlay: null,
        measurement: null,
        located: selection.solids.length ? { focus: selection.solids, primary: innerParts(selection.solids, model.info), gap: scan && !shiftText(f.where, nameOf) ? itemGap(f, selection.solids) : null } : null,
      });
      overlay.current = useStore.getState().highlights;
    }
    useStore.setState({ hidden: {}, isolated: null });
    if (!(scan && selection.solids.length === 2)) setSelection(selection, false);
    setSection({ enabled: false });
    if (point(xyz) && cut) {
      const { axis: a, offset } = cutFor(f, axis); // Phase 15: from the located parts (or the user's choice), never always Y
      setSection({ enabled: true, axis: a, offset_mm: offset, flip: false });
      viewStandardAt(VIEW_FOR_AXIS[a], xyz, scan && selection.solids.length === 2 ? itemDistance(f) : null);
    } else if (point(xyz) && !selection.solids.length) focusPoint(xyz);
    else fitKeys(selection.solids); // visual review F5: frame the implicated parts, not a share of the whole model
  }
  function back() {
    pick("");
    chooseAxis(null);
    requestAnimationFrame(() => trigger.current?.focus());
  }
  useEffect(() => {
    if (!selected) return;
    const article = ref.current?.querySelector("article");
    article?.scrollIntoView({ block: "start" }); // Phase 18: the item, not the coverage above it
    article?.querySelector("button")?.focus({ preventScroll: true });
  }, [id, selected?.id]);
  const f = selected,
    w = f?.where;
  const nameOf = useModelNames();
  // solid keys ("@1:lid") read as the names of the tree
  const plain = (t: string) => scanWords(t).replace(/@\d+:[\w./-]+/g, (k) => (model?.info.solids.some((x) => x.key === k) ? nameOf(k) : k));
  const lines = f ? detailLines(f.title, f.what_happened, outcomeReasons(f.module_outcome)) : null;
  const ev = f ? fmtEvidence(f.measured ?? [], f.threshold) : null;
  const auto = f ? axisFor(f) : 2;
  const axis = axisChoice ?? auto;
  const own = (f && known?.(f)) || { say: [], weaker: false };
  return (
    <div
      className="wf-stack"
      ref={ref}
      onKeyDown={(e) => {
        const action = keyboard(e.key, !!f, filter);
        if (!action || action === "close") return;
        e.preventDefault();
        e.stopPropagation();
        if (action === "back") back();
        else {
          search("");
          set(0);
        }
      }}
    >
      <h3>
        {partial ? "PARTIAL · " : ""}
        {items.length} recorded {items.length === 1 ? "item" : "items"}
      </h3>
      <div hidden={!!f}>
        {!!items.length ? (
          <div className="wf-stack">
            <input
              type="search"
              aria-label="Filter findings"
              placeholder="Filter by part, check or ID"
              value={filter}
              onChange={(e) => {
                search(e.target.value);
                set(0);
              }}
            />
            {!buckets.length && <p>No filter matches. Clear the search to see all groups.</p>}
            <div className="wf-list">
              {buckets.slice(page * 8, page * 8 + 8).map((g, i, shown) => (
                <Fragment key={JSON.stringify([filter, g.title, g.priority, g.items[0].id])}>
                {g.priority && g.priority !== shown[i - 1]?.priority && <h4 className="wf-prio">{priorityWord(g.priority) || g.priority}</h4>}
                <Bucket
                  group={g}
                  open={(item) => {
                    trigger.current = document.activeElement as HTMLElement;
                    pick(item.id);
                    chooseAxis(null);
                    locate(item);
                  }}
                />
                </Fragment>
              ))}
            </div>
            <Pages page={page} set={set} total={Math.ceil(buckets.length / 8)} />
          </div>
        ) : (
          <p>Nothing listed for this scope. Unexamined areas remain unknown.</p>
        )}
      </div>
      {f && (
        <article className="wf-stack">
          <button onClick={back}>
            <ArrowLeft /> All suggestions
          </button>
          <h2>{plain(f.title)}</h2>
          {priorityWord(priorityLabel(f.priority)) && <small>{priorityWord(priorityLabel(f.priority))}</small>}
          {outcomeText(f.module_outcome) && <strong>Module-specific · {outcomeText(f.module_outcome)}</strong>}
          {lines!.reasons.map((x, i) => (
            <p key={i} className="wf-muted">
              {plain(x)}
            </p>
          ))}
          {lines!.what && <p>{plain(lines!.what)}</p>}
          <div>
            <b>{[...([] as unknown[]).concat(w?.refdes ?? []), ...(w?.solids ?? []).map(nameOf)].filter(Boolean).join(" and ") || "No part identified"}</b>
          </div>
          {reason(f) ? (
            <p className="wf-warn">{reason(f)}</p>
          ) : (
            <div className="wf-row">
              <button onClick={() => locate(f)}>
                <Crosshair /> Locate
              </button>
              <button disabled={!point(w?.point_mm)} onClick={() => locate(f, true, axis)}>
                <Scissors /> Section here · {AXIS_NAMES[axis]}
              </button>
              {section && <button onClick={() => locate(f)}>Clear cut</button>}
            </div>
          )}
          {!reason(f) && point(w?.point_mm) && (
            <AxisChoice
              value={axis}
              auto={auto}
              set={(a) => {
                chooseAxis(a);
                if (section) locate(f, true, a ?? auto);
              }}
            />
          )}
          {shiftText(w, nameOf) && <p className="wf-muted" data-testid="at-a-shift">{shiftText(w, nameOf)}</p>}
          {own.say.map((t) => <p key={t} className={own.weaker ? "wf-warn" : "wf-muted"} data-testid="known-check">{t}</p>)}
          {propose?.(f) && (
            <button className={own.weaker ? "" : "wf-primary"} onClick={propose(f)!}>
              Confirm as a requirement…
            </button>
          )}
          <h3>Change or measure</h3>
          {own.weaker && <p className="wf-muted">This advice of the scan is for the value that it assumes, not for your check:</p>}
          <div>{plain(f.action || "Measure the indicated feature against its design requirement.")}</div>
          {events?.(f)}
          <details className="mc-looked">
            <summary>Technical evidence</summary>
            <small>
              {f.id} · {f.check}
            </small>
          {!!w?.faces?.length && (
            <code>
              Faces{" "}
              {w.faces
                .map((face) => (typeof face === "number" ? face : face.solid + " #" + face.face_index))
                .join(", ")}
            </code>
          )}
          {fmtBoardXY(w?.board_xy_mm) && <code>Board (board frame) · {fmtBoardXY(w?.board_xy_mm)}</code>}
          {point(w?.point_mm) && <code>Model XYZ · {fmtTogether([...w.point_mm]).join(", ")} mm</code>}
          <p>{[f.evidence_class, f.confidence].filter(Boolean).join(" · ")}</p>
          {ev!.measured.length ? (
            ev!.measured.map((m, i) => (
              <div className="wf-pair" key={i}>
                {m.name}
                <code>{m.text}</code>
              </div>
            ))
          ) : (
            <p>No measurements supplied.</p>
          )}
          {f.threshold && (
            <p>
              Limit {ev!.limit} · {display(f.threshold.profile)} · {display(f.threshold.basis)}
            </p>
          )}
          {f.witness && (
            <details>
              <summary>{f.witness.kind} witness</summary>
              <pre>{homeText(display(f.witness.data))}</pre>
              <code>{homeText(f.witness.replay)}</code>
            </details>
          )}
          <h3>Unknowns</h3>
          {f.unknowns?.length ? (
            f.unknowns.map((u, i) => <p key={i}>{display(u)}</p>)
          ) : (
            <p>No uncertainty supplied. Conditions outside this check remain unknown.</p>
          )}
          {f.rerun && (
            <>
              <h3>Rerun</h3>
              <code>{homeText(f.rerun)}</code>
            </>
          )}
          </details>
        </article>
      )}
      {rerun}
      {next}
    </div>
  );
}
