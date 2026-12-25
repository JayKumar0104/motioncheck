/**
 * Pointer controls (CAD style, Z-up turntable):
 *   left-drag            orbit about the point under the cursor at drag start (the target when over empty space)
 *   right/middle-drag,   pan; the grabbed point stays under the cursor
 *   shift+left-drag
 *   wheel / pinch        zoom about the point under the cursor
 *   click (< 4 px move)  'pick' (any button; right-click gives button 2 for a context menu)
 *   double-click         'dblpick'
 *   move                 hover, processed at most once per animation frame
 * The view cube (top right) takes clicks (standard / edge / corner views) and hover; dragging on it orbits.
 */
import type { CameraRig } from "./camera";
import type { CubeHit } from "./viewcube";
import type { ModelHit } from "./model";
import type { V3 } from "./math";

export interface InteractionHost {
  readonly el: HTMLElement;
  readonly rig: CameraRig;
  pick(x: number, y: number): ModelHit | null;
  cubeContains(x: number, y: number): boolean;
  cubeHit(x: number, y: number): CubeHit | null;
  cubeHover(face: number): void;
  cubeClick(hit: CubeHit): void;
  onPick(kind: "pick" | "dblpick", hit: ModelHit | null, e: MouseEvent, x: number, y: number): void;
  onHover(hit: ModelHit | null, e: MouseEvent | null, x: number, y: number): void;
  setPivot(p: V3 | null): void;
  cameraChanged(): void;
}

interface Drag {
  id: number;
  x0: number;
  y0: number;
  x: number;
  y: number;
  button: number;
  event: PointerEvent;
  mode: "orbit" | "pan" | null;
  pivot: V3 | null;
  panDepth: number | undefined;
  onCube: boolean;
}

const CLICK_SLOP = 4;

export class Interaction {
  private drag: Drag | null = null;
  private hoverPos: { x: number; y: number; e: PointerEvent } | null = null;
  private hoverRaf = 0;
  private wheelPivot: { x: number; y: number; t: number; p: V3 } | null = null;
  private readonly off: (() => void)[] = [];
  enabled = true;

  constructor(private readonly host: InteractionHost) {
    const el = host.el;
    const on = <K extends keyof HTMLElementEventMap>(type: K, fn: (e: HTMLElementEventMap[K]) => void, opts?: AddEventListenerOptions) => {
      el.addEventListener(type, fn as EventListener, opts);
      this.off.push(() => el.removeEventListener(type, fn as EventListener, opts));
    };
    on("pointerdown", (e) => this.down(e));
    on("pointermove", (e) => this.move(e));
    on("pointerup", (e) => this.up(e));
    on("pointercancel", (e) => this.cancel(e));
    on("pointerleave", () => this.leave());
    on("dblclick", (e) => this.dbl(e));
    on("wheel", (e) => this.wheel(e), { passive: false });
    on("contextmenu", (e) => e.preventDefault());
  }

  detach(): void {
    for (const f of this.off) f();
    this.off.length = 0;
    if (this.hoverRaf) cancelAnimationFrame(this.hoverRaf);
    this.hoverRaf = 0;
    this.drag = null;
  }

  get dragging(): boolean {
    return !!this.drag?.mode;
  }

  private local(e: MouseEvent): [number, number] {
    const r = this.host.el.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  }

  private down(e: PointerEvent): void {
    if (!this.enabled || e.button > 2) return;
    const [x, y] = this.local(e);
    try {
      this.host.el.setPointerCapture(e.pointerId);
    } catch {
      /* capture is best effort */
    }
    this.drag = { id: e.pointerId, x0: x, y0: y, x, y, button: e.button, event: e, mode: null, pivot: null, panDepth: undefined, onCube: this.host.cubeContains(x, y) };
    if (e.button === 1) e.preventDefault();
  }

  private startDrag(d: Drag): void {
    const panning = d.button === 2 || d.button === 1 || (d.button === 0 && d.event.shiftKey);
    d.mode = panning ? "pan" : "orbit";
    this.host.rig.stop();
    const hit = d.onCube ? null : this.host.pick(d.x0, d.y0);
    if (d.mode === "orbit") {
      d.pivot = hit ? [hit.point.x, hit.point.y, hit.point.z] : null;
      this.host.setPivot(d.pivot);
      this.host.el.style.cursor = "grabbing";
    } else {
      d.panDepth = hit ? this.host.rig.depthOf([hit.point.x, hit.point.y, hit.point.z]) : undefined;
      this.host.el.style.cursor = "move";
    }
    this.host.onHover(null, null, d.x0, d.y0);
  }

