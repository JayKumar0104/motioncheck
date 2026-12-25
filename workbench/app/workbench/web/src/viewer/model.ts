/**
 * Model layer: one Group per solid (its pose, matrixAutoUpdate off) holding the face mesh, the B-rep edge lines and the
 * per-face overlay meshes. Appearance (role tint, selection, face highlights, hover, opacity) is recomputed from the
 * viewer's state; face overlays are rebuilt only for solids whose face colouring changed.
 */
import {
  Box3,
  BufferAttribute,
  BufferGeometry,
  Color,
  DoubleSide,
  FrontSide,
  Group,
  Matrix4,
  Mesh,
  type MeshStandardMaterial,
  type Plane,
  Ray,
  Sphere,
  Vector3,
} from "three";
import { LineSegments2 } from "three/addons/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/addons/lines/LineSegmentsGeometry.js";
import type { LineMaterial } from "three/addons/lines/LineMaterial.js";
import type { FaceRange, Highlight, Mat4, ModelInfo, Selection, SolidMesh, SolidMeta } from "../contract";
import { color as theme } from "../theme";
import { mat4ToThree } from "./math";
import { raycastPickMesh, buildPickMesh, type PickMesh } from "./picking";
import {
  EDGE_OPACITY,
  EDGE_WIDTH,
  edgeMaterial,
  ghostMaterial,
  hoverMaterial,
  mixColor,
  overlayMaterial,
  roleColor,
  solidMaterial,
} from "./materials";

/** Layer of the opaque, visible solid meshes, used by the section-cap stencil passes. */
export const LAYER_CAP = 1;

export interface SolidEntry {
  key: string;
  meta: SolidMeta | null;
  group: Group;
  mesh: Mesh<BufferGeometry, MeshStandardMaterial>;
  edges: LineSegments2 | null;
  edgeMat: LineMaterial;
  pick: PickMesh;
  faces: Map<number, FaceRange>;
  localBox: Box3;
  localSphere: Sphere;
  pose: Matrix4;
  poseInv: Matrix4;
  invDirty: boolean;
  visible: boolean;
  opacity: number;
  overlays: Mesh[];
  overlaySig: string;
  baseColor: Color;
}

export interface ModelHit {
  key: string;
  face_index: number | null;
  point: Vector3;
  t: number;
}

const _sphere = new Sphere();
const _ray = new Ray();
const _o = new Vector3();
const _d = new Vector3();
const _p = new Vector3();

/** Non-indexed copy of the triangles in `ranges` (positions + normals), for overlays that own their buffers. */
export function faceTriangles(mesh: { positions: Float32Array; normals: Float32Array; indices: Uint32Array }, ranges: FaceRange[]): BufferGeometry {
  let n = 0;
  for (const r of ranges) n += r.count - (r.count % 3);
  const pos = new Float32Array(n * 3);
  const nor = new Float32Array(n * 3);
  let w = 0;
  const P = mesh.positions;
  const N = mesh.normals;
  const hasN = N.length === P.length;
  for (const r of ranges) {
    const end = r.start + r.count - (r.count % 3);
    for (let i = r.start; i < end; i++) {
      const v = mesh.indices[i] * 3;
      pos[w] = P[v];
      pos[w + 1] = P[v + 1];
      pos[w + 2] = P[v + 2];
      if (hasN) {
        nor[w] = N[v];
        nor[w + 1] = N[v + 1];
        nor[w + 2] = N[v + 2];
      }
      w += 3;
    }
  }
  const g = new BufferGeometry();
  g.setAttribute("position", new BufferAttribute(pos, 3));
  if (hasN) g.setAttribute("normal", new BufferAttribute(nor, 3));
  else g.computeVertexNormals();
  g.computeBoundingSphere();
  return g;
}

