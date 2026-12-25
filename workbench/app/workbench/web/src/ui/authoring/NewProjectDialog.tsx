/**
 * New project from STEP (phase12/SPEC.md 2): name, folder and the STEP export(s). The server creates the bundle
 * (NAME.toml, inputs/ with the STEP copied, results/, history/); nothing is written by hand.
 */
import { useState } from "react";
import { create } from "zustand";
import { FilePlus2, FolderOpen, X } from "lucide-react";
import { createProject } from "../../authoring/store";
import { openFileDialog } from "../../store";
import { basename } from "../../format";
import { Button } from "../controls/controls";
import { Dialog } from "../controls/overlays";
import { expandHome, homePath } from "../../workflow/product";

const useNP = create<{ open: boolean; steps: string[] }>(() => ({ open: false, steps: [] }));

export function openNewProjectDialog(steps?: string[]): void {
  // Phase 19: files of the open document are taken only when they are named by the caller, and never those of an open project
  useNP.setState({ open: true, steps: steps ?? [] });
}

const closeNP = () => useNP.setState({ open: false });

function slug(s: string): string {
  return s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || "project";
}

export function NewProjectDialog() {
  const { open, steps } = useNP();
  // null: not touched by the user, the default follows the STEP file (Phase 18: shown as a value, not as a grey hint)
  const [name, setName] = useState<string | null>(null);
  const [folder, setFolder] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!open) return null;
  const defName = steps.length ? basename(steps[0]).replace(/\.(step|stp)$/i, "") : "";
  const nm = name ?? defName;
  const fd = folder ?? `~/MotionCheck Projects/${slug(nm)}`;
  const close = () => {
    closeNP();
    setName(null);
    setFolder(null);
  };
  const reason = !steps.length
    ? "Choose at least one STEP file"
    : !nm.trim()
      ? "Name the project"
      : !fd.trim()
        ? "Choose a folder for the project"
        : null;
  const create = async () => {
    if (reason || busy) return;
    setBusy(true);
    const doc = await createProject(expandHome(fd.trim()), nm.trim(), steps);
    setBusy(false);
    if (doc) close();
  };
  const enter = (e: React.KeyboardEvent) => e.key === "Enter" && void create();
  return (
    <Dialog
      title="New project from STEP"
      onClose={close}
      width={560}
      footer={
        <>
          <Button variant="ghost" onClick={close}>
            Cancel
          </Button>
          <Button
            variant="primary"
            icon={FilePlus2}
            busy={busy}
            disabledReason={reason}
            onClick={() => void create()}
          >
            Create project
          </Button>
        </>
      }
    >
      <div className="mc-np">
        <label className="mc-field">
          <span className="mc-field__label">Project name</span>
          <input className="mc-input" value={nm} placeholder="e.g. Sensor enclosure" onChange={(e) => setName(e.target.value)} onKeyDown={enter} aria-label="Project name" />
        </label>
        <label className="mc-field">
          <span className="mc-field__label">Folder</span>
          <input className="mc-input mono" value={fd} spellCheck={false} onChange={(e) => setFolder(e.target.value)} onKeyDown={enter} aria-label="Project folder" />
          <span className="faint small">Created if missing. The STEP files are copied into its inputs/ folder and never modified.</span>
        </label>
        <div className="mc-field">
          <span className="mc-field__label">STEP export{steps.length > 1 ? "s" : ""}</span>
          {steps.map((p, i) => (
            <div key={p} className="row small">
              <span className="mono ellipsis" data-tip={homePath(p)}>
                {basename(p)}
              </span>
              <button type="button" className="mc-chip__x" aria-label={`Remove ${basename(p)}`} onClick={() => useNP.setState({ steps: steps.filter((_, j) => j !== i) })}>
                <X size={10} />
              </button>
            </div>
          ))}
          <Button
            size="sm"
            icon={FolderOpen}
            onClick={() =>
              openFileDialog({
                title: "STEP assembly for the new project",
                kinds: ["step"],
                multi: true,
                confirmLabel: "Use",
                onPick: (ps) => useNP.setState({ steps: [...steps, ...ps.filter((p) => !steps.includes(p))] }),
              })
            }
          >
            Choose STEP…
          </Button>
        </div>
        <div className="faint small">
          Your checks, every run and its result are kept in this folder. Nothing leaves this Mac.
        </div>
      </div>
    </Dialog>
  );
}
