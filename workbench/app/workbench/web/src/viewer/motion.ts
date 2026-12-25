/**
 * Motion axis glyphs (colour theme.visual: this is the visual motion, not evidence). Rotation: the hinge axis as a
 * dashed line through axis_point_mm along axis_direction, past the model bbox, plus the arc the moving centroid sweeps
 * from from_deg to to_deg with an arrowhead at to_deg. Translation: an arrow along the direction from from_mm to to_mm
 * at the moving solids' centroid. Each line is drawn twice: depth-tested at full strength and on top, faint, so hidden
 * stretches stay readable.
 */
import { Box3, ConeGeometry, Group, Mesh, MeshBasicMaterial, Quaternion, Vector3 } from "three";
import { LineSegments2 } from "three/addons/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/addons/lines/LineSegmentsGeometry.js";
import type { Motion } from "../contract";
import { color as theme } from "../theme";
import { add, cross, dot, norm, normalize, perpendicular, rotateAbout, scale, sub, type V3 } from "./math";
import { overlayLineMaterial } from "./materials";

export interface MotionGlyphInput {
  motion: Motion;
  /** Centroid of the moving solids at the motion's start state (state pose applied), world mm. */
  centroid: V3 | null;
  /** Model bbox (world). */
  box: Box3 | null;
}

function lines(points: number[], width: number, dashed: number | null): Group {
  const g = new Group();
  for (const pass of [0, 1]) {
    const geo = new LineSegmentsGeometry();
    geo.setPositions(points);
    const mat = overlayLineMaterial(theme.visual, width, pass === 0 ? 1 : 0.45, pass === 1);
    if (dashed) {
      mat.dashed = true;
      mat.dashSize = dashed;
      mat.gapSize = dashed * 0.6;
      mat.needsUpdate = true;
    }
    const l = new LineSegments2(geo, mat);
    if (dashed) l.computeLineDistances();
    l.renderOrder = pass === 0 ? 9 : 10;
    g.add(l);
  }
  return g;
}

function cone(tip: V3, dir: V3, len: number): Mesh {
  const geo = new ConeGeometry(len * 0.32, len, 18);
  geo.translate(0, -len / 2, 0); // tip at the origin
  const mat = new MeshBasicMaterial({ color: theme.visual, transparent: true, opacity: 0.95, depthTest: false, depthWrite: false });
  const m = new Mesh(geo, mat);
  m.quaternion.copy(new Quaternion().setFromUnitVectors(new Vector3(0, 1, 0), new Vector3(...normalize(dir))));
  m.position.set(...tip);
  m.renderOrder = 11;
  return m;
}

/** Build the glyph group; null when the motion has no usable spec. */
export function buildMotionGlyph(inp: MotionGlyphInput): Group | null {
  const { motion } = inp;
  const box = inp.box && !inp.box.isEmpty() ? inp.box : null;
  const diag = box ? box.getSize(new Vector3()).length() : 100;
  const c0: V3 | null = inp.centroid ?? (box ? (box.getCenter(new Vector3()).toArray() as V3) : null); // rotation arc only
  const out = new Group();
  out.name = "motion-axis";

  if (motion.kind === "rotation" && motion.rotation) {
    const r = motion.rotation;
    const u = normalize(r.axis_direction);
    if (!norm(u)) return null;
    const p: V3 = [...r.axis_point_mm];
    // axis extent: the model bbox projected on the axis, padded
    let t0 = -diag * 0.3;
    let t1 = diag * 0.3;
    if (box) {
      t0 = Infinity;
      t1 = -Infinity;
      for (let i = 0; i < 8; i++) {
        const q: V3 = [i & 1 ? box.max.x : box.min.x, i & 2 ? box.max.y : box.min.y, i & 4 ? box.max.z : box.min.z];
        const t = dot(sub(q, p), u);
        t0 = Math.min(t0, t);
        t1 = Math.max(t1, t);
      }
    }
    const pad = Math.max((t1 - t0) * 0.15, diag * 0.05);
    const a = add(p, scale(u, t0 - pad));
    const b = add(p, scale(u, t1 + pad));
    out.add(lines([...a, ...b], 1.5, diag / 70));

    // sweep arc of the moving centroid
    const from = (r.from_deg * Math.PI) / 180;
    const to = (r.to_deg * Math.PI) / 180;
    if (Math.abs(to - from) > 1e-9) {
      const c = c0 ?? p;
      const foot = add(p, scale(u, dot(sub(c, p), u)));
      let radial = sub(c, foot);
      let rad = norm(radial);
      if (rad < diag * 0.04) {
        radial = perpendicular(u);
        rad = diag * 0.15;
      } else radial = scale(radial, 1 / rad);
      const start = add(foot, scale(radial, rad));
      const n = Math.max(8, Math.min(160, Math.ceil(Math.abs(to - from) / (Math.PI / 90))));
      const pts: number[] = [];
      let prev = rotateAbout(start, foot, u, from);
      for (let i = 1; i <= n; i++) {
        const q = rotateAbout(start, foot, u, from + ((to - from) * i) / n);
        pts.push(...prev, ...q);
        prev = q;
      }
      // radial ticks at both ends
      const tick = (ang: number) => {
        const q = rotateAbout(start, foot, u, ang);
        const d = normalize(sub(q, foot));
        const k = Math.min(rad * 0.12, diag * 0.02);
        pts.push(...add(q, scale(d, -k)), ...add(q, scale(d, k)));
      };
      tick(from);
      tick(to);
      out.add(lines(pts, 2, null));
      const end = rotateAbout(start, foot, u, to);
      const tangent = scale(normalize(cross(u, sub(end, foot))), Math.sign(to - from));
      out.add(cone(end, tangent, Math.max(diag * 0.03, rad * 0.12)));
    }
    return out;
  }

  if (motion.kind === "translation" && motion.translation) {
    const t = motion.translation;
    const u = normalize(t.direction);
    const start = inp.centroid; // never guessed: no known start point, no arrow
    if (!norm(u) || !start) return null;
    if (Math.abs(t.to_mm - t.from_mm) < 1e-9) return null;
    const a = add(start, scale(u, t.from_mm));
    const b = add(start, scale(u, t.to_mm));
    const dir = scale(u, Math.sign(t.to_mm - t.from_mm));
    const len = Math.max(diag * 0.03, Math.abs(t.to_mm - t.from_mm) * 0.06);
    const perp = perpendicular(u);
    const k = diag * 0.018;
    const shaftEnd = sub(b, scale(dir, len * 0.9));
    const pts = [...a, ...shaftEnd, ...add(a, scale(perp, -k)), ...add(a, scale(perp, k)), ...add(b, scale(perp, -k)), ...add(b, scale(perp, k))];
    // CAD-pose tick when 0 lies strictly inside the travel
    const lo = Math.min(t.from_mm, t.to_mm);
    const hi = Math.max(t.from_mm, t.to_mm);
    if (lo < 0 && hi > 0) pts.push(...add(start, scale(perp, -k * 0.6)), ...add(start, scale(perp, k * 0.6)));
    out.add(lines(pts, 2, null));
    out.add(cone(b, dir, len));
    return out;
  }
  return null;
}

export function disposeGroup(g: Group): void {
  g.traverse((o) => {
    const m = o as Mesh;
    if (m.geometry) m.geometry.dispose();
    const mat = m.material as { dispose(): void } | { dispose(): void }[] | undefined;
    if (Array.isArray(mat)) mat.forEach((x) => x.dispose());
    else mat?.dispose();
  });
}