function makeEdges(edges: Float32Array, mat: LineMaterial): LineSegments2 | null {
  const n = edges.length - (edges.length % 6);
  if (n < 6) return null;
  const g = new LineSegmentsGeometry();
  g.setPositions(n === edges.length ? edges : edges.subarray(0, n));
  const l = new LineSegments2(g, mat);
  l.matrixAutoUpdate = false;
  l.renderOrder = 2;
  return l;
}

export class ModelLayer {
  readonly root = new Group();
  readonly entries = new Map<string, SolidEntry>();
  private list: SolidEntry[] = [];
  private overlayMats = new Map<string, MeshStandardMaterial>();
  private meshes = new Map<string, SolidMesh>();
  private hoverMesh: Mesh<BufferGeometry, MeshStandardMaterial>;
  private hoverAt: { key: string; face: number | null } | null = null;
  private edgesVisible = true;
  private sectionOpen = false;
  /** Bounding box of the whole model at the CAD pose. */
  readonly cadBox = new Box3();

  constructor(private readonly clip: Plane[]) {
    this.root.name = "model";
    this.hoverMesh = new Mesh(new BufferGeometry(), hoverMaterial(clip));
    this.hoverMesh.matrixAutoUpdate = false;
    this.hoverMesh.renderOrder = 3;
    this.hoverMesh.visible = false;
  }

  get size(): number {
    return this.list.length;
  }

  build(info: ModelInfo | null, meshes: SolidMesh[]): void {
    this.clear();
    const metas = new Map<string, SolidMeta>();
    for (const s of info?.solids ?? []) metas.set(s.key, s);
    for (const sm of meshes) {
      if (this.entries.has(sm.key)) continue;
      const g = new BufferGeometry();
      g.setAttribute("position", new BufferAttribute(sm.positions, 3));
      if (sm.normals.length === sm.positions.length) g.setAttribute("normal", new BufferAttribute(sm.normals, 3));
      g.setIndex(new BufferAttribute(sm.indices, 1));
      if (!g.getAttribute("normal")) g.computeVertexNormals();
      g.computeBoundingBox();
      g.computeBoundingSphere();
      const mat = solidMaterial(this.clip);
      mat.side = this.sectionOpen ? DoubleSide : FrontSide;
      const mesh = new Mesh(g, mat);
      mesh.matrixAutoUpdate = false;
      mesh.layers.enable(LAYER_CAP);
      mesh.name = sm.key;
      const edgeMat = edgeMaterial(this.clip);
      const edges = makeEdges(sm.edges, edgeMat);
      const group = new Group();
      group.matrixAutoUpdate = false;
      group.name = sm.key;
      group.add(mesh);
      if (edges) {
        edges.visible = this.edgesVisible;
        group.add(edges);
      }
      this.root.add(group);
      const faces = new Map<number, FaceRange>();
      for (const f of sm.faces) faces.set(f.face_index, f);
      const localBox = g.boundingBox ? g.boundingBox.clone() : new Box3();
      const e: SolidEntry = {
        key: sm.key,
        meta: metas.get(sm.key) ?? null,
        group,
        mesh,
        edges,
        edgeMat,
        pick: buildPickMesh(sm.positions, sm.indices, sm.faces),
        faces,
        localBox,
        localSphere: g.boundingSphere ? g.boundingSphere.clone() : new Sphere(),
        pose: new Matrix4(),
        poseInv: new Matrix4(),
        invDirty: false,
        visible: true,
        opacity: 1,
        overlays: [],
        overlaySig: "",
        baseColor: new Color(theme.model),
      };
      if (!localBox.isEmpty()) this.cadBox.union(localBox);
      this.entries.set(sm.key, e);
      this.meshes.set(sm.key, sm);
      this.list.push(e);
    }
  }

  clear(): void {
    this.setHover(null, null);
    for (const e of this.list) {
      e.mesh.geometry.dispose();
      e.mesh.material.dispose();
      e.edges?.geometry.dispose();
      e.edgeMat.dispose();
      for (const o of e.overlays) o.geometry.dispose();
      this.root.remove(e.group);
    }
    for (const m of this.overlayMats.values()) m.dispose();
    this.overlayMats.clear();
    this.entries.clear();
    this.meshes.clear();
    this.list = [];
    this.cadBox.makeEmpty();
  }

