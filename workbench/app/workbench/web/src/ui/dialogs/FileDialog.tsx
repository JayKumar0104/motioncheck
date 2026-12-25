/**
 * In-app file browser over /api/fs/list (local machine only): path bar, parent, recent, filtered files. STEP files can
 * be multi-selected (slots 1, 2, … in selection order).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowUp, Clock, File as FileIcon, FileBox, FileCog, FileText, Folder, RefreshCw } from "lucide-react";
import { api } from "../../api";
import type { FsEntry, FsListing } from "../../contract";
import { addRecent, closeFileDialog, lastDir, rememberDir, useStore, type FileDialogRequest } from "../../store";
import { basename, dirname, fmtBytes } from "../../format";
import { Button, IconButton, Spinner, cx } from "../controls/controls";
import { Dialog } from "../controls/overlays";
import { expandHome, homePath, homeText } from "../../workflow/product";
import { explain } from "../../workflow/journey";

/** Where the chooser looks first: the folder that the caller names, then the last one used, and only then the server's own (undefined). Until Phase 19 a caller
 * without a folder came out at the server's own, before the last one was asked about. */
export const startFolders = (asked: string | undefined, last: string | null): (string | undefined)[] => [...new Set([asked, last].filter((d): d is string => !!d)), undefined];

const KIND_ICON = { dir: Folder, step: FileBox, toml: FileCog, json: FileText, html: FileIcon } as const;
const KIND_LABEL = {
  step: "STEP",
  toml: "project TOML",
  json: "result JSON",
  html: "HTML report",
  dir: "folder",
} as const;

