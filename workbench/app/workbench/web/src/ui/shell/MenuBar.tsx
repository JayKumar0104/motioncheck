/** The menu bar: File, Edit, View, Check, Tools, Help, as in a desktop program. One Tab stop; arrow keys move between menus and entries, a
 * letter goes to the next entry that begins with it, Escape closes and gives the focus back. An entry that cannot run says why. */
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronRight } from "lucide-react";
import { openExample, openPaths, useStore } from "../../store";
import { useAuthoring } from "../../authoring/store";
import { useStacks } from "../../stacks/store";
import { basename, dirname } from "../../format";
import { homePath } from "../../workflow/product";
import { placeOf } from "../../store/recent";
import { cx, kbdText } from "../controls/controls";
import { command, runCommand } from "./actions";

export type Entry =
  | { kind: "item"; id: string; label: string; kbd?: string; reason?: string | null; on?: boolean; detail?: string; run: () => void }
  | { kind: "sub"; id: string; label: string; items: Entry[] }
  | { kind: "sep"; id: string };

const cmd = (id: string, label?: string): Entry => {
  const c = command(id), s = useStore.getState();
  return { kind: "item", id, label: label ?? c.label, kbd: c.kbd, reason: c.unavailable(s), on: c.on?.(s), run: () => void runCommand(id) };
};
const sep = (id: string): Entry => ({ kind: "sep", id });
const sub = (id: string, label: string, items: Entry[]): Entry => ({ kind: "sub", id, label, items });

export const MENUS: { id: string; label: string; entries: () => Entry[] }[] = [
  {
    id: "file", label: "File",
    entries: () => {
      const s = useStore.getState();
      const recent = s.recent.filter((r) => r.exists !== false).slice(0, 10);
      return [
        cmd("new-project"), cmd("open"), cmd("open-result"),
        sub("recent", "Open recent", recent.length
          ? recent.map((r): Entry => ({ kind: "item", id: r.path, label: r.label ?? basename(r.path), detail: placeOf(r) ?? homePath(r.label ? r.path : dirname(r.path)), run: () => void openPaths([r.path]) }))
          : [{ kind: "item", id: "none", label: "Nothing opened yet", reason: "Files that you open are listed here", run: () => undefined }]),
        sub("samples", "Open a sample", (s.examples ?? []).map((ex): Entry => ({ kind: "item", id: ex.id, label: ex.title.split(":")[0], run: () => openExample(ex) }))),
        sep("f1"), cmd("save"), cmd("export-report"), cmd("screenshot"), sep("f2"), cmd("close-all"),
      ];
    },
  },
  {
    id: "edit", label: "Edit",
    entries: () => {
      const s = useStore.getState(), a = useAuthoring.getState();
      const u = a.past.length ? "change in the check" : s.viewUndo.at(-1)?.what, r = a.future.length ? "change in the check" : s.viewRedo.at(-1)?.what;
      return [cmd("undo", u ? `Undo ${u}` : undefined), cmd("redo", r ? `Redo ${r}` : undefined), sep("e1"), cmd("search"), cmd("palette"), cmd("group-new"), cmd("escape")];
    },
  },
  {
    id: "view", label: "View",
    entries: () => [
      cmd("fit"), cmd("fit-all"), sub("orient", "Orient", ["iso", "front", "back", "left", "right", "top", "bottom"].map((v) => cmd("view-" + v))), sep("v1"),
      cmd("hide"), cmd("isolate"), cmd("show-all"), cmd("transparency"), cmd("ghost-toggle"), sep("v2"),
      cmd("section"), cmd("section-flip"), cmd("measure"), sub("select", "Select", [cmd("select-parts", "Parts"), cmd("select-faces", "Faces")]), sep("v3"),
      sub("show", "Show", [cmd("projection"), cmd("edges"), cmd("axes")]), cmd("reset-view"), sep("v4"),
      sub("panels", "Panels", [cmd("toggle-left"), cmd("toggle-right"), cmd("toggle-dock"), sep("p1"), cmd("tab-findings"), cmd("tab-motion"), cmd("tab-compare"), cmd("tab-jobs"), cmd("tab-log")]),
    ],
  },
  {
    id: "check", label: "Check",
    entries: () => [
      cmd("run-check"), cmd("run-options"), cmd("cancel-check"), sep("c1"),
      sub("add", "Add a check", ["clearance", "move", "swing", "slide", "lift_off", "tool_approach", "interference", "pcb_mounting"].map((f) => cmd("add-" + f))), sep("c2"),
      cmd("revise"), cmd("compare"), sep("c3"), cmd("finding-prev"), cmd("finding-next"),
      sub("movement", "Movement", ["jump-ff", "jump-worst", "play", "step-back", "step-fwd", "to-start", "to-end", "mark-prev", "mark-next", "measure-pose"].map((i) => cmd(i))),
    ],
  },
  {
    id: "tools", label: "Tools",
    entries: () => [
      cmd("tool-autoscan"), cmd("tool-suggest"), sep("t1"), cmd("tool-ecad"), cmd("tool-print"), cmd("tool-fasteners"), cmd("workspace-toggle"), sep("t2"),
      cmd("probe"), sep("t3"), cmd("tab-jobs"), cmd("tab-log"),
    ],
  },
  { id: "help", label: "Help", entries: () => [cmd("shortcuts"), cmd("plot-help"), sep("h1"), cmd("about")] },
];

