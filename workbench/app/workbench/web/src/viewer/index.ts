/**
 * MotionCheck Workbench viewer (lane V): the imperative three.js engine behind ViewerAPI (phase11/SPEC.md section 4).
 *
 *   const v = createViewer();   // cheap; no DOM or WebGL yet. Every API call is valid before mount (state is kept).
 *   v.mount(div);               // creates the WebGL canvas + annotation overlay inside `div` (fills it)
 *   v.dispose();                // releases WebGL, DOM nodes, observers and listeners on the element
 *   v.mount(div);               // allowed again after dispose (React StrictMode): the retained state is redrawn
 *
 * Conventions: assembly frame, Z up, mm. Standard views: front looks along +Y (camera on -Y), back along -Y, right
 * along -X, left along +X, top along -Z (+Y up on screen), bottom along +Z, iso from (+1,-1,+1). Rendering is on
 * demand: a frame is drawn only when state changes, the camera moves or a transition runs.
 * Display mesh only: nothing here measures; measurements arrive exact from the server (showMeasurement).
 *
 * Events: 'pick' on click (pointer moved < 4 px; any button, right = 2 for a context menu), 'dblpick' on double-click
 * (the viewer does not fit by itself: the UI decides), 'hover' at most once per frame (button = -1; solid null when
 * over empty space or the view cube), 'camera' when projection or mm_per_px changes (replayed to new listeners).
 * Picking selects through transparent solids (nearest opaque hit wins) and ignores what a section cuts away.
 * Unknown keys (e.g. "@env:NAME" tool envelopes) are ignored by every per-solid call.
 * loadModel resets per-solid state (visibility, opacity, selection, highlights, poses) and clears markers, the
 * measurement, the motion axis and the revision overlay; section, axes, edges and projection persist. Reloading the
 * same model_id keeps the camera.
 */
import {
  Box3,
  Color,
  DirectionalLight,
  Group,
  HemisphereLight,
  Object3D,
  Scene,
  Vector3,
  WebGLRenderer,
} from "three";
import { LineSegments2 } from "three/addons/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/addons/lines/LineSegmentsGeometry.js";
import { LineMaterial } from "three/addons/lines/LineMaterial.js";
import type {
  CameraEvent,
  Highlight,
  Mat4,
  Marker,
  Measurement,
  ModelInfo,
  Motion,
  PickEvent,
  SectionState,
  Selection,
  SolidMesh,
  StandardView,
  Vec3,
  ViewerAPI,
  ViewerEvent,
} from "../contract";
import { color as theme } from "../theme";
import { CameraRig, type Projection } from "./camera";
import { Annotations, type WorldLabel } from "./annotations";
import { Interaction } from "./interaction";
import { anglesFromDirection, boxCorners, dot, fitPoints, norm, sub, mat4ToThree, STANDARD_VIEWS, viewBasis, type V3 } from "./math";
import { GhostLayer, LAYER_CAP, ModelLayer, type ModelHit } from "./model";
import { buildMotionGlyph, disposeGroup } from "./motion";
import { SectionLayer } from "./section";
import { ViewCube, type CubeHit } from "./viewcube";

export { formatMm } from "./math";

type Listener = (e: PickEvent | CameraEvent) => void;

export interface ViewerStats {
  frames: number;
  lastFrameMs: number;
  lastPickMs: number;
  drawCalls: number;
  triangles: number;
  solids: number;
  loadMs: number;
}

const FIT_MARGIN = 1.15;
/** Top strip kept clear of the model when fitting (the UI's floating view toolbar). */
const FIT_INSET_TOP_PX = 66;
const TRANSITION_MS = 260;

const _v = new Vector3();

class Viewer implements ViewerAPI {
  // ------------------------------------------------------------------ retained state (survives dispose/mount)
  private info: ModelInfo | null = null;
  private hidden = new Set<string>();
  private isolateSaved: Set<string> | null = null;
  private opacity = new Map<string, number>();
  private selection: Selection = { solids: [], faces: [] };
  private highlights: Highlight[] = [];
  private poses: Record<string, Mat4> = {};
  private axesVisible = false;
  private listeners = new Map<ViewerEvent, Set<Listener>>();

  // ------------------------------------------------------------------ scene graph (no GL needed)
  private readonly scene = new Scene();
  private readonly rig = new CameraRig();
  private readonly section = new SectionLayer();
  private readonly model = new ModelLayer(this.section.clip);
  private readonly ghost = new GhostLayer(this.section.clip);
  /** The moving parts at the end of their travel (the check builder's preview). */
  private readonly atEnd = new GhostLayer([]);
  private meshes: SolidMesh[] = [];
  private readonly lightRig = new Group();
  private readonly axes: LineSegments2;
  private axesLength = 100;
  private motionGlyph: Group | null = null;
  private cube: ViewCube | null = null;
  private annotations: Annotations | null = null;
  private ghostLabel: WorldLabel | null = null;
  private readonly sceneBox = new Box3();

