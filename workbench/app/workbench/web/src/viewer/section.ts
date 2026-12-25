/**
 * Section plane: one world clipping plane shared by every model material (renderer.localClippingEnabled), stencil caps
 * and a faint plane gizmo.
 *
 * Convention (see math.clipPlaneCoefficients): the plane is normal . x = offset_mm; by default the half-space the
 * normal points into is cut away (you look against the normal at the cut). flip keeps that half instead.
 *
 * Caps: the opaque visible solids (LAYER_CAP) are drawn twice into the stencil buffer only, back faces incrementing and
 * front faces decrementing, both clipped. Where the count is non-zero the plane point lies inside material, and a cap
 * quad on the plane is drawn there (flat sectionCap colour with a fine model-space hatch). Requires closed display
 * meshes; a face that failed to triangulate leaves a gap the cap cannot see. Transparent solids get no cap.
 */
import {
  AlwaysStencilFunc,
  BackSide,
  Box3,
  Color,
  DecrementWrapStencilOp,
  DoubleSide,
  FrontSide,
  IncrementWrapStencilOp,
  Matrix4,
  Mesh,
  MeshBasicMaterial,
  NotEqualStencilFunc,
  Plane,
  PlaneGeometry,
  ReplaceStencilOp,
  Scene,
  ShaderMaterial,
  Vector3,
} from "three";
import { LineSegments2 } from "three/addons/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/addons/lines/LineSegmentsGeometry.js";
import type { SectionState } from "../contract";
import { color as theme } from "../theme";
import { clipPlaneCoefficients, perpendicular, cross, normalize, type V3 } from "./math";
import { overlayLineMaterial } from "./materials";

const CAP_VERT = /* glsl */ `
varying vec3 vWorld;
void main() {
  vec4 w = modelMatrix * vec4(position, 1.0);
  vWorld = w.xyz;
  gl_Position = projectionMatrix * viewMatrix * w;
}`;

const CAP_FRAG = /* glsl */ `
uniform vec3 uColor;
uniform vec3 uHatch;
uniform vec3 uDir;
uniform float uSpacing;
varying vec3 vWorld;
void main() {
  float s = dot(vWorld, uDir) / uSpacing;
  float fw = max(fwidth(s), 1e-6);
  float d = abs(fract(s + 0.5) - 0.5);              // distance to the nearest hatch line, in spacings
  float line = 1.0 - smoothstep(0.35 * fw, 1.0 * fw, d);
  float fade = smoothstep(3.0, 7.0, 1.0 / fw);       // hide the hatch when lines are closer than ~5 px
  gl_FragColor = vec4(mix(uColor, uHatch, line * fade * 0.55), 1.0);
  #include <colorspace_fragment>
}`;

export class SectionLayer {
  /** Shared by every clipped material: empty when the section is off, [plane] when on. */
  readonly clip: Plane[] = [];
  readonly plane = new Plane(new Vector3(0, 0, -1), 0);
  state: SectionState = { enabled: false, normal: [0, 0, 1], offset_mm: 0, flip: false, cap: true };
  private inset = 0;

  readonly backStencil: MeshBasicMaterial;
  readonly frontStencil: MeshBasicMaterial;
  readonly capScene = new Scene();
  private capMesh: Mesh<PlaneGeometry, ShaderMaterial>;
  private capMat: ShaderMaterial;
  /** Gizmo: plane outline (drawn in the main scene). */
  readonly gizmo: LineSegments2;
  private gizmoFill: Mesh<PlaneGeometry, MeshBasicMaterial>;

  constructor() {
    const stencil = (side: typeof FrontSide | typeof BackSide, op: typeof IncrementWrapStencilOp | typeof DecrementWrapStencilOp) => {
      const m = new MeshBasicMaterial({
        side,
        colorWrite: false,
        depthWrite: false,
        depthTest: false,
        stencilWrite: true,
        stencilFunc: AlwaysStencilFunc,
        stencilFail: op,
        stencilZFail: op,
        stencilZPass: op,
      });
      m.clippingPlanes = this.clip;
      return m;
    };
    this.backStencil = stencil(BackSide, IncrementWrapStencilOp);
    this.frontStencil = stencil(FrontSide, DecrementWrapStencilOp);

    this.capMat = new ShaderMaterial({
      vertexShader: CAP_VERT,
      fragmentShader: CAP_FRAG,
      uniforms: {
        uColor: { value: new Color(theme.sectionCap) },
        uHatch: { value: new Color(theme.textFaint) },
        uDir: { value: new Vector3(0.7071, 0.7071, 0) },
        uSpacing: { value: 2 },
      },
      side: DoubleSide,
      stencilWrite: true,
      stencilRef: 0,
      stencilFunc: NotEqualStencilFunc,
      stencilFail: ReplaceStencilOp,
      stencilZFail: ReplaceStencilOp,
      stencilZPass: ReplaceStencilOp,
    });
    this.capMesh = new Mesh(new PlaneGeometry(1, 1), this.capMat);
    this.capMesh.matrixAutoUpdate = false;
    this.capMesh.frustumCulled = false;
    this.capScene.add(this.capMesh);

    const g = new LineSegmentsGeometry();
    g.setPositions(new Float32Array(24));
    this.gizmo = new LineSegments2(g, overlayLineMaterial(theme.textMuted, 1, 0.45, false));
    this.gizmo.matrixAutoUpdate = false;
    this.gizmo.frustumCulled = false;
    this.gizmo.visible = false;
    this.gizmo.renderOrder = 8;
    this.gizmoFill = new Mesh(
      new PlaneGeometry(1, 1),
      new MeshBasicMaterial({ color: new Color(theme.accent), transparent: true, opacity: 0.035, depthWrite: false, side: DoubleSide }),
    );
    this.gizmoFill.matrixAutoUpdate = false;
    this.gizmoFill.frustumCulled = false;
    this.gizmoFill.renderOrder = 7;
    this.gizmo.add(this.gizmoFill);
  }

