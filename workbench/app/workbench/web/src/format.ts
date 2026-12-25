/**
 * Number and label formatting (phase11/DESIGN.md principle 4). Lane U.
 *
 * - Every number carries its unit.
 * - Lengths default to 3 decimals and keep more where the source is more precise, up to 6, without padding beyond the
 *   source (27.805176 stays 27.805176; 0.4 shows as 0.400).
 * - Negative numbers use a real minus sign (U+2212). Signed values (margins) always carry a sign.
 * - Everything is rounded to nearest, but for a number that stands after "certified", "proven", "≥", "at least" or "more than":
 *   that is written with fmtLower, which only rounds down, also below 0 (Phase 18; the server's half is bounds.py).
 */

export const MINUS = "−";
export const DASH = "—";

export interface NumOpts {
  /** Always show a sign (+ / −). Exact zero shows no sign. */
  signed?: boolean;
  /** Fixed number of decimals (disables precision preservation). */
  decimals?: number;
  /** Minimum decimals when preserving precision (default 3). */
  minDecimals?: number;
  /** Maximum decimals when preserving precision (default 6). */
  maxDecimals?: number;
}

function isNum(v: unknown): v is number {
  return typeof v === "number" && !Number.isNaN(v);
}

/** Magnitude digits of |v|: at least minDecimals, at most maxDecimals, no trailing zeros beyond minDecimals. */
export function magnitudeDigits(v: number, minDecimals = 3, maxDecimals = 6): string {
  const abs = Math.abs(v);
  const s = abs.toFixed(maxDecimals);
  const dot = s.indexOf(".");
  if (dot < 0) return minDecimals > 0 ? `${s}.${"0".repeat(minDecimals)}` : s;
  const ip = s.slice(0, dot);
  let fp = s.slice(dot + 1).replace(/0+$/, "");
  if (fp.length < minDecimals) fp = fp.padEnd(minDecimals, "0");
  return fp.length ? `${ip}.${fp}` : ip;
}

/** A plain number with sign handling (no unit). null/NaN → em dash. */
export function fmtNum(v: number | null | undefined, opts: NumOpts = {}): string {
  if (!isNum(v)) return DASH;
  if (!Number.isFinite(v)) return v > 0 ? (opts.signed ? "+∞" : "∞") : `${MINUS}∞`;
  const digits =
    opts.decimals !== undefined
      ? Math.abs(v).toFixed(opts.decimals)
      : magnitudeDigits(v, opts.minDecimals ?? 3, opts.maxDecimals ?? 6);
  // a plain value that rounds to zero shows no sign (no "−0.000" from float noise); a signed value (a margin) keeps
  // its sign, so a tiny violation still reads as negative
  const zero = !/[1-9]/.test(digits);
  let sign = "";
  if (v < 0 && (opts.signed || !zero)) sign = MINUS;
  else if (v > 0 && opts.signed) sign = "+";
  return sign + digits;
}

/** |v| with this many decimals, away from 0 when `up`, from the exact decimal that v prints as (never from its binary value). */
function cutDigits(v: number, decimals: number, up: boolean): string {
  const [mantissa, exponent = "0"] = String(Math.abs(v)).split("e");
  const [ip, fp = ""] = mantissa.split(".");
  const n = BigInt(ip + fp);
  const shift = decimals - fp.length + Number(exponent); // v = n * 10^(shift - decimals)
  const unit = 10n ** BigInt(Math.max(0, -shift));
  const q = shift >= 0 ? n * 10n ** BigInt(shift) : n / unit + (up && n % unit ? 1n : 0n);
  const s = q.toString().padStart(decimals + 1, "0");
  return decimals ? `${s.slice(0, -decimals)}.${s.slice(-decimals)}` : s;
}

/** A lower bound as a number: never above v, whatever the decimals (as fmtNum else: 3 to 6 decimals, signs). */
export function fmtLower(v: number | null | undefined, opts: NumOpts = {}): string {
  if (!isNum(v) || !Number.isFinite(v)) return fmtNum(v, opts);
  const min = opts.minDecimals ?? 3;
  let s = cutDigits(v, opts.decimals ?? opts.maxDecimals ?? 6, v < 0);
  if (opts.decimals === undefined)
    while (s.endsWith("0") && s.length - s.indexOf(".") - 1 > min) s = s.slice(0, -1).replace(/\.$/, "");
  return (v < 0 ? (/[1-9]/.test(s) ? MINUS : "") : v > 0 && opts.signed ? "+" : "") + s;
}

