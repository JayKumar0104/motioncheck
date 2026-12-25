/**
 * Orientation cube + triad, drawn in its own scissored viewport in the top-right corner of the viewport and rotated
 * with the main camera. Clicking a face picks that standard view; clicking near an edge or a corner orbits to the view
 * from that edge/corner direction (the (+1,-1,+1) corner is the iso view).
 */
import {
  CanvasTexture,
  Color,
  EdgesGeometry,
  BoxGeometry,
  LineBasicMaterial,
  LineSegments,
  Mesh,
  MeshBasicMaterial,
  OrthographicCamera,
  PlaneGeometry,
  type Quaternion,
  Raycaster,
  Scene,
  Sprite,
  SpriteMaterial,
  SRGBColorSpace,
  Vector2,
  Vector3,
  type WebGLRenderer,
} from "three";
import { LineSegments2 } from "three/addons/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/addons/lines/LineSegmentsGeometry.js";
import { LineMaterial } from "three/addons/lines/LineMaterial.js";
import type { StandardView } from "../contract";
import { color as theme, font } from "../theme";
import { STANDARD_VIEWS, type V3 } from "./math";

interface FaceDef {
  view: StandardView;
  label: string;
  normal: V3;
  right: V3;
  up: V3;
  shade: number;
}

/** Each face's right/up are the screen axes of its standard view, so the label reads upright in that view. */
const FACES: FaceDef[] = [
  { view: "front", label: "FRONT", normal: [0, -1, 0], right: [1, 0, 0], up: [0, 0, 1], shade: 0.92 },
  { view: "back", label: "BACK", normal: [0, 1, 0], right: [-1, 0, 0], up: [0, 0, 1], shade: 0.8 },
  { view: "right", label: "RIGHT", normal: [1, 0, 0], right: [0, 1, 0], up: [0, 0, 1], shade: 0.86 },
  { view: "left", label: "LEFT", normal: [-1, 0, 0], right: [0, -1, 0], up: [0, 0, 1], shade: 0.8 },
  { view: "top", label: "TOP", normal: [0, 0, 1], right: [1, 0, 0], up: [0, 1, 0], shade: 1.0 },
  { view: "bottom", label: "BOTTOM", normal: [0, 0, -1], right: [1, 0, 0], up: [0, -1, 0], shade: 0.72 },
];

export interface CubeHit {
  /** Direction from the target to the camera for the clicked region. */
  dir: V3;
  /** Set when the region is a face (or the iso corner). */
  view: StandardView | null;
  face: number;
}

const SIZE_PX = 96;
const MARGIN_PX = 10;
/** Below this width the tools take the whole top edge of the view, and the cube stands under them. */
const NARROW_PX = 760;
const UNDER_TOOLS_PX = 66;
const topOf = (width: number) => (width < NARROW_PX ? UNDER_TOOLS_PX : MARGIN_PX);
const EDGE_ZONE = 0.3; // of the half-face: clicks within this band of a border pick the edge/corner view

function faceTexture(label: string, hover: boolean): CanvasTexture {
  const S = 256;
  const c = document.createElement("canvas");
  c.width = S;
  c.height = S;
  const g = c.getContext("2d");
  if (g) {
    g.fillStyle = hover ? "#2b4a73" : "#2a2f36";
    g.fillRect(0, 0, S, S);
    g.strokeStyle = hover ? theme.accentStrong : "#4a515a";
    g.lineWidth = 6;
    g.strokeRect(3, 3, S - 6, S - 6);
    g.fillStyle = hover ? "#ffffff" : theme.text;
    g.font = `600 ${label.length > 5 ? 40 : 46}px ${font.ui}`;
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillText(label, S / 2, S / 2 + 2);
  }
  const t = new CanvasTexture(c);
  t.colorSpace = SRGBColorSpace;
  t.anisotropy = 4;
  return t;
}

function labelSprite(text: string, css: string): Sprite {
  const S = 64;
  const c = document.createElement("canvas");
  c.width = S;
  c.height = S;
  const g = c.getContext("2d");
  if (g) {
    g.fillStyle = css;
    g.font = `700 40px ${font.ui}`;
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillText(text, S / 2, S / 2 + 2);
  }
  const t = new CanvasTexture(c);
  t.colorSpace = SRGBColorSpace;
  const s = new Sprite(new SpriteMaterial({ map: t, depthTest: false, transparent: true }));
  s.scale.set(0.34, 0.34, 1);
  s.renderOrder = 3;
  return s;
}

export class ViewCube {
  readonly scene = new Scene();
  readonly camera = new OrthographicCamera(-1.22, 1.22, 1.22, -1.22, 0.1, 50);
  private faces: Mesh<PlaneGeometry, MeshBasicMaterial>[] = [];
  private tex: { normal: CanvasTexture; hover: CanvasTexture }[] = [];
  private hovered = -1;
  private readonly raycaster = new Raycaster();
  private disposables: { dispose(): void }[] = [];
  visible = true;

