/** The comparison of two results: verdicts and gaps of both sides, pair by pair, as recorded. Every sentence is the page's own (workflow/compared.ts); what the
 * comparison file says about bindings, proofs or repairs is not shown (audit of rc2, W1). */
import { Fragment } from "react";
import { FilePlus2, FileText } from "lucide-react";
import { limitingItems, measuredOnly, pairLines, partChange, type PairEntry } from "../../workflow/pairs";
import { exportReport } from "../../authoring/store";
import { TakeOver } from "../right/TrialNote";
import { whyNone } from "../../workflow/trial";
import type { ComparisonView } from "../../contract";
import {
  comparisonDoc,
  comparisonNotCurrent,
  shownRelation,
  shownStanding,
  openEvidence,
  selectCompareRow,
  selectSolids,
  setRevisionView,
  setRightTab,
  startRevision,
  useStore,
} from "../../store";
import { bothVerdicts, common, rowMeaning, rowOpen, sameCheckIn, sidesOf, twoProjects } from "../../workflow/compared";
import { coverageCompared } from "../../workflow/coverage";
import { requiredText, sameThing, sideText } from "../../workflow/statement";
import { comparisonFiles, pairText, resolvePartSolids, spelled } from "../../store/logic";
import { useResultNames } from "../lib/names";
import { basename, fmtMm, fmtVerdict } from "../../format";
import { Button, SegmentedControl, Spinner, VerdictBadge, WarnDot, cx } from "../controls/controls";
import { JobButton } from "../controls/JobButton";
import { useCommand } from "../shell/useCommand";

/** Beside a verdict that is no answer a gap is only a measured one (workflow/statement.ts, answers). */
const open_ = (verdict: string | null | undefined): string => (verdict && verdict !== "PASS" && verdict !== "FAIL" ? " measured, no answer" : "");
/** The verdict of one side; without the pairs also what decided it there, with its own limit (workflow/statement.ts). */
function Side({ verdict, text }: { verdict?: string | null; text?: string | null }) {
  return (
    <span className="mc-side">
      <VerdictBadge verdict={verdict ?? undefined} size="xs" short recorded="stated" />
      {text && <span className="num">{text}</span>}
    </span>
  );
}

/** The comparison knows only the parts that a check names. "Every other part" is not named, so a change there must not read as "nothing changed". */
export function comparedText(parts: { alias: string; change?: string | null; same_geometry?: boolean | null }[], others: number | null = null): string {
  // equal volume, box and centre are no equal part: two mounts that moved against each other leave all three as they were (browser review of rc4, N1)
  const named = (sure: boolean) => parts.filter((p) => p.change === "unchanged" && (p.same_geometry === true) === sure).map((p) => p.alias);
  const list = (names: string[]) => (names.length > 3 ? `${names.length} parts that the checks name` : names.join(", "));
  const same = named(true), alike = named(false);
  // `others`: parts of the file that no check names; 0: there are none, so nothing is left out (null: not known, then it is said)
  const rest = others === 0 ? "" : "Other parts are not compared: they can have changed.";
  if (!parts.length) return `The checks name no part. ${rest}`;
  if (!same.length && !alike.length) return rest || "Every part of the file is compared.";
  return [same.length ? `${list(same)} did not change: the same file.` : "", alike.length ? `${list(alike)}: same volume, size and centre; whether a feature moved isn't known.` : "", rest].filter(Boolean).join(" ");
}

const inputNames = (x: { inputs?: unknown[] }) => (x.inputs ?? []).map((i) => basename((i as { file?: string }).file ?? "")).filter(Boolean).join(" + ");