  get capsActive(): boolean {
    return this.state.enabled && this.state.cap;
  }

  /** Apply a new section state; `bounds` (model bbox) sizes the cap and the gizmo. */
  set(s: SectionState, bounds: Box3 | null): void {
    this.state = { ...s, normal: [...s.normal] as V3 };
    const c = clipPlaneCoefficients(s.normal, s.offset_mm, s.flip);
    this.plane.normal.set(c.normal[0], c.normal[1], c.normal[2]);
    // Phase 18: a plane that lies exactly in a face (a cut through a recorded point often does) kept some pixels of that face and
    // clipped others: the cap had holes and slanted edges that no part has. The clipping plane stands a hair (1 um, or 20 ppm of
    // the model) inside the kept side, so such a face is always cut off and the material behind it is capped. Display only: the
    // offset shown, the cap and the outline stay where the user put them.
    const size = bounds && !bounds.isEmpty() ? bounds.getSize(new Vector3()).length() : 0;
    this.inset = Math.max(1e-3, 2e-5 * size);
    this.plane.constant = c.constant - this.inset;
    this.clip.length = 0;
    if (s.enabled) this.clip.push(this.plane);
    this.gizmo.visible = s.enabled;
    this.layout(bounds);
  }

  /** Recompute the cap quad and the gizmo outline for the model bounds. */
  layout(bounds: Box3 | null): void {
    const box = bounds && !bounds.isEmpty() ? bounds : new Box3(new Vector3(-50, -50, -50), new Vector3(50, 50, 50));
    const n = normalize(this.state.normal);
    const unit: V3 = n[0] || n[1] || n[2] ? n : [0, 0, 1];
    const center = box.getCenter(new Vector3());
    const size = box.getSize(new Vector3()).length();
    // plane point closest to the model centre
    const off = this.state.offset_mm / Math.max(Math.hypot(...this.state.normal), 1e-12);
    const dist = center.x * unit[0] + center.y * unit[1] + center.z * unit[2] - off;
    const p = new Vector3(center.x - unit[0] * dist, center.y - unit[1] * dist, center.z - unit[2] * dist);
    // in-plane axes: prefer world Z (or X) projected, so the outline is axis-aligned for principal planes
    const u = perpendicular(unit);
    const v = cross(unit, u);
    const basis = new Matrix4().makeBasis(new Vector3(...u), new Vector3(...v), new Vector3(...unit));
    // cap: a generous quad (the stencil limits it to material)
    const capM = basis.clone().scale(new Vector3(size * 3, size * 3, 1)).setPosition(p);
    this.capMesh.matrix.copy(capM);
    this.capMesh.matrixWorldNeedsUpdate = true;
    this.capMesh.updateMatrixWorld(true);
    // hatch: 45 deg in the plane, spacing ~ 1/120 of the model size
    const hd = new Vector3(...u).add(new Vector3(...v)).normalize();
    (this.capMat.uniforms.uDir.value as Vector3).copy(hd);
    this.capMat.uniforms.uSpacing.value = Math.max(size / 120, 1e-3);

    // gizmo: the box corners projected into the plane, padded
    let u0 = Infinity, u1 = -Infinity, v0 = Infinity, v1 = -Infinity;
    for (let i = 0; i < 8; i++) {
      const q = new Vector3(i & 1 ? box.max.x : box.min.x, i & 2 ? box.max.y : box.min.y, i & 4 ? box.max.z : box.min.z).sub(p);
      const a = q.x * u[0] + q.y * u[1] + q.z * u[2];
      const b = q.x * v[0] + q.y * v[1] + q.z * v[2];
      u0 = Math.min(u0, a);
      u1 = Math.max(u1, a);
      v0 = Math.min(v0, b);
      v1 = Math.max(v1, b);
    }
    const pad = size * 0.06;
    u0 -= pad;
    u1 += pad;
    v0 -= pad;
    v1 += pad;
    const corner = (a: number, b: number) => [p.x + u[0] * a + v[0] * b, p.y + u[1] * a + v[1] * b, p.z + u[2] * a + v[2] * b];
    const c00 = corner(u0, v0), c10 = corner(u1, v0), c11 = corner(u1, v1), c01 = corner(u0, v1);
    const seg = new Float32Array([...c00, ...c10, ...c10, ...c11, ...c11, ...c01, ...c01, ...c00]);
    this.gizmo.geometry.setPositions(seg);
    this.gizmo.matrix.identity();
    this.gizmo.matrixWorldNeedsUpdate = true;
    const fillM = basis
      .clone()
      .scale(new Vector3(u1 - u0, v1 - v0, 1))
      .setPosition(corner((u0 + u1) / 2, (v0 + v1) / 2)[0], corner((u0 + u1) / 2, (v0 + v1) / 2)[1], corner((u0 + u1) / 2, (v0 + v1) / 2)[2]);
    this.gizmoFill.matrix.copy(fillM);
    this.gizmoFill.matrixWorldNeedsUpdate = true;
  }

  /** True when the world point is on the side the section removes. */
  removes(p: Vector3): boolean {
    return this.state.enabled && this.plane.distanceToPoint(p) < -this.inset - 1e-9; // a point in the plane is not removed
  }

  dispose(): void {
    this.backStencil.dispose();
    this.frontStencil.dispose();
    this.capMesh.geometry.dispose();
    this.capMat.dispose();
    this.gizmo.geometry.dispose();
    (this.gizmo.material as { dispose(): void }).dispose();
    this.gizmoFill.geometry.dispose();
    this.gizmoFill.material.dispose();
  }
}
