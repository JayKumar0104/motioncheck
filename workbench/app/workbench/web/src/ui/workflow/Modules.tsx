import { buildTransform } from "../../workflow/geometry";
import { useEffect, useState } from "react";
import { clearFindingState, fitKeys, openFileDialog, setSection, useStore } from "../../store";
import { display, outcomeText, type Review, type Pose } from "../../workflow/logic";
import { change, loadScene, runModule, useFlow } from "../../workflow/modules";
import { api } from "../../api";
import { fmtBoardXY, fmtTogether, homePath, homeText } from "../../workflow/product";
import { basename } from "../../format";
import { useJobLock } from "../controls/JobButton";

type Obj = Record<string, unknown>;
const obj = (x: unknown): Obj => (x && typeof x === "object" && !Array.isArray(x) ? (x as Obj) : {});
const num = (x: unknown) => (typeof x === "number" && Number.isFinite(x) ? x : null);
const mm = (x: unknown) => (num(x) == null ? "not reported" : fmtTogether([x], "mm")[0]);
/** Phase 15: the ECAD board, units and registration as engineering lines (units and decimals), raw JSON on demand. */
function EcadSummary({ ecad }: { ecad: NonNullable<Review["ecad"]> }) {
  const b = obj(ecad.board), id = obj(b.identity), u = obj(ecad.units), r = obj(ecad.registration);
  const res = Array.isArray(r.residuals) ? (r.residuals as Obj[]) : [];
  const enc = Object.entries(obj(u.enclosure)).map(
    ([f, v]) => `${basename(f)}: ${(Array.isArray(v) ? v : []).map((x) => obj(x).unit).filter(Boolean).join(", ") || "?"}`,
  );
  return (
    <div className="wf-stack wf-ecad">
      <div className="wf-pair">
        Board
        <code>
          {[id.title, id.revision && "rev " + id.revision, id.file && basename(String(id.file))].filter(Boolean).join(" · ")}
        </code>
      </div>
      <div className="wf-pair">
        Thickness
        <code>
          {mm(b.thickness_mm)}
          {b.thickness_basis ? " · " + String(b.thickness_basis) : ""}
        </code>
      </div>
      <div className="wf-pair">
        Units
        <code>{["board " + String(u.board ?? "?"), ...enc, u.frame && "frame: " + String(u.frame)].filter(Boolean).join(" · ")}</code>
      </div>
      <div className="wf-pair">
        Registration
        <code>
          {[r.method, r.status].filter(Boolean).join(" · ")} · RMS {mm(r.rms_mm)} · max residual {mm(r.max_residual_mm)} ·
          uncertainty {mm(r.uncertainty_mm)}
        </code>
      </div>
      {res.length > 0 && (
        <details>
          <summary>Registration features ({res.length})</summary>
          {res.map((x, i) => (
            <div key={i} className="wf-pair">
              {String(x.feature ?? "?")}
              <code>
                board {fmtBoardXY(x.board_xy) ?? "not reported"} → model{" "}
                {Array.isArray(x.assembly_xyz) ? fmtTogether(x.assembly_xyz as unknown[]).join(", ") + " mm" : "not reported"} ·
                residual {mm(x.residual_mm)}
              </code>
            </div>
          ))}
        </details>
      )}
      <details>
        <summary>Raw board, units and registration records</summary>
        <pre>{homeText(display({ board: ecad.board, units: ecad.units, registration: ecad.registration }))}</pre>
      </details>
    </div>
  );
}

/** Phase 15: Printability on a saved MeshBundle file (advanced). The keys in the file are listed with their counts,
 * so a key that names several solids is visible before the module refuses it. A review of a saved bundle is never
 * attached to the open model (its binding never equals the open model's). */
