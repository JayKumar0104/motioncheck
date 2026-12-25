import { useAuthoring } from "../../authoring/store";
import { useStore } from "../../store";
import { command, runCommand } from "./actions";

/** A button that stands for a command says what the menu says: it is off with the same reason, at the same time. Every button outside the menus takes its
 * reason from here, so that none looks usable and then does nothing (ui/shell/clicks.test.tsx presses them all). */
export function useCommand(id: string): { disabledReason: string | null; onClick: () => void } {
  useAuthoring((s) => s.doc); // some reasons are about the project's checks
  return { disabledReason: useStore(command(id).unavailable), onClick: () => void runCommand(id) };
}