  constructor() {
    this.camera.up.set(0, 0, 1);
    const geo = new PlaneGeometry(1, 1);
    this.disposables.push(geo);
    FACES.forEach((f, i) => {
      const normal = faceTexture(f.label, false);
      const hover = faceTexture(f.label, true);
      this.tex.push({ normal, hover });
      const mat = new MeshBasicMaterial({ map: normal, color: new Color().setScalar(f.shade) });
      const m = new Mesh(geo, mat);
      m.matrixAutoUpdate = false;
      const n = new Vector3(...f.normal);
      m.matrix.makeBasis(new Vector3(...f.right), new Vector3(...f.up), n).setPosition(n.multiplyScalar(0.5));
      m.userData.face = i;
      this.scene.add(m);
      this.faces.push(m);
      this.disposables.push(mat, normal, hover);
    });
    // cube outline
    const box = new BoxGeometry(1.002, 1.002, 1.002);
    const eg = new EdgesGeometry(box);
    box.dispose();
    const em = new LineBasicMaterial({ color: new Color("#5a626c") });
    this.scene.add(new LineSegments(eg, em));
    this.disposables.push(eg, em);

    // triad from the (-,-,-) corner, offset outwards so it does not sit on the cube edges
    const o = -0.62;
    const L = 1.05;
    const seg = new Float32Array([o, o, o, o + L, o, o, o, o, o, o, o + L, o, o, o, o, o, o, o + L]);
    const cx = new Color(theme.axisX), cy = new Color(theme.axisY), cz = new Color(theme.axisZ);
    const cols = new Float32Array([cx.r, cx.g, cx.b, cx.r, cx.g, cx.b, cy.r, cy.g, cy.b, cy.r, cy.g, cy.b, cz.r, cz.g, cz.b, cz.r, cz.g, cz.b]);
    const lg = new LineSegmentsGeometry();
    lg.setPositions(seg);
    lg.setColors(cols);
    const lm = new LineMaterial({ linewidth: 2.2, vertexColors: true, worldUnits: false });
    const triad = new LineSegments2(lg, lm);
    triad.renderOrder = 2;
    this.scene.add(triad);
    this.disposables.push(lg, lm);
    const sx = labelSprite("X", theme.axisX);
    sx.position.set(o + L + 0.16, o, o);
    const sy = labelSprite("Y", theme.axisY);
    sy.position.set(o, o + L + 0.16, o);
    const sz = labelSprite("Z", theme.axisZ);
    sz.position.set(o, o, o + L + 0.16);
    for (const s of [sx, sy, sz]) {
      this.scene.add(s);
      this.disposables.push(s.material, s.material.map as CanvasTexture);
    }
  }

  /** Cube viewport in CSS px, measured from the top-left of the viewer. */
  rect(width: number): { x: number; y: number; w: number; h: number } {
    return { x: width - SIZE_PX - MARGIN_PX, y: topOf(width), w: SIZE_PX, h: SIZE_PX };
  }

  contains(x: number, y: number, width: number): boolean {
    if (!this.visible) return false;
    const r = this.rect(width);
    return x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h;
  }

  private orient(q: Quaternion): void {
    this.camera.quaternion.copy(q);
    const back = new Vector3(0, 0, 1).applyQuaternion(q);
    this.camera.position.copy(back.multiplyScalar(10));
    this.camera.updateMatrixWorld(true);
  }

  hit(x: number, y: number, width: number, q: Quaternion): CubeHit | null {
    const r = this.rect(width);
    const ndc = new Vector2(((x - r.x) / r.w) * 2 - 1, -((y - r.y) / r.h) * 2 + 1);
    this.orient(q);
    this.scene.updateMatrixWorld(true);
    this.raycaster.setFromCamera(ndc, this.camera);
    const hits = this.raycaster.intersectObjects(this.faces, false);
    const h = hits[0];
    if (!h || !h.uv) return null;
    const i = h.object.userData.face as number;
    const f = FACES[i];
    const u = h.uv.x - 0.5;
    const v = h.uv.y - 0.5;
    const lim = 0.5 - EDGE_ZONE * 0.5;
    const dir: V3 = [...f.normal];
    if (Math.abs(u) > lim) for (let k = 0; k < 3; k++) dir[k] += Math.sign(u) * f.right[k];
    if (Math.abs(v) > lim) for (let k = 0; k < 3; k++) dir[k] += Math.sign(v) * f.up[k];
    const nz = dir.filter((c) => c !== 0).length;
    let view: StandardView | null = null;
    if (nz === 1) view = f.view;
    else if (nz === 3 && dir[0] > 0 && dir[1] < 0 && dir[2] > 0) view = "iso";
    return { dir, view, face: i };
  }

  /** Returns true when the hover state changed. */
  setHover(face: number): boolean {
    if (face === this.hovered) return false;
    if (this.hovered >= 0) this.faces[this.hovered].material.map = this.tex[this.hovered].normal;
    this.hovered = face;
    if (face >= 0) this.faces[face].material.map = this.tex[face].hover;
    return true;
  }

  render(renderer: WebGLRenderer, q: Quaternion, width: number, height: number): void {
    if (!this.visible) return;
    const r = this.rect(width);
    const y = height - r.y - r.h; // GL viewport origin is bottom-left
    this.orient(q);
    renderer.setScissorTest(true);
    renderer.setScissor(r.x, y, r.w, r.h);
    renderer.setViewport(r.x, y, r.w, r.h);
    renderer.clearDepth();
    renderer.render(this.scene, this.camera);
    renderer.setScissorTest(false);
    renderer.setViewport(0, 0, width, height);
  }

  dispose(): void {
    for (const d of this.disposables) d.dispose();
    this.disposables = [];
  }
}

/** Kept for tests and docs: the view directions the cube faces map to. */
export function cubeFaceViews(): { view: StandardView; normal: V3; az: number; el: number }[] {
  return FACES.map((f) => ({ view: f.view, normal: f.normal, ...STANDARD_VIEWS[f.view] }));
}

