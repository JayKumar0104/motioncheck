/**
 * Inspector: the selected solid (SolidMeta), face (FaceInfo, exact B-rep), measurement (exact), or the active finding.
 */
import { Blend, EyeOff, Focus, MousePointer2, Ruler, ScanSearch, X } from "lucide-react";
import {
  activeDoc,
  activeFinding,
  clearMeasurement,
  faceKey,
  fitKeys,
  isolate,
  loadFaceInfo,
  setHidden,
  toggleMeasureMode,
  toggleTransparency,
  useStore,
} from "../../store";
import { fmtArea, fmtGap, fmtMm, fmtNum, fmtVec, fmtVolume, fmtXyz, noGap, plural, solidShort } from "../../format";
import { useModelNames } from "../lib/names";
import { Button, EmptyState, IconButton, Spinner } from "../controls/controls";
import { FindingDetail } from "./FindingDetail";
import type { Bbox, Measurement, SolidMeta } from "../../contract";

function bboxText(b: Bbox | null | undefined): string {
  if (!b) return "—";
  return `${fmtNum(b[3] - b[0], { decimals: 3 })} × ${fmtNum(b[4] - b[1], { decimals: 3 })} × ${fmtNum(b[5] - b[2], { decimals: 3 })} mm`;
}

export function Inspector() {
  const target = useStore((s) => s.inspector);
  const sel = useStore((s) => s.selection);
  const measurement = useStore((s) => s.measurement);
  const f = useStore(activeFinding);
  const doc = useStore(activeDoc);

  if (target.kind === "measurement" && measurement) return <MeasurementView m={measurement} />;
  if (target.kind === "face") return <FaceView solid={target.solid} face={target.face_index} />;
  if (target.kind === "solid") {
    const others = sel.solids.length + sel.faces.length;
    return <SolidView solidKey={target.key} count={others} />;
  }
  if (f && doc) return <FindingDetail f={f} doc={doc} />;
  return (
    <EmptyState icon={MousePointer2} title="Nothing selected" compact>
      Click a solid in the view or the tree; <kbd className="mc-kbd">Alt</kbd>+click selects a face. Click a finding to
      see its detail here.
    </EmptyState>
  );
}

function SolidView({ solidKey, count }: { solidKey: string; count: number }) {
  const model = useStore((s) => s.model);
  const hidden = useStore((s) => !!s.hidden[solidKey]);
  const meta: SolidMeta | undefined = model?.info.solids.find((s) => s.key === solidKey);
  if (!meta)
    return (
      <EmptyState title="Solid not in the loaded model" compact>
        {solidKey}
      </EmptyState>
    );
  return (
    <div className="mc-detail">
      <div className="mc-detail__head">
        <div className="row">
          <span className="mc-tag">solid</span>
          {count > 1 && <span className="faint small">{plural(count, "item")} selected</span>}
          <span className="spacer" />
          <IconButton icon={ScanSearch} size="sm" label="Fit" kbd="F" onClick={() => fitKeys([meta.key])} />
          <IconButton
            icon={Focus}
            size="sm"
            label="Isolate (again: exit)"
            kbd="I"
            onClick={() => isolate([meta.key])}
          />
          <IconButton
            icon={Blend}
            size="sm"
            label="Transparency"
            kbd="T"
            onClick={() => toggleTransparency([meta.key])}
          />
          <IconButton
            icon={EyeOff}
            size="sm"
            label={hidden ? "Show" : "Hide"}
            kbd="H"
            active={hidden}
            onClick={() => setHidden([meta.key], !hidden)}
          />
        </div>
        <div className="mc-detail__headline">{meta.label || solidShort(meta.key)}</div>
        <div className="mono faint small ellipsis" data-tip="Solid key: equals the solid strings in result JSON">
          {meta.key}
        </div>
      </div>
      <div className="mc-detail__sec">
        <dl className="mc-kv">
          <dt>selector</dt>
          <dd className="mono small ellipsis" data-tip={meta.selector}>
            {meta.selector}
          </dd>
          <dt>path</dt>
          <dd className="mono small ellipsis" data-tip={meta.node_path || meta.path}>
            {meta.node_path || meta.path}
          </dd>
          <dt>input slot</dt>
          <dd className="num">{meta.slot}</dd>
          <dt>faces</dt>
          <dd className="num">{meta.faces}</dd>
          <dt>volume</dt>
          <dd className="num">{fmtVolume(meta.volume_mm3)}</dd>
          <dt>size</dt>
          <dd className="num">{bboxText(meta.bbox_mm)}</dd>
          <dt>centroid</dt>
          <dd className="num">{fmtXyz(meta.centroid_mm)}</dd>
        </dl>
        <div className="faint small">Exact B-rep properties (from the server), in the CAD pose.</div>
      </div>
      <div className="mc-detail__sec">
        <Button
          size="sm"
          icon={Ruler}
          onClick={() => toggleMeasureMode(true)}
          tip="Click two parts or faces. The answer says whether the distance is proven to be exact"
        >
          Measure
        </Button>
      </div>
    </div>
  );
}