function SavedBundle() {
  const busy = useFlow((s) => s.runs.printability.phase === "busy");
  const viewerOnly = useJobLock();
  const [path, setPath] = useState("");
  const [keys, setKeys] = useState<{ key: string; n: number }[] | string>([]);
  const [key, setKey] = useState("");
  function choose(p: string) {
    setPath(p);
    setKey("");
    setKeys("Reading the bundle…");
    fetch(api.fileUrl(p))
      .then((r) => (r.ok ? r.json() : Promise.reject(Error("HTTP " + r.status))))
      .then((b: { solids?: { key?: string }[] }) => {
        const counts = new Map<string, number>();
        for (const x of b.solids ?? []) if (typeof x.key === "string") counts.set(x.key, (counts.get(x.key) ?? 0) + 1);
        const list = [...counts].map(([k, n]) => ({ key: k, n }));
        setKeys(list.length ? list : "No solids in this file: not a MeshBundle.");
        if (list.length === 1) setKey(list[0].key);
      })
      .catch((e) => setKeys("Unreadable: " + String(e)));
  }
  return (
    <details>
      <summary>Review a saved MeshBundle file · advanced</summary>
      <div className="wf-stack">
        <p>
          A MeshBundle saved by an earlier review. Its faces map to one solid only when its key names exactly one
          solid; otherwise the module refuses it. A saved bundle may be of another model, so its review is never
          drawn on the open model: only its outcome or refusal is reported here.
        </p>
        <button
          onClick={() =>
            openFileDialog({ title: "MeshBundle (.json)", kinds: ["json"], multi: false, onPick: (p) => choose(p[0]) })
          }
        >
          Choose MeshBundle…
        </button>
        {path && <code>{homePath(path)}</code>}
        {typeof keys === "string" ? (
          <p>{keys}</p>
        ) : keys.length ? (
          <label>
            Solid key
            <select value={key} onChange={(e) => setKey(e.target.value)}>
              <option value="">Choose a key</option>
              {keys.map((k) => (
                <option key={k.key} value={k.key}>
                  {k.key}
                  {k.n > 1 ? ` · names ${k.n} solids (ambiguous)` : ""}
                </option>
              ))}
            </select>
          </label>
        ) : null}
        <button
          disabled={!path || !key || busy || !!viewerOnly}
          title={viewerOnly ?? undefined}
          onClick={() => void runModule("printability", JSON.stringify(["bundle", path, key]), { bundle: path, solid: key })}
        >
          Review MeshBundle
        </button>
      </div>
    </details>
  );
}

export function Board() {
  const project = useFlow((s) => s.board);
  const viewerOnly = useJobLock();
  const [scene, set] = useState<unknown>();
  return (
    <div className="wf-stack">
      <h2>Board and enclosure</h2>
      <p>
        Use an ECAD project with the board, enclosure and registration. Check source units and missing components
        before interpreting access.
      </p>
      {project && <code>{homePath(project)}</code>}
      <div className="wf-row">
        <button
          onClick={() =>
            openFileDialog({
              title: "Open ECAD project",
              kinds: ["toml", "json"],
              multi: false,
              onPick: (paths) => {
                set(undefined);
                change({ board: paths[0] });
              },
            })
          }
        >
          Choose ECAD project…
        </button>
        {project && (
          <button
            disabled={!!viewerOnly}
            title={viewerOnly ?? undefined}
            onClick={() => {
              set("Loading…");
              void loadScene(project)
                .then((data) => {
                  if (useFlow.getState().board === project) set(data);
                })
                .catch((e) => set(String(e)));
            }}
          >
            Inspect scene
          </button>
        )}
      </div>
      {scene != null && (
        <details open>
          <summary>Registration scene · display only</summary>
          <pre>{homeText(display(scene))}</pre>
        </details>
      )}
    </div>
  );
}
export function Print() {
  const model = useStore((s) => s.model);
  const { solid, profile } = useFlow();
  return (
    <div className="wf-stack">
      <h2>Review a build pose</h2>
      <p>
        Mesh estimates only. Supports, bridging and wall paths can differ with slicer settings. No print approval.
      </p>
      <label>
        STEP solid
        <select value={solid} onChange={(e) => change({ solid: e.target.value })}>
          <option value="">Choose one solid</option>
          {model?.info.solids.map((s) => (
            <option value={s.key} key={s.key}>
              {s.label} · {s.key}
            </option>
          ))}
        </select>
      </label>
      <label>
        Profile name
        <input
          value={profile}
          placeholder="Adapter default"
          onChange={(e) => change({ profile: e.target.value })}
        />
      </label>
      <SavedBundle />
    </div>
  );
}