  dispose(): void {
    this.clear();
    this.hoverMesh.geometry.dispose();
    this.hoverMesh.material.dispose();
  }

  /** Release GPU-side resources but keep the scene graph (a later mount re-uploads). */
  releaseGpu(): void {
    for (const e of this.list) {
      e.mesh.geometry.dispose();
      e.mesh.material.dispose();
      e.edges?.geometry.dispose();
      e.edgeMat.dispose();
      for (const o of e.overlays) o.geometry.dispose();
    }
    for (const m of this.overlayMats.values()) m.dispose();
    this.hoverMesh.geometry.dispose();
    this.hoverMesh.material.dispose();
  }

  keys(): string[] {
    return this.list.map((e) => e.key);
  }

  // ----------------------------------------------------------------------------------------- visibility / opacity
  applyVisibility(isVisible: (key: string) => boolean): void {
    for (const e of this.list) {
      e.visible = isVisible(e.key);
      this.syncVisible(e);
    }
    if (this.hoverAt && !this.entries.get(this.hoverAt.key)?.visible) this.setHover(null, null);
  }

  private syncVisible(e: SolidEntry): void {
    const shown = e.visible && e.opacity > 0.001;
    e.group.visible = shown;
    if (shown && e.opacity >= 1) e.mesh.layers.enable(LAYER_CAP);
    else e.mesh.layers.disable(LAYER_CAP);
  }

  applyOpacity(op: ReadonlyMap<string, number>): void {
    for (const e of this.list) {
      const o = Math.max(0, Math.min(1, op.get(e.key) ?? 1));
      e.opacity = o;
      const m = e.mesh.material;
      const transparent = o < 1;
      if (m.transparent !== transparent) {
        m.transparent = transparent;
        m.needsUpdate = true;
      }
      m.opacity = o;
      m.depthWrite = !transparent;
      this.syncEdgeStyle(e);
      this.syncVisible(e);
    }
  }

  setEdgesVisible(b: boolean): void {
    this.edgesVisible = b;
    for (const e of this.list) if (e.edges) e.edges.visible = b;
  }

  /** With a section active, faces are drawn double-sided so the cut shows the interior in the cap colour. */
  setSectionOpen(b: boolean): void {
    if (this.sectionOpen === b) return;
    this.sectionOpen = b;
    for (const e of this.list) {
      e.mesh.material.side = b ? DoubleSide : FrontSide;
      e.mesh.material.needsUpdate = true;
    }
  }

  // ----------------------------------------------------------------------------------------- appearance
  private selectedKeys = new Set<string>();

  private syncEdgeStyle(e: SolidEntry): void {
    const selected = this.selectedKeys.has(e.key);
    const m = e.edgeMat;
    const fade = e.opacity < 1 ? Math.max(0.15, Math.min(1, e.opacity * 1.1)) : 1;
    if (selected) {
      m.color.set(theme.accentStrong);
      m.linewidth = EDGE_WIDTH * 1.6;
      m.opacity = Math.max(0.5, fade);
    } else {
      m.color.set(theme.edges);
      m.linewidth = EDGE_WIDTH;
      m.opacity = EDGE_OPACITY * fade;
    }
    m.transparent = true;
  }

