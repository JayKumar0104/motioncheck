/**
 * Screen-space annotations on a 2D canvas laid over the WebGL canvas (pointer-events: none): markers, the exact
 * measurement dimension, axis labels and the revision-overlay label. Redrawn after every 3D frame from projected world
 * points, so they stay attached when the camera moves, and drawn again into screenshots.
 */
import type { Marker, Measurement } from "../contract";
import { noGap, overlapOf } from "../format";
import { color as theme, font } from "../theme";
import { formatMm, type V3 } from "./math";

/** Two lengths with so many decimals that different ones never read alike. */
function twoMm(a: number, b: number): [string, string] {
  for (let d = 3; d < 6; d++) if (Math.abs(a - b) < 1e-6 || a.toFixed(d) !== b.toFixed(d)) return [`${a.toFixed(d)} mm`, `${b.toFixed(d)} mm`];
  return [`${a.toFixed(6)} mm`, `${b.toFixed(6)} mm`];
}

export type Project = (p: readonly number[]) => [number, number] | null;

export interface WorldLabel {
  pos: V3;
  text: string;
  color: string;
  bold?: boolean;
  /** Draw as a label pill (e.g. the revision-overlay name) instead of bare text. */
  pill?: boolean;
  /** The name of a part, above it. */
  name?: boolean;
}

interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}
const apart = (a: Rect, b: Rect, pad = 6) => a.x > b.x + b.w + pad || b.x > a.x + a.w + pad || a.y > b.y + b.h + pad || b.y > a.y + a.h + pad;

const MARKER_COLOR: Record<Marker["kind"], string> = {
  failure: theme.failFace,
  limiting: theme.limiting,
  where: theme.accent,
  probe: theme.probe,
  measure: theme.accent,
};

export function markerColor(kind: Marker["kind"]): string {
  return MARKER_COLOR[kind] ?? theme.accent;
}

function roundRect(g: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number): void {
  g.beginPath();
  g.moveTo(x + r, y);
  g.lineTo(x + w - r, y);
  g.arcTo(x + w, y, x + w, y + r, r);
  g.lineTo(x + w, y + h - r);
  g.arcTo(x + w, y + h, x + w - r, y + h, r);
  g.lineTo(x + r, y + h);
  g.arcTo(x, y + h, x, y + h - r, r);
  g.lineTo(x, y + r);
  g.arcTo(x, y, x + r, y, r);
  g.closePath();
}

export class Annotations {
  readonly canvas: HTMLCanvasElement;
  private g: CanvasRenderingContext2D | null;
  private w = 1;
  private h = 1;
  private dpr = 1;
  markers: Marker[] = [];
  measurement: Measurement | null = null;
  /** the gap a requirement asks for between the two measured parts */
  needs: number | null = null;
  /** not a finding: the preview of a form, or a place that the scan suggests */
  tentative: "preview" | "scan" | null = null;
  private taken: Rect[] = [];
  labels: WorldLabel[] = [];
  pivot: V3 | null = null;

  constructor() {
    this.canvas = document.createElement("canvas");
    Object.assign(this.canvas.style, {
      position: "absolute",
      inset: "0",
      width: "100%",
      height: "100%",
      pointerEvents: "none",
    });
    this.g = this.canvas.getContext("2d");
  }

  resize(w: number, h: number, dpr: number): void {
    this.w = w;
    this.h = h;
    this.dpr = dpr;
    this.drawn = true; // a resize clears the canvas; force one redraw
    this.canvas.width = Math.max(1, Math.round(w * dpr));
    this.canvas.height = Math.max(1, Math.round(h * dpr));
  }

  get empty(): boolean {
    return !this.markers.length && !this.measurement && !this.labels.length && !this.pivot;
  }

  private drawn = false;

