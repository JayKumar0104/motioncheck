/** The parts of the model: search (/), nested tree with visibility, isolate, counts and warnings; selection syncs with the viewer. */
import { memo, useEffect, useMemo, useRef, useState } from "react";
import { Box, Boxes, ChevronRight, Eye, EyeDashed, EyeOff, File as FileIcon, Focus } from "lucide-react";
import type { TreeNode } from "../../contract";
import {
  effectiveHidden,
  fitKeys,
  isolate,
  sceneHiddenSet,
  selectedSolids,
  selectSolids,
  treePick,
  setRightTab,
  showAll,
  toggleHidden,
  useStore,
} from "../../store";
import { cx, SearchInput, Spinner, WarnDot } from "../controls/controls";
import { Disclosure } from "../controls/overlays";
import { ancestorsOf, defaultExpanded, flattenTree, type FlatRow } from "./treeModel";
import { plural } from "../../format";

export function Parts() {
  const model = useStore((s) => s.model);
  const loading = useStore((s) => s.modelLoading);
  if (!model)
    return (
      <p className="mc-hint">
        {loading ? (
          <span className="row">
            <Spinner size={12} /> <span className="ellipsis">Reading {loading}</span>
          </span>
        ) : (
          "The STEP file of this project is not open."
        )}
      </p>
    );
  return (
    <>
      <TreePickBar />
      <AssemblyTree key={model.key} />
    </>
  );
}

/** phase 13 (A2): while the editor waits for a part, the tree can answer it too. */
function TreePickBar() {
  const req = useStore((s) => s.pickRequest);
  if (!req) return null;
  return (
    <div className="mc-treepick" role="status">
      {req.wantFace ? "Pick the face in the 3D view" : "Click a part here or in the 3D view"}
      <span className="faint"> · {req.label}</span>
    </div>
  );
}