  applyAppearance(sel: Selection, hl: readonly Highlight[]): void {
    this.selectedKeys = new Set(sel.solids);
    const solidRole = new Map<string, string>();
    const faceCol = new Map<string, Map<number, string>>();
    const faceMap = (k: string) => {
      let m = faceCol.get(k);
      if (!m) faceCol.set(k, (m = new Map()));
      return m;
    };
    for (const h of hl) {
      const c = roleColor(h.role, h.color);
      if (h.face_index === undefined || h.face_index === null) solidRole.set(h.solid, c);
      else faceMap(h.solid).set(h.face_index, c);
    }
    for (const f of sel.faces) faceMap(f.solid).set(f.face_index, theme.selected);

    for (const e of this.list) {
      const role = solidRole.get(e.key);
      const c = role ? mixColor(theme.model, role, 0.82) : new Color(theme.model);
      if (this.selectedKeys.has(e.key)) c.lerp(new Color(theme.selected), 0.5);
      e.baseColor.copy(c);
      e.mesh.material.color.copy(c);
      this.syncEdgeStyle(e);
      this.rebuildOverlays(e, faceCol.get(e.key));
    }
    this.syncHoverTint();
  }

  private overlayMat(css: string): MeshStandardMaterial {
    let m = this.overlayMats.get(css);
    if (!m) this.overlayMats.set(css, (m = overlayMaterial(css, this.clip)));
    return m;
  }

  private rebuildOverlays(e: SolidEntry, faces: Map<number, string> | undefined): void {
    const items = faces ? [...faces.entries()].filter(([f]) => e.faces.has(f)).sort((a, b) => a[0] - b[0]) : [];
    const sig = items.map(([f, c]) => `${f}:${c}`).join(",");
    if (sig === e.overlaySig) return;
    e.overlaySig = sig;
    for (const o of e.overlays) {
      e.group.remove(o);
      o.geometry.dispose();
    }
    e.overlays = [];
    if (!items.length) return;
    const byColor = new Map<string, FaceRange[]>();
    for (const [f, c] of items) {
      const r = e.faces.get(f);
      if (!r || r.count <= 0) continue;
      let arr = byColor.get(c);
      if (!arr) byColor.set(c, (arr = []));
      arr.push(r);
    }
    const src = this.meshes.get(e.key);
    if (!src) return;
    for (const [c, ranges] of byColor) {
      const m = new Mesh(faceTriangles(src, ranges), this.overlayMat(c));
      m.matrixAutoUpdate = false;
      m.renderOrder = 1;
      e.group.add(m);
      e.overlays.push(m);
    }
  }

  // ----------------------------------------------------------------------------------------- hover
  /** Returns true when the hovered entity changed. */
  setHover(key: string | null, face: number | null): boolean {
    const same = key === null ? this.hoverAt === null : this.hoverAt?.key === key && this.hoverAt?.face === face;
    if (same) return false;
    const prev = this.hoverAt;
    this.hoverAt = key === null ? null : { key, face };
    this.hoverMesh.removeFromParent();
    this.hoverMesh.visible = false;
    if (prev) {
      const pe = this.entries.get(prev.key);
      if (pe) pe.mesh.material.emissive.setRGB(0, 0, 0);
    }
    if (key !== null) {
      const e = this.entries.get(key);
      const src = this.meshes.get(key);
      const r = face !== null ? e?.faces.get(face) : undefined;
      if (e && src && r && r.count > 0) {
        const old = this.hoverMesh.geometry;
        this.hoverMesh.geometry = faceTriangles(src, [r]);
        old.dispose();
        e.group.add(this.hoverMesh);
        this.hoverMesh.visible = true;
      }
    }
    this.syncHoverTint();
    return true;
  }

  private syncHoverTint(): void {
    if (!this.hoverAt) return;
    const e = this.entries.get(this.hoverAt.key);
    if (e) e.mesh.material.emissive.set(theme.hover).multiplyScalar(0.07);
  }

  // ----------------------------------------------------------------------------------------- poses
  setPoses(poses: Record<string, Mat4>): void {
    for (const e of this.list) {
      const m = poses[e.key];
      if (m) mat4ToThree(m, e.pose);
      else e.pose.identity();
      e.group.matrix.copy(e.pose);
      e.group.matrixWorldNeedsUpdate = true;
      e.invDirty = true;
    }
  }

