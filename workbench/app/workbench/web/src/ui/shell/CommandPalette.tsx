/** Command palette (Mod+K): commands, findings of the active result, and solids, with a fuzzy filter. */
import { useMemo, useRef, useState, useEffect } from "react";
import { createPortal } from "react-dom";
import { Box, ListChecks, TerminalSquare } from "lucide-react";
import { activeDoc, fitKeys, selectFinding, selectSolids, setPaletteOpen, setRightTab, useStore } from "../../store";
import { fuzzyFilter } from "../lib/fuzzy";
import { COMMANDS } from "./actions";
import { cx, kbdText, VerdictBadge } from "../controls/controls";
import { useRecorded } from "../lib/recorded";
import { findingLabel, marginText, oneVerdict } from "../../store/logic";
import { kindText } from "../../workflow/story";

interface Item {
  id: string;
  section: "Commands" | "Findings" | "Parts";
  label: string;
  detail?: string;
  kbd?: string;
  verdict?: string;
  reason?: string | null;
  text: string;
  run: () => void;
}

export function CommandPalette() {
  const open = useStore((s) => s.paletteOpen);
  if (!open) return null;
  return <PaletteBody />;
}

function PaletteBody() {
  const [q, setQ] = useState("");
  const [idx, setIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const state = useStore.getState();
  const doc = useStore(activeDoc);
  const status = useStore(s => doc ? s.stale[doc.source.path]?.assessment?.status : undefined);
  const model = state.model;
  const recorded = useRecorded();

  const items = useMemo<Item[]>(() => {
    const out: Item[] = [];
    for (const c of COMMANDS) {
      if (c.id === "palette") continue;
      const reason = c.unavailable(state);
      out.push({
        id: "c:" + c.id,
        section: "Commands",
        label: c.label,
        detail: c.group,
        kbd: c.kbd,
        reason,
        text: `${c.label} ${c.group}`,
        run: c.run,
      });
    }
    for (const f of oneVerdict(doc?.findings ?? [])) {
      out.push({
        id: "f:" + f.id,
        section: "Findings",
        label: findingLabel(f),
        detail: `${status?.replaceAll("_", " ") ?? "pending"} · ${kindText(f.kind)}${marginText(f) ? ` · ${marginText(f)}` : ""}`,
        verdict: f.verdict,
        text: `${f.id} ${f.kind} ${f.headline} ${f.verdict}`,
        run: () => {
          setRightTab("findings");
          selectFinding(f.id);
        },
      });
    }
    for (const s of model?.info.solids ?? []) {
      out.push({
        id: "s:" + s.key,
        section: "Parts",
        label: s.label || s.key,
        detail: s.key,
        text: `${s.label} ${s.key} ${s.selector}`,
        run: () => {
          selectSolids([s.key]);
          setRightTab("inspector");
          fitKeys([s.key]);
        },
      });
    }
    return out;
    // Refresh result labels when ownership changes while the palette is open.
  }, [doc, status]);

  const filtered = useMemo(() => {
    const f = fuzzyFilter(items, q, (x) => x.text, 120);
    // keep sections grouped, in order of their best match
    const order: Item["section"][] = [];
    for (const it of f) if (!order.includes(it.section)) order.push(it.section);
    return order.flatMap((sec) => f.filter((x) => x.section === sec));
  }, [items, q]);

  useEffect(() => setIdx(0), [q]);
  useEffect(() => {
    listRef.current?.querySelector(`[data-idx="${idx}"]`)?.scrollIntoView({ block: "nearest" });
  }, [idx]);
  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  const close = () => setPaletteOpen(false);
  const runItem = (it: Item | undefined) => {
    if (!it || it.reason) return;
    close();
    it.run();
  };

  return createPortal(
    <div
      className="mc-dialog-backdrop mc-dialog-backdrop--top"
      onPointerDown={(e) => e.target === e.currentTarget && close()}
    >
      <div className="mc-palette" role="dialog" aria-modal="true" aria-label="Find a command, a finding or a part">
        <input
          ref={inputRef}
          className="mc-palette__input"
          placeholder="Find a command, a finding or a part"
          value={q}
          role="combobox"
          aria-expanded="true"
          aria-controls="mc-palette-list"
          aria-activedescendant={filtered[idx] ? `pal-${idx}` : undefined}
          spellCheck={false}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") {
              e.preventDefault();
              setIdx((i) => Math.min(filtered.length - 1, i + 1));
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              setIdx((i) => Math.max(0, i - 1));
            } else if (e.key === "Enter") {
              e.preventDefault();
              runItem(filtered[idx]);
            } else if (e.key === "Escape") {
              e.preventDefault();
              e.stopPropagation();
              close();
            }
          }}
        />
        <div className="mc-palette__list" id="mc-palette-list" role="listbox" ref={listRef}>
          {filtered.length === 0 && <div className="mc-palette__empty faint">No matches</div>}
          {filtered.map((it, i) => {
            const head = i === 0 || filtered[i - 1].section !== it.section;
            const I = it.section === "Commands" ? TerminalSquare : it.section === "Findings" ? ListChecks : Box;
            return (
              <div key={it.id}>
                {head && <div className="mc-palette__section label">{it.section}</div>}
                <div
                  id={`pal-${i}`}
                  data-idx={i}
                  role="option"
                  aria-selected={i === idx}
                  aria-disabled={it.reason ? true : undefined}
                  className={cx("mc-palette__item", i === idx && "is-active", it.reason && "is-disabled")}
                  onMouseMove={() => setIdx(i)}
                  onClick={() => runItem(it)}
                  data-tip={it.reason ?? undefined}
                >
                  <I size={14} strokeWidth={1.75} className="faint" aria-hidden />
                  {it.verdict && <VerdictBadge verdict={it.verdict} size="xs" short recorded={recorded} />}
                  <span className="mc-palette__label ellipsis">{it.label}</span>
                  {it.detail && <span className="mc-palette__detail ellipsis">{it.reason ?? it.detail}</span>}
                  {it.kbd && <kbd className="mc-kbd">{kbdText(it.kbd)}</kbd>}
                </div>
              </div>
            );
          })}
        </div>
        <div className="mc-palette__foot faint small">
          <span>
            <kbd className="mc-kbd">↑</kbd> <kbd className="mc-kbd">↓</kbd> move
          </span>
          <span>
            <kbd className="mc-kbd">Enter</kbd> run
          </span>
          <span>
            <kbd className="mc-kbd">Esc</kbd> close
          </span>
        </div>
      </div>
    </div>,
    document.body,
  );
}
