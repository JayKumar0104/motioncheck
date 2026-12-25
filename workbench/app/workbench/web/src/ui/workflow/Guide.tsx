import { useAuthoring } from "../../authoring/store";
import type { PartRef } from "../../authoring/types";
import { aboutCheck } from "../lib/checks";
import { resolveSelectors } from "../../store/logic";
import { useEffect, useRef, useState } from "react";
import { Lightbulb } from "lucide-react";
import { openDialog, setRightTab, setSection, useStore } from "../../store";
import { display, type Review, ecadWhere, otherCad } from "../../workflow/logic";
import { askedScan, availability, change, go, runModule, useFlow } from "../../workflow/modules";
import { useJobLock } from "../controls/JobButton";
import { moduleRemedy } from "../../workflow/journey";
import { Findings } from "./Findings";
import { Board, Print, Layers as Slice, Coverage } from "./Modules";
import { Proposals } from "./Proposals";
import { useAgainst } from "./against";

function Progress({ started, message, cancel }: { started?: number; message?: string; cancel?: () => void }) {
  const [seconds, tick] = useState(0);
  useEffect(() => {
    const id = setInterval(() => tick(Math.floor((Date.now() - (started ?? Date.now())) / 1000)), 1000);
    return () => clearInterval(id);
  }, [started]);
  return (
    <div className="wf-stack">
      <progress aria-label="Review progress" />
      <p role="status">
        {message} · {seconds} s
      </p>
      <button onClick={cancel}>Cancel</button>
    </div>
  );
}
/** The check at rest of the open project that is about exactly these two parts. */
function knownCheck(solids: string[]): string | null {
  const doc = useAuthoring.getState().doc, info = useStore.getState().model?.info;
  if (!doc || !info || solids.length !== 2 || doc.path !== useStore.getState().project?.path) return null;
  const keys = (refs: unknown): string[] =>
    !Array.isArray(refs) ? [] : refs.flatMap((r: PartRef) => ("solid" in r ? [r.solid] : "alias" in r ? resolveSelectors(doc.parts.find((p) => p.alias === r.alias)?.select ?? [], info) : []));
  const c = doc.checks.find((x) => {
    if (x.form !== "clearance" || !x.spec) return false;
    const a = keys(x.spec.parts.parts), b = keys(x.spec.parts.against);
    return a.length === 1 && b.length === 1 && [a[0], b[0]].sort().join() === [...solids].sort().join();
  });
  return c ? `${c.id}, ${aboutCheck(c)}` : null;
}

/** ": 152 looked at, 1 not decided, 0 left out" */
export function coverageLine(r: Review | undefined): string {
  const c = r?.coverage as { checked?: unknown; unresolved?: unknown; skipped?: unknown } | undefined;
  const n = (v: unknown) => (typeof v === "number" ? v : null);
  const said = [[n(c?.checked), "looked at"], [n(c?.unresolved), "not decided"], [n(c?.skipped) || null, "left out"]].filter(([v]) => v !== null).map(([v, w]) => `${v} ${w}`);
  return said.length ? `: ${said.join(", ")}` : "";
}

