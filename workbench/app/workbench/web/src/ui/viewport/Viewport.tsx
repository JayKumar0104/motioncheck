/**
 * Viewport: hosts the single viewer instance (lane V), the floating view toolbar, scale bar, motion HUD, the empty-state
 * launcher and drag-and-drop import. If the 3D view cannot start, or its graphics context is lost, the rest of the Workbench
 * keeps working and the place of the view says what still can be done.
 */
import { useEffect, useRef, useState } from "react";
import { Box } from "lucide-react";
import {
  connectViewer,
  ensureViewer,
  fitKeys,
  getViewer,
  restartViewer,
  handleHover,
  handlePick,
  mountViewer,
  setCamera,
  setViewerStatus,
  uploadAndOpen,
  useStore,
} from "../../store";
import { Button, Spinner } from "../controls/controls";
import { ViewToolbar } from "./ViewToolbar";
import { ScaleBar } from "./ScaleBar";
import { Launcher } from "./Launcher";
import { MotionHud } from "./MotionHud";
import { basename } from "../../format";

export function Viewport() {
  const hostRef = useRef<HTMLDivElement>(null);
  const status = useStore((s) => s.viewerStatus);
  const viewerError = useStore((s) => s.viewerError);
  const model = useStore((s) => s.model);
  const loading = useStore((s) => s.modelLoading);
  const revisionLoading = useStore((s) => s.revisionLoading);
  const nothing = useStore((s) => !s.project && !s.docs.length && !s.projectLoading && !s.docLoading);
  const [dragOver, setDragOver] = useState(false);

  // Create once (module singleton), mount once per element: StrictMode's mount → unmount → mount reuses both.
  useEffect(() => {
    const el = hostRef.current;
    if (!el) return;
    const { viewer, error } = ensureViewer();
    if (!viewer) {
      setViewerStatus("unavailable", error);
      return;
    }
    try {
      mountViewer(el);
    } catch (e) {
      setViewerStatus("unavailable", e instanceof Error ? e.message : String(e));
      return;
    }
    const v = getViewer()!;
    const offs: (() => void)[] = [];
    try {
      offs.push(v.on("pick", handlePick));
      offs.push(v.on("hover", handleHover));
      offs.push(v.on("dblpick", (e) => e.solid && fitKeys([e.solid])));
      offs.push(v.on("camera", (e) => setCamera(e.projection, e.mm_per_px)));
      offs.push(connectViewer(v));
      const off = v.onContext?.((alive) => setViewerStatus(alive ? "ready" : "lost", alive ? null : "The graphics context was lost."));
      if (off) offs.push(off);
      setViewerStatus("ready");
    } catch (e) {
      setViewerStatus("unavailable", e instanceof Error ? e.message : String(e));
    }
    const ro = new ResizeObserver(() => {
      try {
        v.resize();
      } catch {
        /* engine reports its own errors */
      }
    });
    ro.observe(el);
    return () => {
      ro.disconnect();
      for (const off of offs) off();
    };
  }, []);

  // Phase 18: a file may be dropped anywhere in the window. (Dropped beside the view, the browser used to leave the page for it.)
  useEffect(() => {
    const files = (e: DragEvent) => !!e.dataTransfer?.types.includes("Files");
    const over = (e: DragEvent) => {
      if (!files(e)) return;
      e.preventDefault();
      setDragOver(true);
    };
    const leave = (e: DragEvent) => e.relatedTarget === null && setDragOver(false);
    const drop = (e: DragEvent) => {
      if (!files(e)) return;
      e.preventDefault();
      setDragOver(false);
      const dropped = [...e.dataTransfer!.files];
      if (dropped.length && !document.querySelector(".mc-dialog")) void uploadAndOpen(dropped);
    };
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
    };
  }, []);

  const again = () => {
    try {
      restartViewer();
      setViewerStatus("ready");
    } catch (e) {
      setViewerStatus("unavailable", e instanceof Error ? e.message : String(e));
    }
  };
  const blind = status === "unavailable" || status === "lost";
  return (
    <div
      className={`mc-viewport ${dragOver ? "is-drop" : ""} ${!model && !loading ? "is-empty" : ""}`}
      onContextMenu={(e) => e.preventDefault()}
    >
      <div ref={hostRef} className="mc-viewport__host" aria-label="3D view" />
      {blind && (model || loading || !nothing) && (
        <div className="mc-viewport__unavailable" role="alert" data-testid="no-3d">
          <Box size={28} strokeWidth={1.25} aria-hidden />
          <h2>{status === "lost" ? "The 3D view stopped" : "This browser shows no 3D view"}</h2>
          <p>
            {status === "lost"
              ? "The browser took the graphics away, for example after sleep or because too much was drawn. Nothing of your project is lost."
              : "The model needs WebGL 2. Switch graphics acceleration on in the browser's settings, or open this page in another browser."}
          </p>
          <p>Checks, findings with their numbers, the gap plot, comparisons and reports work without it.</p>
          {status === "lost" ? <Button variant="primary" onClick={again}>Start the 3D view again</Button> : <Button onClick={() => window.location.reload()}>Try again</Button>}
          {viewerError && <small className="faint">{viewerError}</small>}
        </div>
      )}
      {(model || loading) && !blind && <ViewToolbar />}
      {!model && !loading && nothing && <Launcher />}
      {(loading || revisionLoading) && (
        <div className="mc-viewport__loading" role="status">
          <Spinner size={14} />
          <span>{loading ? `Reading ${loading}…` : "Reading the other revision…"}</span>
        </div>
      )}
      {model && !blind && <ScaleBar />}
      {model && !blind && <MotionHud />}
      {dragOver && (
        <div className="mc-viewport__drop" aria-hidden>
          <div>Drop a STEP file or a result to open it</div>
          <div className="muted small">They are copied into the Workbench&apos;s imports folder on this machine; nothing leaves it.</div>
        </div>
      )}
      {model && model.info.non_solid?.length > 0 && (
        <div className="mc-viewport__badge" data-tip={model.info.non_solid.join("\n")}>
          <span className="mc-warn-dot" aria-hidden /> {model.info.non_solid.length === 1 ? "One body" : `${model.info.non_solid.length} bodies`} of {model.files.map(basename).join(", ")} without a solid: not checked
        </div>
      )}
    </div>
  );
}
