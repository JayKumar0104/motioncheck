/**
 * Camera rig: one perspective and one orthographic camera driven by a single orbit state (target, azimuth, elevation,
 * distance), so switching projection keeps the framing (ortho visible height = perspective visible height at the
 * target). Z-up turntable: azimuth about world Z, elevation clamped to [-90, 90] deg (exact top/bottom views are
 * reachable without gimbal flips because the orientation is built from the basis, not from lookAt).
 */
import { Matrix4, OrthographicCamera, PerspectiveCamera, Quaternion, Raycaster, Vector2, Vector3 } from "three";
import {
  easeInOutCubic,
  lerpAngle,
  viewBasis,
  viewHeightForDistance,
  type Basis,
  type V3,
} from "./math";

export type Projection = "perspective" | "orthographic";

export interface OrbitState {
  target: V3;
  az: number;
  el: number;
  distance: number;
}

const VFOV_DEG = 30;
const HALF_PI = Math.PI / 2;

interface Anim {
  from: OrbitState;
  to: OrbitState;
  t0: number;
  ms: number;
}

const _m = new Matrix4();
const _v = new Vector3();
const _r = new Vector3();
const _u = new Vector3();
const _b = new Vector3();

export class CameraRig {
  readonly persp = new PerspectiveCamera(VFOV_DEG, 1, 0.1, 1e5);
  readonly ortho = new OrthographicCamera(-1, 1, 1, -1, 0, 1e5);
  projection: Projection = "perspective";
  state: OrbitState = { target: [0, 0, 0], az: Math.PI / 4, el: Math.atan(1 / Math.SQRT2), distance: 500 };
  width = 1;
  height = 1;
  /** Bounding sphere of everything drawable, for near/far planes. */
  sceneCenter: V3 = [0, 0, 0];
  sceneRadius = 100;
  private anim: Anim | null = null;
  private readonly raycaster = new Raycaster();

  constructor() {
    this.persp.up.set(0, 0, 1);
    this.ortho.up.set(0, 0, 1);
    this.update();
  }

  get camera(): PerspectiveCamera | OrthographicCamera {
    return this.projection === "perspective" ? this.persp : this.ortho;
  }

  get vfov(): number {
    return (VFOV_DEG * Math.PI) / 180;
  }

  get aspect(): number {
    return this.width / Math.max(this.height, 1);
  }

  basis(): Basis {
    return viewBasis(this.state.az, this.state.el);
  }

  /** Visible height in mm at the target plane (both projections). */
  viewHeight(): number {
    return viewHeightForDistance(this.state.distance, this.vfov);
  }

  setSize(w: number, h: number): void {
    this.width = Math.max(1, w);
    this.height = Math.max(1, h);
    this.update();
  }

  /** Bounds for distance clamping. */
  minDistance(): number {
    return Math.max(this.sceneRadius * 2e-4, 1e-3);
  }
  maxDistance(): number {
    return Math.max(this.sceneRadius * 60, 10);
  }

  set(s: Partial<OrbitState>): void {
    this.anim = null;
    this.state = this.normalised({ ...this.state, ...s });
    this.update();
  }

  private normalised(s: OrbitState): OrbitState {
    return {
      target: [s.target[0], s.target[1], s.target[2]],
      az: s.az,
      el: Math.max(-HALF_PI, Math.min(HALF_PI, s.el)),
      distance: Math.max(this.minDistance(), Math.min(this.maxDistance(), s.distance)),
    };
  }

  animateTo(s: Partial<OrbitState>, ms = 260): void {
    const to = this.normalised({ ...this.state, ...s });
    const from = { ...this.state, target: [...this.state.target] as V3 };
    if (ms <= 0) {
      this.set(to);
      return;
    }
    this.anim = { from, to, t0: performance.now(), ms };
  }

  get animating(): boolean {
    return this.anim !== null;
  }

  /** Where the camera is heading: the transition's end state, or the current state. */
  get goal(): OrbitState {
    return this.anim ? this.anim.to : this.state;
  }

  /** Change the end state of a running transition (keeps its timing), or jump when none runs. */
  retarget(s: Partial<OrbitState>): void {
    if (this.anim) this.anim.to = this.normalised({ ...this.anim.to, ...s });
    else this.set(s);
  }

  stop(): void {
    this.anim = null;
  }

  /** Advance the transition; returns true while it is still running. */
  step(now: number): boolean {
    const a = this.anim;
    if (!a) return false;
    const k = easeInOutCubic((now - a.t0) / a.ms);
    const f = a.from;
    const t = a.to;
    this.state = {
      target: [f.target[0] + (t.target[0] - f.target[0]) * k, f.target[1] + (t.target[1] - f.target[1]) * k, f.target[2] + (t.target[2] - f.target[2]) * k],
      az: lerpAngle(f.az, t.az, k),
      el: f.el + (t.el - f.el) * k,
      distance: Math.exp(Math.log(f.distance) + (Math.log(t.distance) - Math.log(f.distance)) * k),
    };
    if (k >= 1) {
      this.state = { ...t, az: t.az };
      this.anim = null;
    }
    this.update();
    return this.anim !== null;
  }

