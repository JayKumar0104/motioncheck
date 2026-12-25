/** Axis ticks and scales for the plot, timeline and scale bar (pure; tested in ticks.test.ts). */

/** The nearest "nice" number (1, 2, 2.5, 5 × 10^k) at or above x. */
export function niceStep(x: number): number {
  if (!(x > 0) || !Number.isFinite(x)) return 0;
  const exp = Math.floor(Math.log10(x));
  const base = Math.pow(10, exp);
  const f = x / base;
  const nice = f <= 1 + 1e-9 ? 1 : f <= 2 + 1e-9 ? 2 : f <= 2.5 + 1e-9 ? 2.5 : f <= 5 + 1e-9 ? 5 : 10;
  return nice * base;
}

/** Ticks covering [min, max] with at most ~maxCount ticks, on a nice step, inside the interval. */
export function niceTicks(min: number, max: number, maxCount = 6): { step: number; ticks: number[] } {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return { step: 0, ticks: [] };
  if (max < min) [min, max] = [max, min];
  if (max === min) return { step: 0, ticks: [min] };
  const step = niceStep((max - min) / Math.max(1, maxCount));
  const first = Math.ceil(min / step - 1e-9) * step;
  const ticks: number[] = [];
  for (let v = first, i = 0; v <= max + step * 1e-9 && i < 1000; v = first + ++i * step) ticks.push(roundTo(v, step));
  return { step, ticks };
}

/** Decimals needed to print values on a step grid. */
export function stepDecimals(step: number): number {
  if (!(step > 0)) return 0;
  let d = 0;
  while (d < 8 && Math.abs(Math.round(step * 10 ** d) - step * 10 ** d) > 1e-6) d++;
  return d;
}

function roundTo(v: number, step: number): number {
  const d = stepDecimals(step);
  const r = Number(v.toFixed(d));
  return Object.is(r, -0) ? 0 : r;
}

/** Expand a data range to a nice padded domain for a y axis; always includes `include` values. */
export function niceDomain(values: number[], include: number[] = [], padFrac = 0.08): [number, number] {
  const all = [...values, ...include].filter((v) => Number.isFinite(v));
  if (!all.length) return [0, 1];
  let lo = Math.min(...all);
  let hi = Math.max(...all);
  if (hi === lo) {
    const d = Math.abs(lo) > 0 ? Math.abs(lo) * 0.5 : 1;
    lo -= d;
    hi += d;
  }
  const pad = (hi - lo) * padFrac;
  lo -= pad;
  hi += pad;
  const step = niceStep((hi - lo) / 5);
  return [Math.floor(lo / step) * step, Math.ceil(hi / step) * step];
}

/** Scale bar: a nice length in mm that spans roughly targetPx pixels. */
export function scaleBar(mmPerPx: number, targetPx = 96): { mm: number; px: number } | null {
  if (!(mmPerPx > 0) || !Number.isFinite(mmPerPx)) return null;
  const raw = mmPerPx * targetPx;
  const exp = Math.floor(Math.log10(raw));
  const base = Math.pow(10, exp);
  const f = raw / base;
  const nice = f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10;
  const mm = nice * base;
  return { mm, px: mm / mmPerPx };
}

/** Linear map from [d0, d1] to [r0, r1]. */
export function linear(d0: number, d1: number, r0: number, r1: number): (v: number) => number {
  const k = d1 === d0 ? 0 : (r1 - r0) / (d1 - d0);
  return (v: number) => r0 + (v - d0) * k;
}