/** A lower bound of a length: "0.312358 mm". */
export function fmtLowerMm(v: number | null | undefined, opts: NumOpts = {}): string {
  return isNum(v) ? `${fmtLower(v, opts)} mm` : DASH;
}

/** Length in mm: "0.400 mm", "−0.200 mm" (signed: "+0.400 mm"), "27.805176 mm". */
export function fmtMm(v: number | null | undefined, opts: NumOpts = {}): string {
  if (!isNum(v)) return DASH;
  return `${fmtNum(v, opts)} mm`;
}

/** A distance that reads 0: the parts can touch, overlap or be a hair apart. */
export const noGap = (v: number | null | undefined): boolean => isNum(v) && v < 5e-7;
/** The server's word on whether two parts overlap: true, a common volume or one inside the other; false, looked at and neither; null, not looked at. */
export type Overlap = boolean | null | undefined;
export const overlapOf = (m: { overlap?: Overlap } | null | undefined): boolean | null => m?.overlap ?? null;
/** What a distance of 0 says, in the server's words: at rest the checker calls every distance up to 0.0001 mm a contact and writes 0 for it. An overlap needs a witness of it; a 0 alone is none (audit of rc3, finding 4: 0.0000004 mm were called an overlap). */
export const zeroText = (overlap: Overlap): string =>
  overlap ? "overlap" : overlap === false ? "touching, or at most 0.0001 mm apart" : "touching, overlapping, or at most 0.0001 mm apart";
/** The same as a predicate: "A and B ...". */
export const zeroPhrase = (overlap: Overlap): string =>
  overlap ? "overlap" : overlap === false ? "touch, or are at most 0.0001 mm apart" : "touch, overlap, or are at most 0.0001 mm apart";
/** A gap between two parts, in words when it reads 0. */
export function fmtGap(v: number | null | undefined, overlap: Overlap, opts: NumOpts = {}): string {
  return noGap(v) ? zeroText(overlap) : fmtMm(v, opts);
}
/** Two recorded positions between which something happens, as [from, to]: widened by what the six decimals of the record can hide, and rounded outward, so that the true
 * place lies between the numbers shown (audit of rc3, finding 5). `way`: from where to where the movement goes; nothing lies before or behind it. */
export function fmtSpan(v: readonly [number, number], unit: string | null | undefined, decimals = 3, way: readonly [number, number] = [-Infinity, Infinity]): [string, string] {
  const k = 10 ** decimals, hide = 5e-7;
  const lo = Math.floor(+((v[0] - hide) * k).toFixed(6)) / k, hi = Math.ceil(+((v[1] + hide) * k).toFixed(6)) / k;
  return [fmtParam(Math.max(lo, way[0]), unit, { decimals }), fmtParam(Math.min(hi, way[1]), unit, { decimals })];
}

/** Angle in degrees: "52.500°". */
export function fmtDeg(v: number | null | undefined, opts: NumOpts = {}): string {
  if (!isNum(v)) return DASH;
  return `${fmtNum(v, opts)}°`;
}

/** A motion parameter value with its unit ("mm" | "deg" | other). */
export function fmtParam(v: number | null | undefined, unit: string | null | undefined, opts: NumOpts = {}): string {
  if (unit === "deg") return fmtDeg(v, opts);
  if (unit === "mm" || !unit) return fmtMm(v, opts);
  if (!isNum(v)) return DASH;
  return `${fmtNum(v, opts)} ${unit}`;
}

/** Unit suffix for a parameter, as shown next to inputs. */
export function unitLabel(unit: string | null | undefined): string {
  if (unit === "deg") return "°";
  return unit || "mm";
}

/** Point in mm: "100.000, 42.600, 50.000 mm". */
export function fmtXyz(p: readonly number[] | null | undefined, opts: NumOpts = {}): string {
  if (!p || p.length < 3 || !p.slice(0, 3).every(isNum)) return DASH;
  return `${p
    .slice(0, 3)
    .map((x) => fmtNum(x, opts))
    .join(", ")} mm`;
}