function List({ entries, label, at, close, left, sub: isSub }: { entries: Entry[]; label: string; at: DOMRect; close: (all: boolean) => void; left?: () => void; sub?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState<{ id: string; rect: DOMRect } | null>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const els = () => [...(ref.current?.querySelectorAll<HTMLButtonElement>(":scope > button") ?? [])];
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const w = el.offsetWidth, h = el.offsetHeight;
    let x = isSub ? at.right - 3 : at.left, y = isSub ? at.top - 5 : at.bottom + 2;
    if (x + w > window.innerWidth - 4) x = isSub ? at.left - w + 3 : window.innerWidth - w - 4;
    if (y + h > window.innerHeight - 4) y = Math.max(4, window.innerHeight - h - 4);
    setPos({ left: Math.max(4, x), top: y });
  }, [at.left, at.top, at.right, at.bottom, isSub]);
  // once, when it opens: the page behind it goes on changing, and a menu that is drawn again keeps the entry that has the focus
  useLayoutEffect(() => els()[0]?.focus(), []); // eslint-disable-line react-hooks/exhaustive-deps
  const enter = (e: Entry, el: HTMLElement) => {
    if (e.kind === "sub") setOpen({ id: e.id, rect: el.getBoundingClientRect() });
    else if (e.kind === "item" && !e.reason) {
      close(true);
      e.run();
    }
  };
  const onKey = (e: React.KeyboardEvent) => {
    const all = els(), i = all.indexOf(document.activeElement as HTMLButtonElement);
    const go = (n: number) => all[(n + all.length) % all.length]?.focus();
    const cur = entries.filter((x) => x.kind !== "sep")[i];
    if (e.key === "ArrowDown") go(i + 1);
    else if (e.key === "ArrowUp") go(i - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(-1);
    else if (e.key === "ArrowRight" && cur?.kind === "sub") enter(cur, all[i]);
    else if (e.key === "ArrowLeft" && isSub) left?.();
    else if (e.key === "Escape") close(false);
    else if (e.key === "Tab") close(true);
    else if (e.key.length === 1 && /\S/.test(e.key) && !e.metaKey && !e.ctrlKey) {
      const hit = [...all.slice(i + 1), ...all.slice(0, i + 1)].find((b) => b.textContent?.trim().toLowerCase().startsWith(e.key.toLowerCase()));
      hit?.focus();
    } else return; // left and right between the menus are the bar's
    e.preventDefault();
    e.stopPropagation();
  };
  const shown = open && entries.find((x) => x.kind === "sub" && x.id === open.id);
  return createPortal(
    <>
      <div ref={ref} className="mc-popover mc-menu mc-menu--bar" role="menu" aria-label={label} style={pos ?? { left: -9999, top: -9999 }} onKeyDown={onKey} data-menu>
        {entries.map((e) =>
          e.kind === "sep" ? (
            <div key={e.id} className="mc-menu__sep" role="separator" />
          ) : (
            <button
              key={e.id}
              type="button"
              role={e.kind === "item" && e.on !== undefined ? "menuitemcheckbox" : "menuitem"}
              aria-checked={e.kind === "item" ? e.on : undefined}
              aria-haspopup={e.kind === "sub" ? "menu" : undefined}
              aria-expanded={e.kind === "sub" ? open?.id === e.id : undefined}
              aria-disabled={e.kind === "item" && e.reason ? true : undefined}
              data-tip={e.kind === "item" && e.reason ? e.reason : undefined} /* the line under the label is cut off when the reason is long */
              tabIndex={-1}
              className={cx("mc-menu__item", e.kind === "item" && e.reason && "is-disabled", open?.id === e.id && "is-open")}
              onPointerEnter={(ev) => {
                ev.currentTarget.focus();
                if (e.kind === "sub") setOpen({ id: e.id, rect: ev.currentTarget.getBoundingClientRect() });
                else setOpen(null);
              }}
              onClick={(ev) => enter(e, ev.currentTarget)}
            >
              <span className="mc-menu__icon">{e.kind === "item" && e.on ? <Check size={14} strokeWidth={2} aria-hidden /> : null}</span>
              <span className="mc-menu__label">
                {e.label}
                {e.kind === "item" && (e.reason || e.detail) && <small>{e.reason ?? e.detail}</small>}
              </span>
              {e.kind === "item" && e.kbd && <span className="mc-menu__kbd">{kbdText(e.kbd)}</span>}
              {e.kind === "sub" && <ChevronRight size={14} strokeWidth={1.75} aria-hidden />}
            </button>
          ),
        )}
      </div>
      {shown?.kind === "sub" && (
        <List
          key={shown.id}
          sub
          entries={shown.items}
          label={shown.label}
          at={open!.rect}
          close={close}
          left={() => {
            const b = els()[entries.filter((x) => x.kind !== "sep").findIndex((x) => x.id === shown.id)];
            setOpen(null);
            b?.focus();
          }}
        />
      )}
    </>,
    document.body,
  );
}

