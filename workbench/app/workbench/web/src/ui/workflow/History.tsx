import { useEffect, useState } from "react";
import { activeDoc, useStore } from "../../store";
import { VerdictBadge } from "../controls/controls";
import { useRecorded } from "../lib/recorded";
import type { Job } from "../../contract";
import { basename } from "../../format";

/** A job's verdict with what stands behind it now. Only the current verification keeps the verdict's colour; anything else
 * is neutral and says what it is (Phase 17, P8). ERROR is the job's own outcome, not a design verdict: always as it is. */
export function JobVerdict({ job, size, tip }: { job: Job; size: "xs" | "sm"; tip?: string }) {
  const path = job.outputs.result;
  const assessment = useStore((s) => (path ? s.stale[path]?.assessment : undefined));
  const recorded = useRecorded(path ?? null);
  const status =
    assessment?.status === "current" && assessment.jobId !== job.id
      ? "historical"
      : assessment?.status === "current" && recorded
        ? "unconfirmed"
        : assessment?.status;
  const live = status === "current";
  return (
    <>
      <small className={live ? "wf-job is-current" : "wf-job"}>{status === "revision" ? "trial" : (status?.replaceAll("_", " ") ?? "as recorded")}</small>
      <VerdictBadge
        verdict={job.verdict}
        size={size}
        short={size === "xs"}
        recorded={live || job.verdict === "ERROR" ? false : status ? true : "stated"}
        tip={tip}
      />
    </>
  );
}

// The active file can be replaced at the same path. Retain the earlier failure independently of that slot.
export function PreviousFailure() {
  const doc = useStore(activeDoc);
  const project = useStore((s) => s.project?.path);
  const assessment = useStore((s) => (doc ? s.stale[doc.source.path]?.assessment : undefined));
  const [previous, set] = useState(new Map<string, string>());
  const current = assessment?.status === "current";
  useEffect(() => {
    if (!project || !doc || doc.project?.file !== project) return;
    if (doc.verdict.overall !== "FAIL" && !current) return;
    set((old) => {
      const next = new Map(old);
      if (doc.verdict.overall === "FAIL") next.set(project, doc.source.path);
      else next.delete(project);
      return next;
    });
  }, [project, doc, current]);
  const path = project && previous.get(project);
  if (!path || current || (doc?.verdict.overall === "FAIL" && doc.project?.file === project)) return null;
  return (
    <span className="wf-prior" data-tip={`An earlier result of this project, ${basename(path)}, failed. As recorded: it says nothing about the files now`}>
      Before <VerdictBadge verdict="FAIL" size="xs" short recorded />
    </span>
  );
}
