/**
 * Jobs dock (SPEC A9, invariant 0.2): checker runs with state, verdict (ERROR violet, never green), exit code, duration,
 * argv, log tail and outputs. The server classifies ERROR; the UI shows it as it is.
 */
import { projectOf, runName } from "../../store/runs";
import { asRecordedText, homeText, homePath } from "../../workflow/product";
import { stageText } from "../../workflow/journey";
import { progressText } from "../../workflow/logic";
import { useEffect, useState } from "react";
import { Ban, CircleCheck, CircleDashed, ExternalLink, FileText, RefreshCw, CircleStop } from "lucide-react";
import { JobVerdict } from "../workflow/History";
import type { Job } from "../../contract";
import {
  cancelJob,
  makeReport,
  openEvidence,
  openReport,
  refreshJobs,
  resultHandlers,
  selectJob,
  useStore,
} from "../../store";
import { basename, fmtClock, fmtDuration } from "../../format";
import { uncertifiedLabel } from "../../authoring/dfma";
import { JobButton } from "../controls/JobButton";
import { Button, CopyButton, EmptyState, IconButton, Spinner, cx } from "../controls/controls";

function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(t);
  }, [active]);
  return now;
}

function duration(j: Job, now: number): number | null {
  if (!j.started_at) return null;
  return (j.finished_at ?? now) - j.started_at;
}

/** P13-E6: names of the results a job's output rests on that were not this Workbench's runs, or null. */
function weakBasis(j: Job): string | null {
  const weak = (j.basis ?? []).filter((b) => b.provenance !== "run");
  if (!weak.length) return null;
  return weak.map((b) => `${b.file.split("/").pop()} (${b.role}: ${b.provenance})`).join(", ") + (weak.length === 1 ? " is" : " are");
}

