/**
 * Materials and colours. Every role colour comes from src/theme.ts. Depth layering (no z-fighting):
 *   solid faces    polygonOffset (+2, +3)  pushed furthest back
 *   face overlays  polygonOffset (+1, +1)  in front of their own faces, behind the B-rep edges
 *   edges          no offset               on top of both
 *   ghost overlay  polygonOffset (-1, -1)  wins over coincident surfaces of the main model
 */
import {
  Color,
  DoubleSide,
  FrontSide,
  LessEqualDepth,
  MeshStandardMaterial,
  type Plane,
  type WebGLProgramParametersWithUniforms,
} from "three";
import { LineMaterial } from "three/addons/lines/LineMaterial.js";
import { color as theme } from "../theme";
import type { HighlightRole } from "../contract";

export const OFFSET_SOLID = { factor: 2, units: 3 };
export const OFFSET_OVERLAY = { factor: 1, units: 1 };

export const EDGE_OPACITY = 0.78;
export const EDGE_WIDTH = 1.0; // CSS px

const ROLE_COLOR: Record<HighlightRole, string> = {
  selected: theme.selected,
  hover: theme.hover,
  moving: theme.moving,
  base: theme.base,
  obstacle: theme.obstacle,
  limiting: theme.limiting,
  fail: theme.failFace,
  inconclusive: theme.inconclusive,
  pass: theme.pass,
  changed: theme.changed,
  unsupported: theme.unsupported,
};

export function roleColor(role: HighlightRole, override?: string): string {
  return override || ROLE_COLOR[role] || theme.accent;
}

/** sRGB hex -> linear Color (three's working space). */
export function col(css: string): Color {
  return new Color(css);
}

function glslVec3(css: string): string {
  const c = new Color(css);
  return `vec3(${c.r.toFixed(5)}, ${c.g.toFixed(5)}, ${c.b.toFixed(5)})`;
}

/**
 * When a section opens a solid (no stencil cap), its back faces are drawn flat in the section-cap colour, so the cut
 * reads as material instead of a lit hollow shell.
 */
const INTERIOR = glslVec3(theme.sectionCap);
function injectInterior(shader: WebGLProgramParametersWithUniforms): void {
  shader.fragmentShader = shader.fragmentShader.replace(
    "#include <opaque_fragment>",
    `#ifdef DOUBLE_SIDED\n\tif ( ! gl_FrontFacing ) outgoingLight = ${INTERIOR};\n#endif\n#include <opaque_fragment>`,
  );
}

export function solidMaterial(clip: Plane[]): MeshStandardMaterial {
  const m = new MeshStandardMaterial({
    color: col(theme.model),
    roughness: 0.6,
    metalness: 0.04,
    polygonOffset: true,
    polygonOffsetFactor: OFFSET_SOLID.factor,
    polygonOffsetUnits: OFFSET_SOLID.units,
    side: FrontSide,
  });
  m.clippingPlanes = clip;
  m.onBeforeCompile = injectInterior;
  m.customProgramCacheKey = () => "mc-solid-1";
  return m;
}

export function overlayMaterial(css: string, clip: Plane[]): MeshStandardMaterial {
  const m = new MeshStandardMaterial({
    color: col(css),
    emissive: col(css),
    emissiveIntensity: 0.32,
    roughness: 0.5,
    metalness: 0,
    polygonOffset: true,
    polygonOffsetFactor: OFFSET_OVERLAY.factor,
    polygonOffsetUnits: OFFSET_OVERLAY.units,
    side: FrontSide,
  });
  m.clippingPlanes = clip;
  return m;
}

export function hoverMaterial(clip: Plane[]): MeshStandardMaterial {
  const m = new MeshStandardMaterial({
    color: col(theme.hover),
    emissive: col(theme.hover),
    emissiveIntensity: 0.25,
    roughness: 0.5,
    metalness: 0,
    transparent: true,
    opacity: 0.45,
    depthWrite: false,
    depthFunc: LessEqualDepth,
    polygonOffset: true,
    polygonOffsetFactor: OFFSET_OVERLAY.factor,
    polygonOffsetUnits: OFFSET_OVERLAY.units,
    side: FrontSide,
  });
  m.clippingPlanes = clip;
  return m;
}

export function ghostMaterial(css: string, opacity: number, clip: Plane[]): MeshStandardMaterial {
  const m = new MeshStandardMaterial({
    color: col(css),
    emissive: col(css),
    emissiveIntensity: 0.35,
    roughness: 0.7,
    metalness: 0,
    transparent: true,
    opacity,
    depthWrite: false,
    polygonOffset: true,
    polygonOffsetFactor: -1,
    polygonOffsetUnits: -1,
    side: DoubleSide,
  });
  m.clippingPlanes = clip;
  return m;
}

export function edgeMaterial(clip: Plane[], css: string = theme.edges, opacity = EDGE_OPACITY, width = EDGE_WIDTH): LineMaterial {
  const m = new LineMaterial({
    color: col(css).getHex(),
    linewidth: width,
    transparent: opacity < 1,
    opacity,
    worldUnits: false,
  });
  // LineMaterial's colour uniform takes a hex in sRGB; set it through Color to stay colour-managed.
  m.color = new Color(css);
  m.clippingPlanes = clip;
  return m;
}

export function overlayLineMaterial(css: string, width: number, opacity = 1, onTop = true): LineMaterial {
  const m = new LineMaterial({ linewidth: width, transparent: true, opacity, worldUnits: false });
  m.color = new Color(css);
  m.depthTest = !onTop;
  m.depthWrite = false;
  return m;
}

/** Mix two sRGB colours (in linear space). */
export function mixColor(a: string | Color, b: string | Color, t: number): Color {
  const ca = typeof a === "string" ? new Color(a) : a.clone();
  const cb = typeof b === "string" ? new Color(b) : b;
  return ca.lerp(cb, t);
}
