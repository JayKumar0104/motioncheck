/**
 * Exact decimal helpers for the tolerance-stack editor (phase13/SPEC.md S1, S7). Lead-owned.
 *
 * The calculator itself is on the server (exact rationals). These helpers only (1) turn what the designer typed into
 * the explicit-unit strings the stack file stores, (2) add and subtract tolerance entries exactly (BigInt decimals, so
 * "1.80 ± 0.15" becomes exactly "1.65" and "1.95"), and (3) format the server's exact rationals for display in another
 * unit, marking a non-terminating conversion with "≈".
 */

export type LenUnit = "mm" | "um" | "in" | "thou";

export const UNITS: { id: LenUnit; label: string; mmNum: bigint; mmDen: bigint }[] = [
  { id: "mm", label: "mm", mmNum: 1n, mmDen: 1n },
  { id: "um", label: "µm", mmNum: 1n, mmDen: 1000n },
  { id: "in", label: "in", mmNum: 127n, mmDen: 5n },
  { id: "thou", label: "thou", mmNum: 127n, mmDen: 5000n },
];

const UNIT_ALIASES: Record<string, LenUnit> = {
  mm: "mm",
  um: "um",
  "µm": "um",
  "μm": "um",
  in: "in",
  thou: "thou",
  mil: "thou",
};

export function unitLabel(u: string): string {
  return UNITS.find((x) => x.id === u)?.label ?? u;
}

const DEC = /^[+-]?\d+(\.\d+)?$/;
const QTY = /^[ \t]*([+-]?[0-9]+(?:\.[0-9]+)?)[ \t]*([A-Za-zµμ]*)[ \t]*$/;

/** "1.8" (in the default unit), "1.8 mm", "0.07in" -> {num, unit} or null. Units are explicit in the result. */
export function parseQty(text: string, defaultUnit: LenUnit): { num: string; unit: string } | null {
  const m = QTY.exec(text ?? "");
  if (!m) return null;
  // units are case-sensitive, as on the server (P13-E3): "MM" is not millimetres (lane Q D7)
  const u = m[2] ?? "";
  if (!u) return { num: m[1], unit: defaultUnit === "um" ? "um" : defaultUnit };
  if (!(u in UNIT_ALIASES)) return null;
  return { num: m[1], unit: u };
}

/** The stored text for a typed value: explicit unit always ("1.8" -> "1.8 mm"). Invalid text is kept verbatim so the
 * server names the problem. */
export function toStored(text: string, defaultUnit: LenUnit): string {
  const q = parseQty(text, defaultUnit);
  if (!q) return text;
  return `${q.num} ${q.unit}`;
}

export function splitStored(text: string | null | undefined): { num: string; unit: string } | null {
  if (!text) return null;
  const m = QTY.exec(text);
  if (!m || !m[2]) return null;
  return { num: m[1], unit: m[2] };
}

// ------------------------------------------------------------------------------------------------ exact decimals

function scaleOf(s: string): number {
  const i = s.indexOf(".");
  return i < 0 ? 0 : s.length - i - 1;
}

function toBig(s: string, scale: number): bigint {
  const neg = s.startsWith("-");
  const t = s.replace(/^[+-]/, "");
  const [ip, fp = ""] = t.split(".");
  const v = BigInt(ip + fp.padEnd(scale, "0"));
  return neg ? -v : v;
}

function fromBig(v: bigint, scale: number): string {
  const neg = v < 0n;
  let t = (neg ? -v : v).toString();
  if (scale > 0) {
    t = t.padStart(scale + 1, "0");
    t = t.slice(0, t.length - scale) + "." + t.slice(t.length - scale);
    t = t.replace(/0+$/, "").replace(/\.$/, "");
  }
  if (t === "0" || t === "") return "0";
  return (neg ? "-" : "") + t;
}

export function isDecimal(s: string): boolean {
  return DEC.test(s);
}

export function decAdd(a: string, b: string): string {
  const k = Math.max(scaleOf(a), scaleOf(b));
  return fromBig(toBig(a, k) + toBig(b, k), k);
}

export function decSub(a: string, b: string): string {
  const k = Math.max(scaleOf(a), scaleOf(b));
  return fromBig(toBig(a, k) - toBig(b, k), k);
}