/** The title line: which revision is which, what the view shows, and what comes next. */
export function CompareActions() {
  const cmp = useStore((s) => comparisonDoc(s)?.comparison);
  const view = useStore((s) => s.revisionView);
  const loading = useStore((s) => s.revisionLoading);
  // Phase 18: a report of what is on screen (a run with its comparison), not of the project's current verification
  const result = useStore((s) => {
    const d = comparisonDoc(s);
    return d?.comparison && d.findings.length && s.project ? d.source.path : null;
  });
  const project = useStore((s) => s.project);
  const trial = useStore((s) => shownRelation(s)?.role);
  const revise = useCommand("revise");
  if (!cmp) return <span className="spacer" />;
  const before = comparisonFiles(cmp, "before"), after = comparisonFiles(cmp, "after");
  return (
    <>
      <span className="spacer" />
      {loading && <Spinner size={13} />}
      <SegmentedControl
        ariaLabel="Revision shown in the view"
        size="sm"
        value={view}
        onChange={(v) => void setRevisionView(v)}
        options={[
          { value: "before", label: "Before", tip: before.map(basename).join(", ") || undefined, disabledReason: before.length ? null : "The comparison names no files for it" },
          { value: "after", label: "After", tip: after.map(basename).join(", ") || undefined, disabledReason: after.length ? null : "The comparison names no files for it" },
          { value: "overlay", label: "Both", tip: "The new revision, with the earlier shape of the changed parts over it", disabledReason: twoProjects(cmp) ? "These are two different projects: there is no earlier shape of the same parts" : before.length && after.length ? null : "Both revisions are needed" },
        ]}
      />
      {result && <TakeOver size="sm" />}
      {result && (
        <JobButton size="sm" icon={FileText} tip="One dated page for the result on screen: verdicts, margins, this comparison and the files. A revision is labelled as recorded" onClick={() => void exportReport()}>
          Save report
        </JobButton>
      )}
      {project && <Button size="sm" variant="primary" icon={FilePlus2} disabledReason={revise.disabledReason} onClick={() => startRevision(trial)}>Next revision…</Button>}
    </>
  );
}

export function CompareDock() {
  const cmp = useStore((s) => comparisonDoc(s)?.comparison);
  return cmp ? <CompareBody cmp={cmp} /> : null;
}

