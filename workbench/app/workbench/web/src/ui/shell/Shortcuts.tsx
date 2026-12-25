/** Phase 18: the list of keyboard and mouse shortcuts (key "?", the status bar, the command palette). The keys come from the command
 * registry, so the list cannot differ from what the keys do. */
import { create } from "zustand";
import { Dialog } from "../controls/overlays";
import { Kbd, kbdText } from "../controls/controls";
import { COMMANDS, type Command } from "./actions";

const useOpen = create<{ open: boolean }>(() => ({ open: false }));
export const openShortcuts = () => useOpen.setState({ open: true });
const close = () => useOpen.setState({ open: false });

const TITLES: Command["group"][] = ["File", "Edit", "View", "Check", "Movement", "Tools", "Help"];
const EXTRA: Partial<Record<Command["group"], [string, string][]>> = { Movement: [["Ten steps at once", "Shift+←/→"]] };
const MOUSE: [string, string][] = [
  ["Orbit", "drag"],
  ["Pan", "right-drag or Shift-drag"],
  ["Zoom to the cursor", "wheel"],
  ["Select a part; add one", "click; Cmd-click"],
  ["Select a face", "Alt-click, or Select, Faces"],
  ["Frame a part", "double-click"],
  ["More for a part", "right-click"],
];

export function Shortcuts() {
  const open = useOpen((s) => s.open);
  if (!open) return null;
  return (
    <Dialog title="Keyboard and mouse" onClose={close} width={760}>
      <div className="mc-keys">
        {TITLES.map((group) => (
          <section key={group}>
            <h3 className="label">{group}</h3>
            <dl>
              {COMMANDS.filter((c) => c.group === group && c.kbd).map((c) => (
                <div key={c.id}>
                  <dt>{c.label}</dt>
                  <dd>
                    <Kbd>{kbdText(c.kbd!)}</Kbd>
                  </dd>
                </div>
              ))}
              {(EXTRA[group] ?? []).map(([what, key]) => (
                <div key={what}>
                  <dt>{what}</dt>
                  <dd>
                    <Kbd>{kbdText(key)}</Kbd>
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
        <section>
          <h3 className="label">Mouse in the 3D view</h3>
          <dl>
            {MOUSE.map(([what, how]) => (
              <div key={what}>
                <dt>{what}</dt>
                <dd className="muted">{how}</dd>
              </div>
            ))}
          </dl>
        </section>
      </div>
      <p className="muted small mc-keys__note">
        Tab goes through the controls, Enter or Space presses them, arrow keys move inside lists and tabs. Escape closes a dialog,
        then steps back.
      </p>
    </Dialog>
  );
}
