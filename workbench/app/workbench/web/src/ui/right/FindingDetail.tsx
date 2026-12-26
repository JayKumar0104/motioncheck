/** A finding for a designer: what happens in one sentence, how much room there is, is needed and is missing, the two places to look at, and what to
 * do. What the checker wrote (codes, margins, poses, faces, JSON paths) is folded under *Technical evidence*, complete. */
import { Witnesses } from "../workflow/Witness";
import { ChevronLeft, ChevronRight, Crosshair, FilePlus2, Focus, Pencil, SquareScissors } from "lucide-react";
import type { EvidenceDoc, Finding, Statement } from "../../contract";
import {
  activeMotion,
  comparisonNotCurrent,
  docBinding,
  focusPoint,
  isolate,
  selectFace,
  selectFinding,
  selectSolids,
  setMotionValue,
  setRightTab,
  setSection,
  showEvent,
  shownStanding,
  useStore,
  viewedEvent,
  viewStandardAt,
} from "../../store";
import { useResultNames } from "../lib/names";
import { useRecorded } from "../lib/recorded";
import { CATEGORY_INFO, findingCategory } from "../../store/findingCategory";
import { eventText, findingSolids, locationText, marginIsBound, motionForFinding, pairText, poseOwner } from "../../store/logic";
import { isConditional } from "../../store/tracks";
import { agrees, alsoFailing, answers, askedFor, cardOf, deciding, inView, isFixed, isGap, liveCard, marginFits, NO_ANSWER, ofText, samePair, sameThing, spotOf, statementsOf, tellOne, type Card } from "../../workflow/statement";
import { betweenText, coverText, firstWord, foundText, headline, helps, kindText, openText, overlapFacts, places, sentence, smallWord, sourceNow, sourceOf, spanText, stretches, stretchText, wayText, wholeWay, worstFirst } from "../../workflow/story";
import { whyNone } from "../../workflow/trial";
import { coverageText, kept, provenWhere } from "../../workflow/coverage";
import { limitingView } from "../dock/chartData";
import { homeText, shellPath } from "../../workflow/product";
import { checkOrder, comparisonFiles, designName, findingLabel, halfWords, halvesOf, homeEvent, isOptional, isSetup, statedFinding } from "../../store/logic";
import { limitingItems } from "../../workflow/pairs";
import { common, rowMeaning, rowOpen, sameCheckIn, sidesOf } from "../../workflow/compared";
import { startEdit, useAuthoring } from "../../authoring/store";
import { useCommand } from "../shell/useCommand";
import { verdictTip } from "../lib/labels";
import { fmtDeg, fmtGap, fmtLowerMm, fmtMm, fmtParam, fmtSpan, fmtXyz, noGap, verdictKey } from "../../format";
import { Button, Code, IconButton, JsonNum, SectionLabel, VerdictBadge } from "../controls/controls";
import { Disclosure } from "../controls/overlays";
import { useShallow } from "zustand/react/shallow";

function statusTone(status: string): string | undefined {
  const k = verdictKey(status);
  return k === "NOT_RUN" ? undefined : k.toLowerCase();
}

