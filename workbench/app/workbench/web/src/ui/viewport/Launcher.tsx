/** Empty-state launcher (DESIGN "Empty state"): one compact panel, not a splash page. Phase 18: one start (the sample for somebody
 * who has opened nothing yet, otherwise their own file), then recent files, then the samples with their files folded away. */
import { useEffect, useRef, useState } from "react";
import { ChevronDown, Clock, FileBox, FileCog, FilePlus2, FileText, Play, Upload } from "lucide-react";
import { homePath, homeText } from "../../workflow/product";
import { startSample } from "../../workflow/journey";
import type { ExampleEntry } from "../../contract";
import { openNewProjectDialog } from "../authoring/NewProjectDialog";
import { clearRecent, loadExamples, openDialog, openExample, openPaths, useStore } from "../../store";
import { Button, Kbd, kbdText, Spinner } from "../controls/controls";
import { cx } from "../controls/controls";
import { basename, dirname } from "../../format";

export function Launcher() {
  const examples = useStore((s) => s.examples);
  const examplesError = useStore((s) => s.examplesError);
  const recent = useStore((s) => s.recent);
  const docLoading = useStore((s) => s.docLoading);
  const projectLoading = useStore((s) => s.projectLoading);
  const sample = startSample(examples);
  const first = recent.length === 0 && !!sample;
  // the start is one key away: Enter opens it (a focus the user has set stays)
  const ref = useRef<HTMLDivElement>(null);
  const listed = examples !== null;
  useEffect(() => {
    if (listed && (!document.activeElement || document.activeElement === document.body))
      ref.current?.querySelector<HTMLButtonElement>(".mc-btn--primary")?.focus({ preventScroll: true });
  }, [listed, first]);

  return (
    <div className="mc-launcher" role="region" aria-label="Open files" ref={ref}>
      {first && (
        <div className="mc-launcher__first">
          <div>
            <div className="mc-launcher__title">Start with the sample</div>
            <div className="muted small">
              {sample.title.split(":")[0]}: a part that hits another one on its way out. It opens as your own copy with two
              checks; run them to see where it fails.
            </div>
          </div>
          <Button icon={Play} variant="primary" onClick={() => openExample(sample)} busy={projectLoading}>
            Open sample
          </Button>
        </div>
      )}
      <div className="mc-launcher__head">
        <span className="label">{first ? "Or open your own" : "Open"}</span>
        <span className="muted small">
          drop a STEP file or a result anywhere · <Kbd>{kbdText("Mod+O")}</Kbd>
        </span>
      </div>
      <div className="mc-launcher__open">
        <Button
          icon={FileBox}
          variant={first ? "default" : "primary"}
          onClick={() => openDialog("step")}
          tip="A STEP assembly (one or more files: slot 1, 2, …)"
        >
          Open STEP…
        </Button>
        <Button
          icon={FilePlus2}
          onClick={() => openNewProjectDialog()}
          tip="Start a project from your own STEP export: create checks graphically, run, revise, report"
        >
          New project…
        </Button>
        <Button
          icon={FileCog}
          onClick={() => openDialog("project")}
          busy={projectLoading}
          tip="A MotionCheck project TOML"
        >
          Project…
        </Button>
        <Button
          icon={FileText}
          onClick={() => openDialog("result")}
          busy={!!docLoading}
          tip="A result or comparison JSON written by bin/motioncheck"
        >
          Result…
        </Button>
      </div>

      {recent.length > 0 && (
        <div className="mc-launcher__section">
          <div className="row">
            <span className="label">Recent</span>
            <span className="spacer" />
            <button type="button" className="mc-link-btn" onClick={clearRecent}>
              clear
            </button>
          </div>
          <ul className="mc-launcher__list">
            {[...recent].sort((a, b) => Number(a.kind !== "project") - Number(b.kind !== "project")).slice(0, 6).map((r) => (
              <li key={r.path}>
                <button
                  type="button"
                  className={cx("mc-recent", r.exists === false && "is-missing")}
                  onClick={() => (r.exists === false ? undefined : void openPaths([r.path]))}
                  aria-disabled={r.exists === false || undefined}
                  data-tip={
                    homeText(r.path) +
                    (r.exists === false
                      ? "\nThis file no longer exists"
                      : r.readOnly
                        ? "\nRead-only (shipped example or hardware): open a working copy to edit"
                        : "")
                  }
                >
                  <Clock size={12} strokeWidth={1.75} className="faint" aria-hidden />
                  <span className="ellipsis">{r.label ?? basename(r.path)}</span>
                  <span className="faint small ellipsis mc-recent__dir">{r.label ? homePath(r.path) : homePath(dirname(r.path))}</span>
                  <span className="mc-tag">{r.exists === false ? "missing" : r.readOnly ? `${r.kind} · read-only` : r.kind}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="mc-launcher__section">
        <div className="row">
          <span className="label">Samples</span>
          <span className="muted small">open as your own copy</span>
        </div>
        {examples === null && !examplesError && (
          <div className="row faint small">
            <Spinner size={11} /> loading
          </div>
        )}
        {examplesError && (
          <div className="small err-text">
            Could not list the samples: {examplesError}{" "}
            <button type="button" className="mc-link-btn" onClick={() => void loadExamples()}>
              retry
            </button>
          </div>
        )}
        {examples && examples.length === 0 && !examplesError && (
          <div className="faint small">No samples in this copy of the Workbench.</div>
        )}
        <ul className="mc-launcher__list">
          {(examples ?? []).filter((ex) => !first || ex.id !== sample.id).map((ex) => (
            <Sample key={ex.id} ex={ex} />
          ))}
        </ul>
      </div>
      <div className="mc-launcher__foot muted small">
        <Upload size={11} strokeWidth={1.75} aria-hidden />
        <span className="ellipsis">Everything stays on this Mac.</span>
      </div>
    </div>
  );
}

function Sample({ ex }: { ex: ExampleEntry }) {
  const [open, setOpen] = useState(false);
  const chip = (label: string, tip: string, what: Parameters<typeof openExample>[1]) => (
    <button key={label + tip} type="button" className="mc-chip-btn" data-tip={homeText(tip)} onClick={() => openExample(ex, what)}>
      {label}
    </button>
  );
  return (
    <li className="mc-example">
      <div className="mc-example__row">
        <button
          type="button"
          className="mc-example__main"
          onClick={() => openExample(ex)}
          data-tip={`${ex.title}\n${ex.description}\n\nOpens a working copy (your runs and edits never change the shipped example).`}
        >
          <span className="mc-example__title ellipsis">{ex.title}</span>
          <span className="mc-example__desc muted ellipsis">{ex.description}</span>
        </button>
        <button
          type="button"
          className="mc-link-btn mc-example__more"
          aria-expanded={open}
          aria-label={`Files of ${ex.title}`}
          data-tip="The shipped files, for viewing: STEP, project and recorded results"
          onClick={() => setOpen(!open)}
        >
          files <ChevronDown size={11} strokeWidth={1.75} aria-hidden />
        </button>
      </div>
      {open && (
        <span className="mc-example__links">
          {ex.files.step.length > 0 && chip("STEP", ex.files.step.join("\n"), { step: true })}
          {ex.files.project && chip("project", ex.files.project, { project: true })}
          {ex.files.results.map((r) => chip(basename(r).replace(/\.json$/, ""), r, { result: r }))}
          {ex.files.comparison && chip("comparison", ex.files.comparison, { comparison: true })}
        </span>
      )}
    </li>
  );
}
