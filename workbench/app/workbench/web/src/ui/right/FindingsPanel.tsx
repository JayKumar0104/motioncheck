/**
 * Findings tab (SPEC A6): every requirement and operation of the active result with its verdict, codes and margin,
 * grouped by procedure → operations, then requirements. Click or ↑/↓ → selectFinding. A selected finding takes the whole panel; the list is folded under it.
 */
import { memo, useEffect, useMemo, useRef } from "react";
import { ExternalLink, FileText, FolderOpen, ListChecks } from "lucide-react";
import type { EvidenceDoc, Finding, Verdict } from "../../contract";
import {
  activeDoc,
  openDialog,
  openEvidence,
  openReport,
  makeReport,
  selectFinding,
  setDockTab,
  setFindingFilter,
  useStore,
} from "../../store";
import { leftOutIn, provenWhere } from "../../workflow/coverage";
import { deciding, tellOne } from "../../workflow/statement";
import { checksOnly, countByVerdict, designName, filterFindings, findingLabel, findingOf, flatFindingOrder, groupFindings, isOptional, marginText, oneVerdict, tally } from "../../store/logic";
import { JobIconButton } from "../controls/JobButton";
import { CATEGORY_INFO, ISSUE_CATEGORIES, findingCategory, type FindingCategory } from "../../store/findingCategory";
import { isConditional } from "../../store/tracks";
import { kindText } from "../../workflow/story";
import { leftOutNote } from "../../workflow/product";
import { verdictTip } from "../lib/labels";
import { useRecorded } from "../lib/recorded";
import { fmtVerdict } from "../../format";
import { useResultNames } from "../lib/names";
import {
  Button,
  Code,
  cx,
  EmptyState,
  IconButton,
  SearchInput,
  Spinner,
  VerdictBadge,
  WarnDot,
} from "../controls/controls";
import { Disclosure } from "../controls/overlays";
import { FindingDetail } from "./FindingDetail";
import { LaterTrial, TrialNote, useTrialText } from "./TrialNote";

const CHIP_ORDER: Verdict[] = ["FAIL", "ERROR", "INCONCLUSIVE", "NOT_RUN", "PASS"];

/** A procedure whose checks all start from the same state is no sequence. Its own verdict still stands when it says more than its checks. */
const sequence = (g: ReturnType<typeof groupFindings>[number]): boolean =>
  g.kind === "procedure" && (g.items.length < 1 || new Set(g.items.map((i) => (i.finding.state as { id?: string } | undefined)?.id ?? "")).size > 1 || (!!g.head && g.head.verdict !== "PASS" && g.items.every((i) => i.finding.verdict === "PASS")));

export function FindingsPanel() {
  const doc = useStore(activeDoc);
  const loading = useStore((s) => s.docLoading);
  if (!doc) {
    return loading ? (
      <EmptyState title="Opening result…" compact>
        <span className="row">
          <Spinner size={12} /> {loading}
        </span>
      </EmptyState>
    ) : (
      <EmptyState
        icon={ListChecks}
        title="No result open"
        compact
        actions={
          <Button icon={FolderOpen} size="sm" onClick={() => openDialog("result")}>
            Open result…
          </Button>
        }
      >
        Open a result JSON written by <span className="mono">bin/motioncheck</span>, or run a project check. Every
        verdict shown here comes from that file.
      </EmptyState>
    );
  }
  return <FindingsBody key={doc.source.path} />;
}