function ReviewBody({
  review: r,
  blocked,
  partial,
  run,
  ready,
}: {
  review: Review;
  blocked?: string;
  partial: boolean;
  run: () => void;
  ready: boolean;
}) {
  const [index, set] = useState(0);
  const lock = useJobLock();
  const pose = r.poses?.[index],
    name = r.module.name;
  const issues =
    pose?.findings ??
    (pose?.finding_ids ? r.findings.filter((f) => pose.finding_ids!.includes(f.id)) : r.findings);
  const solid = useFlow((s) => s.solid);
  const against = useAgainst(r);
  const wrongSolid =
    name === "printability" &&
    issues.some(
      (f) =>
        f.where?.solids?.some((key) => key !== solid) ||
        f.where?.faces?.some((face) => typeof face !== "number" && face.solid !== solid),
    );
  const info = useStore((s) => s.model?.info);
  const items = issues.map((f) => ({
    ...f,
    module_outcome: name === "ecad" ? f.module_outcome : undefined,
    where:
      name === "printability" && !f.where?.solids?.length && f.where?.faces?.length
        ? { ...f.where, solids: [solid] }
        : name === "ecad" && f.where
          ? ecadWhere(f.where, r.inputs, info)
          : f.where,
  }));

  return (
    <>
      {name !== "autoscan" && <Coverage review={r} />}
      {name === "printability" && (
        <>
          {r.poses?.length ? (
            <label>
              Build orientation
              <select value={index} onChange={(e) => set(Number(e.target.value))}>
                {r.poses.map((p, i) => (
                  <option key={i} value={i}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <p>No orientation records supplied. Showing model coordinates.</p>
          )}
          {pose && <code>Build Z · {display(pose.frame?.[2]?.join(", "))}</code>}
          {!blocked && <Slice key={index} pose={pose} />}
        </>
      )}
      <Findings
        key={index}
        items={items}
        groups={r.groups}
        partial={partial}
        blocked={wrongSolid ? "Face references do not match the submitted solid. Rerun review." : blocked}
        rerun={
          <button disabled={!ready} title={lock ?? undefined} onClick={run}>
            {name === "autoscan" ? "Scan again" : "Rerun review"}
          </button>
        }
        scan={name === "autoscan"}
        known={name === "autoscan" ? (f) => {
          const own = against.findings[f.id] ?? [];
          // the server compares the proposals; an item is weaker when the check that it would become is
          const mine = (r.proposals ?? []).filter((p) => Array.isArray(p.from_findings) && p.from_findings.includes(f.id)).flatMap((p) => against.proposals[p.id] ?? []);
          if (own.length) return { say: own.map((c) => c.say), weaker: [...own, ...mine].some((c) => c.weaker) };
          const there = knownCheck(f.where?.solids ?? []); // the page's own look, as long as the server has not answered
          return { say: there ? [`There is already a check for these parts: ${there}.`] : [], weaker: false };
        } : undefined}
        propose={
          name === "autoscan"
            ? (f) =>
                r.proposals?.some((p) => Array.isArray(p.from_findings) && p.from_findings.includes(f.id))
                  ? () => change({ module: "autoscan", step: 3, wanted: f.id })
                  : null
            : undefined
        }
        next={
          name === "autoscan" && (
            <button onClick={() => change({ module: "autoscan", step: 3, wanted: undefined })}>
              Turn suggestions into checks ({r.proposals?.length ?? 0} of {r.findings.length} can become one)
            </button>
          )
        }
      />
      {name === "autoscan" && (
        <details className="mc-looked" open={partial}>
          <summary>What was looked at</summary>
          <Coverage review={r} />
        </details>
      )}
    </>
  );
}

export function Guide() {
  const flow = useFlow(),
    { module: name, step, board, solid, profile } = flow;
  const model = useStore((s) => s.model),
    project = useStore((s) => s.project);
  const loading = useStore((s) => s.modelLoading);
  // visual review F17: requirements confirmed from proposals for this project, not every requirement it holds
  const saved = flow.confirmed && flow.confirmed.project === project?.path ? flow.confirmed.count : 0;
  const main = name === "autoscan",
    ecad = name === "ecad";
  const moduleState = flow.availability?.[name];
  const run = flow.runs[name];
  const binding = ecad
    ? board
    : JSON.stringify([
        model?.info.model_id,
        model?.info.files.map((i) => i.sha256),
        ...(main ? [] : [solid, profile]),
      ]);
  const busy = run.phase === "busy",
    partial = run.phase === "partial";
  const mismatch = run.binding !== binding;
  const r = name === "printability" && mismatch ? undefined : run.review;
  const scopeMismatch =
    !!r &&
    name !== "printability" &&
    (!model ||
      !model.info.files.length ||
      model.info.files.some((file) => !file.sha256 || !r.inputs.some((i) => i.sha256 === file.sha256)) ||
      r.inputs.some(
        (i) => /[.](step|stp)$/i.test(i.path) && !model.info.files.some((file) => file.sha256 === i.sha256),
      ));
  const blocked = !r
    ? "No review loaded."
    : mismatch || scopeMismatch
      ? otherCad(r.inputs, !mismatch && !model, loading)
      : r.stale?.stale !== false
        ? "Review " +
          (r.stale?.stale ? "stale" : "freshness unknown") +
          " · " +
          (r.stale?.reasons?.join(" ") || "Rerun review.")
        : r.provenance?.origin === "altered"
          ? "Altered review. Rerun."
          : undefined;
  const viewerOnly = useJobLock();
  const unavailable =
    viewerOnly ||
    flow.failure ||
    (flow.availability && !moduleState?.available ? moduleState?.reason || "Module unavailable" : undefined);
  const setup = ecad
    ? !board && "Choose an ECAD project."
    : !model
      ? "Open a STEP model first."
      : !main && !model.info.solids.some((s) => s.key === solid)
        ? "Choose an exact solid."
        : model.files.some((f) => !/[.](step|stp)$/i.test(f))
          ? "Unsupported file. Use STEP."
          : undefined;
  const ready = !unavailable && !setup && !!moduleState?.available && !busy && !loading;
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!flow.availability && !flow.failure) void availability();
  }, []);
  // Phase 15: a section cut made while locating belongs to that step; it never carries into a later step or module
  const placed = useRef(false);
  useEffect(() => {
    if (placed.current && useStore.getState().section.enabled) setSection({ enabled: false });
    placed.current = true;
  }, [name, step]);
  useEffect(() => {
    if (ref.current) ref.current.scrollTop = 0;
  }, [name, step, run.started, saved]);
  function start() {
    if (!ready) return;
    if (main) go(1);
    void runModule(
      name,
      binding,
      ecad
        ? { project: board }
        : main
          ? { files: model!.files }
          : { model_id: model!.info.model_id, solid, profile },
    );
  }
  const autostart = flow.autostart;
  useEffect(() => {
    if (!autostart || !main) return;
    const now = askedScan({ ready, unavailable: !!unavailable, loading: !!loading, refused: !!setup, good: !!r && !blocked });
    if (now === "wait") return;
    change({ autostart: false });
    if (now === "start") start();
    else if (now === "show") go(2);
  }, [autostart, main, ready, unavailable, loading, setup]); // eslint-disable-line react-hooks/exhaustive-deps
  const showModule = !main || step !== 3;
  // Phase 18: an optional module that is missing says how to get it back and what works without it
  const remedy = unavailable && !viewerOnly && !flow.failure ? moduleRemedy(name, unavailable) : null;
  const moduleNote = unavailable ? (
    <div className="wf-stack" data-testid="module-unavailable">
      <p className="wf-warn">Unavailable · {remedy?.todo ?? unavailable}</p>
      {remedy && <p>{remedy.rest}</p>}
      {remedy?.todo && <small>Reported reason: {unavailable}</small>}
      <button onClick={() => void availability()}>Look again</button>
    </div>
  ) : null;
  return (
    <div
      className="wf wf-guide"
      onKeyDown={(e) => {
        if (e.key === " " || e.key.startsWith("Arrow")) e.stopPropagation();
        if (e.key === "Escape") {
          e.stopPropagation();
          // visual review F15: Escape in a text field never discards the selection or the typed reason
          if ((e.target as HTMLElement).closest?.("textarea, input, select, [contenteditable='true']")) return;
          e.preventDefault();
          if (main && step === 3) go(2);
          else {
            change({ module: "autoscan", step: 0 });
            setRightTab("guide");
          }
        }
      }}
    >
      {partial && (
        <div className="wf-alert" role="alert">
          PARTIAL · Coverage incomplete. Unexamined areas may contain issues.
        </div>
      )}
      <div className="wf-scroll wf-stack" ref={ref}>
        {showModule && (
          <>
            {main ? (
              <>
                <p className="mc-advice">
                  <Lightbulb aria-hidden />
                  <span>
                    <b>Suggestions, not verdicts.</b> AutoScan cannot know what your design needs: you decide what becomes a check.
                  </span>
                </p>
                {!model && !loading && <button className="wf-primary" onClick={() => openDialog("step")}>Open STEP…</button>}
              </>
            ) : ecad ? (
              <>
                <p className="mc-advice"><Lightbulb aria-hidden /><span><b>Its own outcome.</b> What this module says is about the board in the enclosure (module-specific). It is no verdict of the checker.</span></p>
                <Board />
              </>
            ) : (
              <>
                <p className="mc-advice"><Lightbulb aria-hidden /><span><b>Estimates, not verdicts.</b> They depend on how the part lies on the printer.</span></p>
                <Print />
              </>
            )}
            {unavailable ? (
              moduleNote
            ) : !flow.availability ? (
              <p>Checking adapter…</p>
            ) : null}
            {unavailable ? null : main && !model && loading ? (
              <>
                <p role="status">Reading {loading}. {autostart ? "The scan starts by itself when the model is there." : ""}</p>
                <progress aria-label="Reading the STEP file" />
              </>
            ) : (
              setup && <p>{setup}</p>
            )}
            {busy ? (
              <Progress {...run} />
            ) : (
              <>
                {run.phase !== "idle" && !(mismatch && name === "printability" && run.review) && (
                  <div className={run.phase === "complete" ? "wf-kicker" : "wf-warn"} role="status">
                    {run.phase === "complete" ? (main ? `Scan finished${coverageLine(r)}` : "Finished") : run.phase.toUpperCase()} {run.message}
                  </div>
                )}
                {(!r || (step === 1 && main) || blocked) && (
                  <button disabled={!ready} title={viewerOnly ?? undefined} className="wf-primary" onClick={start}>
                    {main ? "Run AutoScan" : ecad ? "Review board fit" : "Review faces"}
                  </button>
                )}
                {r && blocked && <p className="wf-warn">{blocked}</p>}
                {r && (
                  <ReviewBody
                    ready={ready}
                    key={run.started}
                    review={r}
                    blocked={blocked}
                    partial={partial}
                    run={start}
                  />
                )}
                {!r && name === "printability" && mismatch && run.review && (
                  <p className="wf-warn">
                    The last review is of another model, solid or saved MeshBundle. It is not attached to the open model.
                  </p>
                )}
                {!r && !unavailable && <p>Not looked at yet. Nothing is known about this file.</p>}
              </>
            )}
          </>
        )}
        {main && step === 3 && (
          <Proposals
            key={JSON.stringify([run.started, project?.path, binding])}
            review={r}
            blocked={
              r && r.provenance?.origin !== "run"
                ? "Run a local scan before confirmation."
                : partial
                  ? "Partial scan. Complete a new scan before confirming."
                  : blocked ||
                    (project && model && project.inputs.map((i) => i.file).join("\n") !== model.files.join("\n")
                      ? "Scan the saved project inputs before confirmation."
                      : undefined)
            }
          />
        )}
      </div>
    </div>
  );
}
