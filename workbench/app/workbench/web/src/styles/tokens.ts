/**
 * CSS custom properties generated from src/theme.ts (single source: the viewer, plot and CSS use the same colours).
 * Injected once at startup, before the first render.
 */
import { cssVariables } from "../theme";

/** Four sizes of type, no more: 12 (secondary, axis numbers), 13 (body), 15 (headings), 20 (the one number that matters). */
export const SIZE_TOKENS = `:root {
  --fs-small: 12px;
  --fs-label: 12px;
  --fs-ui: 13px;
  --fs-title: 15px;
  --fs-max: 20px;
  --lh: 1.45;
  --r-ctl: 5px;
  --r-pop: 8px;
  --h-ctl: 28px;
  --h-row: 28px;
  --h-top: 44px;
  --h-status: 26px;
  --h-tabs: 36px;
}`;

export function injectTokens(doc: Document = document): void {
  if (doc.getElementById("mc-tokens")) return;
  const el = doc.createElement("style");
  el.id = "mc-tokens";
  el.textContent = `${cssVariables()}\n${SIZE_TOKENS}\n`;
  doc.head.prepend(el);
}