function FindingsBody() {
  const doc = useStore(activeDoc)!;
  const stale = useStore((s) => s.stale[doc.source.path]);
  const filter = useStore((s) => s.findingFilter);
  const activeId = useStore((s) => s.activeFindingId);
  const project = useStore((s) => s.project?.path);
  const holds = useStore((s) => (s.project?.inputs ?? []).map((i) => i.file.split("/").pop()).join(" + "));
  const other = holds && holds !== designName(doc) ? holds : null;
  const listRef = useRef<HTMLDivElement>(null);
  // lane Q recheck nit 1, Phase 17 (P8): a verdict that is not confirmed current is neutral and says "as recorded"
  const recorded = useRecorded();
  const trial = useTrialText();
  const name = useResultNames();

  // the head of a sequence of steps repeats its steps: it is shown when there are several, and never counted as a check
  const checks = useMemo(() => checksOnly(doc.findings), [doc]);
  const sum = useMemo(() => tally(checks, doc.verdict?.overall), [checks, doc]);
  const counts = useMemo(() => countByVerdict(sum.asked), [sum]);
  const without = useMemo(() => leftOutIn(checks, findingLabel, name), [checks, name]);
  const filtered = useMemo(() => filterFindings(oneVerdict(doc.findings), filter), [doc, filter]);
  const groups = useMemo(() => groupFindings(filtered), [filtered]);
  const order = useMemo(() => flatFindingOrder(groups), [groups]);
  const active = findingOf(doc.findings, activeId);
  // Phase 18: a low panel gives the room of the unused filters to the selected finding; a filter in use always stays in sight
  const filtering = !!filter.query || filter.verdicts.length > 0 || (filter.categories ?? []).length > 0;

  // Phase 18: what had the keyboard is gone (the running check in the Guide): arrow keys go through the findings from here
  useEffect(() => {
    if (document.activeElement === document.body) listRef.current?.focus({ preventScroll: true });
  }, []);
  useEffect(() => {
    if (!activeId) return;
    listRef.current?.querySelector(`[data-fid="${CSS.escape(activeId)}"]`)?.scrollIntoView({ block: "nearest" });
  }, [activeId]);

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp" && e.key !== "Home" && e.key !== "End") return;
    e.preventDefault();
    e.stopPropagation();
    if (!order.length) return;
    const i = order.findIndex((f) => f.id === activeId);
    let n = i;
    if (e.key === "ArrowDown") n = i < 0 ? 0 : Math.min(order.length - 1, i + 1);
    else if (e.key === "ArrowUp") n = i < 0 ? 0 : Math.max(0, i - 1);
    else if (e.key === "Home") n = 0;
    else n = order.length - 1;
    selectFinding(order[n].id);
  };

  const toggleVerdict = (v: Verdict) => {
    const cur = filter.verdicts;
    setFindingFilter({ verdicts: cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v] });
  };

  const tool = doc.tool as { name?: string; version?: string };
  return (
    <div className={cx("mc-findings", active && !filtering && "has-active")}>
      {stale?.provenance && stale.provenance.status !== "run" && (
        <div className="mc-stalebanner small" role="status">
          <strong>{stale.provenance.status === "imported" ? "IMPORTED." : "ALTERED."}</strong> {stale.provenance.why} The
          verdicts below are copied from the file as recorded; re-run the check for a current verdict.
        </div>
      )}
      <LaterTrial />
      <TrialNote />
      {stale?.stale && !trial && (
        <div className="mc-stalebanner small" role="status">
          {other ? (
            <>
              <strong>STALE.</strong> This result checked {designName(doc)}. The project holds {other} now, and a new run checks that file. These verdicts are not a
              current verification of this project; they are shown as recorded.
              <details>
                <summary>What the server found</summary>
                {stale.reasons.join("; ")}
              </details>
            </>
          ) : (
            <>
              <strong>STALE.</strong> These verdicts are not a current verification of this project: {stale.reasons.join("; ")}. They are shown as recorded; a new run can be
              current once that is settled.
            </>
          )}
        </div>
      )}
      {active && (
        <div className="mc-findings__detail">
          <FindingDetail f={active} doc={doc} />
        </div>
      )}
      {!active && sum.beside && <p className="small muted" data-testid="not-required">{sum.beside}</p>}
      {!active && sum.passed && (
        <p className="mc-note" data-testid="covers">
          {sum.head}{recorded ? ", as recorded" : ""}. This covers {sum.asked.length === 1 ? "this one check" : `these ${sum.asked.length} checks`} and nothing else.{without && <> <b data-testid="covers-not">{without}</b></>} It is no approval to build or use the part.
        </p>
      )}
      {!active && leftOutNote(project) && <p className="mc-note">{leftOutNote(project)}</p>}
      <details className="mc-findings__all" open={!active || filtering}>
        <summary>All results ({checks.length})</summary>
      <div className="mc-findings__head">
        <div className="row">
          <FileText size={13} strokeWidth={1.75} className="faint" aria-hidden />
          <span className="ellipsis small grow" data-tip={doc.source.path}>
            <b>{designName(doc)}</b>{doc.project?.name ? `, project ${doc.project.name}` : ""}
          </span>
          <span
            className="faint small mono"
            data-tip={`${doc.source.kind}${doc.source.sha256 ? `\nsha256 ${doc.source.sha256}` : ""}`}
          >
            {tool?.name ?? "motioncheck"} {tool?.version ?? ""}
          </span>
          <ReportButton path={doc.source.path} />
        </div>
        {doc.findings.length > 0 && (
          <div className="mc-chips" role="group" aria-label="Filter by verdict">
            <button
              type="button"
              className={cx("mc-chip", filter.verdicts.length === 0 && !(filter.categories ?? []).length && "is-on")}
              aria-pressed={filter.verdicts.length === 0 && !(filter.categories ?? []).length}
              onClick={() => setFindingFilter({ verdicts: [], categories: [] })}
            >
              All <span className="num">{sum.asked.length}</span>
            </button>
            {/* Phase 18: a verdict that no finding has is no filter; one that is set stays in sight */}
            {CHIP_ORDER.filter((v) => counts[v] > 0 || sum.more.some((f) => f.verdict === v) || filter.verdicts.includes(v)).map((v) => (
              <button
                key={v}
                type="button"
                className={cx(
                  "mc-chip",
                  !recorded && `mc-chip--${v.toLowerCase()}`, // P8: only a current verdict has a verdict's colour
                  filter.verdicts.includes(v) && "is-on",
                  counts[v] === 0 && "is-zero",
                )}
                aria-pressed={filter.verdicts.includes(v)}
                data-tip={`Show ${fmtVerdict(v)} findings${counts[v] === 0 ? " (none)" : ""}`}
                onClick={() => toggleVerdict(v)}
              >
                <span className="mc-chip__dot" aria-hidden />
                {v === "INCONCLUSIVE" ? "INCONCL." : fmtVerdict(v)} <span className="num">{counts[v]}</span>
              </button>
            ))}
          </div>
        )}
        {doc.findings.length > 0 && <CategoryChips findings={checks} />}
        {doc.findings.length > 0 && (
          <SearchInput
            value={filter.query}
            onChange={(q) => setFindingFilter({ query: q })}
            placeholder="Filter by name, code or part"
            ariaLabel="Filter findings"
          />
        )}
      </div>

      <div className="mc-findings__list-wrap">
        {(doc.unsupported?.length > 0 || doc.warnings?.length > 0) && (
          <div className="mc-findings__notes">
            {doc.unsupported?.map((u, i) => (
              <div key={i} className="mc-warnrow" data-tip={u.json_path ? `result JSON: ${u.json_path}` : undefined}>
                <WarnDot tip="Unsupported or ambiguous: shown with its code, never hidden" />
                <Code tone="warn">{u.code}</Code>
                <span className="small">{u.message}</span>
              </div>
            ))}
            {doc.warnings?.length > 0 && (
              <Disclosure title="Result warnings" count={doc.warnings.length}>
                {doc.warnings.map((w, i) => (
                  <div key={i} className="mc-warnrow">
                    <WarnDot tip="Warning from the result" />
                    <span className="small">{w}</span>
                  </div>
                ))}
              </Disclosure>
            )}
          </div>
        )}
        <div
          className="mc-flist"
          role="listbox"
          aria-label="Findings"
          tabIndex={0}
          ref={listRef}
          onKeyDown={onKey}
          aria-activedescendant={activeId ? `f-${activeId}` : undefined}
        >
          {doc.replay != null && <ReplayBlock doc={doc} />}
          {doc.comparison && doc.findings.length === 0 && (
            <div className="mc-flist__empty small">
              <div className="muted">
                This is a comparison of two results. Its rows and the changed parts are in the panel below the view.
              </div>
              <Button size="sm" onClick={() => setDockTab("compare")}>
                Show the comparison
              </Button>
            </div>
          )}
          {doc.findings.length === 0 && !doc.comparison && doc.replay == null && (
            <div className="mc-flist__empty faint small">
              This result lists no requirements or operations
              {doc.unsupported?.length ? " it could show (see the unsupported items above)" : ""}.
            </div>
          )}
          {doc.findings.length > 0 && filtered.length === 0 && (
            <div className="mc-flist__empty faint small">
              No finding matches the filter.{" "}
              <button type="button" className="mc-link-btn" onClick={() => setFindingFilter({ verdicts: [], categories: [], query: "" })}>
                Clear filters
              </button>
            </div>
          )}
          {groups.map((g) => (
            <div key={g.key} className="mc-fgroup" role="group" aria-label={g.label}>
              {(groups.length > 1 || g.items.length > 1) && <div className="mc-fgroup__head">
                <span className="label">{g.kind !== "procedure" ? "At rest" : sequence(g) ? "Steps of" : "Movements"}</span>
                {sequence(g) && <span className="mono small ellipsis">{g.label}</span>}
              </div>}
              {g.head && g.items.length !== 1 && sequence(g) && <FindingRow f={g.head} depth={0} active={g.head.id === activeId} recorded={recorded} name={name} />}
              {g.items.map((it) => (
                <FindingRow key={it.finding.id} f={it.finding} depth={it.depth} active={it.finding.id === activeId} recorded={recorded} name={name} />
              ))}
            </div>
          ))}
        </div>
      </div>
      </details>
    </div>
  );
}

