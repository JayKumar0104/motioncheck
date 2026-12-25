import { useEffect, useRef, useState } from "react";
import { checkCount, homePath, homeText } from "../../workflow/product";
import { proposalValues } from "../../workflow/journey";
import { useAuthoring } from "../../authoring/store";
import { basename } from "../../format";
import { openDialog, openProject, runProjectCheck, useStore } from "../../store";
import { api } from "../../api";
import { client } from "../../workflow/api";
import { canValidate, display, validatedDiff, type Review } from "../../workflow/logic";
import { change, go, useFlow } from "../../workflow/modules";
import { openNewProjectDialog } from "../authoring/NewProjectDialog";
import { useJobLock } from "../controls/JobButton";
import { tickedAtFirst, useAgainst } from "./against";

export function Proposals({ review, blocked }: { review?: Review; blocked?: string }) {
  const wanted = useFlow((s) => s.wanted);
  // Phase 18: coming from a located item, its own proposal is first and ticked; nothing is saved without a reason and a preview
  const from = (p: NonNullable<Review["proposals"]>[number]) =>
    !!wanted && Array.isArray(p.from_findings) && p.from_findings.includes(wanted);
  const against = useAgainst(review);
  const touched = useRef(false);
  const [ids, select] = useState<string[]>([]),
    [reason, type] = useState("");
  useEffect(() => {
    if (!touched.current) select(tickedAtFirst((review?.proposals ?? []).filter(from).map((p) => p.id), against));
  }, [against]);
  const [diff, set] = useState(""),
    [error, warn] = useState(""),
    [busy, wait] = useState(false);
  const [doing, tell] = useState("");
  const [saved, finish] = useState(false);
  const [draftId, keepDraft] = useState("");
  const [page, turn] = useState(0);
  const shown = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (diff) shown.current?.scrollIntoView({ block: "nearest" }); // the preview and its Save, not the button above them
  }, [diff]);
  const project = useStore((s) => s.project);
  const viewerOnly = useJobLock();
  const lastSaved = useFlow((s) => (s.confirmed && s.confirmed.project === project?.path ? s.confirmed : null));
  const doc = useAuthoring((s) => s.doc),
    dirty = useAuthoring((s) => s.editor?.dirty);
  const proposals = [...(review?.proposals ?? [])].sort((a, b) => Number(from(b)) - Number(from(a))),
    scan = review?.raw?.path;
  const why =
    blocked ||
    (!scan
      ? "Scan the STEP file first."
      : !project
        ? "Create or open a project for these inputs."
        : doc?.path !== project.path
          ? "Load the project editor."
          : doc.read_only ||
            doc.parse_error ||
            (dirty
              ? "Save or discard unsaved changes first."
              : !proposals.length
                ? "The scan suggests no check. Add one yourself from the Check menu."
                : ""));
  const valid = canValidate(
    ids,
    proposals.map((p) => p.id),
    reason,
  );
  function reset() {
    set("");
    keepDraft("");
    warn("");
  }
  async function confirm(commit: boolean) {
    if (!valid || busy || why || !scan || !doc || !project || (commit && !diff)) return;
    wait(true);
    tell(commit ? "Saving: the draft is validated once more, then written" : "Validating the draft with AutoScan and the checker's loader");
    warn("");
    // AutoScan writes confirmed requirements only into a project file it created itself; the open project is never
    // modified. The destination is a new checker project beside it (shown before any save).
    const target = confirmedTarget(project.path);
    const request = { scan, project: target, ids, reason: reason.trim() };
    try {
      const fresh = await api.authoringDoc(project.path);
      if (!fresh.sha256 || fresh.sha256 !== doc.sha256)
        throw Error("Project changed on disk. Reload and review again.");
      const decision = await client.confirm(request, false);
      const checked = validatedDiff(decision);
      if (!commit) {
        set(checked);
        keepDraft(decision.draft_sha256 ?? "");
        return;
      }
      // the same draft up to AutoScan's own confirmation timestamp; the server re-validates it at commit
      if (!draftId || decision.draft_sha256 !== draftId) throw Error("Draft changed. Validate again before saving.");
      if (
        useStore.getState().project?.path !== project.path ||
        useAuthoring.getState().editor?.dirty ||
        useAuthoring.getState().doc?.sha256 !== fresh.sha256
      )
        throw Error("Project or editor changed. Review again.");
      validatedDiff(await client.confirm({ ...request, expect_draft_sha256: draftId }, true), true);
      finish(true);
      const before = useFlow.getState().confirmed;
      change({ wanted: undefined, confirmed: { project: target, count: (before?.project === target ? before.count : 0) + ids.length } });
      await openProject(target);
    } catch (e) {
      set("");
      warn(String(e));
    } finally {
      wait(false);
    }
  }
  return (
    <div className="wf-stack">
      <h2>Turn suggestions into checks</h2>
      <p>Tick only what your design really needs. A saved check has no result until you run it.</p>
      {lastSaved && (
        <>
          <p role="status">
            Saved {lastSaved.count} check{lastSaved.count === 1 ? "" : "s"} into this project. They have no result yet.
          </p>
          <button className={ids.length ? "" : "wf-primary"} disabled={!!viewerOnly} title={viewerOnly ?? undefined} onClick={() => void runProjectCheck()}>
            Run {checkCount(project)} check{checkCount(project) === 1 ? "" : "s"}
          </button>
        </>
      )}
      {!project && (
        <div className="wf-row">
          <button className="wf-primary" onClick={() => openNewProjectDialog()}>
            Create project from STEP
          </button>
          <button onClick={() => openDialog("project")}>Open project</button>
        </div>
      )}
      {why && (
        <>
          <p className="wf-warn">{why}</p>
          {project && <button onClick={() => go(1)}>Return to scan</button>}
        </>
      )}
      {against.state === "unknown" && !!proposals.length && <p className="wf-warn">It could not be looked up whether this project has checks for the same parts already. Compare the values yourself.</p>}
      {proposals.slice(page * 10, page * 10 + 10).map((p) => (
        <div className="wf-proposal" key={p.id}>
          <label>
            <input
              type="checkbox"
              disabled={!!why || busy || saved}
              checked={ids.includes(p.id)}
              onChange={(e) => {
                reset();
                touched.current = true;
                select(e.target.checked ? [...ids, p.id] : ids.filter((i) => i !== p.id));
              }}
            />{" "}
            {p.title}
          </label>
          {(against.proposals[p.id] ?? []).map((c) => (
            <p key={c.id} className={c.weaker ? "wf-warn" : "wf-muted"} data-testid="own-check">{c.weaker && c.say_form ? `${c.say_form[0].toUpperCase()}${c.say_form.slice(1)}` : c.say}</p>
          ))}
          {proposalValues(p).map((v) => (
            <div className="wf-pair" key={v.name}>
              {v.name}
              <code data-tip={v.source ? "Proposed, not a requirement yet. Source: " + v.source : undefined}>{v.value}</code>
            </div>
          ))}
          <details>
            <summary>Everything about this suggestion</summary>
            <pre>{homeText(display(p))}</pre>
          </details>
        </div>
      ))}
      {proposals.length > 10 && (
        <div className="wf-row">
          <button disabled={!page} onClick={() => turn(page - 1)}>
            Previous
          </button>
          {page + 1} / {Math.ceil(proposals.length / 10)}
          <button disabled={(page + 1) * 10 >= proposals.length} onClick={() => turn(page + 1)}>
            Next
          </button>
        </div>
      )}
      {!!proposals.length && (
        <>
          <label>
            Why is this needed? ({ids.length} ticked)
            <textarea
              disabled={busy || !!why || saved}
              value={reason}
              onChange={(e) => {
                reset();
                type(e.target.value);
              }}
              placeholder="Which design constraint requires this?"
            />
          </label>
          {project &&
            (/\.confirmed\.toml$/i.test(project.path) ? (
              <p className="wf-muted">
                Adds the ticked checks to this project, <b data-tip={homePath(project.path)}>{basename(project.path)}</b>, which an earlier confirmation wrote. The original project file stays as it is.
              </p>
            ) : (
              <p className="wf-muted">
                Writes a new project file beside yours, <b data-tip={homePath(confirmedTarget(project.path))}>{basename(confirmedTarget(project.path))}</b>, with only the ticked checks. Your project file stays as it is.
              </p>
            ))}
          {!saved && (
            <button className={diff ? "" : "wf-primary"} disabled={busy || !!why || !valid} onClick={() => void confirm(false)}>
              {busy && !diff ? "Validating… about 10 s" : "Validate and preview"}
            </button>
          )}
          {diff && (
            <div className="wf-stack" ref={shown}>
              <h3>{saved ? "Saved" : "What will be written (not saved yet)"}</h3>
              <ul className="mc-bullets">
                {proposals.filter((p) => ids.includes(p.id)).map((p) => (
                  <li key={p.id}>{p.title}{proposalValues(p).length ? `: ${proposalValues(p).map((v) => `${v.name} ${v.value}`).join(", ")}` : ""}</li>
                ))}
              </ul>
              <details>
                <summary>The text of the file</summary>
                <pre>{homeText(diff)}</pre>
              </details>
              {!saved && (
                <button className="wf-primary" disabled={busy || !!why || !valid} onClick={() => void confirm(true)}>
                  {busy ? "Saving… about 10 to 20 s" : `Save ${ids.length} check${ids.length === 1 ? "" : "s"}`}
                </button>
              )}
            </div>
          )}
          {busy && (
            <>
              <progress aria-label="Confirming proposal" />
              <p role="status">{doing}</p>
            </>
          )}
          {error && (
            <p className="wf-warn" role="alert">
              Confirmation refused · {error}
            </p>
          )}
        </>
      )}
    </div>
  );
}

/** Destination of an AutoScan confirmation: a project file AutoScan owns, beside the open project. */
export function confirmedTarget(path: string): string {
  return /\.confirmed\.toml$/i.test(path) ? path : path.replace(/\.toml$/i, "") + ".confirmed.toml";
}
