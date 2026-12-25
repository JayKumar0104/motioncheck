/**
 * Fastener cross-section (phase12/SPEC.md 5): an axisymmetric half-section drawn from the result's own `section`
 * primitives (mcdfma joint.section_data: nominal values, s along the axis head -> tip, r radial), mirrored about the
 * axis. Dimension bars are placed from those primitives and labelled with the engine's check values (nominal margin
 * and worst-case margin from the result JSON), never with numbers computed here.
 */
import type { DfmaCheck, DfmaJoint } from "../../authoring/types";

type Prim = Record<string, number | string | null | number[][] | undefined>;

const n = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

function checkFor(j: DfmaJoint, fam: string): DfmaCheck | undefined {
  return j.checks.find((c) => c.family === fam);
}

function fmt(s: string | null | undefined): string {
  if (s === null || s === undefined) return "—";
  const v = Number(String(s).replace("~", ""));
  return Number.isFinite(v) ? v.toFixed(3) : String(s);
}

export function FastenerSection({ j, height = 300 }: { j: DfmaJoint; height?: number }) {
  const prims = (j.section?.primitives ?? []) as Prim[];
  if (!prims.length) return <div className="faint small">This result has no section data for the joint.</div>;
  const screw = prims.find((p) => p.type === "screw");
  // extents
  let sMin = Infinity,
    sMax = -Infinity,
    rMax = 0;
  for (const p of prims) {
    for (const k of ["s0", "s1", "s_top", "s_tip", "s_mouth", "s_small", "s_bearing", "s_bottom"]) {
      const v = n(p[k]);
      if (v !== null) {
        sMin = Math.min(sMin, v);
        sMax = Math.max(sMax, v);
      }
    }
    for (const k of ["r_out", "r_head", "r", "r_mouth", "r_af"]) {
      const v = n(p[k]);
      if (v !== null) rMax = Math.max(rMax, v);
    }
  }
  const bottom = n(j.section?.bottom_s);
  if (bottom !== null) sMax = Math.max(sMax, bottom + 0.6);
  if (!Number.isFinite(sMin)) return null;
  const W = 300;
  const pad = 14;
  const dimW = 96; // right column for dimension labels
  const sc = Math.min((W - dimW - 2 * pad) / (2 * rMax), (height - 2 * pad) / (sMax - sMin));
  const cx = pad + rMax * sc;
  const y = (s: number) => pad + (s - sMin) * sc;
  const xr = (r: number) => r * sc;
  const rect = (r0: number, r1: number, s0: number, s1: number, cls: string, key: string, title?: string) => (
    <g key={key}>
      <rect x={cx + xr(r0)} y={y(Math.min(s0, s1))} width={xr(r1 - r0)} height={Math.abs(y(s1) - y(s0))} className={cls}>
        {title && <title>{title}</title>}
      </rect>
      <rect x={cx - xr(r1)} y={y(Math.min(s0, s1))} width={xr(r1 - r0)} height={Math.abs(y(s1) - y(s0))} className={cls} />
    </g>
  );
  const els: React.ReactNode[] = [];
  prims.forEach((p, i) => {
    const t = p.type;
    if (t === "layer") els.push(rect(n(p.r_in)!, n(p.r_out)!, n(p.s0)!, n(p.s1)!, "sec-layer", `L${i}`, `clamped layer ${p.part}`));
    else if (t === "female_pilot") {
      const s1 = n(p.s1)!;
      els.push(rect(n(p.r)!, n(p.r_out)!, n(p.s0)!, s1, "sec-female", `F${i}`, "female part: pilot bore"));
      els.push(rect(0, n(p.r_out)!, s1, s1 + 0.6, "sec-female", `Fb${i}`, "pilot bottom (material)"));
    } else if (t === "female_thread") {
      els.push(rect(n(p.r)!, n(p.r_out)!, n(p.s0)!, n(p.s1)!, "sec-female", `T${i}`, "threaded female part"));
      const sb = n(p.s_bottom);
      if (sb !== null) els.push(rect(0, n(p.r_out)!, sb, sb + 0.6, "sec-female", `Tb${i}`, "hole bottom"));
    } else if (t === "nut") els.push(rect(n(p.r_in)!, n(p.r_af)!, n(p.s0)!, n(p.s1)!, "sec-nut", `N${i}`, "nut"));
    else if (t === "washer") els.push(rect(n(p.r_in)!, n(p.r_out)!, n(p.s0)!, n(p.s1)!, "sec-washer", `W${i}`, "washer"));
    else if (t === "counterbore") els.push(rect(0, n(p.r)!, n(p.s0)!, n(p.s1)!, "sec-void", `C${i}`, "counterbore"));
    else if (t === "countersink") {
      const sm = n(p.s_mouth)!, ss = n(p.s_small)!, rm = n(p.r_mouth)!, rs = n(p.r_small)!;
      for (const sgn of [1, -1])
        els.push(
          <polygon key={`K${i}${sgn}`} className="sec-void" points={`${cx + sgn * xr(rm)},${y(sm)} ${cx + sgn * xr(rs)},${y(ss)} ${cx},${y(ss)} ${cx},${y(sm)}`} />,
        );
    }
  });
  // the screw on top
  if (screw) {
    const st = n(screw.s_top)!, sb = n(screw.s_bearing)!, tip = n(screw.s_tip)!, rh = n(screw.r_head)!, rs = n(screw.r_shank)!;
    const hp = screw.head_profile as number[][] | null | undefined;
    if (hp && hp.length) {
      for (const sgn of [1, -1]) {
        const pts = [[st, 0], ...hp, [hp[hp.length - 1][0], 0]].map(([s, r]) => `${cx + sgn * xr(r)},${y(s)}`).join(" ");
        els.push(<polygon key={`H${sgn}`} className="sec-screw" points={pts} />);
      }
    } else els.push(rect(0, rh, st, sb, "sec-screw", "head", "screw head (nominal)"));
    els.push(rect(0, rs, sb, tip, "sec-screw", "shank", "screw shank (nominal)"));
    const t0 = n(screw.thread_s0), t1 = n(screw.thread_s1);
    if (t0 !== null && t1 !== null) els.push(rect(rs * 0.55, rs, t0, t1, "sec-thread", "thr", "thread (nominal)"));
  }
  els.push(<line key="axis" x1={cx} x2={cx} y1={pad / 2} y2={height - pad / 2} className="sec-axis" />);

  // dimension bars, labelled with engine values
  const dims: { s0: number; s1: number; label: string; check?: DfmaCheck }[] = [];
  const bc = checkFor(j, "bottom_clearance");
  if (screw && bottom !== null) dims.push({ s0: n(screw.s_tip)!, s1: bottom, label: "tip → bottom", check: bc });
  const fem = prims.find((p) => p.type === "female_pilot" || p.type === "female_thread" || p.type === "nut");
  const ov = checkFor(j, "overlap") ?? checkFor(j, "engagement");
  if (screw && fem) {
    const a = Math.max(n(fem.s_lead) ?? n(fem.s0)!, n(screw.s_bearing)!);
    const b = Math.min(n(fem.s1)!, n(screw.s_tip)!);
    if (b > a) dims.push({ s0: a, s1: b, label: ov?.family === "engagement" ? "engagement" : "screw in female", check: ov });
  }
  if (screw && bottom !== null && fem) dims.push({ s0: n(fem.s0)!, s1: bottom, label: "hole depth" });
  const hr = checkFor(j, "head_recess") ?? checkFor(j, "head_protrusion");
  const xd = cx + rMax * sc + 10;
  const bars = dims.map((d, i) => {
    const x = xd + i * 9;
    const bad = d.check?.engine_verdict === "FAIL";
    return (
      <g key={`d${i}`} className={bad ? "sec-dim sec-dim--fail" : "sec-dim"}>
        <line x1={x} x2={x} y1={y(d.s0)} y2={y(d.s1)} />
        <line x1={x - 3} x2={x + 3} y1={y(d.s0)} y2={y(d.s0)} />
        <line x1={x - 3} x2={x + 3} y1={y(d.s1)} y2={y(d.s1)} />
      </g>
    );
  });
  return (
    <div className="mc-section">
      <svg width={W} height={height} viewBox={`0 0 ${W} ${height}`} role="img" aria-label={`Cross-section of joint ${j.id}`}>
        {els}
        {bars}
        {dims.map((d, i) => (
          <text key={`t${i}`} x={xd + dims.length * 9 + 4} y={Math.max(10, y((d.s0 + d.s1) / 2) + 4 + (i - (dims.length - 1) / 2) * 0)} className={d.check?.engine_verdict === "FAIL" ? "sec-label sec-label--fail" : "sec-label"}>
            {i + 1}
          </text>
        ))}
      </svg>
      <ol className="mc-section__legend small">
        {dims.map((d, i) => (
          <li key={i} className={d.check?.engine_verdict === "FAIL" ? "mc-text-fail" : undefined}>
            <span className="mono">{i + 1}</span> {d.label}
            {d.check ? (
              <span className="faint">
                {" "}
                — {d.check.label ?? d.check.family}: nominal margin {fmt(d.check.nominal_margin_mm)}, worst {fmt(d.check.worst_margin_mm)} mm (req{" "}
                {d.check.requirement?.relation} {fmt(d.check.requirement?.limit_mm)})
              </span>
            ) : (
              <span className="faint"> — nominal geometry from the result's section (no check of its own)</span>
            )}
          </li>
        ))}
        {hr && (
          <li className={hr.engine_verdict === "FAIL" ? "mc-text-fail" : undefined}>
            head: {hr.label ?? hr.family}: nominal margin {fmt(hr.nominal_margin_mm)}, worst {fmt(hr.worst_margin_mm)} mm
          </li>
        )}
      </ol>
      <div className="faint small">Drawn at nominal values from the result's section data; margins are the engine's.</div>
    </div>
  );
}
