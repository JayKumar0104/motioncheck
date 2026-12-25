/**
 * Shared design tokens (phase11/DESIGN.md). Lead-owned: the viewer and the UI both read colours from here, so a role
 * means the same colour in the 3D view, the plot, the timeline and the lists. CSS mirrors these as custom properties
 * (src/styles/tokens.css, lane U), generated from this object by cssVariables().
 */
export const color = {
  // surfaces (graphite, neutral; no gradients)
  bg: "#15171a",
  viewport: "#24282d",
  surface1: "#1c1f23",
  surface2: "#23272c",
  surface3: "#2c3137",
  border: "#30353c",
  borderStrong: "#48505a",
  // text
  text: "#eceff2",
  textMuted: "#b6bec7",
  textFaint: "#9ba4ae", // at least 4.5:1 on every surface (WCAG AA)
  // accent (selection, focus, primary action)
  accent: "#5b9cf5",
  accentStrong: "#7db2ff",
  accentMuted: "#5b9cf533",
  // verdicts (never reuse PASS green for anything that is not a checker PASS)
  pass: "#3db47b",
  fail: "#f2716b",
  failText: "#f7a39e", // the same red as text: 4.5:1 on the selected row, too
  inconclusive: "#e3a33b",
  error: "#c06cf0",
  notRun: "#9ba4ae",
  // motion evidence tracks (SPEC 0.4): certified intervals, sampled measurements, visual motion
  provedClear: "#2f8f63",
  violation: "#ec5b56",
  unproved: "#e3a33b",
  contactWindow: "#5f7ea6",
  interference: "#b0302c",
  sampled: "#cfd6de",
  probe: "#4fc3d9",
  visual: "#7db2ff",
  // geometry roles in the viewer
  model: "#bcc2c9",
  edges: "#0a0b0d",
  moving: "#6fa3ff",
  movingOther: "#93a9cc", // moves with the pair in view but does not belong to it
  base: "#99a2ab",
  obstacle: "#c9935d",
  limiting: "#ffd25c",
  failFace: "#ff5a52",
  changed: "#b48cff",
  unsupported: "#e3a33b",
  hover: "#9cc4ff",
  selected: "#5b9cf5",
  overlay: "#b48cff",
  axisX: "#e5534b",
  axisY: "#57ab5a",
  axisZ: "#539bf5",
  sectionCap: "#5a626c",
} as const;

export type ColorToken = keyof typeof color;

export const font = {
  ui: '"Inter Variable", "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif',
  mono: '"JetBrains Mono Variable", "JetBrains Mono", ui-monospace, "SF Mono", Menlo, monospace',
} as const;

export function verdictColor(v: string | null | undefined): string {
  switch (v) {
    case "PASS":
      return color.pass;
    case "FAIL":
      return color.fail;
    case "INCONCLUSIVE":
      return color.inconclusive;
    case "ERROR":
      return color.error;
    default:
      return color.notRun;
  }
}

export function cssVariables(): string {
  const kebab = (s: string) => s.replace(/[A-Z]/g, (m) => "-" + m.toLowerCase());
  const lines = Object.entries(color).map(([k, v]) => `  --c-${kebab(k)}: ${v};`);
  lines.push(`  --font-ui: ${font.ui};`, `  --font-mono: ${font.mono};`);
  return `:root {\n${lines.join("\n")}\n}`;
}