function AssemblyTree() {
  const model = useStore((s) => s.model)!;
  const root = model.info.root;
  const [query, setQuery] = useState("");
  const [expanded, setExpanded] = useState(() => defaultExpanded(root));
  const [cursor, setCursor] = useState(0);
  const searchRef = useRef<HTMLInputElement>(null);
  const treeRef = useRef<HTMLDivElement>(null);
  const focusTick = useStore((s) => s.searchFocusTick);
  const selection = useStore((s) => s.selection);
  const hiddenUser = useStore((s) => s.hidden);
  const scene = useStore((s) => s.scene);
  const isolated = useStore((s) => s.isolated);
  const opacity = useStore((s) => s.opacity);

  useEffect(() => {
    if (focusTick) {
      searchRef.current?.focus();
      searchRef.current?.select();
    }
  }, [focusTick]);

  const st = useStore.getState();
  const hiddenAll = useMemo(() => effectiveHidden(useStore.getState()), [hiddenUser, scene, model]); // eslint-disable-line react-hooks/exhaustive-deps
  const sceneHidden = useMemo(() => sceneHiddenSet(useStore.getState()), [scene, model]); // eslint-disable-line react-hooks/exhaustive-deps
  const selSet = useMemo(() => new Set(selectedSolids(st)), [selection]); // eslint-disable-line react-hooks/exhaustive-deps
  const nonSolid = useMemo(() => new Set(model.info.non_solid ?? []), [model]);

  // reveal the viewer's selection in the tree
  useEffect(() => {
    if (!selSet.size) return;
    const anc = ancestorsOf(root, selSet);
    setExpanded((prev) => {
      let changed = false;
      const next = new Set(prev);
      for (const a of anc)
        if (!next.has(a)) {
          next.add(a);
          changed = true;
        }
      return changed ? next : prev;
    });
    requestAnimationFrame(() =>
      treeRef.current?.querySelector(".mc-tree__row.is-selected")?.scrollIntoView({ block: "nearest" }),
    );
  }, [selSet, root]);

  const rows = useMemo(() => flattenTree(root, expanded, query), [root, expanded, query]);
  const cur = Math.min(cursor, rows.length - 1);

  const toggle = (id: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const onKey = (e: React.KeyboardEvent) => {
    const r = rows[cur];
    if (!r) return;
    let handled = true;
    if (e.key === "ArrowDown") setCursor(Math.min(rows.length - 1, cur + 1));
    else if (e.key === "ArrowUp") setCursor(Math.max(0, cur - 1));
    else if (e.key === "ArrowRight") {
      if (r.hasChildren && !r.expanded) toggle(r.node.id);
      else if (r.hasChildren) setCursor(cur + 1);
    } else if (e.key === "ArrowLeft") {
      if (r.hasChildren && r.expanded && !query) toggle(r.node.id);
      else {
        for (let i = cur - 1; i >= 0; i--)
          if (rows[i].depth < r.depth) {
            setCursor(i);
            break;
          }
      }
    } else if (e.key === "Enter") {
      if (treePick(r.node.solids, e)) return;
      selectSolids(r.node.solids, e.metaKey || e.ctrlKey);
      setRightTab("inspector");
    } else if (e.key === " ") toggleHidden(r.node.solids);
    else if (e.key === "Home") setCursor(0);
    else if (e.key === "End") setCursor(rows.length - 1);
    else handled = false;
    if (handled) {
      e.preventDefault();
      e.stopPropagation();
    }
  };

  useEffect(() => {
    treeRef.current?.querySelector(`[data-row="${cur}"]`)?.scrollIntoView({ block: "nearest" });
  }, [cur]);

  const total = model.info.solids.length;
  const off = isolated ? total - isolated.length : hiddenAll.size;

  return (
    <div className="mc-assembly">
      <div className="mc-assembly__search">
        <SearchInput
          inputRef={searchRef}
          value={query}
          onChange={setQuery}
          placeholder="Find a part"
          kbd="/"
          ariaLabel="Find a part"
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") {
              e.preventDefault();
              treeRef.current?.focus();
            }
          }}
        />
      </div>
      <div
        className="mc-tree"
        role="tree"
        aria-label="Parts"
        tabIndex={0}
        ref={treeRef}
        aria-activedescendant={rows[cur] ? `tree-${cur}` : undefined}
        onKeyDown={onKey}
      >
        {rows.length === 0 && <div className="mc-tree__empty faint">No part matches “{query}”.</div>}
        {rows.map((r, i) => (
          <TreeRow
            key={r.node.id}
            index={i}
            row={r}
            cursor={i === cur}
            selected={r.node.solids.length > 0 && r.node.solids.every((k) => selSet.has(k))}
            hidden={r.node.solids.length > 0 && r.node.solids.every((k) => hiddenAll.has(k))}
            sceneHidden={r.node.solids.length > 0 && r.node.solids.every((k) => sceneHidden.has(k))}
            partlyHidden={r.node.solids.some((k) => hiddenAll.has(k))}
            isolated={!!isolated && r.node.solids.length > 0 && r.node.solids.every((k) => isolated.includes(k))}
            transparent={r.node.solids.length > 0 && r.node.solids.every((k) => (opacity[k] ?? 1) < 1)}
            nonSolid={nonSolid.has(r.node.path)}
            sceneId={scene?.id}
            onToggle={toggle}
            onCursor={setCursor}
          />
        ))}
      </div>
      {off > 0 && (
        <div className="mc-assembly__foot">
          <span>
            {off} of {plural(total, "part")} {scene && !isolated && sceneHidden.size === off ? "not there in this step" : "hidden"}
          </span>
          {(isolated || Object.keys(hiddenUser).length > 0) && (
            <button type="button" className="mc-link-btn" onClick={showAll}>
              Show all
            </button>
          )}
        </div>
      )}
      {(model.info.non_solid?.length > 0 || model.info.warnings?.length > 0) && (
        <div className="mc-assembly__warnings">
          {model.info.non_solid?.length > 0 && (
            <Disclosure title="Bodies without a solid" count={model.info.non_solid.length}>
              <ul className="mc-warnlist">
                {model.info.non_solid.map((p) => (
                  <li key={p}>
                    <WarnDot tip="Not a solid: shown for reference, not checked as a solid" />
                    <span className="mono ellipsis" data-tip={p}>
                      {p}
                    </span>
                  </li>
                ))}
              </ul>
            </Disclosure>
          )}
          {model.info.warnings?.length > 0 && (
            <Disclosure title="Model warnings" count={model.info.warnings.length} defaultOpen>
              <ul className="mc-warnlist">
                {model.info.warnings.map((w, i) => (
                  <li key={i}>
                    <WarnDot tip="Model warning" />
                    <span className="small">{w}</span>
                  </li>
                ))}
              </ul>
            </Disclosure>
          )}
        </div>
      )}
    </div>
  );
}