  // ----------------------------------------------------------------------------------------- bounds
  /** World bbox (posed) of `keys` (or every visible solid when keys is undefined/empty). */
  worldBox(keys?: readonly string[] | null): Box3 | null {
    const out = new Box3();
    const use = keys && keys.length ? keys.map((k) => this.entries.get(k)).filter((e): e is SolidEntry => !!e) : this.list.filter((e) => e.visible);
    const list = use.length ? use : keys && keys.length ? [] : this.list;
    for (const e of list) {
      if (e.localBox.isEmpty()) continue;
      out.union(e.localBox.clone().applyMatrix4(e.pose));
    }
    return out.isEmpty() ? null : out;
  }

  /**
   * The 8 corners of each solid's local bbox under its current pose (setPose), for fitting: tighter than the AABB of
   * the posed boxes and always the posed geometry. Same key rules as worldBox.
   */
  worldCorners(keys?: readonly string[] | null): [number, number, number][] {
    const use = keys && keys.length ? keys.map((k) => this.entries.get(k)).filter((e): e is SolidEntry => !!e) : this.list.filter((e) => e.visible);
    const list = use.length ? use : keys && keys.length ? [] : this.list;
    const out: [number, number, number][] = [];
    const p = new Vector3();
    for (const e of list) {
      const b = e.localBox;
      if (b.isEmpty()) continue;
      for (let i = 0; i < 8; i++) {
        p.set(i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z).applyMatrix4(e.pose);
        out.push([p.x, p.y, p.z]);
      }
    }
    return out;
  }

  /** Volume-weighted centroid (CAD pose, from SolidMeta) of `keys`, or the bbox centre when metadata is missing. */
  centroid(keys: readonly string[]): Vector3 | null {
    let w = 0;
    const c = new Vector3();
    for (const k of keys) {
      const e = this.entries.get(k);
      if (!e) continue;
      const m = e.meta;
      if (m && m.centroid_mm && Number.isFinite(m.volume_mm3)) {
        const v = Math.max(Math.abs(m.volume_mm3), 1e-9);
        c.addScaledVector(new Vector3(...m.centroid_mm), v);
        w += v;
      } else if (!e.localBox.isEmpty()) {
        c.add(e.localBox.getCenter(new Vector3()));
        w += 1;
      }
    }
    return w > 0 ? c.multiplyScalar(1 / w) : null;
  }

  // ----------------------------------------------------------------------------------------- picking
  /**
   * Nearest visible hit along the world ray. `keep(p)` rejects points a section removes. A solid drawn transparent is
   * selected through: the nearest opaque hit wins, and a transparent one only when nothing opaque is behind it.
   */
  /** Does the ray meet one of these solids (whatever is hidden or see-through)? */
  covers(origin: Vector3, dir: Vector3, keys: readonly string[]): boolean {
    for (const k of keys) {
      const e = this.entries.get(k);
      if (!e) continue;
      if (e.invDirty) {
        e.poseInv.copy(e.pose).invert();
        e.invDirty = false;
      }
      _o.copy(origin).applyMatrix4(e.poseInv);
      _d.copy(dir).transformDirection(e.poseInv);
      if (raycastPickMesh(e.pick, [_o.x, _o.y, _o.z], [_d.x, _d.y, _d.z], Infinity, undefined)) return true;
    }
    return false;
  }