  // ------------------------------------------------------------------ mounted resources
  private renderer: WebGLRenderer | null = null;
  private host: HTMLElement | null = null;
  private wrap: HTMLDivElement | null = null;
  private resizeObs: ResizeObserver | null = null;
  private interaction: Interaction | null = null;
  private raf = 0;
  private width = 1;
  private height = 1;
  private lastCamera: CameraEvent | null = null;
  private hostPositionSet = false;
  readonly stats: ViewerStats = { frames: 0, lastFrameMs: 0, lastPickMs: 0, drawCalls: 0, triangles: 0, solids: 0, loadMs: 0 };

  constructor() {
    this.scene.name = "motioncheck";
    this.atEnd.root.matrixAutoUpdate = false;
    this.scene.add(this.model.root, this.ghost.root, this.atEnd.root, this.section.gizmo, this.lightRig);

    // lights: a hemisphere fixed to world Z (sky above) plus key and fill lights that follow the camera
    const hemi = new HemisphereLight(new Color("#f4f7fb"), new Color("#2c3036"), 1.05);
    hemi.position.set(0, 0, 1);
    this.scene.add(hemi);
    const key = new DirectionalLight(new Color("#ffffff"), 2.1);
    key.position.set(-0.55, 0.85, 1.0);
    const fill = new DirectionalLight(new Color("#dce6f5"), 0.75);
    fill.position.set(0.9, -0.35, 0.55);
    const keyTarget = new Object3D();
    key.target = keyTarget;
    fill.target = keyTarget;
    this.lightRig.add(key, fill, keyTarget);

    // assembly axes at the origin
    const g = new LineSegmentsGeometry();
    g.setPositions(new Float32Array(18));
    const cx = new Color(theme.axisX), cy = new Color(theme.axisY), cz = new Color(theme.axisZ);
    g.setColors(new Float32Array([cx.r, cx.g, cx.b, cx.r, cx.g, cx.b, cy.r, cy.g, cy.b, cy.r, cy.g, cy.b, cz.r, cz.g, cz.b, cz.r, cz.g, cz.b]));
    const am = new LineMaterial({ linewidth: 2, vertexColors: true, worldUnits: false, transparent: true, opacity: 0.95 });
    am.depthTest = false;
    am.depthWrite = false;
    this.axes = new LineSegments2(g, am);
    this.axes.renderOrder = 12;
    this.axes.visible = false;
    this.axes.frustumCulled = false;
    this.scene.add(this.axes);
    this.setAxesLength(100);
  }

  // =========================================================================================== lifecycle
  mount(el: HTMLElement): void {
    if (this.renderer) {
      if (this.host === el) return;
      this.dispose();
    }
    // WebGL first: if it is unavailable this throws before the host element is touched.
    const renderer = new WebGLRenderer({ antialias: true, stencil: true, alpha: false, powerPreference: "high-performance" });
    this.host = el;
    if (getComputedStyle(el).position === "static") {
      el.style.position = "relative";
      this.hostPositionSet = true;
    }
    const wrap = document.createElement("div");
    wrap.className = "mc-viewer";
    Object.assign(wrap.style, { position: "absolute", inset: "0", overflow: "hidden", background: theme.viewport });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.localClippingEnabled = true;
    renderer.autoClear = false;
    renderer.info.autoReset = false;
    renderer.setClearColor(new Color(theme.viewport), 1);
    const canvas = renderer.domElement;
    Object.assign(canvas.style, { position: "absolute", inset: "0", width: "100%", height: "100%", display: "block", touchAction: "none", outline: "none" });
    // a lost context is said on screen (the rest of the Workbench goes on); most browsers give it back by themselves
    canvas.addEventListener("webglcontextlost", (e) => {
      e.preventDefault();
      if (this.renderer === renderer) this.contextListeners.forEach((f) => f(false));
    });
    canvas.addEventListener("webglcontextrestored", () => {
      if (this.renderer !== renderer) return;
      this.contextListeners.forEach((f) => f(true));
      this.invalidate();
    });
    wrap.appendChild(canvas);
    this.cube ??= new ViewCube();
    this.annotations ??= new Annotations();
    wrap.appendChild(this.annotations.canvas);
    el.appendChild(wrap);
    this.wrap = wrap;
    this.renderer = renderer;
    this.interaction = new Interaction({
      el: canvas,
      rig: this.rig,
      pick: (x, y) => this.pickAt(x, y),
      cubeContains: (x, y) => !!this.cube && this.cube.contains(x, y, this.width),
      cubeHit: (x, y) => (this.cube ? this.cube.hit(x, y, this.width, this.rig.camera.quaternion) : null),
      cubeHover: (f) => {
        if (this.cube?.setHover(f)) this.invalidate();
      },
      cubeClick: (h) => this.cubeClick(h),
      onPick: (kind, hit, e, x, y) => this.emit(kind, this.pickEvent(hit, e, x, y)),
      onHover: (hit, e, x, y) => this.hovered(hit, e, x, y),
      setPivot: (p) => {
        if (this.annotations) this.annotations.pivot = p;
        this.invalidate();
      },
      cameraChanged: () => this.userCamera(),
    });
    this.resizeObs = new ResizeObserver(() => this.resize());
    this.resizeObs.observe(el);
    window.addEventListener("resize", this.onWindowResize); // devicePixelRatio changes (moving between displays)
    this.resize();
  }