const FindingRow = memo(function FindingRow({
  f,
  depth,
  active,
  recorded,
  name,
}: {
  f: Finding;
  depth: number;
  active: boolean;
  recorded: boolean;
  name: (key: string) => string;
}) {
  const m = f.margin;
  const margin = marginText(f), told = deciding(f);
  const codes = f.reasons.filter((r) => r.code).map((r) => r.code);
  return (
    <div
      id={`f-${f.id}`}
      data-fid={f.id}
      role="option"
      aria-selected={active}
      className={cx("mc-frow", active && "is-active", !recorded && `mc-frow--${f.verdict.toLowerCase()}`)}
      style={{ paddingLeft: 8 + depth * 12 }}
      onClick={() => selectFinding(f.id)}
    >
      <div className="mc-frow__line1">
        <VerdictBadge verdict={f.verdict} size="xs" short conditional={isConditional(f)} recorded={recorded} tip={verdictTip(f)} />
        <span className="mc-frow__id ellipsis" data-tip={`${f.headline}\n${f.id}`}>
          {findingLabel(f)}
        </span>
        {margin && (
          <span
            className="mc-frow__margin num"
            data-tip={told?.value != null ? tellOne(told, name) : provenWhere(f) ? `Proven, ${provenWhere(f)}` : m?.json_path ? `result JSON: ${m.json_path}` : undefined}
          >
            {margin}
          </span>
        )}
      </div>
      <div className="mc-frow__line2">
        <span className="ellipsis" data-tip={f.parts.length ? f.parts.map(name).join(", ") : undefined}>
          {f.aspect === "procedure" ? "Steps in order" : kindText(f.kind)}{isOptional(f) ? " · not required" : ""}
          {f.aspect && f.aspect !== "operation" && f.aspect !== "procedure" && f.aspect !== f.kind
            ? ({ nominal: "", tolerance: " · with tolerances" }[f.aspect] ?? ` · ${f.aspect}`)
            : ""}
          
          {!f.operation && f.parts.length
            ? ` · ${f.parts.slice(0, 2).map(name).join(", ")}${f.parts.length > 2 ? "…" : ""}`
            : ""}
        </span>
        {codes.length > 0 && (
          <span className="mc-frow__codes" data-tip={codes.join("\n")}>
            {codes.length === 1 ? (
              <Code tone={f.verdict === "INCONCLUSIVE" ? "warn" : undefined}>{codes[0]}</Code>
            ) : (
              <Code>{codes.length} codes</Code>
            )}
          </span>
        )}
      </div>
    </div>
  );
});