export function FindingDetail({ f, doc }: { f: Finding; doc: EvidenceDoc }) {
  const model = useStore((s) => s.model);
  const motion = motionForFinding(doc, f);
  const keys = new Set(model?.info.solids.map((s) => s.key) ?? []);
  const labelOf = useResultNames();
  const recorded = useRecorded(doc.source.path);
  const m = f.margin;
  const hasMargin =
    m &&
    (m.value_mm != null || m.requirement_mm != null || m.margin_mm != null || m.proved_mm != null || m.proved_withheld || m.pair_bound != null);
  const owner = f.at ? poseOwner(f, motion, labelOf) : null;
  const where = spotOf(f, motion), halves = halvesOf(doc.findings, f), half = statedFinding(doc.findings, f) === f ? undefined : halves.find((h) => h.finding === f);
  // the advice for a step that only its tolerances break stands with that half
  const told = half || f.changes?.length || f.change ? f : (halves.find((h) => h.verdict === "FAIL" && h.finding.changes?.length)?.finding ?? f);
  const roleOf = new Map<string, string>();
  for (const k of motion?.moving ?? []) roleOf.set(k, "moving");
  for (const fr of f.faces ?? []) if (!roleOf.has(fr.solid)) roleOf.set(fr.solid, fr.role);
  const involved = findingSolids(f, motion).filter((k) => keys.has(k));
  const revise = useCommand("revise");
  const project = useStore((s) => s.project);
  const check = useAuthoring((s) => s.doc?.checks.find((c) => (f.operation ? c.id === f.operation && c.procedure === f.procedure : c.id === f.requirement_id)));

  return (
    <div className="mc-detail">
      <div className="mc-detail__head">
        <div className="row">
          {/* a half of a check is a statement of its own, in words: no verdict of the whole stands over its numbers (test set C, 19) */}
          {half ? <b className="mc-detail__half" data-testid="half">{half.text[0].toUpperCase() + half.text.slice(1)}</b> : <VerdictBadge verdict={f.verdict} size="md" tip={verdictTip(f)} conditional={isConditional(f)} recorded={recorded} />}
          <span className="mc-detail__design ellipsis" data-tip={`Checked was ${designName(doc)}`}>{designName(doc)}</span>
          <Neighbours doc={doc} id={f.id} />
        </div>
        <h3 className="mc-detail__headline">{findingLabel(f)}</h3>
        <p className="muted small">
          {kindText(f.kind)}
          {f.aspect === "tolerance" ? ", with tolerances" : halves.length && f.aspect === "nominal" ? ", as drawn" : ""}
        </p>
        {halves.length > 0 && (
          <p className="muted small" data-testid="halves">
            {halves.map((h, i) => (
              <span key={h.text}>
                {i > 0 && "; "}
                {h.finding === f ? h.text : <button type="button" className="mc-link-btn" onClick={() => selectFinding(h.finding.id)}>{h.text}</button>}
              </span>
            ))}
          </p>
        )}
        <Say f={f} motion={motion} labelOf={labelOf} />
        {f.aspect !== "procedure" && !isSetup(f) && <Covered f={f} labelOf={labelOf} />}
        {isOptional(f) && <p className="mc-note" data-testid="optional">This step is not required: it decides nothing for the whole.</p>}
        {isConditional(f) && (
          <p className="mc-note">
            {f.conditional_note ?? "This verdict depends on a step before it that is not met."} It is still the checker's {f.verdict}.
          </p>
        )}
      </div>

      <Room f={f} labelOf={labelOf} cover={halves.length && f.aspect === "nominal" ? "These numbers are of the parts as drawn." : coverText(f, doc)} recorded={recorded} />

      <div className="mc-detail__sec mc-stack">
        <Look f={f} involved={involved} motionDir={motion?.translation?.direction ?? null} />
        <Helps f={told} motion={motion} labelOf={labelOf} />
        <NextSteps f={f} />
        {check?.editable && <Button icon={Pencil} onClick={() => startEdit(check)}>Edit this check…</Button>}
      </div>
      <PreviousRevision f={f} />

      <details className="mc-evidence" data-testid="evidence">
        <summary>Technical evidence</summary>
      <InView f={f} labelOf={labelOf} />
      {f.reasons.length > 0 && (
        <div className="mc-detail__sec">
          <SectionLabel>Reasons</SectionLabel>
          <ul className="mc-reasons">
            {f.reasons.map((r, i) => (
              <li key={i} data-tip={r.json_path ? `result JSON: ${r.json_path}` : undefined}>
                <div className="row">
                  <Code tone={statusTone(r.status)}>{r.code || "(no code)"}</Code>
                  {r.status && <span className="faint small">{r.status}</span>}
                  {r.moving && r.obstacle && <span className="faint small">{pairText([r.moving, r.obstacle], labelOf)}</span>}
                </div>
                <div className="small">{r.message}</div>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="mc-detail__sec">
        <CategoryLine f={f} />
        <SectionLabel>Requirement</SectionLabel>
        {f.basis && <div className="small muted">{f.basis}</div>}
        <dl className="mc-kv">
          <dt>id</dt>
          <dd className="small mc-path">{f.id}</dd>
          {f.json_path && (
            <>
              <dt>in the result</dt>
              <dd><code className="mc-path">{f.json_path}</code></dd>
            </>
          )}
          <dt>file</dt>
          <dd><code className="mc-path">{homeText(doc.source.path)}</code></dd>
          <dt>measure again</dt>
          <dd><code className="mc-path">bin/motioncheck replay {shellPath(doc.source.path)}</code></dd>
        </dl>
      </div>
      <Witnesses doc={doc} f={f} />
      <AspectVerdicts f={f} recorded={recorded} />

      <Compared f={f} motion={motion} labelOf={labelOf} />
      {(hasMargin || f.band_mm != null) && <EngineeringMargin f={f} doc={doc} labelOf={labelOf} />}

      {(f.at || motion) && (
        <div className="mc-detail__sec">
          <SectionLabel>Pose</SectionLabel>
          <dl className="mc-kv">
            {f.at && (
              <>
                <dt data-tip="The recorded pose of this event and pair, whatever the view shows">{owner!.event}</dt>
                <dd data-testid="pose-row">
                  <span className="num">
                    {f.at.param} = {fmtParam(f.at.value, f.at.unit)}
                  </span>
                  {f.at.bracket && (
                    <span
                      className="num faint"
                      data-tip="Bracket from the result JSON: the failure lies between these values"
                    >
                      {" "}
                      between {fmtSpan(f.at.bracket, f.at.unit, 3, motion ? [motion.param.min, motion.param.max] : undefined).join(" and ")}
                    </span>
                  )}
                  {owner!.pair && <div className="small faint">{owner!.pair}</div>}
                  {f.at.scenario && <div className="small faint">{f.at.scenario.text}</div>}
                </dd>
              </>
            )}
            {motion && (
              <>
                <dt>motion</dt>
                <dd className="small">
                  {motion.kind} · {motion.param.name} {fmtParam(motion.param.min, motion.param.unit)} →{" "}
                  {fmtParam(motion.param.max, motion.param.unit)}
                </dd>
              </>
            )}
          </dl>
        </div>
      )}

      {where?.xyz_mm && (
        <div className="mc-detail__sec">
          <SectionLabel>Where</SectionLabel>
          <div className="row">
            <JsonNum path={where.json_path}>{fmtXyz(where.xyz_mm)}</JsonNum>
            <span className="spacer" />
            <Button
              size="sm"
              icon={Crosshair}
              onClick={() => focusPoint(where.xyz_mm!)}
              tip="Centre the view on this point"
            >
              Focus
            </Button>
          </div>
          {locationText(where, motion, labelOf) && (
            <div className="small" data-testid="where-of">
              {locationText(where, motion, labelOf)}
              {where.source === "dimension" && <span className="faint"> · where the checker measured its suggested change</span>}
            </div>
          )}
          {where.mover_xyz_mm && (
            <div className="small faint">
              on the mover: <span className="num">{fmtXyz(where.mover_xyz_mm)}</span>
            </div>
          )}
        </div>
      )}

      {f.state && (f.state.id || f.state.removed?.length || f.state.posed?.length) ? (
        <div className="mc-detail__sec">
          <SectionLabel>Evaluation state</SectionLabel>
          <dl className="mc-kv">
            {f.state.id && (
              <>
                <dt>state</dt>
                <dd className="mono">{f.state.id}</dd>
              </>
            )}
            <dt>present</dt>
            <dd className="small">{f.state.present === "*" ? "every solid" : `${f.state.present.length} solids`}</dd>
            {f.state.removed?.length > 0 && (
              <>
                <dt>removed</dt>
                <dd className="small">{f.state.removed.map(labelOf).join(", ")}</dd>
              </>
            )}
            {f.state.posed?.map((p, i) => (
              <span key={i} style={{ display: "contents" }}>
                <dt>posed</dt>
                <dd className="small">
                  {p.solids.map(labelOf).join(", ")}
                  {p.angle_deg != null && <span className="num"> at {fmtDeg(p.angle_deg)}</span>}
                  {p.hinge && <span className="faint"> ({p.hinge})</span>}
                </dd>
              </span>
            ))}
          </dl>
        </div>
      ) : null}

      {f.changes?.some((c) => c.checker_text && c.checker_text !== c.text) && (
        <div className="mc-detail__sec">
          <SectionLabel>The checker's own suggestion</SectionLabel>
          <p className="small muted">It names only what is missing. A PASS needs a little more, so the amount above is larger.</p>
          <ul className="mc-bullets small">
            {f.changes.filter((c) => c.checker_text && c.checker_text !== c.text).map((c) => <li key={c.item}>{c.checker_text}</li>)}
          </ul>
        </div>
      )}

      {(f.parts.length > 0 || f.faces.length > 0) && (
        <div className="mc-detail__sec">
          <SectionLabel>Parts and faces</SectionLabel>
          <ul className="mc-partlist">
            {f.parts.map((k) => (
              <li key={k}>
                <button
                  type="button"
                  className="mc-partlist__btn"
                  disabled={!keys.has(k)}
                  data-tip={keys.has(k) ? k : `${k} is not in the loaded model`}
                  onClick={() => {
                    selectSolids([k]);
                    setRightTab("inspector");
                  }}
                >
                  <span className={`mc-role mc-role--${roleOf.get(k) ?? "base"}`} aria-hidden />
                  <span className="ellipsis">{labelOf(k)}</span>
                  <span className="faint small">{roleOf.get(k) ?? ""}</span>
                </button>
              </li>
            ))}
            {f.faces.map((fr, i) => (
              <li key={`f${i}`}>
                <button
                  type="button"
                  className="mc-partlist__btn"
                  disabled={!keys.has(fr.solid)}
                  data-tip={`${fr.solid} face ${fr.face_index}${fr.label ? ` (${fr.label})` : ""}${(fr as { index_note?: string }).index_note ? `\n${(fr as { index_note?: string }).index_note}` : ""}`}
                  onClick={() => {
                    selectFace(fr.solid, fr.face_index);
                    setRightTab("inspector");
                  }}
                >
                  <span
                    className={`mc-role mc-role--${/^datum /.test(fr.label ?? "") ? "datum" : `face-${f.verdict === "FAIL" ? "fail" : "limiting"}`}`}
                    aria-hidden
                  />
                  <span className="ellipsis">
                    {labelOf(fr.solid)} · face <span className="num">{fr.face_index}</span>
                  </span>
                  <span className="faint small">{fr.label ?? fr.role}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {((f.claims?.length ?? 0) > 0 || (f.not_claimed?.length ?? 0) > 0) && (
        <div className="mc-detail__sec">
          {f.claims && f.claims.length > 0 && (
            <Disclosure title="Claims" count={f.claims.length}>
              <ul className="mc-bullets small">
                {f.claims.map((c, i) => (
                  <li key={i}>{c}</li>
                ))}
              </ul>
            </Disclosure>
          )}
          {f.not_claimed && f.not_claimed.length > 0 && (
            <Disclosure title="Not claimed" count={f.not_claimed.length}>
              <ul className="mc-bullets small muted">
                {f.not_claimed.map((c, i) => (
                  <li key={i}>{c}</li>
                ))}
              </ul>
            </Disclosure>
          )}
        </div>
      )}
      </details>
      {project && f.verdict !== "PASS" && (
        <div className="mc-detail__next">
          <Button icon={FilePlus2} variant="primary" {...revise} tip="Choose the revised export: the same requirements are checked again and compared with this result">
            Check a revised STEP…
          </Button>
        </div>
      )}
    </div>
  );
}

/** Which parts were looked at, and which were not: a PASS says nothing about a part that the check leaves out (package review of rc4, W1). */
function Covered({ f, labelOf }: { f: Finding; labelOf: (k: string) => string }) {
  const c = coverageText(f.coverage, labelOf);
  return (
    <div className="small muted" data-testid="coverage">
      {c.against}{c.stop && <> <span data-testid="end-stop">{c.stop}</span></>}{c.left && <> <b data-testid="not-checked">{c.left}</b></>}
      {c.all && (
        <details className="mc-settled">
          <summary>All of these parts</summary>
          <ul>
            <li><b>Against ({c.all.against.length}): </b>{c.all.against.join(", ")}</li>
            {c.all.left.length > 0 && <li><b>Not checked ({c.all.left.length}): </b>{c.all.left.join(", ")}</li>}
          </ul>
        </details>
      )}
    </div>
  );
}

/** A check without an answer: what to do about it, as the server says it (browser review of rc3, B5). */
function NextSteps({ f }: { f: Finding }) {
  const steps = f.verdict === "PASS" || f.verdict === "FAIL" || !Array.isArray(f.next_steps) ? [] : f.next_steps.filter((x) => typeof x === "string" && x);
  if (!steps.length) return null;
  return (
    <div className="mc-change" data-testid="next-steps">
      <b>What you can do</b>
      {steps.map((x) => <p key={x}>{x}</p>)}
    </div>
  );
}

/** What would help, pair by pair. A correction settles its own pair only, so a pair for which the result holds none is named with what still happens to it. */
function Helps({ f, motion, labelOf }: { f: Finding; motion: ReturnType<typeof motionForFinding>; labelOf: (k: string) => string }) {
  const shown = useStore(useShallow((s) => (s.activeFindingId === f.id ? (viewedEvent(s)?.pair ?? null) : null)));
  const list = helps(f, motion, labelOf, shown);
  if (!list.length) return null;
  const told = list.filter((h) => h.text), left = list.filter((h) => !h.text && !h.included);
  const pair = (h: (typeof list)[number]) => (h.pair ? pairText(h.pair, labelOf) : ""), still = left.map((h) => h.still).filter(Boolean);
  const several = new Set(list.map(pair)).size > 1; // four holes of one board are one pair of parts
  return (
    <div className="mc-change" data-testid="helps">
      <b>What would help</b>
      {told.map((h, i) => (
        <div key={i}>
          {h.pair && several && <h4>{pair(h)}</h4>}
          <p>{h.text}</p>
        </div>
      ))}
      {f.changes_note && <p data-testid="helps-note">{f.changes_note}</p>}
      {left.length > 0 && (
        <p className="mc-change__left" data-testid="helps-left">
          This settles {told.map(pair).filter(Boolean).join(" and ") || "what is named above"} only.{still.length > 0 && ` ${still.join("; ")}.`}
        </p>
      )}
      <small>
        {told.length > 1 ? "Every one of these has to be settled. " : ""}
        {told.some((h) => h.amount === "minimum") && `${told.some((h) => h.amount === "pass") ? "An amount without the words for a PASS" : "Such an amount"} only just reaches the minimum, and a PASS needs more. `}
        {told.some((h) => h.amount === "unknown") && "Whether such an amount is enough for a PASS is not recorded. "}
        Nobody has tried this suggestion: check the revised part.
      </small>
    </div>
  );
}

/** Previous and next check, what did not pass first. */
function Neighbours({ doc, id }: { doc: EvidenceDoc; id: string }) {
  const prev = useCommand("finding-prev"), next = useCommand("finding-next");
  const order = checkOrder(doc.findings);
  const i = order.findIndex((x) => x.id === id);
  if (order.length < 2 || i < 0) return null;
  return (
    <span className="mc-neighbours">
      <IconButton icon={ChevronLeft} size="sm" label="Previous check" kbd="[" {...prev} />
      <span className="small muted nowrap">{i + 1} of {order.length}</span>
      <IconButton icon={ChevronRight} size="sm" label="Next check" kbd="]" {...next} />
    </span>
  );
}

const cap = (t: string) => t[0].toUpperCase() + t.slice(1);
/** The three numbers of one row, under what they are of. */
function Numbers({ s, c, pair, labelOf }: { s: Statement | null; c: Card; pair: readonly string[] | null; labelOf: (k: string) => string }) {
  return (
    <>
      <div className="mc-room__pair small">
        {c.what && <div><b data-testid="quantity">{c.what}</b></div>}
        {(c.what && ofText(s)) || (pair?.length === 2 ? `${labelOf(pair[0])} to ${labelOf(pair[1])}` : c.what ? null : "Gap")}
      </div>
      <dl>
        <div><dt>Actual</dt><dd>{c.actual}</dd></div>
        {c.required && <div><dt>Required</dt><dd>{c.required}</dd></div>}
        {c.rest && <div className="mc-room__rest"><dt>{c.restName}</dt><dd>{c.rest}</dd></div>}
      </dl>
    </>
  );
}

/** How much room there is at the place on screen, how much is needed, how much is missing; and the two places worth going to. */
function Room({ f, labelOf, cover, recorded }: { f: Finding; labelOf: (k: string) => string; cover: string | null; recorded: boolean }) {
  const toFirst = useCommand("jump-ff"), toSmall = useCommand("jump-worst");
  const motion = useStore(activeMotion);
  const shown = useStore((s) => s.activeFindingId === f.id);
  const view = useStore(useShallow((s) => viewedEvent(s)));
  const pm = useStore((s) => s.poseMeasure);
  const bound = useStore((s) => docBinding(s).ok);
  const live = useStore((s) => s.connection === "ok");
  const value = useStore((s) => s.motionValue);
  if (!shown) return null;
  // one statement of the result, with its own limit; only where it has none of this place, what is measured here (workflow/statement.ts)
  const row = motion ? (view ? inView(f, view) : null) : deciding(f), home = motion ? homeEvent(f, motion) : null;
  // what decides without a position of its own (a tolerance case, a plug's room) stands first, wherever the parts are; beside its FAIL no gap that passes is shown at the place on screen
  const lead = motion && !home ? deciding(f) : null, ok = answers(f), first_ = lead && lead !== row ? cardOf(lead, ok) : null;
  const quiet = !!motion && f.verdict === "FAIL" && !home && row?.status === "PASS", s = quiet ? null : row;
  const pair = view?.pair ?? s?.between ?? null;
  const now = !quiet && pm?.status === "done" && pm.measurement && samePair(pm.pair, pair) && !s?.scenario && view?.kind !== "scenario" && (motion || isGap(s)) ? pm.measurement : null;
  const told = cardOf(s, ok), g = told ?? (now ? liveCard(now, askedFor(f, motion, pair, view, value), ok) : null);
  const open = ok ? null : <p className="mc-room__facts" data-testid="no-answer">{NO_ANSWER}</p>;
  const source = told ? sourceOf(s!, f, motion) : now ? sourceNow(now, live) : "";
  const again = told && now && isGap(s) ? `${sourceNow(now, live)}: ${fmtGap(now.distance_mm, now.overlap)}` : null;
  const { first, smallest, scenario } = places(f, motion);
  const facts = g?.actual === "overlap" ? overlapFacts(f, motion, pair) : null;
  // at the smallest measured gap: what is certain between the measured positions, or that nothing is
  const atSmall = !!motion && !!g && !facts && !!view?.exact && view.kind !== "first";
  const env = atSmall ? limitingView(motion!) : null;
  const least = env?.envelope && pair && env.pair?.join() === pair.join() ? Math.min(...env.envelope.map((p) => p[1])) : null;
  const here = (kind: string) => !!view?.exact && (view.kind === kind || (kind === "limiting" && view.kind === "worst"));
  return (
    <div className="mc-detail__sec mc-stack">
      {first_ && (
        <div className={first_.short ? "mc-room is-short" : "mc-room"} data-testid="room" data-tip={sourceOf(lead!, f, motion)}>
          <Numbers s={lead!} c={first_} pair={lead!.between} labelOf={labelOf} />
          {open}
          <small>{cap(sourceOf(lead!, f, motion))}</small>
          {cover && <small className="mc-room__facts" data-testid="cover">{cover}</small>}
        </div>
      )}
      {quiet ? null : g ? (
        <div className={g.short ? "mc-room is-short" : "mc-room"} data-testid={first_ ? "room-here" : "room"} data-tip={source}>
          <Numbers s={s} c={g} pair={pair} labelOf={labelOf} />
          {open}
          <small>{pm?.status === "running" && !told ? "Measuring at this position…" : cap(source)}</small>
          {again && <small className="mc-room__facts" data-testid="measured-again">{cap(again)}</small>}
          {facts && (facts.volume || facts.clear) && (
            <small className="mc-room__facts" data-testid="overlap-facts">
              Recorded by the run for the whole stretch{facts.volume ? `: ${facts.volume}` : ""}.{facts.clear ? ` ${facts.clear}.` : ""}
            </small>
          )}
          {atSmall && <small className="mc-room__facts" data-testid="between">{betweenText(recorded ? null : least, recorded, g!.restName === "Missing" ? g!.rest : null, motion!.curve?.partial && motion!.curve.covers ? spanText(motion!, ...motion!.curve.covers) : null)}</small>}
          {cover && !first_ && <small className="mc-room__facts" data-testid="cover">{cover}</small>}
        </div>
      ) : pm?.status === "running" ? (
        <p className="muted small">Measuring the gap at this position…</p>
      ) : !bound ? (
        <p className="mc-note">The view shows other geometry than this result's, so no gap is measured on it.</p>
      ) : null}
      {motion && (first || smallest || scenario) && (
        <div className="mc-places" role="group" aria-label="Go to">
          {scenario && (
            <Button active={here("scenario")} onClick={() => showEvent("scenario", scenario.mark.value)} tip={`${pairText(scenario.pair, labelOf)}, the tolerance case that decides. The parts are drawn without it`}>
              With tolerances <small>at {wayText(motion, scenario.mark.value)}</small>
            </Button>
          )}
          {first && (
            <Button active={here("first")} {...toFirst} kbd="J" tip={`${pairText(first.pair, labelOf)}, the first place where the requirement is not met`}>
              {firstWord(motion)} <small>at {wayText(motion, first.mark.value)}</small>
            </Button>
          )}
          {smallest && (
            <Button active={here("limiting")} {...toSmall} kbd="W" tip={`${pairText(smallest.pair, labelOf)}, the place with the least room compared with what is needed`}>
              {smallWord(motion, f)} <small>at {wayText(motion, smallest.mark.value)}</small>
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

/** What happens: the worst place and the first in one line; then every stretch of the way, the worst first, with what was not settled beside it. */
function Say({ f, motion, labelOf }: { f: Finding; motion: ReturnType<typeof motionForFinding>; labelOf: (k: string) => string }) {
  const list = f.verdict === "FAIL" && f.aspect !== "procedure" ? worstFirst(stretches(motion, f)) : [];
  if (!motion || !list.length) {
    const also = f.verdict === "FAIL" ? alsoFailing(f, labelOf) : [];
    return (
      <div className="mc-detail__say">
        <p data-testid="sentence">{sentence(f, motion, labelOf)}</p>
        {also.length > 0 && (
          <div data-testid="also">
            <p className="small muted">Not met, too:</p>
            <ul className="mc-bullets small">{also.slice(0, 6).map((x) => <li key={x}>{x}</li>)}</ul>
            {also.length > 6 && <p className="small muted">and {also.length - 6} more, under Technical evidence</p>}
          </div>
        )}
      </div>
    );
  }
  const head = headline(f, motion, labelOf);
  const settled = list.slice(0, 8).map((x) => ({ pair: x.pair, text: [foundText(motion, x), openText(motion, x)].filter(Boolean).join("; ") })).filter((x) => x.text);
  return (
    <div className="mc-detail__say" data-testid="sentence">
      {head && <p className="mc-detail__first" data-testid="headline">{head}</p>}
      <p className="muted">{wholeWay(motion)[0].toUpperCase() + wholeWay(motion).slice(1)}:</p>
      <ul className="mc-way">
        {list.slice(0, 8).map((s, i) => (
          <li key={i}>
            <button type="button" className={`mc-way__${s.kind}`} onClick={() => setMotionValue(s.overlap?.[0] ?? s.from)} data-tip="Go there">
              <span className="mc-way__mark" aria-hidden />
              {stretchText(motion, s, labelOf)}
            </button>
          </li>
        ))}
      </ul>
      {list.length > 8 && <p className="small muted">and {list.length - 8} more, in the plot</p>}
      {settled.length > 0 && (
        <details className="mc-settled" data-testid="settled">
          <summary>How this was settled</summary>
          <ul>
            {settled.map((x, i) => (
              <li key={i}>{x.pair ? <b>{pairText(x.pair, labelOf)}: </b> : null}{x.text}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

/** Everything that was held against a limit, row by row as the result has it: what it is, how much, the limit, and where. */
function Compared({ f, motion, labelOf }: { f: Finding; motion: ReturnType<typeof motionForFinding>; labelOf: (k: string) => string }) {
  const list = statementsOf(f).map((x) => ({ s: x, text: tellOne(x, labelOf) })).filter((x) => x.text !== null);
  if (!list.length) return null;
  return (
    <div className="mc-detail__sec" data-testid="compared">
      <SectionLabel>What was compared</SectionLabel>
      <ul className="mc-reasons">
        {list.slice(0, 60).map(({ s, text }, i) => (
          <li key={i} data-tip={`result JSON: ${s.row}`}>
            <div className="row">
              {answers(f) ? <Code tone={statusTone(s.status)}>{s.status}</Code> : <Code>measured</Code>}
              <span className="faint small">{s.role === "deciding" ? "deciding" : s.role === "first" ? "first violation" : ""}{s.at && motion ? ` ${s.begins ? "beginning " : ""}at ${wayText(motion, s.at.value)}` : ""}</span>
            </div>
            <div className="small">{text}</div>
          </li>
        ))}
      </ul>
      {list.length > 60 && <p className="small muted">and {list.length - 60} more, in the result</p>}
    </div>
  );
}

/** Operation findings carry per-aspect verdicts and prerequisite status (adapter extras). */
function AspectVerdicts({ f, recorded }: { f: Finding; recorded: boolean }) {
  const v = f.verdicts as Record<string, unknown> | undefined;
  const pre = typeof f.prerequisite_status === "string" ? f.prerequisite_status : null;
  const blocked = Array.isArray(f.blocked_by) ? (f.blocked_by as unknown[]).map(String) : [];
  // the verdict word is the check's; what holds as drawn and what with tolerances is said in words
  const both = typeof v?.tolerance === "string", aspects = v ? (["nominal", "tolerance", "overall"] as const).filter((k) => typeof v[k] === "string" && (both || k === "overall" || (k === "nominal" && typeof v.overall !== "string"))) : [];
  if (!aspects.length && !pre && !blocked.length) return null;
  return (
    <div className="mc-detail__sec">
      <SectionLabel>Verdicts</SectionLabel>
      <dl className="mc-kv">
        {aspects.map((k) => (
          <span key={k} style={{ display: "contents" }}>
            <dt>{both && k !== "overall" ? (k === "nominal" ? "as drawn" : "with tolerances") : k}</dt>
            <dd>
              {both && k !== "overall" ? halfWords(String(v![k])) : (
                <VerdictBadge verdict={String(v![k])} size="xs" recorded={recorded} tip={typeof v![`${k}_path`] === "string" ? `result JSON: ${String(v![`${k}_path`])}` : undefined} />
              )}
            </dd>
          </span>
        ))}
        {pre && (
          <>
            <dt>prerequisites</dt>
            <dd className="small">{pre}</dd>
          </>
        )}
        {blocked.length > 0 && (
          <>
            <dt>blocked by</dt>
            <dd className="small mono">{blocked.join(", ")}</dd>
          </>
        )}
      </dl>
    </div>
  );
}

/** Phase 17 (P6): the recorded event the view shows, by name: its highlighted pair is this one. */
function InView({ f, labelOf }: { f: Finding; labelOf: (k: string) => string }) {
  const motion = useStore(activeMotion);
  const exact = useStore((s) => viewedEvent(s)?.exact ?? false);
  const text = useStore((s) => {
    const v = viewedEvent(s);
    return v ? eventText(v, labelOf) : null;
  });
  const shown = useStore((s) => s.activeFindingId === f.id && docBinding(s).ok);
  if (!motion || !text || !shown) return null;
  return (
    <div className="mc-detail__sec small" data-testid="event-in-view">
      <div>
        <span className="faint">{exact ? "In view: " : "Between recorded poses; nearest: "}</span>
        {text}
      </div>
    </div>
  );
}

/** Phase 17: a second run, with every answer of the kernel proven, has another number, or could not prove one. */
export const SEARCHED_TIP =
  "What the checker's kernel found: an upper bound. Measured again, the parts come closer than this somewhere in this check, or how close they come could not be proven";
const FIXED_TIP = "Of a pair that no stated tolerance touches: it has less room than the worst case of the others, and is the same in every case";
const WITHHELD_TIP =
  "The result states a certified margin. It is shown only for an unaltered run of this Workbench whose own record supports it. The verdict above is what the checker wrote";
const withheldText = (why: string) => (
  <>
    withheld <div className="small" data-testid="certificate-withheld">{why}</div>
  </>
);

/**
 * Engineering margin (phase12/SPEC.md 7): every number is a field of the result (JSON path in the tooltip). A sampled
 * worst case is labelled as such and never as a bound; a suggested correction is labelled untested. Phase 17 (P4, P5): a
 * margin is certified only for every pair of the check together, a proven distance is named for its one pair, and a value
 * the checker only bounded is not written as measured.
 */
function EngineeringMargin({ f, doc, labelOf }: { f: Finding; doc: EvidenceDoc; labelOf: (k: string) => string }) {
  const m = f.margin ?? {};
  const why = whyNone(useStore(shownStanding));
  const tol = f.aspect === "nominal" ? doc.findings.find((x) => x.requirement_id === f.requirement_id && x.aspect === "tolerance") : undefined;
  const tm = f.aspect === "tolerance" ? f.margin : tol?.margin;
  const kind = (m.kind as string | undefined) ?? "";
  const fixed = isFixed(deciding(f)), sampledWorst = kind === "worst_checked_scenario" && !fixed;
  // only faces of the pair the numbers belong to; a datum face limits nothing
  const lim = (f.faces ?? []).filter(
    (x) => (x.role as string) !== "moving" && !/^datum /.test(x.label ?? "") && (!m.pair || m.pair[1] === x.solid),
  );
  const whose = m.role ? `${m.role.replace("_", " ")} pair` : "limiting";
  const scenario = (f.aspect === "tolerance" ? f.scenario : tol?.scenario) as Record<string, unknown> | string | undefined;
  const scenarioText = typeof scenario === "string" ? scenario : scenario ? JSON.stringify(scenario) : null;
  const rows: [string, React.ReactNode, string?][] = [];
  const num = (v: number | null | undefined, signed = false, lower = false) =>
    v == null ? null : (
      <JsonNum path={m.json_path} className={signed && v < 0 ? "mc-neg" : undefined}>
        {lower ? fmtLowerMm(v, { signed }) : fmtMm(v, { signed })}
      </JsonNum>
    );
  const where = provenWhere(f), motion = motionForFinding(doc, f), whole = !motion || kept(f, motion) === "all";
  const held = (n: React.ReactNode, at: unknown) => (typeof at === "string" && at ? <>{n} <span className="small muted">({at})</span></> : n);
  const bounded = marginIsBound(m), fits = marginFits(f); // else its numbers are of several rows: what was compared stands above, row by row
  if (fits && m.requirement_mm != null) rows.push(["required", num(m.requirement_mm), "The declared floor or limit"]);
  if (fits && m.value_mm != null)
    rows.push(
      m.upper_bound
        ? [
            "at most",
            <>
              {num(m.value_mm)}
              {m.searched_note && !m.proved_withheld && (
                <div className="small" data-testid="searched-note">
                  {m.searched_note}
                </div>
              )}
            </>,
            m.searched ? SEARCHED_TIP : "Above what the checker measures exactly: an upper bound, not a measured clearance",
          ]
        : [sampledWorst ? "worst checked" : "measured", noGap(m.value_mm) ? <span data-testid="no-gap">{fmtGap(m.value_mm, m.overlap)}</span> : num(m.value_mm), sampledWorst ? "Value in the worst checked scenario (sampled: not a bound)" : "The distance the checker measured (nominal geometry), rounded to nearest: 6 decimals"],
    );
  if (fits && m.margin_mm != null && answers(f))
    rows.push(
      m.basis === "suggested_change"
        ? ["remaining", <>{num(m.margin_mm, true)} <span className="faint small">overlap + requirement</span></>, "The change the checker computed for this pair: its overlap plus the requirement, as a negative margin (not measured minus required)"]
        : [
            m.searched ? "remaining, at most" : bounded ? "remaining, at least" : "remaining",
            m.overlap && typeof m.overlap_mm !== "number" ? <span data-testid="depth">not known: the depth of the overlap is not recorded</span> : bounded ? held(num(m.margin_mm, true, bounded), where) : num(m.margin_mm, true, bounded),
            m.overlap
              ? "Measured value minus the requirement says nothing about parts that are inside each other"
              : bounded
              ? "The least gap of the boxes around the parts, minus the requirement: no distance was measured"
              : fixed
              ? FIXED_TIP
              : m.role
                ? "Worst evaluated margin of the pair named below, over the operation: another pair may have a smaller one"
                : sampledWorst
                  ? "Margin in the worst checked scenario: a sample, not a guaranteed bound"
                  : "Measured value minus the requirement (negative: violated)",
          ],
    );
  // the record has 6 decimals: said wherever a number is called proven (review rc2, W-P); such a number is only rounded down
  const rounded = doc.precision ? `. ${doc.precision.note}` : "";
  if (m.proved_mm != null) {
    const n = m.proved_scope;
    rows.push([
      "certified margin ≥",
      held(num(m.proved_mm, true, true), where),
      (where
        ? `A lower bound on the remaining margin that the checker proved (from the result JSON), ${where}; there clearance ≥ requirement + this value, before the declared numerical allowance`
        : !whole
        ? "A lower bound on the remaining margin that the checker proved (from the result JSON), before the declared numerical allowance. For which part of the way it holds is not recorded"
        : "A lower bound on the remaining margin that the checker proved over the whole stroke or range (from the result JSON); clearance ≥ requirement + this value, for every pair of the check, before the declared numerical allowance") +
        (n
          ? ` (the least over ${n.pairs} pairs: ${n.evaluated} evaluated, ${n.pruned} clear by bounding box${n.contact_pairs ? `; ${n.contact_pairs} declared contact(s) have their own certificates` : ""})`
          : "") +
        rounded,
    ]);
  } else if (m.proved_withheld)
    rows.push(["certified margin", withheldText(why ?? m.proved_withheld), WITHHELD_TIP]);
  if (m.pair_bound)
    rows.push([
      "proven distance ≥",
      <>
        <JsonNum path={m.pair_bound.json_path}>{fmtLowerMm(m.pair_bound.distance_mm)}</JsonNum>{" "}
        <span className="faint small">{pairText(m.pair_bound.pair, labelOf)} only</span>
      </>,
      "A distance, not a margin: proven for this one pair over the whole stroke, after the declared numerical allowance" + rounded,
    ]);
  if (tm && f.aspect === "nominal") {
    if (tm.margin_mm != null) rows.push(isFixed(tol && deciding(tol)) ? ["least with tolerances", <span className="num">{fmtMm(tm.margin_mm as number, { signed: true })}</span>, FIXED_TIP] : ["worst tolerance case", <span className="num">{fmtMm(tm.margin_mm as number, { signed: true })}</span>, "Worst checked scenario of the tolerance analysis (sampled: not a bound)"]);
    if (tm.proved_mm != null) rows.push(["tolerance margin ≥", held(<span className="num">{fmtLowerMm(tm.proved_mm as number, { signed: true })}</span>, tm.proved_where), "Proved lower bound on the margin over every tolerance combination" + rounded]);
    else if (tm.proved_withheld) rows.push(["tolerance margin", withheldText(why ?? tm.proved_withheld), WITHHELD_TIP]);
  }
  if (f.band_mm != null) rows.push(["uncertainty", <span className="num">± {fmtMm(f.band_mm)}</span>, "The requirement's band: values within it of the floor are INCONCLUSIVE, never PASS"]);
  return (
    <div className="mc-detail__sec">
      <SectionLabel right={kind && (kind !== "at_least" || bounded) ? <span className="faint small">{(fixed ? "in every tolerance case" : kind.replace(/_/g, " "))}</span> : undefined}>Engineering margin</SectionLabel>
      <dl className="mc-kv">
        {rows.map(([k, v, tip]) => (
          <span key={k} style={{ display: "contents" }}>
            <dt data-tip={tip}>{k}</dt>
            <dd>{v}</dd>
          </span>
        ))}
        {fits && (m.label || m.pair || lim.length > 0) && (
          <>
            <dt data-tip={m.role ? "The numbers above are this pair's" : "The pair (or hole) with the smallest margin: the numbers above are its numbers"}>
              {whose}
            </dt>
            <dd className="small" data-testid="margin-pair">
              {m.label || m.pair ? (
                <span>
                  {m.pair && !String(m.label ?? "").includes("(") ? pairText(m.pair, labelOf) : String(m.label)}
                  {m.stage ? `, ${m.stage.replace(/_/g, " ")}` : ""}
                  {m.scenario ? <span className="faint"> ({m.scenario.text})</span> : null}
                </span>
              ) : null}
              {lim.length > 0 && <span className="faint"> {lim.slice(0, 3).map((x) => `${labelOf(x.solid)} f${x.face_index}`).join(", ")}</span>}
            </dd>
          </>
        )}
        {scenarioText && (
          <>
            <dt data-tip="The combination of tolerance values that gave the worst checked margin (a sample, not a bound)">worst scenario</dt>
            <dd className="small mono ellipsis" data-tip={scenarioText}>
              {scenarioText}
            </dd>
          </>
        )}
      </dl>
    </div>
  );
}


/** phase 13 (F1): what kind of evidence stands behind a non-PASS (display only; the verdict is the checker's). */
function CategoryLine({ f }: { f: Finding }) {
  const c = findingCategory(f);
  if (c === "proved" || c === "not_run") return null;
  const info = CATEGORY_INFO[c];
  return (
    <div className="mc-catline" data-tip="Grouping derived from the checker's verdict and reason codes, for navigation only">
      <span className="mc-catbadge">{info.label}</span>
      <span className="small muted">{info.explain}</span>
    </div>
  );
}

/** Two ways to see into a tight place: a cut through it, at the position it was recorded at, and the involved parts alone. */
function Look({ f, involved, motionDir }: { f: Finding; involved: string[]; motionDir: number[] | null }) {
  const model = useStore((s) => s.model);
  const isolated = useStore((s) => s.isolated);
  const section = useStore((s) => s.section);
  const pm = useStore((s) => s.poseMeasure);
  const bound = useStore((s) => docBinding(s).ok);
  const near = useStore((s) => viewedEvent(s)?.pair ?? null);
  const cutOff = useCommand("section").disabledReason;
  // the gap on screen; without one, the place that the result names, at its own position
  const spot = spotOf(f, useStore(activeMotion));
  const gap = pm?.status === "done" ? pm.measurement : null;
  const p = gap?.point_a_mm ?? spot?.xyz_mm ?? null;
  if (!model || !bound || (!p && involved.length < 1)) return null;
  const best = motionDir ? ([0, 1, 2] as const).reduce((a, b) => (Math.abs(motionDir[b]) < Math.abs(motionDir[a]) ? b : a), 0 as 0 | 1 | 2) : 1;
  const gapDir = gap ? gap.point_b_mm.map((x, i) => Math.abs(x - gap.point_a_mm[i])) : null;
  // the cut has to hold the gap and, if it can, the way
  const axis = gapDir && Math.max(...gapDir) > 1e-6 ? ([0, 1, 2] as const).reduce((a, b) => (gapDir[b] + Math.abs(motionDir?.[b] ?? 0) * 1e-3 < gapDir[a] + Math.abs(motionDir?.[a] ?? 0) * 1e-3 ? b : a), 0 as 0 | 1 | 2) : best;
  const cut = () => {
    if (section.enabled) return setSection({ enabled: false });
    if (!p) return;
    const at = gap ? undefined : (spot?.value ?? (spot?.pair ? undefined : f.at?.value));
    if (at !== undefined && f.motion_id) setMotionValue(at);
    setSection({ enabled: true, axis, offset_mm: p[axis], flip: false });
    viewStandardAt(axis === 0 ? "right" : axis === 1 ? "back" : "top", p, gap?.distance_mm); // against the normal, at the cut face
  };
  const pair = (near ?? involved).filter((k) => involved.includes(k));
  const alone = !!isolated && pair.length > 0 && isolated.length === pair.length && pair.every((k) => isolated.includes(k));
  return (
    <div className="row mc-look">
      {p && <Button size="sm" icon={SquareScissors} active={section.enabled} disabledReason={cutOff} onClick={cut} tip="Cut the model open at the gap. Drawing only: the numbers stay the same">Section here</Button>}
      {pair.length > 0 && <Button size="sm" icon={Focus} active={alone} disabledReason={cutOff} onClick={() => isolate(alone ? null : pair)} tip="Show only the parts of this gap">{alone ? "Show the others" : pair.length > 1 ? "Only these parts" : "Only this part"}</Button>}
    </div>
  );
}

/** phase 13 (F2): the same requirement in an open revision comparison (copied from the comparison JSON). */
function PreviousRevision({ f }: { f: Finding }) {
  const labelOf = useResultNames();
  const docs = useStore((s) => s.docs);
  const stale = useStore((s) => s.stale);
  const activePath = useStore(s => s.activeDocPath);
  const rows = docs
    .filter((d) => d.comparison && d.source.path === activePath)
    .flatMap((d) => (d.comparison?.rows ?? []).map((r) => ({ r, d })))
    .filter(({ r }) => r.id === f.requirement_id || r.id === f.operation || r.id === `${f.procedure}/${f.operation}`);
  if (!rows.length) return null;
  const { r, d } = rows[rows.length - 1];
  // what decided on each side, with its own limit, as that result has it: never derived here (lane Q recheck; rc4)
  const { before: was, after: is } = r.statements ?? { before: null, after: null };
  const weak = comparisonNotCurrent(stale[d.source.path]), held = sameCheckIn(d.comparison!, r), v = sidesOf(r);
  const one = held && !!was && !!is && was.limit === is.limit && sameThing(was, is);
  const signed = (v: number) => `${v > 0 ? "+" : ""}${fmtMm(v)}`;
  return (
    <div className="mc-detail__sec">
      <SectionLabel right={<span className="faint small ellipsis">{comparisonFiles(d.comparison!, "before").map((x) => x.split("/").pop()).join(" + ")}</span>}>Previous revision</SectionLabel>
      <div className="small muted">{common(d.comparison!).first ?? weak.why}</div>
      <div className="row small">
        <VerdictBadge verdict={v.before ?? "NOT_RUN"} size="xs" prefix="before" recorded="stated" tip="From the comparison JSON" />
        <span className="faint">→</span>
        <VerdictBadge verdict={v.after ?? "NOT_RUN"} size="xs" prefix="after" recorded="stated" tip="From the comparison JSON" />
        {one && r.margin_delta_mm != null && limitingItems(r).same && <span className="num faint">Δmargin {signed(r.margin_delta_mm)}</span>}
      </div>
      {(was || is) && (
        <div className="small num" data-testid="previous-sides">
          {([["before", was, v.before], ["after", is, v.after]] as const).map(([k, x, verdict]) => (x && agrees(x, verdict) ? <div key={k}>{k}: {tellOne(x, labelOf)}</div> : null))}
        </div>
      )}
      <div className="small muted">{[rowMeaning(d.comparison!, r), rowOpen(d.comparison!, r)].filter(Boolean).join(" ")}</div>
    </div>
  );
}