  dispose(): void {
    if (this.raf) cancelAnimationFrame(this.raf);
    this.raf = 0;
    this.interaction?.detach();
    this.interaction = null;
    this.resizeObs?.disconnect();
    this.resizeObs = null;
    window.removeEventListener("resize", this.onWindowResize);
    this.model.setHover(null, null);
    if (this.renderer) {
      this.model.releaseGpu();
      this.ghost.root.traverse((o) => {
        const m = o as { geometry?: { dispose(): void }; material?: { dispose(): void } };
        m.geometry?.dispose();
        m.material?.dispose();
      });
      this.cube?.dispose();
      this.cube = null;
      this.renderer.dispose();
      this.renderer.forceContextLoss();
      this.renderer = null;
    }
    this.wrap?.remove();
    this.wrap = null;
    if (this.host && this.hostPositionSet) this.host.style.position = "";
    this.hostPositionSet = false;
    this.host = null;
    this.lastCamera = null;
  }

  private readonly contextListeners = new Set<(alive: boolean) => void>();
  onContext(cb: (alive: boolean) => void): () => void {
    this.contextListeners.add(cb);
    return () => void this.contextListeners.delete(cb);
  }

  private readonly onWindowResize = (): void => this.resize();

  resize(): void {
    const r = this.renderer;
    const el = this.host;
    if (!r || !el) return;
    const w = Math.max(1, Math.floor(el.clientWidth));
    const h = Math.max(1, Math.floor(el.clientHeight));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (r.getPixelRatio() !== dpr) r.setPixelRatio(dpr);
    this.width = w;
    this.height = h;
    r.setSize(w, h, false);
    this.annotations?.resize(w, h, dpr);
    const sized = w !== this.rig.width || h !== this.rig.height;
    this.rig.setSize(w, h);
    if (this.framingPending) this.resolveFraming();
    else if (this.framing && sized) this.applyFraming("retarget"); // keep the programmatic framing until the user moves
    this.renderNow();
  }

  // =========================================================================================== framing
  /**
   * Programmatic framing: loadModel's initial view, fit, viewStandard, view-cube clicks and focusPoint. It is resolved
   * on the next frame, so setPose / setVisibility calls made in the same tick count whatever the call order, and it is
   * re-applied when the viewport is resized or the projection changes, until the user orbits, pans or zooms.
   */
  private framing: { keys: string[] | null; angles: { az: number; el: number } | null; focus: { xyz: V3; r: number } | null; margin?: number } | null = null;
  private framingPending: "animate" | "jump" | null = null;

  private requestFraming(f: NonNullable<Viewer["framing"]>, mode: "animate" | "jump"): void {
    this.framing = f;
    this.framingPending = mode;
    this.invalidate();
  }

  private resolveFraming(): void {
    if (!this.framingPending || this.width <= 1 || this.height <= 1) return; // wait for a real viewport size
    const mode = this.framingPending;
    this.framingPending = null;
    this.applyFraming(mode);
  }

  private applyFraming(mode: "animate" | "jump" | "retarget"): void {
    const f = this.framing;
    if (!f) return;
    const goal = this.rig.goal;
    const az = f.angles?.az ?? goal.az;
    const el = f.angles?.el ?? goal.el;
    let fit: { center: V3; distance: number } | null;
    if (f.focus) {
      const b = viewBasis(az, el);
      const { xyz, r } = f.focus;
      const pts: V3[] = [];
      for (const v of [b.right, b.up, b.back]) for (const s of [-r, r]) pts.push([xyz[0] + v[0] * s, xyz[1] + v[1] * s, xyz[2] + v[2] * s]);
      fit = this.fitPointsNow(pts, az, el, 1.1);
    } else fit = this.fitFor(f.keys, az, el, f.margin);
    const s = fit ? { az, el, target: fit.center, distance: fit.distance } : f.angles ? { az, el } : null;
    if (!s) return;
    if (mode === "animate") this.rig.animateTo(s, TRANSITION_MS);
    else if (mode === "retarget") this.rig.retarget(s);
    else this.rig.set(s);
  }