/** phase 13 (F1): why a finding is not PASS, by kind of evidence (display only: derived from verdict and codes). */
function CategoryChips({ findings }: { findings: Finding[] }) {
  const filter = useStore((s) => s.findingFilter);
  const cats = filter.categories ?? [];
  const counts = new Map<FindingCategory, number>();
  for (const f of findings) {
    const c = findingCategory(f);
    counts.set(c, (counts.get(c) ?? 0) + 1);
  }
  // an active filter is always drawn (with its count, possibly 0) so it can never hide findings invisibly (lane Q D2)
  const present = ISSUE_CATEGORIES.filter((c) => (counts.get(c) ?? 0) > 0 || cats.includes(c));
  if (!present.length) return null;
  const toggle = (c: FindingCategory) =>
    setFindingFilter({ categories: cats.includes(c) ? cats.filter((x) => x !== c) : [...cats, c] });
  return (
    <div className="mc-chips mc-catchips" role="group" aria-label="Filter by kind of issue">
      <span className="faint small">why not PASS</span>
      {present.map((c) => (
        <button
          key={c}
          type="button"
          className={cx("mc-chip mc-catchip", `mc-catchip--${c}`, cats.includes(c) && "is-on")}
          aria-pressed={cats.includes(c)}
          data-tip={`${CATEGORY_INFO[c].label}: ${CATEGORY_INFO[c].explain}\n(Display grouping from the verdict and reason codes; verdicts are the checker's.)`}
          onClick={() => toggle(c)}
        >
          {CATEGORY_INFO[c].short} <span className="num">{counts.get(c) ?? 0}</span>
        </button>
      ))}
    </div>
  );
}