/** Direction vector (unitless). */
export function fmtVec(p: readonly number[] | null | undefined, decimals = 4): string {
  if (!p || p.length < 3) return DASH;
  return `(${p
    .slice(0, 3)
    .map((x) => fmtNum(x, { decimals }))
    .join(", ")})`;
}

export function fmtArea(v: number | null | undefined): string {
  if (!isNum(v)) return DASH;
  return `${fmtNum(v)} mm²`;
}

export function fmtVolume(v: number | null | undefined): string {
  if (!isNum(v)) return DASH;
  return `${fmtNum(v, { decimals: 3 })} mm³`;
}

const VERDICT_LABEL: Record<string, string> = {
  PASS: "PASS",
  FAIL: "FAIL",
  INCONCLUSIVE: "INCONCLUSIVE",
  ERROR: "ERROR",
  NOT_RUN: "NOT RUN",
};

/** Display text for a checker verdict string. Unknown strings are shown verbatim (never recoloured as a verdict). */
export function fmtVerdict(v: string | null | undefined): string {
  if (v === null || v === undefined || v === "") return "n/a";
  return VERDICT_LABEL[v] ?? v;
}

/** Normalise a verdict-like string to one of the five verdict styles. Unknown → NOT_RUN style (neutral). */
export function verdictKey(v: string | null | undefined): "PASS" | "FAIL" | "INCONCLUSIVE" | "ERROR" | "NOT_RUN" {
  switch (v) {
    case "PASS":
    case "FAIL":
    case "INCONCLUSIVE":
    case "ERROR":
      return v;
    default:
      return "NOT_RUN";
  }
}

export function fmtBytes(n: number | null | undefined): string {
  if (!isNum(n) || n < 0) return DASH;
  if (n < 1024) return `${Math.round(n)} B`;
  const units = ["KiB", "MiB", "GiB", "TiB"];
  let v = n / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v < 10 ? v.toFixed(1) : Math.round(v).toString()} ${units[i]}`;
}

/** Duration from seconds: "850 ms", "12.4 s", "3 min 05 s", "1 h 02 min". */
export function fmtDuration(seconds: number | null | undefined): string {
  if (!isNum(seconds) || seconds < 0 || !Number.isFinite(seconds)) return DASH;
  if (seconds < 1) return `${Math.round(seconds * 1000)} ms`;
  if (seconds < 60) return `${seconds < 10 ? seconds.toFixed(2) : seconds.toFixed(1)} s`;
  const total = Math.round(seconds);
  if (total < 3600) {
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${m} min ${String(s).padStart(2, "0")} s`;
  }
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  return `${h} h ${String(m).padStart(2, "0")} min`;
}

/** Clock time for an epoch in seconds: "14:03:22". */
export function fmtClock(epochSeconds: number | null | undefined): string {
  if (!isNum(epochSeconds)) return DASH;
  const d = new Date(epochSeconds * 1000);
  const p = (x: number) => String(x).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

/** Last path component. */
export function basename(p: string | null | undefined): string {
  if (!p) return "";
  const s = p.replace(/[\\/]+$/, "");
  const i = Math.max(s.lastIndexOf("/"), s.lastIndexOf("\\"));
  return i >= 0 ? s.slice(i + 1) : s;
}

/** Directory part of a path ("" when none). */
export function dirname(p: string | null | undefined): string {
  if (!p) return "";
  const s = p.replace(/[\\/]+$/, "");
  const i = Math.max(s.lastIndexOf("/"), s.lastIndexOf("\\"));
  return i > 0 ? s.slice(0, i) : i === 0 ? "/" : "";
}

/** Short display name of a solid key "@1:door/knob" → "door/knob" (slot kept when > 1). */
export function solidShort(key: string): string {
  const m = /^@(\d+|[a-z]+):(.*)$/.exec(key);
  if (!m) return key;
  return m[1] === "1" ? m[2] : `${m[1]}:${m[2]}`;
}

/** Pluralise: plural(3, "solid") → "3 solids". */
export function plural(n: number, word: string, pluralWord?: string): string {
  return `${n} ${n === 1 ? word : (pluralWord ?? word + "s")}`;
}