export function MenuBar() {
  const [open, setOpen] = useState<number | null>(null);
  const [stop, setStop] = useState(0);
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  // what the entries say follows the state while the menu is open
  useStore((s) => (open === null ? 0 : s));
  useStacks((s) => s.dirty);
  useEffect(() => {
    if (open === null) return;
    const down = (e: PointerEvent) => {
      const t = e.target as Element;
      if (!t.closest?.("[data-menu], .mc-menubar")) setOpen(null);
    };
    document.addEventListener("pointerdown", down, true);
    window.addEventListener("blur", close);
    function close() {
      setOpen(null);
    }
    return () => {
      document.removeEventListener("pointerdown", down, true);
      window.removeEventListener("blur", close);
    };
  }, [open]);
  const move = (n: number) => {
    const i = (n + MENUS.length) % MENUS.length;
    setStop(i);
    if (open !== null) setOpen(i);
    else refs.current[i]?.focus();
  };
  const menu = open === null ? null : MENUS[open];
  return (
    <div
      className="mc-menubar"
      role="menubar"
      aria-label="Menus"
      onKeyDown={(e) => {
        if (e.metaKey || e.ctrlKey || e.altKey) return; // Cmd-Enter runs the checks, also from here
        if (e.key === "ArrowRight") move((open ?? stop) + 1);
        else if (e.key === "ArrowLeft") move((open ?? stop) - 1);
        else if ((e.key === "ArrowDown" || e.key === "Enter" || e.key === " ") && open === null) setOpen(stop);
        else return;
        e.preventDefault();
        e.stopPropagation();
      }}
    >
      {MENUS.map((m, i) => (
        <button
          key={m.id}
          ref={(el) => void (refs.current[i] = el)}
          type="button"
          role="menuitem"
          aria-haspopup="menu"
          aria-expanded={open === i}
          tabIndex={i === stop ? 0 : -1}
          className={cx("mc-menubar__btn", open === i && "is-open")}
          onFocus={() => setStop(i)}
          onPointerDown={(e) => {
            if (e.button !== 0) return;
            e.preventDefault();
            setStop(i);
            setOpen(open === i ? null : i);
          }}
          onPointerEnter={() => open !== null && open !== i && (setStop(i), setOpen(i))}
        >
          {m.label}
        </button>
      ))}
      {menu && refs.current[open!] && (
        <List
          key={menu.id}
          entries={menu.entries()}
          label={menu.label}
          at={refs.current[open!]!.getBoundingClientRect()}
          close={(all) => {
            const b = refs.current[open!];
            setOpen(null);
            if (!all || document.activeElement === document.body || document.activeElement?.closest("[data-menu]")) b?.focus({ preventScroll: true });
          }}
        />
      )}
    </div>
  );
}