function CompareBody({ cmp }: { cmp: ComparisonView }) {
  const st = useStore((s) => {
    const d = comparisonDoc(s);
    return d ? s.stale[d.source.path] : undefined;
  });
  const weak = comparisonNotCurrent(st);
  const view = useStore((s) => s.revisionView);
  const rowId = useStore((s) => s.compareRowId);
  const model = useStore((s) => s.model);
  const side = view === "before" ? "before" : "after";
  const { comparable, first } = common(cmp);
  const dir = (comparisonDoc(useStore.getState())?.source.path ?? "").replace(/[^/]*$/, "");
  const file = (f?: string | null) => (!f ? null : f.startsWith("/") ? f : dir + f);
  const changed = cmp.parts.filter((p) => p.change !== "unchanged");
  const labelOf = useResultNames();
  const why = whyNone(useStore(shownStanding));
  const named = new Set(cmp.parts.flatMap((p) => resolvePartSolids(p, side, model?.info).keys));
  const others = model && cmp.parts.every((p) => resolvePartSolids(p, side, model.info).keys.length) ? model.info.solids.filter((x) => !named.has(x.key)).length : null;
  // the comparison writes the name of a part in small letters; it is spelled here as in the file
  const partName = (p: ComparisonView["parts"][number]) => spelled(p.alias, resolvePartSolids(p, side, model?.info).keys.map(labelOf));
  const names = { before: inputNames(cmp.before) || "earlier revision", after: inputNames(cmp.after) || "new revision" };
  return (
    <div className="mc-compare">
      <p className="mc-compare__say">
        {first && <><b data-testid="not-comparable">{first}</b>{" "}</>}
        <b>{names.before}</b> {fmtVerdict(cmp.before?.verdict)}, {bothVerdicts(cmp)} <b>{names.after}</b> {fmtVerdict(cmp.after?.verdict)}.{" "}
        <span className="muted">
          {first ? "" : "Both were checked against the same requirements. "}{why ? `${why}.` : weak.why}
        </span>{" "}
        {file(cmp.before?.file) && <button type="button" className="mc-link-btn" onClick={() => void openEvidence(file(cmp.before.file)!)}>Open the earlier result</button>}
      </p>
      <UnreadSides cmp={cmp} />
      <div className="mc-compare__body">
        <table className="mc-table mc-table--rows" aria-label="Comparison rows">
          <thead>
            <tr>
              <th>Check</th>
              <th data-tip="Verdict and margin as the earlier result recorded them">Before: {names.before}</th>
              <th data-tip="Verdict and margin as the new result recorded them">After: {names.after}</th>
              <th className="num-col">Required</th>
              <th className="num-col">Change</th>
              <th>What it means</th>
            </tr>
          </thead>
          <tbody>
            {cmp.rows.map((r) => {
              const { before: was, after: is } = r.statements ?? { before: null, after: null };
              const v = sidesOf(r), held = sameCheckIn(cmp, r); // no difference between two checks that are not known to be the same
              // pair by pair only where every number is a gap between two parts: a board on its mounts is told by what decided, with its own limit
              const lines = held && [was, is].every((x) => !x || x.quantity === "gap") && r.kind !== "pcb_mounting" ? pairLines(r.pairs as PairEntry[] | undefined) : [];
              const lim = limitingItems(r);
              const open = rowOpen(cmp, r);
              const asked = requiredText(was, is), one = held && !!was && !!is && was.limit === is.limit && sameThing(was, is); // a difference is one of the same thing under the same limit
              const note = lines.length || !held ? null : !lim.same && lim.after ? `After the change the smallest measured gap is at another pair (${pairText(lim.after!, labelOf)}), so no difference is given.` : null;
              return (
                <Fragment key={r.id}>
                <tr
                  className={cx("is-clickable", r.id === rowId && "is-active")}
                  onClick={() => selectCompareRow(r.id)}
                  tabIndex={0}
                  onKeyDown={(e) => e.key === "Enter" && selectCompareRow(r.id)}
                  data-tip={r.json_path ? `comparison JSON: ${r.json_path}` : undefined}
                >
                  <td>
                    {r.id.split("/").pop()}
                    {!lines.length && lim.before && <small className="mc-compare__where">{lim.same ? pairText(lim.before, labelOf) : `before ${pairText(lim.before, labelOf)}, after ${pairText(lim.after!, labelOf)}`}</small>}
                  </td>
                  <td><Side verdict={v.before} text={lines.length ? null : sideText(was, v.before)} /></td>
                  <td><Side verdict={v.after} text={lines.length ? null : sideText(is, v.after)} /></td>
                  <td className="num num-col">{lines.length ? "" : asked}</td>
                  <td className="num num-col">{lines.length ? "" : one && !open_(v.before) && !open_(v.after) && r.margin_delta_mm != null && lim.same ? fmtMm(r.margin_delta_mm, { signed: true }) : "–"}</td>
                  <td>
                    {rowMeaning(cmp, r)}
                    {note && <small className="mc-compare__where">{note}</small>}
                  </td>
                </tr>
                {lines.map((l) => (
                  <tr key={r.id + l.key} className="mc-compare__pair">
                    <td>{l.pair ? pairText(l.pair, labelOf) : l.key}</td>
                    <td className="num">{l.before}{open_(v.before)}</td>
                    <td className="num">{l.after}{open_(v.after)}</td>
                    <td className="num num-col">{l.required}</td>
                    <td className="num num-col" data-tip={l.why ?? undefined}>{open_(v.before) || open_(v.after) ? "–" : (l.change ?? "–")}</td>
                    <td className="muted">{l.role}</td>
                  </tr>
                ))}
                {(() => { const seen = coverageCompared(r.coverage?.before, r.coverage?.after, labelOf); return seen && <tr className="mc-compare__open" data-testid="compare-coverage"><td colSpan={6} className="muted">{seen}</td></tr>; })()}
                {open && <tr className="mc-compare__open"><td colSpan={6} className="muted">{open}</td></tr>}
                </Fragment>
              );
            })}
            {comparable && cmp.rows.some((r) => measuredOnly(r.pairs as PairEntry[] | undefined)) && (
              <tr className="mc-compare__between"><td colSpan={6} className="muted">Gaps are measured at positions of the way. Between the measured positions the gap can be smaller.</td></tr>
            )}
            {cmp.rows.length === 0 && <tr><td colSpan={6} className="muted">The comparison lists no checks.</td></tr>}
          </tbody>
        </table>
        <div className="mc-compare__parts" role="group" aria-label="Changed parts">
          <h3 className="label">Changed parts</h3>
          <p className="muted" data-testid="compared-parts">{twoProjects(cmp) ? "Parts of two different projects are not compared." : comparedText(cmp.parts.map((p) => ({ ...p, alias: partName(p) })), others)}</p>
          {changed.map((p) => {
            const res = resolvePartSolids(p, side, model?.info);
            return (
              <button
                key={p.alias}
                type="button"
                className="mc-node__main"
                disabled={!res.keys.length}
                onClick={() => (selectSolids(res.keys), setRightTab("inspector"))}
                data-tip={res.keys.length ? res.keys.join("\n") : "Not in the open model"}
              >
                <span className="ellipsis">{partName(p)}</span>
                <small>
                  {partChange(p)}
                  {res.by === "name" ? ", found by its name only" : ""}
                </small>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}

/** A side whose parts could not be read from its own result is named: what stands above about parts is then of the other side alone. */
function UnreadSides({ cmp }: { cmp: ComparisonView }) {
  if (!cmp.unread?.length) return null;
  return (
    <div className="mc-compare__binding">
      <div className="mc-warnrow">
        <WarnDot tip="Its result file is missing, was changed, or cannot be read" />
        <span className="small">
          {cmp.unread.length === 2 ? "Neither result file could be read again" : `The ${cmp.unread[0] === "before" ? "earlier" : "later"} result file could not be read again`}, so its parts are not marked in the model.
        </span>
      </div>
    </div>
  );
}
