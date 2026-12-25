/**
 * Synthetic display meshes shaped like the server's MeshBundle (per-face index ranges, unshared vertices per face,
 * B-rep-like edge segments), for the viewer harness and tests. Dev only; not imported by the app.
 */
import type { Bbox, FaceRange, ModelInfo, SolidMesh, SolidMeta, Vec3 } from "../../contract";

class Builder {
  pos: number[] = [];
  nor: number[] = [];
  idx: number[] = [];
  faces: FaceRange[] = [];
  edges: number[] = [];

  /** A planar face spanned by corner o and edge vectors u, v, tessellated as an m x m grid; returns its face_index. */
  quadFace(o: Vec3, u: Vec3, v: Vec3, m: number, surface: FaceRange["surface"] = "plane"): number {
    const n = cross(u, v);
    const ln = Math.hypot(...n) || 1;
    const nn: Vec3 = [n[0] / ln, n[1] / ln, n[2] / ln];
    const base = this.pos.length / 3;
    for (let j = 0; j <= m; j++)
      for (let i = 0; i <= m; i++) {
        const a = i / m;
        const b = j / m;
        this.pos.push(o[0] + u[0] * a + v[0] * b, o[1] + u[1] * a + v[1] * b, o[2] + u[2] * a + v[2] * b);
        this.nor.push(...nn);
      }
    const start = this.idx.length;
    for (let j = 0; j < m; j++)
      for (let i = 0; i < m; i++) {
        const p = base + j * (m + 1) + i;
        this.idx.push(p, p + 1, p + m + 2, p, p + m + 2, p + m + 1);
      }
    const fi = this.faces.length + 1;
    this.faces.push({ face_index: fi, start, count: this.idx.length - start, surface });
    return fi;
  }

  seg(a: Vec3, b: Vec3): void {
    this.edges.push(...a, ...b);
  }

  build(key: string): SolidMesh {
    return {
      key,
      positions: new Float32Array(this.pos),
      normals: new Float32Array(this.nor),
      indices: new Uint32Array(this.idx),
      faces: this.faces,
      edges: new Float32Array(this.edges),
    };
  }
}

function cross(a: Vec3, b: Vec3): Vec3 {
  return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
}

/** Box split into s x s B-rep faces per side (6 s^2 faces), each face an m x m grid. */
export function boxSolid(key: string, min: Vec3, max: Vec3, s = 7, m = 3): SolidMesh {
  const b = new Builder();
  const [x0, y0, z0] = min;
  const [x1, y1, z1] = max;
  const dx = x1 - x0, dy = y1 - y0, dz = z1 - z0;
  // sides: origin, u, v (outward normal = u x v)
  const sides: [Vec3, Vec3, Vec3][] = [
    [[x0, y0, z0], [0, dy, 0], [dx, 0, 0]], // bottom (-z)
    [[x0, y0, z1], [dx, 0, 0], [0, dy, 0]], // top (+z)
    [[x0, y0, z0], [dx, 0, 0], [0, 0, dz]], // front (-y)
    [[x0, y1, z0], [0, 0, dz], [dx, 0, 0]], // back (+y)
    [[x0, y0, z0], [0, 0, dz], [0, dy, 0]], // left (-x)
    [[x1, y0, z0], [0, dy, 0], [0, 0, dz]], // right (+x)
  ];
  for (const [o, u, v] of sides) {
    for (let j = 0; j < s; j++)
      for (let i = 0; i < s; i++) {
        const fo: Vec3 = [o[0] + (u[0] * i + v[0] * j) / s, o[1] + (u[1] * i + v[1] * j) / s, o[2] + (u[2] * i + v[2] * j) / s];
        b.quadFace(fo, [u[0] / s, u[1] / s, u[2] / s], [v[0] / s, v[1] / s, v[2] / s], m);
      }
    // unique grid lines of this side
    for (let k = 0; k <= s; k++) {
      const a1: Vec3 = [o[0] + (u[0] * k) / s, o[1] + (u[1] * k) / s, o[2] + (u[2] * k) / s];
      b.seg(a1, [a1[0] + v[0], a1[1] + v[1], a1[2] + v[2]]);
      const a2: Vec3 = [o[0] + (v[0] * k) / s, o[1] + (v[1] * k) / s, o[2] + (v[2] * k) / s];
      b.seg(a2, [a2[0] + u[0], a2[1] + u[1], a2[2] + u[2]]);
    }
  }
  return b.build(key);
}