const TreeRow = memo(function TreeRow({
  row,
  index,
  cursor,
  selected,
  hidden,
  sceneHidden,
  partlyHidden,
  isolated,
  transparent,
  nonSolid,
  sceneId,
  onToggle,
  onCursor,
}: {
  row: FlatRow;
  index: number;
  cursor: boolean;
  selected: boolean;
  hidden: boolean;
  sceneHidden: boolean;
  partlyHidden: boolean;
  isolated: boolean;
  transparent: boolean;
  nonSolid: boolean;
  sceneId?: string;
  onToggle: (id: string) => void;
  onCursor: (i: number) => void;
}) {
  const n: TreeNode = row.node;
  const I = n.kind === "file" ? FileIcon : n.kind === "assembly" ? Boxes : Box;
  const count = n.solids.length;
  const EyeI = sceneHidden ? EyeDashed : hidden ? EyeOff : Eye;
  const eyeTip = sceneHidden
    ? `Not present in state ${sceneId ?? "of this finding"} (removed or not listed); Esc returns to the free view`
    : hidden
      ? "Show"
      : "Hide";
  return (
    <div
      id={`tree-${index}`}
      data-row={index}
      role="treeitem"
      aria-level={row.depth + 1}
      aria-expanded={row.hasChildren ? row.expanded : undefined}
      aria-selected={selected}
      className={cx(
        "mc-tree__row",
        selected && "is-selected",
        cursor && "is-cursor",
        hidden && "is-hidden",
        partlyHidden && !hidden && "is-partly-hidden",
      )}
      style={{ paddingLeft: 8 + row.depth * 14 }}
      onClick={(e) => {
        onCursor(index);
        if (treePick(n.solids, e)) return;
        if (count) {
          selectSolids(n.solids, e.metaKey || e.ctrlKey);
          setRightTab("inspector");
        }
      }}
      onDoubleClick={() => count && fitKeys(n.solids)}
      data-tip={n.selector ? `${n.selector}${count ? `\n${plural(count, "solid")}` : ""}` : undefined}
    >
      <span
        className={cx("mc-tree__chev", row.hasChildren && row.expanded && "is-open", !row.hasChildren && "is-leaf")}
        onClick={(e) => {
          e.stopPropagation();
          if (row.hasChildren) onToggle(n.id);
        }}
        aria-hidden
      >
        {row.hasChildren && <ChevronRight size={12} strokeWidth={2} />}
      </span>
      <I size={13} strokeWidth={1.75} className="mc-tree__icon" aria-hidden />
      <span className="mc-tree__label ellipsis" data-tip={n.label || n.path || n.id}>{n.label || n.path || n.id}</span>
      {nonSolid && <WarnDot tip="Non-solid body (not checked as a solid)" />}
      {transparent && <span className="mc-tree__tag" data-tip="Drawn see-through (T)">see-through</span>}
      {isolated && <span className="mc-tree__tag mc-tree__tag--accent" data-tip="Only this is shown (I)">isolated</span>}
      {n.kind !== "part" && count > 0 && <span className="mc-count">{count}</span>}
      {count > 0 && (
        <span className="mc-tree__actions">
          <button
            type="button"
            className="mc-ibtn mc-ibtn--xs mc-tree__iso"
            aria-label={`Isolate ${n.label}`}
            data-tip="Isolate (again: exit)"
            data-tip-kbd="I"
            tabIndex={-1}
            onClick={(e) => {
              e.stopPropagation();
              isolate(n.solids);
            }}
          >
            <Focus size={14} strokeWidth={1.75} aria-hidden />
          </button>
          <button
            type="button"
            className={cx("mc-ibtn mc-ibtn--xs mc-tree__eye", (hidden || sceneHidden) && "is-off")}
            aria-label={`${hidden ? "Show" : "Hide"} ${n.label}`}
            data-tip={eyeTip}
            data-tip-kbd={sceneHidden ? undefined : "H"}
            tabIndex={-1}
            onClick={(e) => {
              e.stopPropagation();
              toggleHidden(n.solids);
            }}
          >
            <EyeI size={14} strokeWidth={1.75} aria-hidden />
          </button>
        </span>
      )}
    </div>
  );
});