  /** The user moved the camera: drop the programmatic framing (no refit on resize any more). */
  private userCamera(): void {
    this.framing = null;
    this.framingPending = null;
    this.invalidate();
  }

  // =========================================================================================== model
  loadModel(info: ModelInfo, meshes: SolidMesh[]): void {
    const t0 = performance.now();
    const sameModel = !!this.info && this.info.model_id === info.model_id && this.model.size > 0;
    this.info = info;
    this.meshes = meshes;
    this.setGhosts(null);
    this.hidden.clear();
    this.isolateSaved = null;
    this.opacity.clear();
    this.selection = { solids: [], faces: [] };
    this.highlights = [];
    this.poses = {};
    this.clearAnnotations();
    this.ghost.set(null);
    this.ghostLabel = null;
    this.model.build(info, meshes);
    this.model.setEdgesVisible(this.edgesVisible);
    this.model.setSectionOpen(this.section.state.enabled);
    this.applyAll();
    this.updateBounds();
    this.section.layout(this.sceneBox.isEmpty() ? null : this.sceneBox);
    const diag = this.model.cadBox.isEmpty() ? 100 : this.model.cadBox.getSize(_v).length();
    this.setAxesLength(diag * 0.3);
    if (!sameModel) {
      // iso + fit now (so a following fit() starts from it), and again on the next frame / first real size
      const iso = STANDARD_VIEWS.iso;
      this.framing = { keys: null, angles: { az: iso.az, el: iso.el }, focus: null };
      this.applyFraming("jump");
      this.framingPending = "jump";
    }
    this.axes.visible = this.axesVisible && this.model.size > 0;
    this.stats.loadMs = performance.now() - t0;
    this.stats.solids = this.model.size;
    this.invalidate();
  }

  clearModel(): void {
    this.info = null;
    this.meshes = [];
    this.setGhosts(null);
    this.model.clear();
    this.hidden.clear();
    this.isolateSaved = null;
    this.opacity.clear();
    this.selection = { solids: [], faces: [] };
    this.highlights = [];
    this.poses = {};
    this.clearAnnotations();
    this.ghost.set(null);
    this.ghostLabel = null;
    this.updateBounds();
    this.framing = null;
    this.framingPending = null;
    this.axes.visible = false;
    this.stats.solids = 0;
    this.invalidate();
  }

  private clearAnnotations(): void {
    this.setMotionGlyph(null);
    if (this.annotations) {
      this.annotations.markers = [];
      this.annotations.measurement = null;
    }
    this.pendingMarkers = [];
    this.pendingMeasurement = null;
  }

  private applyAll(): void {
    this.model.applyVisibility((k) => !this.hidden.has(k));
    this.model.applyOpacity(this.opacity);
    this.model.applyAppearance(this.selection, this.highlights);
    this.model.setPoses(this.poses);
  }

  // =========================================================================================== visibility
  setVisibility(keys: string[], visible: boolean): void {
    for (const k of keys) {
      if (visible) this.hidden.delete(k);
      else this.hidden.add(k);
    }
    this.model.applyVisibility((k) => !this.hidden.has(k));
    this.invalidate();
  }

  showAll(): void {
    this.hidden.clear();
    this.isolateSaved = null;
    this.model.applyVisibility(() => true);
    this.invalidate();
  }

  isolate(keys: string[] | null): void {
    if (keys === null) {
      if (this.isolateSaved) this.hidden = this.isolateSaved;
      this.isolateSaved = null;
    } else {
      if (!this.isolateSaved) this.isolateSaved = new Set(this.hidden);
      const keep = new Set(keys);
      this.hidden = new Set(this.model.keys().filter((k) => !keep.has(k)));
    }
    this.model.applyVisibility((k) => !this.hidden.has(k));
    this.invalidate();
  }

  setOpacity(keys: string[], opacity: number): void {
    const o = Number.isFinite(opacity) ? Math.max(0, Math.min(1, opacity)) : 1;
    for (const k of keys) {
      if (o >= 1) this.opacity.delete(k);
      else this.opacity.set(k, o);
    }
    this.model.applyOpacity(this.opacity);
    this.invalidate();
  }

  // =========================================================================================== appearance
  setSelection(sel: Selection): void {
    this.selection = { solids: [...(sel?.solids ?? [])], faces: [...(sel?.faces ?? [])] };
    this.model.applyAppearance(this.selection, this.highlights);
    this.invalidate();
  }

  highlight(h: Highlight[]): void {
    this.highlights = [...(h ?? [])];
    this.model.applyAppearance(this.selection, this.highlights);
    this.invalidate();
  }

  private edgesVisible = true;
  setEdgesVisible(b: boolean): void {
    this.edgesVisible = b;
    this.model.setEdgesVisible(b);
    this.invalidate();
  }