export function decCmp(a: string, b: string): number {
  const k = Math.max(scaleOf(a), scaleOf(b));
  const x = toBig(a, k);
  const y = toBig(b, k);
  return x < y ? -1 : x > y ? 1 : 0;
}

/** Keep the written precision of the nominal (1.80 ± 0.1 -> 1.70 / 1.90): pad to the larger of the two scales. */
export function padTo(s: string, scale: number): string {
  if (scaleOf(s) >= scale) return s;
  return (s.includes(".") ? s : s + ".") + "0".repeat(scale - scaleOf(s));
}

/** nominal ± tolerance (same unit) -> exact lower and upper strings. */
export function symmetric(nominal: string, tol: string): { lower: string; upper: string } | null {
  if (!isDecimal(nominal) || !isDecimal(tol) || tol.startsWith("-")) return null;
  const k = Math.max(scaleOf(nominal), scaleOf(tol));
  return { lower: padTo(decSub(nominal, tol), k), upper: padTo(decAdd(nominal, tol), k) };
}

/** nominal +plus / −minus (both entered as magnitudes) -> exact limits. */
export function deviations(nominal: string, plus: string, minus: string): { lower: string; upper: string } | null {
  if (![nominal, plus, minus].every(isDecimal) || plus.startsWith("-") || minus.startsWith("-")) return null;
  const k = Math.max(scaleOf(nominal), scaleOf(plus), scaleOf(minus));
  return { lower: padTo(decSub(nominal, minus), k), upper: padTo(decAdd(nominal, plus), k) };
}

/** If lower/upper sit symmetrically about the nominal (all in one unit), the ± value; else the two deviations. */
export function describeTolerance(nominal: string, lower: string, upper: string):
  | { kind: "symmetric"; tol: string }
  | { kind: "deviations"; plus: string; minus: string }
  | null {
  if (![nominal, lower, upper].every(isDecimal)) return null;
  const plus = decSub(upper, nominal);
  const minus = decSub(nominal, lower);
  if (decCmp(plus, minus) === 0) return { kind: "symmetric", tol: plus };
  return { kind: "deviations", plus, minus };
}

// ------------------------------------------------------------------------------------------------ display of rationals

function gcd(a: bigint, b: bigint): bigint {
  a = a < 0n ? -a : a;
  b = b < 0n ? -b : b;
  while (b) [a, b] = [b, a % b];
  return a;
}

export function parseRational(pq: string): [bigint, bigint] | null {
  const m = /^(-?\d+)\/(\d+)$/.exec(pq ?? "");
  if (!m) return null;
  return [BigInt(m[1]), BigInt(m[2])];
}

/**
 * An exact rational in mm ("p/q") shown in `unit` with at most `digits` decimals. Exact when the expansion terminates
 * within `digits` (no mark); otherwise rounded half away from zero and marked approximate.
 */
export function showRational(pq: string, unit: LenUnit, digits = 6): { text: string; exact: boolean } {
  const r = parseRational(pq);
  if (!r) return { text: "—", exact: false };
  const u = UNITS.find((x) => x.id === unit) ?? UNITS[0];
  let num = r[0] * u.mmDen;
  let den = r[1] * u.mmNum;
  const g = gcd(num, den);
  num /= g;
  den /= g;
  const neg = num < 0n;
  const a = neg ? -num : num;
  // exact digits needed?
  let d = den;
  let twos = 0;
  let fives = 0;
  while (d % 2n === 0n) {
    d /= 2n;
    twos++;
  }
  while (d % 5n === 0n) {
    d /= 5n;
    fives++;
  }
  const need = Math.max(twos, fives);
  if (d === 1n && need <= digits) {
    const scaled = (a * 10n ** BigInt(need)) / den;
    const s = fromBig(scaled, need);
    return { text: (neg && s !== "0" ? "-" : "") + s, exact: true };
  }
  const p = 10n ** BigInt(digits);
  const scaled = (a * p * 2n + den) / (den * 2n);
  const s = fromBig(scaled, digits);
  return { text: (neg && s !== "0" ? "-" : "") + s, exact: false };
}

/** Signed display with an explicit + for positive margins (engineering convention for reserves). */
export function signed(text: string): string {
  if (text.startsWith("-")) return "−" + text.slice(1);
  if (text === "0") return "0";
  return "+" + text;
}