/** Z-axis cylinder: side split into `split` faces of `seg/split` facets each, plus two caps. */
export function cylinderSolid(key: string, c: Vec3, r: number, h: number, seg = 64, split = 4): SolidMesh {
  const b = new Builder();
  const per = Math.max(1, Math.floor(seg / split));
  const total = per * split;
  const ang = (k: number) => (k / total) * Math.PI * 2;
  for (let f = 0; f < split; f++) {
    const base = b.pos.length / 3;
    for (let k = f * per; k <= (f + 1) * per; k++) {
      const a = ang(k);
      const cx = Math.cos(a), sy = Math.sin(a);
      b.pos.push(c[0] + r * cx, c[1] + r * sy, c[2], c[0] + r * cx, c[1] + r * sy, c[2] + h);
      b.nor.push(cx, sy, 0, cx, sy, 0);
    }
    const start = b.idx.length;
    for (let k = 0; k < per; k++) {
      const p = base + k * 2;
      b.idx.push(p, p + 2, p + 3, p, p + 3, p + 1);
    }
    b.faces.push({ face_index: b.faces.length + 1, start, count: b.idx.length - start, surface: "cylinder" });
    const a = ang(f * per);
    b.seg([c[0] + r * Math.cos(a), c[1] + r * Math.sin(a), c[2]], [c[0] + r * Math.cos(a), c[1] + r * Math.sin(a), c[2] + h]);
  }
  for (const top of [false, true]) {
    const z = top ? c[2] + h : c[2];
    const base = b.pos.length / 3;
    b.pos.push(c[0], c[1], z);
    b.nor.push(0, 0, top ? 1 : -1);
    for (let k = 0; k <= total; k++) {
      const a = ang(k);
      b.pos.push(c[0] + r * Math.cos(a), c[1] + r * Math.sin(a), z);
      b.nor.push(0, 0, top ? 1 : -1);
    }
    const start = b.idx.length;
    for (let k = 0; k < total; k++) {
      if (top) b.idx.push(base, base + 1 + k, base + 2 + k);
      else b.idx.push(base, base + 2 + k, base + 1 + k);
    }
    b.faces.push({ face_index: b.faces.length + 1, start, count: b.idx.length - start, surface: "plane" });
    for (let k = 0; k < total; k++) {
      const a0 = ang(k), a1 = ang(k + 1);
      b.seg([c[0] + r * Math.cos(a0), c[1] + r * Math.sin(a0), z], [c[0] + r * Math.cos(a1), c[1] + r * Math.sin(a1), z]);
    }
  }
  return b.build(key);
}

function bboxOf(m: SolidMesh): Bbox {
  const lo = [Infinity, Infinity, Infinity];
  const hi = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < m.positions.length; i += 3)
    for (let k = 0; k < 3; k++) {
      lo[k] = Math.min(lo[k], m.positions[i + k]);
      hi[k] = Math.max(hi[k], m.positions[i + k]);
    }
  return [lo[0], lo[1], lo[2], hi[0], hi[1], hi[2]];
}

export interface SynthScene {
  info: ModelInfo;
  meshes: SolidMesh[];
  /** Keys of the hinged "lid" solids and their hinge, for pose playback tests. */
  lid: string[];
  hinge: { point: Vec3; axis: Vec3 };
}

/**
 * ~`count` solids: a base plate, a grid of boxes (s = 7 -> 294 faces each) and cylinders, and a hinged lid on top.
 * Deterministic (seeded).
 */
export function synthScene(count = 150, opts: { s?: number; m?: number } = {}): SynthScene {
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  const meshes: SolidMesh[] = [];
  const s = opts.s ?? 7;
  const m = opts.m ?? 3;
  const cols = Math.ceil(Math.sqrt(count * 1.2));
  const pitch = 60;
  const W = cols * pitch;
  meshes.push(boxSolid("@1:/plate", [-20, -20, -12], [W, W, 0], s, m));
  let n = 1;
  for (let j = 0; j < cols && n < count - 2; j++)
    for (let i = 0; i < cols && n < count - 2; i++) {
      const x = i * pitch + 5;
      const y = j * pitch + 5;
      if (rnd() < 0.62) {
        const w = 20 + rnd() * 25, d = 20 + rnd() * 25, h = 10 + rnd() * 60;
        meshes.push(boxSolid(`@1:/grid/box_${n}`, [x, y, 0], [x + w, y + d, h], s, m));
      } else {
        const r = 8 + rnd() * 14;
        meshes.push(cylinderSolid(`@1:/grid/pin_${n}`, [x + r + 2, y + r + 2, 0], r, 15 + rnd() * 70, 96, 6));
      }
      n++;
    }
  // hinged lid (two solids) along the back edge of the plate, hinge axis along X at y = W, z = 90
  const lidA = boxSolid("@1:/lid/panel", [0, W * 0.55, 88], [W * 0.6, W, 92], s, m);
  const lidB = cylinderSolid("@1:/lid/knob", [W * 0.3, W * 0.6, 92], 6, 14, 48, 4);
  meshes.push(lidA, lidB);
  const solids: SolidMeta[] = meshes.map((mm) => {
    const bb = bboxOf(mm);
    return {
      key: mm.key,
      slot: 1,
      path: mm.key.slice(3),
      label: mm.key.split("/").pop() ?? mm.key,
      node_path: mm.key.slice(3),
      selector: mm.key.slice(3),
      faces: mm.faces.length,
      volume_mm3: (bb[3] - bb[0]) * (bb[4] - bb[1]) * (bb[5] - bb[2]),
      bbox_mm: bb,
      centroid_mm: [(bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, (bb[2] + bb[5]) / 2],
    };
  });
  const all = solids.map((x) => x.bbox_mm);
  const bbox: Bbox = [
    Math.min(...all.map((b) => b[0])),
    Math.min(...all.map((b) => b[1])),
    Math.min(...all.map((b) => b[2])),
    Math.max(...all.map((b) => b[3])),
    Math.max(...all.map((b) => b[4])),
    Math.max(...all.map((b) => b[5])),
  ];
  const info: ModelInfo = {
    model_id: `synth-${count}`,
    files: [{ slot: 1, path: "synthetic.step", sha256: "0", units: ["mm"], solids: meshes.length }],
    root: { id: "root", label: "synthetic", path: "/", slot: 1, kind: "file", selector: "/", children: [], solids: meshes.map((x) => x.key) },
    solids,
    non_solid: [],
    load_check: {},
    bbox_mm: bbox,
    tessellation: { linear_deflection_mm: 0.1, angular_deflection_rad: 0.5, relative: false, note: "display mesh; not used for verdicts" },
    warnings: [],
    seconds: 0,
  };
  return { info, meshes, lid: [lidA.key, lidB.key], hinge: { point: [0, W, 90], axis: [1, 0, 0] } };
}