  // =========================================================================================== poses
  setPose(poses: Record<string, Mat4>): void {
    this.poses = poses ?? {};
    this.model.setPoses(this.poses);
    this.updateBounds();
    this.invalidate();
  }

  // =========================================================================================== camera
  setProjection(p: Projection): void {
    if (p !== "perspective" && p !== "orthographic") return;
    if (p === this.rig.projection) return;
    this.rig.projection = p;
    this.rig.update();
    // the ortho visible height equals the perspective one at the target (same framing); a programmatic framing that
    // is still in force is refitted for the new projection so nothing is cut off
    if (this.framing && !this.framingPending) this.applyFraming("retarget");
    this.invalidate();
  }

  getProjection(): Projection {
    return this.rig.projection;
  }

  /** Usable-area fit for a view orientation, keeping the top FIT_INSET_TOP_PX clear for the floating view toolbar. */
  private fitPointsNow(pts: V3[], az: number, el: number, margin: number): { center: V3; distance: number } | null {
    const inset = this.height > 1 ? Math.min(FIT_INSET_TOP_PX / this.height, 0.3) : 0;
    return fitPoints(pts, viewBasis(az, el), this.rig.vfov, this.rig.aspect, margin, this.rig.projection === "orthographic", inset);
  }

  /**
   * Fit for a view orientation: frames `keys` (or every visible solid, plus the revision overlay) using each solid's
   * bbox corners under its current pose, so posed solids are framed where they are drawn.
   */
  private fitFor(keys: readonly string[] | null, az: number, el: number, margin = FIT_MARGIN): { center: V3; distance: number } | null {
    const pts: V3[] = this.model.worldCorners(keys);
    if ((!keys || !keys.length) && !this.ghost.box.isEmpty()) {
      const g = this.ghost.box;
      pts.push(...boxCorners([g.min.x, g.min.y, g.min.z, g.max.x, g.max.y, g.max.z]));
    }
    if (!pts.length) return null;
    return this.fitPointsNow(pts, az, el, margin);
  }

  viewStandard(v: StandardView): void {
    const a = STANDARD_VIEWS[v];
    if (!a) return;
    this.viewAngles(a.az, a.el);
  }

  private viewAngles(az: number, el: number): void {
    this.requestFraming({ keys: null, angles: { az, el }, focus: null }, "animate");
  }

  fit(keys?: string[]): void {
    const k = Array.isArray(keys) && keys.length ? [...keys] : null;
    if (k && !k.some((x) => this.model.entries.has(x))) return; // only unknown keys (e.g. "@env:NAME"): nothing to frame
    this.requestFraming({ keys: k, angles: null, focus: null }, "animate");
  }

  /** phase 13 (F2): a standard view direction and a focus point in one framing request (one replaces the other). */
  viewStandardAt(v: StandardView, xyz: Vec3, radius_mm: number): void {
    const a = STANDARD_VIEWS[v];
    if (!a || !xyz || xyz.length < 3 || !xyz.every((c) => Number.isFinite(c))) return;
    const r = Number.isFinite(radius_mm) && radius_mm > 0 ? radius_mm : Math.max(this.rig.sceneRadius * 0.15, 1);
    this.requestFraming({ keys: null, angles: { az: a.az, el: a.el }, focus: { xyz: [xyz[0], xyz[1], xyz[2]], r } }, "animate");
  }

  focusPoint(xyz: Vec3, radius_mm: number): void {
    if (!xyz || xyz.length < 3 || !xyz.every((c) => Number.isFinite(c))) return;
    const r = Number.isFinite(radius_mm) && radius_mm > 0 ? radius_mm : Math.max(this.rig.sceneRadius * 0.15, 1);
    this.requestFraming({ keys: null, angles: null, focus: { xyz: [xyz[0], xyz[1], xyz[2]], r } }, "animate");
  }