export function Layers({ pose }: { pose?: Pose }) {
  const model = useStore((s) => s.model);
  const solid = useFlow((s) => s.solid);
  const bounds = model?.info.solids.find((s) => s.key === solid)?.bbox_mm;
  const [height, set] = useState(0);
  const [pitch, type] = useState("0.2");
  const transform = buildTransform(pose);
  const preview = useStore((s) => s.preview);
  const showing = useStore((s) => s.scene?.id === "printability-preview");
  useEffect(
    () => () => {
      if (useStore.getState().scene?.id === "printability-preview") {
        clearFindingState();
        setSection({ enabled: false });
      }
    },
    [],
  );
  if (!bounds || (pose && !transform))
    return <p>Complete orientation frame and bounds unavailable. Use Section here on a witness.</p>;
  if (preview) return <p>Close the authoring preview to inspect layers.</p>;
  const size = pose?.size?.[2] ?? bounds[5] - bounds[2];
  function show() {
    clearFindingState();
    useStore.setState({
      scene: {
        id: "printability-preview",
        present: [solid],
        removed: [],
        posed: transform ? [{ solids: [solid], mat4: transform }] : [],
      },
      isolated: null,
      hidden: {},
      measurement: null,
      overlay: null,
    });
    setSection({ enabled: false });
    fitKeys([solid]);
  }
  function cut(z: number) {
    if (!showing) show();
    set(z);
    setSection({ axis: 2, enabled: true, offset_mm: (transform ? 0 : bounds![2]) + z, flip: false });
  }
  return (
    <details>
      <summary>{pose ? "Build layers" : "Model Z sections"} · display only</summary>
      <div className="wf-stack">
        <p>Approximate slice positions. No toolpaths. Locate returns to the original CAD frame.</p>
        <div className="wf-row">
          <button onClick={show}>{pose ? "Show build pose" : "Isolate solid"}</button>
          {showing && (
            <button
              onClick={() => {
                clearFindingState();
                setSection({ enabled: false });
                fitKeys([solid]);
              }}
            >
              Return to CAD
            </button>
          )}
        </div>
        <label>
          Layer height (mm)
          <input type="number" step="0.01" min="0.01" value={pitch} onChange={(e) => type(e.target.value)} />
        </label>
        <label>
          Cut at {height.toFixed(3)} mm from base
          <input
            type="range"
            min={0}
            max={size}
            step={Number(pitch) > 0 ? Number(pitch) : "any"}
            value={height}
            onChange={(e) => cut(Number(e.target.value))}
          />
        </label>
        <div className="wf-row">
          <button onClick={() => cut(height)}>Show section</button>
          <button onClick={() => setSection({ enabled: false })}>Clear cut</button>
        </div>
      </div>
    </details>
  );
}

export function Coverage({ review: r }: { review: Review }) {
  const c = r.coverage;
  return (
    <div className="wf-stack">
      <h3>Coverage · {r.profile?.name || "Profile unknown"}</h3>
      <div className="wf-grid">
        {(["checked", "unresolved", "skipped"] as const).map((k) => (
          <div key={k}>
            <small>{k}</small>
            <code>{display(c[k])}</code>
          </div>
        ))}
      </div>
      {c.notes?.map((note, i) => (
        <p key={i}>{display(note)}</p>
      ))}
      <details>
        <summary>Inputs, units and thresholds</summary>
        {r.inputs.map((i, k) => (
          <div key={k}>
            {i.role} · {display(i.units)}
            <code>{homePath(i.path)}</code>
          </div>
        ))}
        <pre>{homeText(display(r.profile?.thresholds))}</pre>
      </details>
      {r.module.name === "ecad" && (
        <>
          <p>
            <strong>Module-specific outcome · {outcomeText(r.module_outcome) || "not reported"}</strong> (board fit
            only, never an assembly verdict)
          </p>
          {r.ecad && <EcadSummary ecad={r.ecad} />}
          <details>
            <summary>Checks ({r.ecad?.checks?.length ?? 0})</summary>
            {(r.ecad?.checks ?? []).map((c, k) => (
              <div key={k}>
                {c.title ?? c.check} · {outcomeText(c.module_outcome) || "no outcome"}
                <code>{display(c.counts)}</code>
              </div>
            ))}
          </details>
          <details>
            <summary>Connector and hole access</summary>
            <p>
              {r.ecad?.connectors ? `${r.ecad.connectors.length} connector finding(s); ` : "Connectors not reported; "}
              open a finding for its evidence. Missing records leave access unknown.
            </p>
            <pre>{homeText(display(r.ecad?.holes))}</pre>
          </details>
          <p>
            Nominal clearance and tolerance are reported per finding. Where a finding has no tolerance record,
            tolerance coverage is unknown.
          </p>
        </>
      )}
      {r.module.name === "printability" && (
        <details>
          <summary>Uncertainty and slicer differences</summary>
          <pre>{homeText(display(r.uncertainty))}</pre>
          <pre>{homeText(display(r.slicer_differences))}</pre>
        </details>
      )}
    </div>
  );
}