  /** `fine` (Phase 19, while measuring): a smaller part that is drawn faded in front of a solid one is what was aimed at. Otherwise solid parts go first, so
   * that a click reaches what stands inside a faded housing. */
  raycast(origin: Vector3, dir: Vector3, keep: ((p: Vector3) => boolean) | null, fine = false): ModelHit | null {
    let small: { hit: ModelHit; r: number } | null = null, solid = Infinity;
    let bestOpaque: ModelHit | null = null;
    let bestClear: ModelHit | null = null;
    _ray.set(origin, dir);
    for (const e of this.list) {
      if (!e.group.visible) continue;
      const transparent = e.opacity < 1;
      const limit = transparent ? (fine ? Infinity : (bestClear?.t ?? Infinity)) : (bestOpaque?.t ?? Infinity);
      _sphere.copy(e.localSphere).applyMatrix4(e.pose);
      if (_ray.distanceSqToPoint(_sphere.center) > _sphere.radius * _sphere.radius * 1.0001) continue;
      if (_sphere.center.distanceTo(origin) - _sphere.radius > limit) continue;
      if (e.invDirty) {
        e.poseInv.copy(e.pose).invert();
        e.invDirty = false;
      }
      _o.copy(origin).applyMatrix4(e.poseInv);
      _d.copy(dir).transformDirection(e.poseInv);
      const accept = keep
        ? (t: number) => keep(_p.copy(origin).addScaledVector(dir, t))
        : undefined;
      const h = raycastPickMesh(e.pick, [_o.x, _o.y, _o.z], [_d.x, _d.y, _d.z], limit, accept);
      if (!h) continue;
      const hit: ModelHit = { key: e.key, face_index: h.face_index, t: h.t, point: origin.clone().addScaledVector(dir, h.t) };
      if (transparent) {
        bestClear = hit;
        if (!small || _sphere.radius < small.r) small = { hit, r: _sphere.radius };
      } else {
        bestOpaque = hit;
        solid = _sphere.radius;
      }
    }
    if (fine && small && (!bestOpaque || (small.hit.t < (bestOpaque as ModelHit).t && small.r < solid))) return small.hit;
    return bestOpaque ?? bestClear;
  }
}

// ------------------------------------------------------------------------------------------- ghost (revision overlay)
export class GhostLayer {
  readonly root = new Group();
  private objs: { mesh: Mesh<BufferGeometry, MeshStandardMaterial>; edges: LineSegments2 | null; edgeMat: LineMaterial }[] = [];
  readonly box = new Box3();
  label = "";

  constructor(private readonly clip: Plane[]) {
    this.root.name = "ghost";
    this.root.renderOrder = 5;
  }

  set(meshes: SolidMesh[] | null, opts?: { color?: string; opacity?: number; label?: string }): void {
    this.clear();
    if (!meshes || !meshes.length) return;
    const css = opts?.color || theme.overlay;
    const opacity = Math.max(0.05, Math.min(1, opts?.opacity ?? 0.25));
    this.label = opts?.label ?? "";
    for (const sm of meshes) {
      const g = new BufferGeometry();
      g.setAttribute("position", new BufferAttribute(sm.positions, 3));
      if (sm.normals.length === sm.positions.length) g.setAttribute("normal", new BufferAttribute(sm.normals, 3));
      g.setIndex(new BufferAttribute(sm.indices, 1));
      if (!g.getAttribute("normal")) g.computeVertexNormals();
      g.computeBoundingBox();
      g.computeBoundingSphere();
      if (g.boundingBox) this.box.union(g.boundingBox);
      const mesh = new Mesh(g, ghostMaterial(css, opacity, this.clip));
      mesh.renderOrder = 5;
      const edgeMat = edgeMaterial(this.clip, css, Math.min(0.45, opacity * 1.6), EDGE_WIDTH);
      const edges = makeEdges(sm.edges, edgeMat);
      if (edges) {
        edges.renderOrder = 6;
        this.root.add(edges);
      }
      this.root.add(mesh);
      this.objs.push({ mesh, edges, edgeMat });
    }
  }

  get active(): boolean {
    return this.objs.length > 0;
  }

  clear(): void {
    for (const o of this.objs) {
      o.mesh.geometry.dispose();
      o.mesh.material.dispose();
      o.edges?.geometry.dispose();
      o.edgeMat.dispose();
    }
    this.root.clear();
    this.objs = [];
    this.box.makeEmpty();
    this.label = "";
  }
}