  private move(e: PointerEvent): void {
    if (!this.enabled) return;
    const d = this.drag;
    const [x, y] = this.local(e);
    if (d && d.id === e.pointerId) {
      if (!d.mode && Math.hypot(x - d.x0, y - d.y0) > CLICK_SLOP) this.startDrag(d);
      if (d.mode) {
        const dx = x - d.x;
        const dy = y - d.y;
        const rig = this.host.rig;
        if (d.mode === "orbit") {
          const k = (Math.PI * 1.25) / Math.max(rig.height, 300);
          rig.orbit(-dx * k, dy * k, d.pivot ?? undefined);
        } else {
          const w = rig.worldPerPixel(d.panDepth);
          const b = rig.basis();
          rig.pan(
            (-dx * b.right[0] + dy * b.up[0]) * w,
            (-dx * b.right[1] + dy * b.up[1]) * w,
            (-dx * b.right[2] + dy * b.up[2]) * w,
          );
        }
        this.host.cameraChanged();
      }
      d.x = x;
      d.y = y;
      return;
    }
    // hover, coalesced to one raycast per frame
    this.hoverPos = { x, y, e };
    if (!this.hoverRaf)
      this.hoverRaf = requestAnimationFrame(() => {
        this.hoverRaf = 0;
        const h = this.hoverPos;
        if (!h || this.drag) return;
        if (this.host.cubeContains(h.x, h.y)) {
          const c = this.host.cubeHit(h.x, h.y);
          this.host.cubeHover(c ? c.face : -1);
          this.host.el.style.cursor = c ? "pointer" : "";
          this.host.onHover(null, h.e, h.x, h.y);
          return;
        }
        this.host.cubeHover(-1);
        this.host.el.style.cursor = "";
        this.host.onHover(this.host.pick(h.x, h.y), h.e, h.x, h.y);
      });
  }

  private up(e: PointerEvent): void {
    const d = this.drag;
    if (!d || d.id !== e.pointerId) return;
    this.drag = null;
    try {
      this.host.el.releasePointerCapture(e.pointerId);
    } catch {
      /* ignore */
    }
    this.host.el.style.cursor = "";
    if (d.mode) {
      this.host.setPivot(null);
      this.host.cameraChanged();
      return;
    }
    if (d.onCube) {
      if (d.button === 0) {
        const c = this.host.cubeHit(d.x0, d.y0);
        if (c) this.host.cubeClick(c);
      }
      return;
    }
    this.host.onPick("pick", this.host.pick(d.x0, d.y0), d.event, d.x0, d.y0);
  }

  private cancel(e: PointerEvent): void {
    if (this.drag && this.drag.id === e.pointerId) {
      this.drag = null;
      this.host.setPivot(null);
      this.host.el.style.cursor = "";
    }
  }

  private leave(): void {
    if (this.drag) return;
    this.hoverPos = null;
    this.host.cubeHover(-1);
    this.host.onHover(null, null, -1, -1);
  }

  private dbl(e: MouseEvent): void {
    if (!this.enabled) return;
    const [x, y] = this.local(e);
    if (this.host.cubeContains(x, y)) return;
    this.host.onPick("dblpick", this.host.pick(x, y), e, x, y);
  }

  private wheel(e: WheelEvent): void {
    if (!this.enabled) return;
    e.preventDefault();
    const [x, y] = this.local(e);
    let dy = e.deltaY;
    if (e.deltaMode === 1) dy *= 16;
    else if (e.deltaMode === 2) dy *= 400;
    const k = e.ctrlKey ? 0.01 : 0.0016; // ctrl = trackpad pinch
    const s = Math.min(2, Math.max(0.5, Math.exp(dy * k)));
    const rig = this.host.rig;
    const now = performance.now();
    let pivot: V3;
    const wp = this.wheelPivot;
    if (wp && now - wp.t < 300 && Math.hypot(wp.x - x, wp.y - y) < 3) {
      pivot = wp.p;
    } else {
      const hit = this.host.pick(x, y);
      pivot = hit ? [hit.point.x, hit.point.y, hit.point.z] : rig.pointOnTargetPlane(x, y);
    }
    this.wheelPivot = { x, y, t: now, p: pivot };
    const d0 = rig.state.distance;
    const d1 = Math.max(rig.minDistance(), Math.min(rig.maxDistance(), d0 * s));
    const f = d1 / d0;
    const t = rig.state.target;
    rig.set({
      target: [pivot[0] + (t[0] - pivot[0]) * f, pivot[1] + (t[1] - pivot[1]) * f, pivot[2] + (t[2] - pivot[2]) * f],
      distance: d1,
    });
    this.host.cameraChanged();
  }
}
