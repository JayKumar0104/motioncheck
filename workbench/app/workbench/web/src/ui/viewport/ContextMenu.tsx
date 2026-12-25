/** Viewport right-click menu: hide, isolate, transparency, fit, measure from here. */
import { Blend, EyeOff, Focus, Ruler, Scan, ScanSearch, Eye, SquareMousePointer } from "lucide-react";
import {
  closeContextMenu,
  fitAll,
  fitKeys,
  isolate,
  measureFrom,
  selectedSolids,
  selectFace,
  setHidden,
  setRightTab,
  showAll,
  toggleTransparency,
  useStore,
} from "../../store";
import { Menu, type MenuItem } from "../controls/overlays";
import { useModelNames } from "../lib/names";

export function ViewerContextMenu() {
  const cm = useStore((s) => s.contextMenu);
  const nameOf = useModelNames();
  if (!cm) return null;
  const s = useStore.getState();
  const sel = selectedSolids(s);
  const target = cm.solid ? (sel.includes(cm.solid) ? sel : [cm.solid]) : sel;
  const name = cm.solid ? nameOf(cm.solid) : null;
  const none = target.length ? null : "Right-click a solid, or select one first";
  const items: MenuItem[] = [
    { kind: "header", id: "h", label: name ? (target.length > 1 ? `${target.length} solids` : name) : "View" },
    {
      id: "hide",
      label: "Hide",
      icon: EyeOff,
      kbd: "H",
      disabledReason: none,
      onSelect: () => setHidden(target, true),
    },
    { id: "iso", label: "Isolate", icon: Focus, kbd: "I", disabledReason: none, onSelect: () => isolate(target) },
    {
      id: "tr",
      label: "Transparency",
      icon: Blend,
      kbd: "T",
      disabledReason: none,
      onSelect: () => toggleTransparency(target),
    },
    { id: "fit", label: "Fit", icon: ScanSearch, kbd: "F", disabledReason: none, onSelect: () => fitKeys(target) },
    { kind: "separator", id: "s1" },
    {
      id: "measure",
      label: cm.face_index ? "Measure from this face" : "Measure from this solid",
      icon: Ruler,
      disabledReason: cm.solid ? null : "Right-click a solid to measure from it",
      onSelect: () =>
        measureFrom(cm.face_index ? { solid: cm.solid!, face_index: cm.face_index } : { solid: cm.solid! }),
    },
    {
      id: "face",
      label: cm.face_index ? `Inspect face ${cm.face_index}` : "Inspect face",
      icon: SquareMousePointer,
      disabledReason: cm.solid && cm.face_index ? null : "No face under the cursor",
      onSelect: () => {
        selectFace(cm.solid!, cm.face_index!);
        setRightTab("inspector");
      },
    },
    { kind: "separator", id: "s2" },
    { id: "showall", label: "Show all", icon: Eye, kbd: "Shift+H", onSelect: showAll },
    { id: "fitall", label: "Fit all", icon: Scan, kbd: "Shift+F", onSelect: fitAll },
  ];
  return (
    <Menu anchor={{ x: cm.x, y: cm.y }} items={items} onClose={closeContextMenu} ariaLabel="Viewport context menu" />
  );
}
