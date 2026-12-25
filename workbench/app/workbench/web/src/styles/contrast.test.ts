/** Phase 19: every verdict can be read (4.5:1, WCAG AA) on every surface it stands on: panels, a hovered row, the selected row, a card. Computed from the
 * colours and the mixing rules of the badge (styles/controls.css), so a change of either is noticed. */
// @ts-expect-error the page has no Node types; this test runs in Node, and vitest empties style files that are imported
import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import { color } from "../theme";

type RGB = number[];
const hex = (h: string): RGB => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const mix = (a: RGB, b: RGB, t: number): RGB => a.map((v, i) => v * t + b[i] * (1 - t));
const lum = (c: RGB) => c.map((v) => ((v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)).reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
export const ratio = (a: RGB, b: RGB) => (Math.max(lum(a), lum(b)) + 0.05) / (Math.min(lum(a), lum(b)) + 0.05);
const css: string = readFileSync(new URL("./controls.css", import.meta.url), "utf8");
const badge = css.slice(css.indexOf(".mc-verdict {"), css.indexOf("}", css.indexOf(".mc-verdict {")));
const share = (prop: string) => Number(new RegExp(`(?:^|\\s)${prop}:\\s*color-mix\\(in srgb, var\\(--v\\) (\\d+)%`).exec(badge)![1]) / 100;
const WHITE = [255, 255, 255];
const surfaces: Record<string, RGB> = {
  panel: hex(color.surface1), hovered: hex(color.surface2), card: hex(color.surface3), view: hex(color.viewport),
  selected: mix(hex(color.accent), hex(color.surface1), 0.2), "selected card": mix(hex(color.accent), hex(color.surface3), 0.2),
};
const verdicts = { PASS: color.pass, FAIL: color.fail, INCONCLUSIVE: color.inconclusive, ERROR: color.error, "NOT RUN": color.notRun, "as recorded": color.textMuted };
it.each(Object.entries(verdicts))("%s", (_name, c) => {
  for (const [where, s] of Object.entries(surfaces)) {
    const r = ratio(mix(hex(c), WHITE, share("color")), mix(hex(c), s, share("background")));
    expect(r, `${where}: ${r.toFixed(2)}`).toBeGreaterThanOrEqual(4.5);
  }
});
it.each([["text", color.text], ["textMuted", color.textMuted], ["textFaint", color.textFaint], ["fail as text", color.failText], ["accentStrong", color.accentStrong], ["warning text", color.inconclusive]])("%s", (_n, c) => {
  for (const [where, s] of Object.entries(surfaces)) if (where !== "selected card") expect(ratio(hex(c), s), where).toBeGreaterThanOrEqual(4.5);
});