function fmtDate(epoch: number): string {
  const d = new Date(epoch * 1000);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function FileDialog() {
  const req = useStore((s) => s.fileDialog);
  if (!req) return null;
  return <FileDialogBody req={req} />;
}

function FileDialogBody({ req }: { req: FileDialogRequest }) {
  const [listing, setListing] = useState<FsListing | null>(null);
  const [places, setPlaces] = useState<{ name: string; path: string }[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pathInput, setPathInput] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [cursor, setCursor] = useState(0);
  const listRef = useRef<HTMLDivElement>(null);
  const recentAll = useStore((s) => s.recent);
  const kindsKey = req.kinds.join(",");

  // Phase 19: the path field belongs to whoever is in it, from the moment it has the focus: an answer that comes between "select all" and the first letter
  // would otherwise put the old folder back, and what is typed would be added to it ("~~/Exports")
  const held = useRef<"focus" | "typed" | null>(null);
  const asked = useRef(0); // Phase 18: the folder asked for last is shown, whichever answer comes last
  const load = useCallback(async (path?: string) => {
    const n = ++asked.current;
    setLoading(true);
    setError(null);
    try {
      const l = await api.fsList(path);
      if (n !== asked.current) return true;
      setListing(l);
      const pl = (l as FsListing & { places?: { name: string; path: string }[] }).places;
      if (Array.isArray(pl) && pl.length) setPlaces(pl);
      if (!held.current) setPathInput(homePath(l.path));
      setSelected([]);
      setCursor(0);
      rememberDir(l.path);
      return true;
    } catch (e) {
      if (n !== asked.current) return true;
      const { what, todo } = explain(e instanceof Error ? e.message : String(e));
      setError(homeText([what, todo].filter(Boolean).join(". ")));
      if (path && !held.current) setPathInput(homePath(path));
      return false;
    } finally {
      if (n === asked.current) setLoading(false);
    }
  }, []);

  // the folder the caller names, else the last one used (Phase 19: also for a revision; the next delivery lies where the last one was taken from);
  // a folder that is gone or not served falls back to the next
  useEffect(() => {
    void (async () => {
      for (const dir of startFolders(req.dir, lastDir())) if (await load(dir)) return;
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load]);

  const entries = useMemo(() => {
    const all = listing?.entries ?? [];
    const dirs = all.filter((e) => e.kind === "dir").sort((a, b) => a.name.localeCompare(b.name));
    const files = all
      .filter((e) => e.kind !== "dir" && req.kinds.includes(e.kind))
      .sort((a, b) => a.name.localeCompare(b.name));
    return [...dirs, ...files];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [listing, kindsKey]);
  const hidden = (listing?.entries.length ?? 0) - entries.length;
  const recent = recentAll.filter((r) =>
    req.kinds.some((k) =>
      k === "json"
        ? r.kind === "result" || r.kind === "comparison"
        : k === "toml"
          ? r.kind === "project"
          : r.kind === k,
    ),
  );

  const confirm = (paths = selected) => {
    if (!paths.length) return;
    closeFileDialog();
    for (const p of paths) if (/\.(step|stp)$/i.test(p)) addRecent(p, "step"); // whatever it was chosen for: a revised file is looked for among them
    req.onPick(paths);
  };

  const go = (path?: string) => {
    held.current = null;
    void load(path);
  };
  const activate = (e: FsEntry, additive: boolean) => {
    if (e.kind === "dir") return go(e.path);
    if (req.multi && additive)
      setSelected((cur) => (cur.includes(e.path) ? cur.filter((p) => p !== e.path) : [...cur, e.path]));
    else setSelected([e.path]);
  };

  const onKey = (ev: React.KeyboardEvent) => {
    if (!entries.length) return;
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      ev.preventDefault();
      const n = Math.max(0, Math.min(entries.length - 1, cursor + (ev.key === "ArrowDown" ? 1 : -1)));
      setCursor(n);
      if (entries[n].kind !== "dir" && !ev.shiftKey) setSelected([entries[n].path]);
      listRef.current?.querySelector(`[data-i="${n}"]`)?.scrollIntoView({ block: "nearest" });
    } else if (ev.key === "Enter") {
      ev.preventDefault();
      const e = entries[cursor];
      if (e?.kind === "dir") go(e.path);
      else if (selected.length) confirm();
      else if (e) confirm([e.path]);
    } else if (ev.key === "Backspace" && listing?.parent) {
      ev.preventDefault();
      go(listing.parent);
    }
  };

  const kindsText = req.kinds.map((k) => KIND_LABEL[k]).join(", ");

  return (
    <Dialog
      title={req.title}
      onClose={closeFileDialog}
      width={760}
      className="mc-filedlg"
      initialFocus={listRef} // arrows choose, Enter opens
      footer={
        <>
          <span className="faint small ellipsis grow">
            {selected.length
              ? req.multi && selected.length > 1
                ? `${selected.length} files (slots in selection order): ${selected.map(basename).join(", ")}`
                : homePath(selected[0])
              : `Showing folders and ${kindsText} files${hidden > 0 ? ` (${hidden} other files hidden)` : ""}${req.multi ? " · ⌘/Ctrl-click to select several" : ""}`}
          </span>
          <Button variant="ghost" onClick={closeFileDialog}>
            Cancel
          </Button>
          <Button
            variant="primary"
            onClick={() => confirm()}
            disabledReason={selected.length ? null : "Select a file first"}
          >
            {req.confirmLabel ?? "Open"}
          </Button>
        </>
      }
    >
      <div className="mc-filedlg__bar">
        <IconButton
          icon={ArrowUp}
          label="Parent folder"
          kbd="Backspace"
          onClick={() => listing?.parent && go(listing.parent)}
          disabledReason={listing?.parent ? null : "Already at the top"}
        />
        <input
          className="mc-input mono grow"
          value={pathInput}
          aria-label="Folder path"
          spellCheck={false}
          placeholder={listing ? homePath(listing.path) : undefined}
          onFocus={() => void (held.current ??= "focus")}
          onBlur={() => {
            if (held.current !== "focus") return;
            held.current = null; // looked at, not changed
            if (listing) setPathInput(homePath(listing.path));
          }}
          onChange={(e) => {
            held.current = "typed";
            setPathInput(e.target.value);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              held.current = null;
              const p = expandHome(pathInput.trim());
              if (/\.(step|stp|toml|json|html)$/i.test(p)) confirm([p]);
              else go(p);
            }
          }}
        />
        <IconButton icon={RefreshCw} label="Reload" onClick={() => go(listing?.path)} />
      </div>
      <div className="mc-filedlg__body">
        <div className="mc-filedlg__side">
          {places.length > 0 && (
            <>
              <div className="label">Places</div>
              {places.map((p) => (
                <button
                  key={p.path}
                  type="button"
                  className={cx("mc-filedlg__recent", listing?.path === p.path && "is-on")}
                  data-tip={p.path}
                  onClick={() => go(p.path)}
                >
                  <Folder size={12} strokeWidth={1.75} className="faint" aria-hidden />
                  <span className="ellipsis">{p.name}</span>
                </button>
              ))}
            </>
          )}
          {recent.length > 0 && <div className="label" style={places.length ? { marginTop: 10 } : undefined}>
            Recent
          </div>}
          {recent.slice(0, 10).map((r) => (
            <button
              key={r.path}
              type="button"
              className="mc-filedlg__recent"
              data-tip={r.path}
              onClick={() => confirm([r.path])}
              onDoubleClick={() => confirm([r.path])}
            >
              <Clock size={12} strokeWidth={1.75} className="faint" aria-hidden />
              <span className="ellipsis">{basename(r.path)}</span>
            </button>
          ))}
          {recent.length > 0 && (
            <>
              <div className="label" style={{ marginTop: 10 }}>
                Recent folders
              </div>
              {[...new Set(recent.map((r) => dirname(r.path)))].slice(0, 6).map((d) => (
                <button key={d} type="button" className="mc-filedlg__recent" data-tip={d} onClick={() => go(d)}>
                  <Folder size={12} strokeWidth={1.75} className="faint" aria-hidden />
                  <span className="ellipsis">{basename(d) || d}</span>
                </button>
              ))}
            </>
          )}
        </div>
        <div
          className="mc-filedlg__list"
          role="listbox"
          aria-label="Files"
          aria-multiselectable={req.multi}
          tabIndex={0}
          ref={listRef}
          onKeyDown={onKey}
        >
          {loading && (
            <div className="mc-filedlg__msg">
              <Spinner size={12} /> listing…
            </div>
          )}
          {error && <div className="mc-filedlg__msg err-text small">{error}</div>}
          {!loading && !error && entries.length === 0 && (
            <div className="mc-filedlg__msg faint small">No folders or {kindsText} files here.</div>
          )}
          {!loading &&
            entries.map((e, i) => {
              const I = KIND_ICON[e.kind] ?? FileIcon;
              const isSel = selected.includes(e.path);
              const slot = req.multi && selected.length > 1 && isSel ? selected.indexOf(e.path) + 1 : null;
              return (
                <div
                  key={e.path}
                  data-i={i}
                  role="option"
                  aria-selected={isSel}
                  className={cx(
                    "mc-filedlg__row",
                    isSel && "is-selected",
                    i === cursor && "is-cursor",
                    e.kind === "dir" && "is-dir",
                  )}
                  onClick={(ev) => {
                    setCursor(i);
                    if (e.kind !== "dir") activate(e, ev.metaKey || ev.ctrlKey || ev.shiftKey);
                  }}
                  onDoubleClick={() =>
                    e.kind === "dir"
                      ? go(e.path)
                      : confirm(req.multi && selected.length > 1 ? selected : [e.path])
                  }
                >
                  <I size={14} strokeWidth={1.75} className="faint" aria-hidden />
                  <span className="ellipsis grow">{e.name}</span>
                  {slot && <span className="mc-tag mc-tag--accent">slot {slot}</span>}
                  <span className="num faint mc-filedlg__size">{e.kind === "dir" ? "" : fmtBytes(e.size)}</span>
                  <span className="num faint mc-filedlg__date">{fmtDate(e.mtime)}</span>
                </div>
              );
            })}
        </div>
      </div>
    </Dialog>
  );
}