  draw(project: Project): void {
    const g = this.g;
    if (!g) return;
    if (this.empty && !this.drawn) return; // nothing on screen and nothing to draw: skip the full-canvas clear
    this.drawn = !this.empty;
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, this.canvas.width, this.canvas.height);
    g.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    this.paint(g, project);
  }

  /** Paint into any 2D context whose transform maps CSS px of the viewer (used for screenshots). */
  paint(g: CanvasRenderingContext2D, project: Project): void {
    this.taken = [];
    const m0 = this.measurement, ends = m0 ? [project(m0.point_a_mm), project(m0.point_b_mm)] : [];
    if (ends[0] && ends[1]) this.taken.push({ x: (ends[0][0] + ends[1][0]) / 2 - 14, y: (ends[0][1] + ends[1][1]) / 2 - 14, w: 28, h: 28 }); // the ring at the gap
    for (const l of this.labels) {
      const p = l.pill ? project(l.pos) : null;
      if (p) this.taken.push({ x: p[0] - 16, y: p[1] + 2, w: 32, h: 20 }); // the earlier shape hangs below the place of its name: no name covers it
    }
    // the lines to the names first, so that none crosses a name
    const boxes: (() => void)[] = [];
    for (const l of this.labels) this.drawLabel(g, project, l, boxes);
    for (const box of boxes) box();
    for (const m of this.markers) this.drawMarker(g, project, m);
    if (this.measurement) this.drawMeasurement(g, project, this.measurement);
    if (this.pivot) {
      const p = project(this.pivot);
      if (p) {
        g.beginPath();
        g.arc(p[0], p[1], 4, 0, Math.PI * 2);
        g.strokeStyle = theme.accentStrong;
        g.lineWidth = 1.5;
        g.stroke();
        g.beginPath();
        g.arc(p[0], p[1], 1.2, 0, Math.PI * 2);
        g.fillStyle = theme.accentStrong;
        g.fill();
      }
    }
  }

  private inView(p: [number, number], pad = 40): boolean {
    return p[0] > -pad && p[1] > -pad && p[0] < this.w + pad && p[1] < this.h + pad;
  }

  /** Room for a name: inside the view, clear of the other names and of the ring at the gap, not under the view's tools (they end at 72) and not
   * under the position shown at the bottom. */
  private place(at: Rect): Rect {
    const { w, h } = at;
    const r: Rect = { ...at, x: Math.max(4, Math.min(this.w - w - 4, at.x)), y: Math.max(74, at.y) };
    const side = w / 2 + 22, foot = typeof window !== "undefined" && window.innerWidth <= 1100 ? 80 : 46; // a small window has the scale below the position (styles/inspector.css, .mc-hud)
    return [[0, 0], [0, -26], [0, 26], [-side, 0], [side, 0], [0, -52], [0, 52], [-side, 26], [side, 26]]
      .map(([dx, dy]) => ({ ...r, x: r.x + dx, y: r.y + dy }))
      .find((q) => q.x >= 4 && q.x + w <= this.w - 4 && q.y >= 74 && q.y + h < this.h - foot && this.taken.every((t) => apart(t, q, 2))) ?? r;
  }

  private leader(g: CanvasRenderingContext2D, p: readonly [number, number], r: Rect, css: string): void {
    g.strokeStyle = css;
    g.lineWidth = 1;
    g.beginPath();
    g.moveTo(p[0], p[1]);
    g.lineTo(Math.max(r.x + 6, Math.min(r.x + r.w - 6, p[0])), p[1] < r.y ? r.y : Math.min(p[1], r.y + r.h));
    g.stroke();
  }

  private drawLabel(g: CanvasRenderingContext2D, project: Project, l: WorldLabel, boxes: (() => void)[]): void {
    const p = project(l.pos);
    if (!p || !this.inView(p)) return;
    if (l.name) {
      g.font = `600 13px ${font.ui}`;
      const w = g.measureText(l.text).width + 14;
      const r = this.place({ x: p[0] - w / 2, y: p[1] - 34, w, h: 22 });
      this.taken.push(r);
      this.leader(g, p, r, l.color);
      boxes.push(() => {
        roundRect(g, Math.round(r.x) + 0.5, Math.round(r.y) + 0.5, Math.round(r.w), r.h, 4);
        g.fillStyle = "rgba(21,23,26,0.9)";
        g.fill();
        g.strokeStyle = l.color;
        g.lineWidth = 1;
        g.stroke();
        g.font = `600 13px ${font.ui}`;
        g.textAlign = "left";
        g.textBaseline = "middle";
        g.fillStyle = theme.text;
        g.fillText(l.text, r.x + 7, r.y + r.h / 2 + 0.5);
      });
      return;
    }
    if (l.pill) {
      g.font = `500 12px ${font.ui}`;
      const w = g.measureText(l.text).width + 12;
      const r = this.place({ x: p[0] - w / 2, y: p[1] - 24, w, h: 20 });
      this.taken.push(r);
      this.leader(g, p, r, l.color);
      boxes.push(() => this.pill(g, r.x + w / 2, r.y + 10, l.text, { color: l.color, border: l.color + "88", anchor: "center" }));
      return;
    }
    g.font = `600 12px ${font.ui}`;
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.lineWidth = 3;
    g.strokeStyle = "rgba(21,23,26,0.85)";
    g.strokeText(l.text, p[0], p[1]);
    g.fillStyle = l.color;
    g.fillText(l.text, p[0], p[1]);
  }

  private pill(g: CanvasRenderingContext2D, x: number, y: number, text: string, opts: { color: string; border: string; mono?: boolean; caption?: string; anchor?: "left" | "center"; flip?: number }): void {
    const main = `500 12px ${opts.mono ? font.mono : font.ui}`;
    const cap = `500 12px ${font.ui}`;
    g.font = main;
    const tw = g.measureText(text).width;
    let cw = 0;
    if (opts.caption) {
      g.font = cap;
      cw = g.measureText(opts.caption).width + 8;
    }
    const padX = 6;
    const w = tw + cw + padX * 2;
    const h = 20;
    let left = opts.anchor === "center" ? x - w / 2 : x;
    // Phase 17: a marker's label names its event and pair: at the edge of the view it goes to the marker's other side
    if (opts.flip !== undefined && left + w > this.w - 4) left = Math.max(4, opts.flip - w);
    const top = y - h / 2;
    roundRect(g, Math.round(left) + 0.5, Math.round(top) + 0.5, Math.round(w), h, 4);
    g.fillStyle = "rgba(21,23,26,0.92)";
    g.fill();
    g.strokeStyle = opts.border;
    g.lineWidth = 1;
    g.stroke();
    g.textBaseline = "middle";
    g.textAlign = "left";
    g.font = main;
    g.fillStyle = opts.color;
    g.fillText(text, left + padX, y + 0.5);
    if (opts.caption) {
      g.font = cap;
      g.fillStyle = theme.textMuted;
      g.fillText(opts.caption, left + padX + tw + 8, y + 1);
    }
  }

  private drawMarker(g: CanvasRenderingContext2D, project: Project, m: Marker): void {
    const p = project(m.xyz_mm);
    if (!p || !this.inView(p)) return;
    const c = markerColor(m.kind);
    const [x, y] = p;
    g.save();
    // halo
    g.beginPath();
    g.arc(x, y, 9, 0, Math.PI * 2);
    g.fillStyle = c + "33";
    g.fill();
    if (m.kind === "failure") {
      // diamond
      g.beginPath();
      g.moveTo(x, y - 6);
      g.lineTo(x + 6, y);
      g.lineTo(x, y + 6);
      g.lineTo(x - 6, y);
      g.closePath();
    } else {
      g.beginPath();
      g.arc(x, y, 4.5, 0, Math.PI * 2);
    }
    g.fillStyle = c;
    g.fill();
    g.lineWidth = 1.5;
    g.strokeStyle = "#0d0f11";
    g.stroke();
    g.restore();
    if (m.label) this.pill(g, x + 13, y, m.label, { color: theme.text, border: c + "99", flip: x - 13 });
  }

  /** The dimension between the two closest points: the gap with its end ticks, a leader, and beside the parts how much there is and how much is
   * needed. A gap that is too small to see at this scale has a ring around it. */
  private drawMeasurement(g: CanvasRenderingContext2D, project: Project, m: Measurement): void {
    const a = project(m.point_a_mm);
    const b = project(m.point_b_mm);
    if (!a || !b) return;
    const short = this.needs !== null && this.needs - m.distance_mm >= 1e-6; // what a measurement can tell apart (story.ts)
    const c = short ? theme.fail : theme.accentStrong;
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const len = Math.hypot(dx, dy);
    const nx = len > 1e-6 ? -dy / len : 0;
    const ny = len > 1e-6 ? dx / len : 1;
    const mid: [number, number] = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    if (!this.inView(mid, 0)) return;
    const overlap = overlapOf(m), zero = noGap(m.distance_mm); // a distance that reads 0 is an overlap only with the server's word for it
    const [is, wants] = this.needs !== null ? twoMm(m.distance_mm, this.needs) : [formatMm(m.distance_mm), ""];
    const main = overlap ? "Parts overlap" : zero ? `${overlap === false ? "Touching" : "Touching, overlapping"}, or up to 0.0001 mm` : (m.upper_bound ? "at most " : "") + is;
    const under = this.tentative === "scan" ? "suggestion, no verdict" : this.needs !== null ? `${this.tentative ? "preview, " : ""}needs ${wants}` : m.exact ? "measured, exact here" : m.at_least_mm != null ? "closest found" : "as recorded";
    g.save();
    g.lineCap = "round";
    const line = (path: () => void, width: number) => {
      for (const [w, css] of [[width + 2.5, "rgba(21,23,26,0.8)"], [width, c]] as const) {
        g.strokeStyle = css;
        g.lineWidth = w;
        g.beginPath();
        path();
        g.stroke();
      }
    };
    const T = 8;
    line(() => {
      g.moveTo(a[0], a[1]);
      g.lineTo(b[0], b[1]);
      if (len > 3)
        for (const p of [a, b]) {
          g.moveTo(p[0] - nx * T, p[1] - ny * T);
          g.lineTo(p[0] + nx * T, p[1] + ny * T);
        }
    }, 2);
    const ring = len < 14 ? 11 : 0;
    if (ring) line(() => g.arc(mid[0], mid[1], ring, 0, Math.PI * 2), 1.75);
    // the label stands clear of the gap and of the names, inside the view and below its tools
    g.font = `650 15px ${font.ui}`;
    const mw = g.measureText(main).width;
    g.font = `500 12px ${font.ui}`;
    const w = Math.max(mw, g.measureText(under).width) + 20;
    const h = 44;
    const far = Math.max(58, len / 2 + 34);
    let r: Rect | null = null;
    for (const k of [1, 1.6, 2.3])
      for (const deg of [-35, -145, 35, 145, -70, -110, 70, 110, 0, 180]) {
        if (r) break;
        const t = (deg * Math.PI) / 180;
        const x = mid[0] + Math.cos(t) * far * k * 1.35;
        const y = mid[1] + Math.sin(t) * far * k;
        const q: Rect = { x: x - (Math.cos(t) < -0.2 ? w : Math.cos(t) > 0.2 ? 0 : w / 2), y: y - h / 2, w, h };
        if (q.x < 6 || q.y < 72 || q.x + w > this.w - 6 || q.y + h > this.h - 34) continue;
        if (this.taken.some((o) => !apart(o, q))) continue;
        r = q;
      }
    r ??= { x: Math.max(6, Math.min(this.w - w - 6, mid[0] + 30)), y: Math.max(72, mid[1] - 70), w, h };
    this.taken.push(r);
    const end: [number, number] = [Math.max(r.x, Math.min(r.x + w, mid[0])), Math.max(r.y, Math.min(r.y + h, mid[1]))];
    const le = Math.hypot(end[0] - mid[0], end[1] - mid[1]) || 1;
    line(() => {
      g.moveTo(mid[0] + ((end[0] - mid[0]) / le) * (ring || 4), mid[1] + ((end[1] - mid[1]) / le) * (ring || 4));
      g.lineTo(end[0], end[1]);
    }, 1.25);
    roundRect(g, Math.round(r.x) + 0.5, Math.round(r.y) + 0.5, Math.round(w), h, 6);
    g.fillStyle = "rgba(21,23,26,0.95)";
    g.fill();
    g.strokeStyle = c;
    g.lineWidth = 1.5;
    if (this.tentative) g.setLineDash([5, 4]);
    g.stroke();
    g.setLineDash([]);
    g.textAlign = "left";
    g.textBaseline = "middle";
    g.font = `650 15px ${font.ui}`;
    g.fillStyle = theme.text;
    g.fillText(main, r.x + 10, r.y + 15);
    g.font = `500 12px ${font.ui}`;
    g.fillStyle = short ? theme.fail : theme.textMuted;
    g.fillText(under, r.x + 10, r.y + 32);
    g.restore();
  }
}