function FaceView({ solid, face }: { solid: string; face: number }) {
  const info = useStore((s) => s.faceInfo[faceKey(solid, face)]);
  const label = useModelNames()(solid);
  return (
    <div className="mc-detail">
      <div className="mc-detail__head">
        <div className="row">
          <span className="mc-tag">face</span>
          <span className="spacer" />
          <IconButton icon={ScanSearch} size="sm" label="Fit the solid" onClick={() => fitKeys([solid])} />
        </div>
        <div className="mc-detail__headline">
          {label} · face <span className="num">{face}</span>
        </div>
        <div className="mono faint small ellipsis">{solid}</div>
      </div>
      <div className="mc-detail__sec">
        {(info === undefined || info === "loading") && (
          <div className="row faint small">
            <Spinner size={11} /> exact face properties…
          </div>
        )}
        {info && info !== "loading" && "error" in info && (
          <div className="small err-text">
            Could not read the face: {info.error}{" "}
            <button type="button" className="mc-link-btn" onClick={() => void loadFaceInfo(solid, face)}>
              retry
            </button>
          </div>
        )}
        {info && info !== "loading" && !("error" in info) && (
          <>
            <dl className="mc-kv">
              <dt>surface</dt>
              <dd>{info.surface}</dd>
              <dt>area</dt>
              <dd className="num">{fmtArea(info.area_mm2)}</dd>
              <dt>centroid</dt>
              <dd className="num">{fmtXyz(info.centroid_mm)}</dd>
              <dt>size</dt>
              <dd className="num">{bboxText(info.bbox_mm)}</dd>
              {info.plane && (
                <>
                  <dt>normal</dt>
                  <dd className="num">{fmtVec(info.plane.normal)}</dd>
                  <dt>offset</dt>
                  <dd className="num">{fmtMm(info.plane.offset_mm)}</dd>
                </>
              )}
              {info.cylinder && (
                <>
                  <dt>radius</dt>
                  <dd className="num">{fmtMm(info.cylinder.radius_mm)}</dd>
                  <dt>diameter</dt>
                  <dd className="num">{fmtMm(info.cylinder.radius_mm * 2)}</dd>
                  <dt>axis point</dt>
                  <dd className="num">{fmtXyz(info.cylinder.axis_point_mm)}</dd>
                  <dt>axis dir</dt>
                  <dd className="num">{fmtVec(info.cylinder.axis_direction)}</dd>
                </>
              )}
              {(["cone", "sphere", "torus"] as const).map((k) =>
                info[k] ? (
                  <span key={k} style={{ display: "contents" }}>
                    {Object.entries(info[k] as Record<string, unknown>).map(([kk, vv]) => (
                      <span key={kk} style={{ display: "contents" }}>
                        <dt>{kk.replace(/_mm$/, "").replace(/_/g, " ")}</dt>
                        <dd className="num">
                          {typeof vv === "number"
                            ? kk.endsWith("_mm")
                              ? fmtMm(vv)
                              : kk.endsWith("_deg")
                                ? `${fmtNum(vv)}°`
                                : fmtNum(vv)
                            : Array.isArray(vv)
                              ? fmtVec(vv as number[])
                              : String(vv)}
                        </dd>
                      </span>
                    ))}
                  </span>
                ) : null,
              )}
            </dl>
            <div className="faint small">
              Method: {info.method} (exact; the display mesh is only used to pick the face).
            </div>
          </>
        )}
      </div>
      <div className="mc-detail__sec">
        <Button
          size="sm"
          icon={Ruler}
          onClick={() => toggleMeasureMode(true)}
          tip="Pick two entities; Alt+click picks faces"
        >
          Measure
        </Button>
      </div>
    </div>
  );
}

function entityText(e: { solid: string; face_index?: number }, labelOf: (k: string) => string) {
  return e.face_index ? `${labelOf(e.solid)} · face ${e.face_index}` : labelOf(e.solid);
}

function MeasurementView({ m }: { m: Measurement }) {
  const labelOf = useModelNames();
  const interference = !!m.overlap;
  return (
    <div className="mc-detail">
      <div className="mc-detail__head">
        <div className="row">
          {m.exact ? (
            <span className="mc-tag mc-tag--accent">exact</span>
          ) : (
            <span className="mc-tag">{m.at_least_mm != null ? "closest found" : "as recorded"}</span>
          )}
          <span className="mc-tag">{m.posed ? "posed" : "CAD pose"}</span>
          <span className="spacer" />
          <IconButton icon={X} size="sm" label="Clear measurement" onClick={clearMeasurement} />
        </div>
        <div className="mc-measure-value num">
          {m.upper_bound && !noGap(m.distance_mm) ? "at most " : ""}
          {fmtGap(m.distance_mm, m.overlap)}
        </div>
        <div className="small muted">
          {entityText(m.a, labelOf)} ↔ {entityText(m.b, labelOf)}
        </div>
      </div>
      <div className="mc-detail__sec">
        <dl className="mc-kv">
          <dt>point A</dt>
          <dd className="num">{fmtXyz(m.point_a_mm)}</dd>
          <dt>point B</dt>
          <dd className="num">{fmtXyz(m.point_b_mm)}</dd>
          <dt>pose</dt>
          <dd className="small">{m.posed ? "at the current visual pose (single pose)" : "CAD pose"}</dd>
          {m.common_volume_mm3 != null && (
            <>
              <dt>overlap</dt>
              <dd className={interference ? "num err-text" : "num"}>{fmtVolume(m.common_volume_mm3)}</dd>
            </>
          )}
          <dt>method</dt>
          <dd className="small">{m.method}</dd>
        </dl>
        {m.note && <div className="faint small">{m.note}</div>}
        <div className="faint small">
          {m.exact
            ? "An exact distance at one pose. It is a measurement, not a verdict."
            : m.at_least_mm != null
              ? "The closest two points found at one pose, not proven to be the closest. It is a measurement, not a verdict."
              : "A distance the checker recorded for a sampled sweep, shown as recorded. Use Measure for the distance at this position."}
        </div>
      </div>
    </div>
  );
}
