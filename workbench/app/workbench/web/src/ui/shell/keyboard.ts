/** Global keyboard map (DESIGN "Keyboard"). Ignored while typing in a field, except Esc and Mod+K / Mod+O. */
import { useEffect } from "react";
import { escape, setPaletteOpen, stepMotion, useStore } from "../../store";
import { runCommand } from "./actions";
import { useStacks } from "../../stacks/store";

function typing(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  if (!el || !el.tagName) return false;
  if (el.isContentEditable) return true;
  if (el.tagName === "TEXTAREA" || el.tagName === "SELECT") return true;
  if (el.tagName === "INPUT") {
    const type = (el as HTMLInputElement).type;
    return !["checkbox", "radio", "button", "range"].includes(type);
  }
  return false;
}

const VIEW_KEYS: Record<string, string> = {
  "0": "view-iso",
  "1": "view-front",
  "2": "view-back",
  "3": "view-left",
  "4": "view-right",
  "5": "view-top",
  "6": "view-bottom",
};

export function useGlobalKeys(): void {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing) return;
      const mod = e.metaKey || e.ctrlKey;
      const k = e.key;
      if (mod && (k === "k" || k === "K")) {
        e.preventDefault();
        setPaletteOpen(!useStore.getState().paletteOpen);
        return;
      }
      if (mod && (k === "o" || k === "O")) {
        e.preventDefault();
        runCommand("open");
        return;
      }
      if (mod && k === "Enter" && !document.querySelector(".mc-dialog")) {
        e.preventDefault();
        runCommand("run-check");
        return;
      }
      // in a text field Undo is the field's own
      if (mod && (k === "z" || k === "Z") && !typing(e.target) && !document.querySelector(".mc-dialog")) {
        if (useStacks.getState().workspace === "stacks") return;
        e.preventDefault();
        runCommand(e.shiftKey ? "redo" : "undo");
        return;
      }
      const s = useStore.getState();
      if (s.paletteOpen || s.fileDialog || s.compareDialogOpen) return; // modal surfaces own the keyboard
      if (document.querySelector(".mc-dialog")) return; // any open dialog owns the keyboard (phase 12)
      if (k === "Escape") {
        if (typing(e.target)) {
          (e.target as HTMLElement).blur();
          return;
        }
        escape();
        return;
      }
      if (typing(e.target) || mod || e.altKey) return;
      if (k === "?") {
        e.preventDefault();
        runCommand("shortcuts");
        return;
      }
      // phase 13: the Stacks workspace has no 3D view; only the workspace switch applies there
      if (useStacks.getState().workspace === "stacks") {
        if (k === "\\") {
          e.preventDefault();
          runCommand("workspace-toggle");
        }
        return;
      }
      // a focused button/tab/list handles its own Space/Enter/arrows
      const tag = (e.target as HTMLElement | null)?.tagName;
      const role = (e.target as HTMLElement | null)?.getAttribute?.("role");
      const ownsArrows =
        role === "tree" ||
        role === "listbox" ||
        role === "tablist" ||
        role === "tab" ||
        role === "slider" ||
        role === "menuitem" ||
        tag === "INPUT";
      let id: string | null = null;
      switch (k) {
        case "f":
          id = "fit";
          break;
        case "F":
          id = "fit-all";
          break;
        case "o":
        case "O":
          id = "projection";
          break;
        case "h":
          id = "hide";
          break;
        case "H":
          id = "show-all";
          break;
        case "i":
        case "I":
          id = "isolate";
          break;
        case "t":
        case "T":
          id = "transparency";
          break;
        case "s":
          id = "section";
          break;
        case "S":
          id = "section-flip";
          break;
        case "m":
        case "M":
          id = "measure";
          break;
        case "e":
        case "E":
          id = "edges";
          break;
        case "a":
        case "A":
          id = "axes";
          break;
        case "j":
        case "J":
          id = "jump-ff";
          break;
        case "w":
        case "W":
          id = "jump-worst";
          break;
        case "/":
          id = "search";
          break;
        case "\\":
          id = "workspace-toggle";
          break;
        case "x":
        case "X":
          id = "ghost-toggle";
          break;
        case "g":
        case "G":
          id = "group-new";
          break;
        case "r":
        case "R":
          id = "reset-view";
          break;
        case "n":
        case "N":
          id = "new-project";
          break;
        case "p":
        case "P":
          id = "toggle-dock";
          break;
        case "[":
          id = "finding-prev";
          break;
        case "]":
          id = "finding-next";
          break;
        case "Home":
          id = ownsArrows ? null : "to-start";
          break;
        case "End":
          id = ownsArrows ? null : "to-end";
          break;
        case " ": {
          // Space plays/pauses even when a button has focus (it must not re-click the button). Toggles, checkboxes and
          // open menus keep their own Space; without a motion Space is left alone.
          const t = e.target as HTMLInputElement | null;
          const isCheck = tag === "INPUT" && (t?.type === "checkbox" || t?.type === "radio");
          if (isCheck || role === "menuitem" || role === "menuitemcheckbox" || document.querySelector(".mc-popover")) return;
          if (!useStore.getState().activeMotionId) return;
          e.preventDefault();
          runCommand("play");
          return;
        }
        case "ArrowLeft":
        case "ArrowRight":
          if (ownsArrows) return;
          if (useStore.getState().activeMotionId) {
            e.preventDefault();
            stepMotion(k === "ArrowRight" ? 1 : -1, e.shiftKey ? 10 : 1);
          }
          return;
        default:
          id = VIEW_KEYS[k] ?? null;
      }
      if (!id) return;
      e.preventDefault();
      runCommand(id);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}