/** A replay report re-measures a result's witnesses; it carries no design verdict (never shown as PASS). */
function ReplayBlock({ doc }: { doc: EvidenceDoc }) {
  const r = doc.replay as {
    result?: { file?: string };
    summary?: { witnesses?: number; agree?: number; disagree?: number; not_replayable?: number; note?: string | null };
    witnesses?: { id: string; kind?: string; status?: string; item?: string }[];
  };
  const sm = r?.summary ?? {};
  return (
    <div className="mc-replay">
      <div className="row">
        <span className="mc-tag">replay</span>
        <span className="small muted">re-measures the witnesses of a result; no design verdict</span>
      </div>
      {r?.result?.file && (
        <div className="row small">
          <span className="faint">of</span>
          <button
            type="button"
            className="mc-link-btn ellipsis"
            data-tip={r.result.file}
            onClick={() => void openEvidence(r.result!.file!)}
          >
            {r.result.file.split("/").pop()}
          </button>
        </div>
      )}
      <div className="small num">
        {sm.witnesses ?? 0} witnesses · {sm.agree ?? 0} agree · {sm.disagree ?? 0} disagree · {sm.not_replayable ?? 0}{" "}
        not replayable
      </div>
      {sm.note && <div className="faint small">{sm.note}</div>}
      <ul className="mc-replay__list">
        {(r?.witnesses ?? []).map((w) => (
          <li key={w.id} data-tip={w.item}>
            <Code tone={w.status === "agree" ? undefined : "warn"}>{w.status ?? "?"}</Code>
            <span className="mono small ellipsis">{w.id}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The result's HTML report: open it when it exists next to the JSON, else write one with `motioncheck report`. */
function ReportButton({ path }: { path: string }) {
  const html = useStore((s) => s.docReports[path]);
  const running = useStore((s) =>
    s.jobs.some(
      (j) =>
        j.kind === "report" && (j.state === "queued" || j.state === "running") && (j.request as { result?: string } | undefined)?.result === path,
    ),
  );
  if (html === undefined) return null;
  if (html)
    return (
      <IconButton
        icon={ExternalLink}
        size="sm"
        label="Open the HTML report (new tab)"
        tip={`Open ${html.split("/").pop()} in a new tab`}
        onClick={() => openReport(html)}
      />
    );
  return (
    <JobIconButton
      icon={FileText}
      size="sm"
      label="Write an HTML report for this result"
      tip="No HTML report next to this result: make one (motioncheck report; opens in a new tab when written)"
      disabledReason={running ? "a report job is running" : null}
      onClick={() => makeReport(path)}
    />
  );
}