export function JobsDock() {
  const jobs = useStore((s) => s.jobs);
  const selectedId = useStore((s) => s.selectedJobId);
  const runs = useStore((s) => s.health?.runs_folder);
  const running = jobs.some((j) => j.state === "queued" || j.state === "running");
  const now = useNow(running);
  const sel = jobs.find((j) => j.id === selectedId) ?? jobs[0] ?? null;

  if (!jobs.length)
    return (
      <EmptyState icon={CircleDashed} title="No jobs yet" compact>
        Run the checks of a project or compare two results; each run is listed here with its log. A project keeps its results in its own folder, under results.
        {runs ? ` Comparisons are kept in ${homePath(runs)}.` : ""}
      </EmptyState>
    );

  return (
    <div className="mc-jobs">
      <div className="mc-jobs__list">
        <table className="mc-table mc-table--rows" aria-label="Jobs">
          <thead>
            <tr>
              <th>state</th>
              <th>kind</th>
              <th>verdict</th>
              <th className="num-col">exit</th>
              <th className="num-col">time</th>
              <th>started</th>
              <th>output</th>
            </tr>
          </thead>
          <tbody>
            {jobs.map((j) => (
              <tr
                key={j.id}
                className={cx("is-clickable", sel?.id === j.id && "is-active")}
                onClick={() => selectJob(j.id)}
                tabIndex={0}
                onKeyDown={(e) => e.key === "Enter" && selectJob(j.id)}
              >
                <td>
                  {j.state === "done" ? (
                    <span className="row small muted">
                      <CircleCheck size={12} strokeWidth={1.75} aria-hidden /> done
                    </span>
                  ) : j.state === "cancelled" ? (
                    <span className="row small mc-cancelled" data-tip="Cancelled: no verdict, outputs ignored">
                      <Ban size={12} strokeWidth={1.75} aria-hidden /> cancelled
                    </span>
                  ) : (
                    <span className="row small">
                      <Spinner size={11} /> {j.state}
                    </span>
                  )}
                </td>
                <td>
                  {j.kind.replace("_", " ")}
                  {j.request && "project" in j.request && typeof j.request.project === "string" && (
                    <small className="muted" data-tip={j.request.project}>
                      {" "}
                      · {j.request.project.split("/").slice(-2).join("/")}
                    </small>
                  )}
                </td>
                <td>
                  {j.verdict ? (
                    <span className="row" style={{ gap: 4 }}>
                    <JobVerdict
                      job={j}
                      size="xs"
                      tip={
                        j.error_reason
                          ? `ERROR: ${j.error_reason}`
                          : "Job verdict (server classification of the checker's output)"
                      }
                    />
                    </span>
                  ) : j.engine_verdict ? (
                    <span className="mc-chip mc-chip--uncertified" data-tip="QUARANTINED DFMA engine (P12-E4): its own word, not a verdict">
                      {uncertifiedLabel(j.engine_verdict)}
                    </span>
                  ) : j.state === "done" || j.state === "cancelled" ? (
                    <span className="faint small">none</span>
                  ) : (
                    <span className="faint small">…</span>
                  )}
                </td>
                <td className="num num-col">{j.exit_code ?? "—"}</td>
                <td className="num num-col">{fmtDuration(duration(j, now))}</td>
                <td className="num faint">{fmtClock(j.started_at)}</td>
                <td className="ellipsis faint small" data-tip={j.outputs.result ?? j.outputs.html ?? undefined}>
                  {j.outputs.result ? basename(j.outputs.result) : j.outputs.html ? basename(j.outputs.html) : "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {sel && <JobDetail j={sel} now={now} />}
    </div>
  );
}

function JobDetail({ j, now }: { j: Job; now: number }) {
  const foreign = useStore((s) => !!runName(j) && projectOf(j) !== (s.project?.path ?? null));
  const isError = j.verdict === "ERROR";
  const argv = j.argv.map((a) => (/[\s"']/.test(a) ? JSON.stringify(a) : a)).join(" ");
  const live = j.state === "queued" || j.state === "running";
  const resultReason = !j.outputs.result
    ? "This job wrote no result file"
    : j.state === "cancelled"
      ? "The job was cancelled: any partial output is ignored (no verdict)"
      : isError
        ? `The job ended in ERROR${j.error_reason ? ` (${j.error_reason})` : ""}: its output is not treated as a result`
        : j.state !== "done"
          ? "The job is still running"
          : null;
  const isDfma = j.kind === "dfma_check" || j.kind === "dfma_select" || j.kind === "dfma_fdm";
  return (
    <div className="mc-jobs__detail">
      <div className="row">
        {j.verdict ? (
          <JobVerdict job={j} size="sm" tip={j.error_reason ? `ERROR: ${j.error_reason}` : undefined} />
        ) : isDfma && j.engine_verdict ? (
          <span className="mc-chip mc-chip--uncertified" data-tip="QUARANTINED DFMA engine (P12-E4): no engineering PASS, verified fix, purchasing recommendation or manufacturing approval">
            {uncertifiedLabel(j.engine_verdict)}
          </span>
        ) : j.state === "cancelled" ? (
          <span className="mc-tag mc-tag--cancelled">CANCELLED · no verdict</span>
        ) : j.state === "done" ? (
          <span className="mc-tag">no verdict</span>
        ) : (
          <span className="mc-tag mc-tag--accent">
            <Spinner size={9} /> {j.state}
          </span>
        )}
        <span className="mono small">{j.id}</span>
        <span className="faint small">
          {j.state} · exit {j.exit_code ?? "—"} · {fmtDuration(duration(j, now))}
        </span>
        <span className="spacer" />
        {live && (
          <Button size="sm" icon={CircleStop} variant="ghost" onClick={() => void cancelJob(j.id)} tip="Stop the run. A cancelled run has no verdict.">
            {foreign ? `Cancel the run of ${runName(j)}` : "Cancel"}
          </Button>
        )}
        <IconButton icon={RefreshCw} size="sm" label="Refresh jobs" onClick={() => void refreshJobs()} />
      </div>
      {live && j.progress && (
        <div className="mc-progress-line small ellipsis" data-tip={homeText(j.progress)}>
          {j.kind === "project_check" ? stageText(j.progress) || progressText(j.progress) : j.progress}
        </div>
      )}
      {j.changed_during_run && j.changed_during_run.length > 0 && (
        <div className="mc-error-box small">Inputs changed during the run: {j.changed_during_run.map(basename).join(", ")}</div>
      )}
      {isError && (
        <div className="mc-error-box small">
          <strong>ERROR</strong>
          {j.error_reason ? `: ${j.error_reason}` : ""}. Errors are never results: no finding is shown from this run.
        </div>
      )}
      <div className="mc-argv">
        <code className="mono small">{homeText(argv)}</code>
        <CopyButton text={argv} label="Copy" />
      </div>
      <div className="faint small mono ellipsis" data-tip={j.cwd}>
        cwd {homeText(j.cwd)}
      </div>
      <div className="row">
        <Button
          size="sm"
          icon={FileText}
          disabledReason={resultReason}
          onClick={() => {
            if (!j.outputs.result) return;
            if (isDfma) resultHandlers["mcdfma"]?.(j.outputs.result, j);
            else void openEvidence(j.outputs.result);
          }}
        >
          Open result
        </Button>
        {j.outputs.html ? (
          <Button
            size="sm"
            icon={ExternalLink}
            disabledReason={
              j.state !== "done"
                ? "The run has not finished"
                : j.verdict === "ERROR"
                  ? "The job ended in ERROR: its report is not treated as output"
                  : undefined
            }
            onClick={() => openReport(j.outputs.html!)}
            tip={
              weakBasis(j)
                ? `Open the checker's own page in a new tab. ${weakBasis(j)} not a run of this Workbench: the page shows what was recorded, and confirms no repair`
                : "Open the HTML report in a new tab"
            }
          >
            {weakBasis(j) ? "Open report (as recorded)" : "Open report"}
          </Button>
        ) : isDfma ? null : (
          <JobButton
            size="sm"
            icon={FileText}
            disabledReason={resultReason}
            onClick={() => j.outputs.result && makeReport(j.outputs.result)}
            tip="Write an HTML report for this result (motioncheck report) and open it when done"
          >
            Make report
          </JobButton>
        )}
        {j.outputs.log && (
          <span className="faint small mono ellipsis" data-tip={`Full log: ${j.outputs.log}${j.outputs_note ? `\n${j.outputs_note}` : ""}`}>
            log: {basename(j.outputs.log)}
          </span>
        )}
      </div>
      <pre className="mc-logtail mono" aria-label="Log tail">
        {homeText(asRecordedText(j.log_tail ?? "")) || (live ? "waiting for output…" : "(no output)")}
      </pre>
    </div>
  );
}