  /** Turntable orbit by (dAz, dEl) radians about `pivot` (default: the target). */
  orbit(dAz: number, dEl: number, pivot?: readonly number[]): void {
    this.anim = null;
    const s = this.state;
    const el = Math.max(-HALF_PI, Math.min(HALF_PI, s.el + dEl));
    const az = s.az + dAz;
    if (pivot) {
      const q0 = quatFor(s.az, s.el, new Quaternion());
      const q1 = quatFor(az, el, new Quaternion());
      const rot = q1.multiply(q0.invert());
      _v.set(s.target[0] - pivot[0], s.target[1] - pivot[1], s.target[2] - pivot[2]).applyQuaternion(rot);
      s.target = [pivot[0] + _v.x, pivot[1] + _v.y, pivot[2] + _v.z];
    }
    s.az = az;
    s.el = el;
    this.update();
  }

  /** Move the target by a world vector. */
  pan(dx: number, dy: number, dz: number): void {
    this.anim = null;
    const t = this.state.target;
    this.state.target = [t[0] + dx, t[1] + dy, t[2] + dz];
    this.update();
  }

  /** Camera position (perspective) or eye (orthographic, pushed back to see the whole scene). */
  update(): void {
    const s = this.state;
    const b = viewBasis(s.az, s.el);
    _r.set(b.right[0], b.right[1], b.right[2]);
    _u.set(b.up[0], b.up[1], b.up[2]);
    _b.set(b.back[0], b.back[1], b.back[2]);
    _m.makeBasis(_r, _u, _b);
    const R = this.sceneRadius * 1.6 + 1e-3;
    const toCenter = Math.hypot(s.target[0] - this.sceneCenter[0], s.target[1] - this.sceneCenter[1], s.target[2] - this.sceneCenter[2]);

    // perspective
    const p = this.persp;
    p.quaternion.setFromRotationMatrix(_m);
    p.position.set(s.target[0] + _b.x * s.distance, s.target[1] + _b.y * s.distance, s.target[2] + _b.z * s.distance);
    const dc = p.position.distanceTo(_v.set(this.sceneCenter[0], this.sceneCenter[1], this.sceneCenter[2]));
    const far = dc + R * 2 + s.distance;
    const near = Math.max(dc - R, s.distance * 0.05, far * 1e-5);
    p.near = near;
    p.far = far;
    p.aspect = this.aspect;
    p.updateProjectionMatrix();
    p.updateMatrixWorld(true);

    // orthographic: same orientation, frustum height = perspective height at the target
    const o = this.ortho;
    const halfH = this.viewHeight() / 2;
    const halfW = halfH * this.aspect;
    const back = toCenter + R + s.distance;
    o.quaternion.copy(p.quaternion);
    o.position.set(s.target[0] + _b.x * back, s.target[1] + _b.y * back, s.target[2] + _b.z * back);
    o.left = -halfW;
    o.right = halfW;
    o.top = halfH;
    o.bottom = -halfH;
    o.zoom = 1;
    o.near = 0;
    o.far = back + toCenter + R * 2 + 1;
    o.updateProjectionMatrix();
    o.updateMatrixWorld(true);
  }

  /** World ray through CSS-pixel position (x, y) of the viewport. */
  ray(x: number, y: number): { origin: Vector3; dir: Vector3 } {
    const ndc = new Vector2((x / this.width) * 2 - 1, -(y / this.height) * 2 + 1);
    this.raycaster.setFromCamera(ndc, this.camera);
    return { origin: this.raycaster.ray.origin.clone(), dir: this.raycaster.ray.direction.clone() };
  }

  /** Where the ray through (x, y) meets the plane through the target facing the camera. */
  pointOnTargetPlane(x: number, y: number): V3 {
    const { origin, dir } = this.ray(x, y);
    const b = this.basis();
    const n = new Vector3(b.back[0], b.back[1], b.back[2]);
    const t0 = new Vector3(...this.state.target);
    const denom = dir.dot(n);
    if (Math.abs(denom) < 1e-12) return [...this.state.target];
    const t = t0.sub(origin).dot(n) / denom;
    const p = origin.addScaledVector(dir, t);
    return [p.x, p.y, p.z];
  }

  /** Depth (along the view direction) of world point p from the eye of the perspective camera. */
  depthOf(p: readonly number[]): number {
    const b = this.basis();
    const c = this.persp.position;
    return -((p[0] - c.x) * b.back[0] + (p[1] - c.y) * b.back[1] + (p[2] - c.z) * b.back[2]);
  }

  /** World mm per CSS pixel at depth `depth` (perspective) or anywhere (orthographic). */
  worldPerPixel(depth?: number): number {
    if (this.projection === "orthographic" || depth === undefined) return this.viewHeight() / this.height;
    return viewHeightForDistance(Math.max(depth, this.persp.near), this.vfov) / this.height;
  }
}

export function quatFor(az: number, el: number, out: Quaternion): Quaternion {
  const b = viewBasis(az, el);
  _m.makeBasis(_r.set(...b.right), _u.set(...b.up), _b.set(...b.back));
  return out.setFromRotationMatrix(_m);
}