  /** The gap between two points of two parts, seen across: of a ring of directions the one in which it is longest on screen, the travel too, and
   * neither part stands before it. When one part is much larger than the other the smaller one is framed, with the gap in the middle. */
  lookAtGap(a: Vec3, b: Vec3, keys: string[], along: Vec3 | null): void {
    const known = keys.filter((k) => this.model.entries.has(k));
    if (!known.length) return;
    this.scene.updateMatrixWorld();
    const gap = sub(b, a);
    const len = norm(gap);
    const mid: V3 = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2];
    const across = (d: V3, v: readonly number[] | null, l: number) => (v && l > 1e-6 ? Math.sqrt(Math.max(0, 1 - (dot(d, v as V3) / l) ** 2)) : 1);
    const usual = viewBasis(STANDARD_VIEWS.iso.az, STANDARD_VIEWS.iso.el).back;
    let best = { score: -1, az: STANDARD_VIEWS.iso.az, el: STANDARD_VIEWS.iso.el };
    for (const el of [0.3, 0.55, 0.85])
      for (let i = 0; i < 16; i++) {
        const az = STANDARD_VIEWS.iso.az + (i * Math.PI) / 8;
        const d = viewBasis(az, el).back;
        const free = !this.model.covers(new Vector3(mid[0] + d[0] * 1e-3, mid[1] + d[1] * 1e-3, mid[2] + d[2] * 1e-3), new Vector3(...d), known);
        const score = 2 * across(d, gap, len) + 0.8 * across(d, along, along ? norm(along as V3) : 0) + (free ? 1.8 : 0) + 0.45 * dot(d, usual);
        if (score > best.score) best = { score, az, el };
      }
    const size = (k: string) => {
      const c = this.model.worldCorners([k]);
      return c.length ? norm(sub(c[0], c[7])) : 0;
    };
    const sizes = known.map(size).sort((x, y) => x - y);
    const uneven = sizes.length > 1 && sizes[1] > 2.5 * sizes[0];
    this.requestFraming(
      { keys: known, angles: { az: best.az, el: best.el }, focus: uneven ? { xyz: mid, r: Math.max(sizes[0] * 1.1, len * 2) } : null, margin: 2.5 },
      "animate",
    );
  }

  private cubeClick(h: CubeHit): void {
    if (h.view) this.viewStandard(h.view);
    else {
      const a = anglesFromDirection(h.dir, this.rig.goal.az);
      this.viewAngles(a.az, a.el);
    }
  }

  // =========================================================================================== section
  setSection(s: SectionState): void {
    if (!s) return;
    this.section.set(s, this.sceneBox.isEmpty() ? null : this.sceneBox);
    this.model.setSectionOpen(s.enabled);
    this.invalidate();
  }

  // =========================================================================================== glyphs
  setAxesVisible(b: boolean): void {
    this.axesVisible = b;
    this.axes.visible = b && this.model.size > 0; // no axes over the empty state
    this.invalidate();
  }

  private setAxesLength(L: number): void {
    this.axesLength = Math.max(L, 1);
    const l = this.axesLength;
    this.axes.geometry.setPositions(new Float32Array([0, 0, 0, l, 0, 0, 0, 0, 0, 0, l, 0, 0, 0, 0, 0, 0, l]));
  }

  showMotionAxis(m: Motion | null): void {
    if (!m) {
      this.setMotionGlyph(null);
      this.invalidate();
      return;
    }
    this.setMotionGlyph(buildMotionGlyph({ motion: m, centroid: this.motionStart(m), box: this.model.worldBox(null) ?? (this.model.cadBox.isEmpty() ? null : this.model.cadBox) }));
    this.invalidate();
  }

  /**
   * Where the moving solids start (parameter 0): their CAD centroid under the non-motion pose, i.e. base_poses[key]
   * when the motion states one, else the state pose (poses.ts scenePoses composes the motion after that). A motion
   * whose moving key is a tool envelope ("@env:NAME", no mesh) starts at translation.origin_mm (the tip at s = 0).
   */
  private motionStart(m: Motion): V3 | null {
    const meshKeys = m.moving.filter((k) => this.model.entries.has(k));
    const c = meshKeys.length ? this.model.centroid(meshKeys) : null;
    if (c) {
      const base =
        meshKeys.map((k) => m.base_poses?.[k]).find((x) => !!x) ??
        m.state?.posed?.find((p) => p.solids.some((k) => meshKeys.includes(k)))?.mat4;
      if (base) c.applyMatrix4(mat4ToThree(base));
      return [c.x, c.y, c.z];
    }
    const origin = (m.translation as { origin_mm?: unknown } | undefined)?.origin_mm;
    if (Array.isArray(origin) && origin.length === 3 && origin.every((x) => typeof x === "number" && Number.isFinite(x)))
      return [origin[0], origin[1], origin[2]];
    return null;
  }

  private setMotionGlyph(g: Group | null): void {
    if (this.motionGlyph) {
      this.scene.remove(this.motionGlyph);
      disposeGroup(this.motionGlyph);
    }
    this.motionGlyph = g;
    if (g) this.scene.add(g);
  }

  private pendingMarkers: Marker[] = [];
  private pendingMeasurement: Measurement | null = null;
  private needs: number | null = null;
  private tentative: "preview" | "scan" | null = null;
  private names: { key: string; text: string; color: string }[] = [];

  /** Names written at two or more parts (the pair of a finding). */
  setNames(names: { key: string; text: string; color: string }[]): void {
    this.names = names;
    this.invalidate();
  }

  setGhosts(g: { keys: string[]; mat4: Mat4 } | null): void {
    const of = g ? this.meshes.filter((m) => g.keys.includes(m.key)) : [];
    this.atEnd.set(of.length ? of : null, { color: theme.moving, opacity: 0.2 });
    if (g && of.length) {
      this.atEnd.root.matrix.copy(mat4ToThree(g.mat4));
      this.atEnd.root.matrixWorldNeedsUpdate = true;
      this.atEnd.box.applyMatrix4(this.atEnd.root.matrix);
    }
    this.updateBounds();
    this.invalidate();
  }

  showMeasurement(m: Measurement | null, needs_mm: number | null = null, tentative: "preview" | "scan" | null = null): void {
    this.pendingMeasurement = m;
    this.needs = needs_mm;
    this.tentative = tentative;
    if (this.annotations) this.annotations.measurement = m;
    this.invalidate();
  }

  showMarkers(markers: Marker[]): void {
    this.pendingMarkers = [...(markers ?? [])];
    if (this.annotations) this.annotations.markers = this.pendingMarkers;
    this.invalidate();
  }

  setOverlay(meshes: SolidMesh[] | null, opts?: { color?: string; opacity?: number; label?: string }): void {
    this.ghost.set(meshes, opts);
    this.ghostLabel = null;
    if (this.ghost.active && opts?.label) {
      const b = this.ghost.box;
      const c = b.getCenter(new Vector3());
      this.ghostLabel = { pos: [c.x, c.y, b.max.z], text: opts.label, color: opts.color || theme.overlay, pill: true };
    }
    this.updateBounds();
    this.section.layout(this.sceneBox.isEmpty() ? null : this.sceneBox);
    this.invalidate();
  }

  // =========================================================================================== events
  on(event: "pick" | "dblpick" | "hover", cb: (e: PickEvent) => void): () => void;
  on(event: "camera", cb: (e: CameraEvent) => void): () => void;
  on(event: ViewerEvent, cb: ((e: PickEvent) => void) | ((e: CameraEvent) => void)): () => void {
    let set = this.listeners.get(event);
    if (!set) this.listeners.set(event, (set = new Set()));
    const fn = cb as Listener;
    set.add(fn);
    if (event === "camera" && this.lastCamera) (cb as (e: CameraEvent) => void)(this.lastCamera);
    return () => {
      set?.delete(fn);
    };
  }

  private emit(event: ViewerEvent, e: PickEvent | CameraEvent): void {
    const set = this.listeners.get(event);
    if (!set) return;
    for (const fn of [...set]) {
      try {
        fn(e);
      } catch (err) {
        console.error(`viewer ${event} listener failed`, err);
      }
    }
  }

  private pickEvent(hit: ModelHit | null, e: MouseEvent | null, x: number, y: number): PickEvent {
    const r = this.renderer?.domElement.getBoundingClientRect();
    return {
      solid: hit ? hit.key : null,
      face_index: hit ? hit.face_index : null,
      point_mm: hit ? [hit.point.x, hit.point.y, hit.point.z] : null,
      button: e ? e.button : -1,
      shift: !!e?.shiftKey,
      ctrl: !!e?.ctrlKey,
      alt: !!e?.altKey,
      meta: !!e?.metaKey,
      client: e ? [e.clientX, e.clientY] : [(r?.left ?? 0) + x, (r?.top ?? 0) + y],
    };
  }

  private hovered(hit: ModelHit | null, e: MouseEvent | null, x: number, y: number): void {
    if (this.model.setHover(hit ? hit.key : null, hit ? hit.face_index : null)) this.invalidate();
    const ev = this.pickEvent(hit, e, x, y);
    ev.button = -1;
    this.emit("hover", ev);
  }

  // =========================================================================================== picking
  private measuring = false;
  setMeasuring(on: boolean): void {
    this.measuring = on;
  }

  private pickAt(x: number, y: number): ModelHit | null {
    if (!this.model.size) return null;
    const t0 = performance.now();
    this.scene.updateMatrixWorld();
    const { origin, dir } = this.rig.ray(x, y);
    const keep = this.section.state.enabled ? (p: Vector3) => !this.section.removes(p) : null;
    const hit = this.model.raycast(origin, dir, keep, this.measuring);
    this.stats.lastPickMs = performance.now() - t0;
    return hit;
  }

  // =========================================================================================== rendering
  private updateBounds(): void {
    this.sceneBox.makeEmpty();
    const wb = this.model.worldBox(Object.keys(this.poses).length ? this.model.keys() : null);
    if (!this.model.cadBox.isEmpty()) this.sceneBox.union(this.model.cadBox);
    if (wb) this.sceneBox.union(wb);
    if (!this.ghost.box.isEmpty()) this.sceneBox.union(this.ghost.box);
    if (!this.atEnd.box.isEmpty()) this.sceneBox.union(this.atEnd.box);
    if (this.sceneBox.isEmpty()) {
      this.rig.sceneCenter = [0, 0, 0];
      this.rig.sceneRadius = 100;
    } else {
      const c = this.sceneBox.getCenter(new Vector3());
      this.rig.sceneCenter = [c.x, c.y, c.z];
      this.rig.sceneRadius = Math.max(this.sceneBox.getSize(new Vector3()).length() / 2, 1e-3);
    }
    this.rig.update();
  }

  private invalidate(): void {
    if (!this.renderer || this.raf) return;
    this.raf = requestAnimationFrame((t) => this.frame(t));
  }

  private frame(now: number): void {
    this.raf = 0;
    this.resolveFraming(); // after every same-tick setPose / setVisibility
    const animating = this.rig.step(now);
    this.renderNow();
    if (animating) this.invalidate();
  }

  private readonly project = (p: readonly number[]): [number, number] | null => {
    const cam = this.rig.camera;
    if (this.rig.projection === "perspective" && this.rig.depthOf(p) < this.rig.persp.near) return null;
    _v.set(p[0], p[1], p[2]).project(cam);
    if (!Number.isFinite(_v.x) || !Number.isFinite(_v.y)) return null;
    return [((_v.x + 1) / 2) * this.width, ((1 - _v.y) / 2) * this.height];
  };

  private renderNow(): void {
    const r = this.renderer;
    if (!r) return;
    const t0 = performance.now();
    const cam = this.rig.camera;
    this.lightRig.position.copy(cam.position);
    this.lightRig.quaternion.copy(cam.quaternion);
    this.lightRig.updateMatrixWorld(true);
    r.info.reset();
    r.setViewport(0, 0, this.width, this.height);
    r.clear(true, true, true);
    this.scene.updateMatrixWorld();
    if (this.section.capsActive && this.model.size) {
      const mask = cam.layers.mask;
      cam.layers.set(LAYER_CAP);
      this.scene.overrideMaterial = this.section.backStencil;
      r.render(this.scene, cam);
      this.scene.overrideMaterial = this.section.frontStencil;
      r.render(this.scene, cam);
      this.scene.overrideMaterial = null;
      cam.layers.mask = mask;
      r.render(this.section.capScene, cam);
    }
    r.render(this.scene, cam);
    this.cube?.render(r, cam.quaternion, this.width, this.height);
    this.drawAnnotations();
    this.stats.frames++;
    this.stats.lastFrameMs = performance.now() - t0;
    this.stats.drawCalls = r.info.render.calls;
    this.stats.triangles = r.info.render.triangles;
    this.emitCamera();
  }

  private drawAnnotations(): void {
    const a = this.annotations;
    if (!a) return;
    a.markers = this.pendingMarkers;
    a.measurement = this.pendingMeasurement;
    a.needs = this.needs;
    a.tentative = this.tentative;
    const labels: WorldLabel[] = [];
    for (const n of this.names) {
      const c = this.model.worldCorners([n.key]);
      if (!c.length) continue;
      const mean = (i: number) => c.reduce((t, p) => t + p[i], 0) / c.length;
      labels.push({ pos: [mean(0), mean(1), Math.max(...c.map((p) => p[2]))], text: n.text, color: n.color, name: true });
    }
    if (this.axesVisible && this.model.size > 0) {
      const L = this.axesLength * 1.08;
      labels.push({ pos: [L, 0, 0], text: "X", color: theme.axisX, bold: true });
      labels.push({ pos: [0, L, 0], text: "Y", color: theme.axisY, bold: true });
      labels.push({ pos: [0, 0, L], text: "Z", color: theme.axisZ, bold: true });
    }
    if (this.ghostLabel && this.ghost.active) labels.push(this.ghostLabel);
    a.labels = labels;
    a.draw(this.project);
  }

  private emitCamera(): void {
    const ev: CameraEvent = { projection: this.rig.projection, mm_per_px: this.rig.viewHeight() / Math.max(this.height, 1) };
    const last = this.lastCamera;
    if (last && last.projection === ev.projection && Math.abs(last.mm_per_px - ev.mm_per_px) <= last.mm_per_px * 1e-4) return;
    this.lastCamera = ev;
    this.emit("camera", ev);
  }

  screenshot(): string {
    const r = this.renderer;
    if (!r) return "";
    this.renderNow();
    const src = r.domElement;
    const out = document.createElement("canvas");
    out.width = src.width;
    out.height = src.height;
    const g = out.getContext("2d");
    if (!g) return src.toDataURL("image/png");
    g.drawImage(src, 0, 0);
    if (this.annotations) g.drawImage(this.annotations.canvas, 0, 0, out.width, out.height);
    return out.toDataURL("image/png");
  }
}

export function createViewer(): ViewerAPI {
  return new Viewer();
}

/** Harness/diagnostics only (not part of ViewerAPI): frame and pick timings of a viewer made by createViewer. */
export function viewerStats(v: ViewerAPI): ViewerStats | null {
  return v instanceof Viewer ? v.stats : null;
}
