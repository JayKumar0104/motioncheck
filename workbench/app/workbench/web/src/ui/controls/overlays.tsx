/**
 * Tooltip layer, popovers, menus, context menus and dialogs. Portaled to <body>; Esc and outside clicks close them.
 */
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Check, X } from "lucide-react";
import { cx, kbdText, type Icon } from "./controls";

// ------------------------------------------------------------------------------------------------ Tooltip layer

interface TipState {
  text: string;
  kbd?: string;
  rect: DOMRect;
}

/**
 * One global tooltip: any element with data-tip="..." (and optional data-tip-kbd) shows it after a short delay on
 * hover, or at once on keyboard focus. Works for aria-disabled buttons, so disabled reasons stay discoverable.
 */
export function TooltipLayer() {
  const [tip, setTip] = useState<TipState | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const current = useRef<Element | null>(null);
  const pressed = useRef<{ x: number; y: number; el: Element | null } | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);

  useEffect(() => {
    const clear = () => {
      if (timer.current) clearTimeout(timer.current);
      timer.current = null;
      current.current = null;
      setTip(null);
    };
    const show = (el: Element) => {
      const text = el.getAttribute("data-tip");
      if (!text) return;
      setTip({ text, kbd: el.getAttribute("data-tip-kbd") ?? undefined, rect: el.getBoundingClientRect() });
    };
    const tipped = (e: PointerEvent) => (e.target as Element | null)?.closest?.("[data-tip]") ?? null;
    // a press often puts something else under a pointer that rests: that is not asked about, and its words would cover what the press has brought
    const press = (e: PointerEvent) => {
      clear();
      pressed.current = { x: e.clientX, y: e.clientY, el: tipped(e) };
    };
    const move = (e: PointerEvent) => {
      const p = pressed.current;
      if (!p || Math.hypot(e.clientX - p.x, e.clientY - p.y) < 4) return;
      pressed.current = null;
      if (tipped(e) !== p.el) over(e);
    };
    const over = (e: PointerEvent) => {
      if (pressed.current) return;
      const el = tipped(e);
      if (el === current.current) return;
      if (timer.current) clearTimeout(timer.current);
      current.current = el;
      if (!el) return setTip(null);
      const wasShowing = !!tip;
      timer.current = setTimeout(() => show(el), wasShowing ? 60 : 450);
    };
    const focus = (e: FocusEvent) => {
      const el = e.target as Element | null;
      if (!el || !el.matches?.(":focus-visible")) return;
      const t = el.closest("[data-tip]");
      if (t) {
        current.current = t;
        show(t);
      }
    };
    document.addEventListener("pointerover", over);
    document.addEventListener("pointerdown", press, true);
    document.addEventListener("pointermove", move);
    document.addEventListener("focusin", focus);
    document.addEventListener("focusout", clear);
    window.addEventListener("scroll", clear, true);
    window.addEventListener("keydown", clear, true);
    window.addEventListener("blur", clear);
    return () => {
      document.removeEventListener("pointerover", over);
      document.removeEventListener("pointerdown", press, true);
      document.removeEventListener("pointermove", move);
      document.removeEventListener("focusin", focus);
      document.removeEventListener("focusout", clear);
      window.removeEventListener("scroll", clear, true);
      window.removeEventListener("keydown", clear, true);
      window.removeEventListener("blur", clear);
    };
  }, [tip]);

  useLayoutEffect(() => {
    if (!tip || !ref.current) return setPos(null);
    const w = ref.current.offsetWidth;
    const h = ref.current.offsetHeight;
    const r = tip.rect;
    let top = r.bottom + 6;
    if (top + h > window.innerHeight - 4) top = r.top - h - 6;
    let left = r.left + r.width / 2 - w / 2;
    left = Math.max(4, Math.min(left, window.innerWidth - w - 4));
    setPos({ left, top: Math.max(4, top) });
  }, [tip]);

  if (!tip) return null;
  return createPortal(
    <div
      ref={ref}
      className="mc-tooltip"
      role="tooltip"
      style={pos ? { left: pos.left, top: pos.top } : { left: -9999, top: -9999 }}
    >
      <span className="mc-tooltip__text">{tip.text}</span>
      {tip.kbd && <kbd className="mc-kbd">{tip.kbd}</kbd>}
    </div>,
    document.body,
  );
}

// ------------------------------------------------------------------------------------------------ dismiss helper

function useDismiss(
  ref: React.RefObject<HTMLElement | null>,
  onClose: () => void,
  ignore?: React.RefObject<HTMLElement | null>,
) {
  useEffect(() => {
    const down = (e: PointerEvent) => {
      const t = e.target as Node;
      if (ref.current?.contains(t) || ignore?.current?.contains(t)) return;
      onClose();
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        e.preventDefault();
        onClose();
      }
    };
    document.addEventListener("pointerdown", down, true);
    window.addEventListener("keydown", key, true);
    return () => {
      document.removeEventListener("pointerdown", down, true);
      window.removeEventListener("keydown", key, true);
    };
  }, [ref, onClose, ignore]);
}

// ------------------------------------------------------------------------------------------------ Popover

export function Popover({
  anchor,
  onClose,
  children,
  placement = "bottom",
  align = "center",
  className,
  ariaLabel,
}: {
  anchor: React.RefObject<HTMLElement | null> | { x: number; y: number };
  onClose: () => void;
  children: ReactNode;
  placement?: "bottom" | "top";
  align?: "start" | "center" | "end";
  className?: string;
  ariaLabel?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const anchorRef = "current" in anchor ? anchor : undefined;
  useDismiss(ref, onClose, anchorRef);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    let left: number;
    let top: number;
    if ("current" in anchor) {
      const r = anchor.current?.getBoundingClientRect();
      if (!r) return;
      left = align === "start" ? r.left : align === "end" ? r.right - w : r.left + r.width / 2 - w / 2;
      top = placement === "bottom" ? r.bottom + 4 : r.top - h - 4;
      if (placement === "bottom" && top + h > window.innerHeight - 4) top = r.top - h - 4;
      if (placement === "top" && top < 4) top = r.bottom + 4;
    } else {
      left = anchor.x;
      top = anchor.y;
      if (top + h > window.innerHeight - 4) top = Math.max(4, anchor.y - h);
      if (left + w > window.innerWidth - 4) left = Math.max(4, anchor.x - w);
    }
    setPos({ left: Math.max(4, Math.min(left, window.innerWidth - w - 4)), top: Math.max(4, top) });
  }, [anchor, placement, align]);
  return createPortal(
    <div
      ref={ref}
      className={cx("mc-popover", className)}
      role="dialog"
      aria-label={ariaLabel}
      style={pos ? { left: pos.left, top: pos.top } : { left: -9999, top: -9999 }}
    >
      {children}
    </div>,
    document.body,
  );
}

// ------------------------------------------------------------------------------------------------ Menu

export type MenuItem =
  | {
      kind?: "item";
      id: string;
      label: string;
      /** a second line under the label */
      detail?: string;
      icon?: Icon;
      kbd?: string;
      checked?: boolean;
      disabledReason?: string | null;
      onSelect: () => void;
    }
  | { kind: "separator"; id: string }
  | { kind: "header"; id: string; label: string };

export function MenuList({ items, onClose, ariaLabel }: { items: MenuItem[]; onClose: () => void; ariaLabel: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const focusables = useCallback(
    () => [
      ...(ref.current?.querySelectorAll<HTMLButtonElement>('[role^="menuitem"]:not([aria-disabled="true"])') ?? []),
    ],
    [],
  );
  useEffect(() => {
    focusables()[0]?.focus();
  }, [focusables]);
  // a menu gives the keyboard back to where it came from
  useEffect(() => {
    const from = document.activeElement as HTMLElement | null;
    return () => void setTimeout(() => (document.activeElement === document.body || !document.activeElement) && from?.isConnected && from.focus({ preventScroll: true }), 0);
  }, []);
  const onKey = (e: React.KeyboardEvent) => {
    const els = focusables();
    const i = els.indexOf(document.activeElement as HTMLButtonElement);
    if (e.key === "ArrowDown") {
      e.preventDefault();
      els[(i + 1) % els.length]?.focus();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      els[(i - 1 + els.length) % els.length]?.focus();
    } else if (e.key === "Tab") {
      e.preventDefault();
      onClose();
    }
  };
  return (
    <div ref={ref} className="mc-menu" role="menu" aria-label={ariaLabel} onKeyDown={onKey}>
      {items.map((it) => {
        if (it.kind === "separator") return <div key={it.id} className="mc-menu__sep" role="separator" />;
        if (it.kind === "header")
          return (
            <div key={it.id} className="mc-menu__header label">
              {it.label}
            </div>
          );
        const I = it.icon;
        return (
          <button
            key={it.id}
            type="button"
            role={it.checked === undefined ? "menuitem" : "menuitemcheckbox"}
            aria-checked={it.checked}
            aria-disabled={it.disabledReason ? true : undefined}
            className={cx("mc-menu__item", it.disabledReason && "is-disabled")}
            data-tip={it.disabledReason ?? undefined}
            onClick={() => {
              if (it.disabledReason) return;
              onClose();
              it.onSelect();
            }}
          >
            <span className="mc-menu__icon">
              {it.checked !== undefined ? (
                it.checked ? (
                  <Check size={13} strokeWidth={2} aria-hidden />
                ) : null
              ) : I ? (
                <I size={14} strokeWidth={1.75} aria-hidden />
              ) : null}
            </span>
            <span className="mc-menu__label">
              {it.label}
              {(it.disabledReason || it.detail) && <small>{it.disabledReason || it.detail}</small>}
            </span>
            {it.kbd && <span className="mc-menu__kbd">{kbdText(it.kbd)}</span>}
          </button>
        );
      })}
    </div>
  );
}

export function Menu({
  anchor,
  items,
  onClose,
  ariaLabel,
  align = "start",
}: {
  anchor: React.RefObject<HTMLElement | null> | { x: number; y: number };
  items: MenuItem[];
  onClose: () => void;
  ariaLabel: string;
  align?: "start" | "center" | "end";
}) {
  return (
    <Popover anchor={anchor} onClose={onClose} align={align} className="mc-popover--menu" ariaLabel={ariaLabel}>
      <MenuList items={items} onClose={onClose} ariaLabel={ariaLabel} />
    </Popover>
  );
}

// ------------------------------------------------------------------------------------------------ Dialog

/** Where a dialog begins: the control that it names, else its first field, else a button of its content or its foot. Never Close: Enter would shut what was
 * just opened (Phase 19: a typed folder and Enter closed the file dialog). */
export function firstFocus(root: Pick<ParentNode, "querySelector">): HTMLElement | null {
  for (const q of [
    ".mc-dialog__body :is(input, select, textarea):not([disabled], [type=hidden])",
    '.mc-dialog__body button:not([disabled], [aria-disabled="true"])',
    '.mc-dialog__foot .mc-btn--primary:not([aria-disabled="true"])',
    '.mc-dialog__foot button:not([aria-disabled="true"])',
    ".mc-dialog__head button",
  ]) {
    const e = root.querySelector<HTMLElement>(q);
    if (e) return e;
  }
  return null;
}

export function Dialog({
  title,
  onClose,
  children,
  footer,
  width = 640,
  className,
  initialFocus,
}: {
  title: ReactNode;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  width?: number;
  className?: string;
  initialFocus?: React.RefObject<HTMLElement | null>;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    const t = setTimeout(() => {
      if (!ref.current?.contains(document.activeElement)) (initialFocus?.current ?? firstFocus(ref.current!))?.focus();
    }, 0);
    return () => {
      clearTimeout(t);
      prev?.focus?.();
    };
  }, []); // once: a new onClose of the parent does not move the focus
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      // only the topmost dialog handles keys
      const all = document.querySelectorAll(".mc-dialog");
      if (ref.current && all[all.length - 1] !== ref.current) return;
      if (e.key === "Escape" && document.querySelector(".mc-popover")) return; // an open menu closes first
      if (e.key === "Escape") {
        e.stopPropagation();
        e.preventDefault();
        onClose();
      } else if (e.key === "Tab" && ref.current) {
        const els = [
          ...ref.current.querySelectorAll<HTMLElement>(
            'button:not([aria-disabled="true"]), input, select, textarea, [tabindex]:not([tabindex="-1"])',
          ),
        ].filter((x) => x.offsetParent !== null);
        if (!els.length) return;
        const i = els.indexOf(document.activeElement as HTMLElement);
        if (e.shiftKey && (i <= 0 || i === -1)) {
          e.preventDefault();
          els[els.length - 1].focus();
        } else if (!e.shiftKey && i === els.length - 1) {
          e.preventDefault();
          els[0].focus();
        }
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [onClose]);
  return createPortal(
    <div className="mc-dialog-backdrop" onPointerDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} className={cx("mc-dialog", className)} role="dialog" aria-modal="true" aria-labelledby={titleId} style={{ width }}>
        <div className="mc-dialog__head">
          <div className="mc-dialog__title" id={titleId}>{title}</div>
          <button
            type="button"
            className="mc-ibtn mc-ibtn--sm"
            aria-label="Close"
            data-tip="Close"
            data-tip-kbd="Esc"
            onClick={onClose}
          >
            <X size={14} strokeWidth={1.75} aria-hidden />
          </button>
        </div>
        <div className="mc-dialog__body">{children}</div>
        {footer && <div className="mc-dialog__foot">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

// ------------------------------------------------------------------------------------------------ ResizeHandle

/** 1px border with a wider hit area; drag reports the delta in px along its axis. Double-click resets. */
export function ResizeHandle({
  orientation,
  onDrag,
  onReset,
  label,
}: {
  orientation: "vertical" | "horizontal";
  onDrag: (deltaPx: number, phase: "start" | "move" | "end") => void;
  onReset?: () => void;
  label: string;
}) {
  const [dragging, setDragging] = useState(false);
  const onPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const start = orientation === "vertical" ? e.clientX : e.clientY;
    const el = e.currentTarget;
    el.setPointerCapture(e.pointerId);
    setDragging(true);
    onDrag(0, "start");
    const move = (ev: PointerEvent) => onDrag((orientation === "vertical" ? ev.clientX : ev.clientY) - start, "move");
    const up = (ev: PointerEvent) => {
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", up);
      setDragging(false);
      onDrag((orientation === "vertical" ? ev.clientX : ev.clientY) - start, "end");
    };
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
  };
  return (
    <div
      className={cx("mc-resize", `mc-resize--${orientation}`, dragging && "is-dragging")}
      role="separator"
      aria-orientation={orientation}
      aria-label={label}
      onPointerDown={onPointerDown}
      onDoubleClick={onReset}
    />
  );
}

// ------------------------------------------------------------------------------------------------ Disclosure

export function Disclosure({
  title,
  children,
  defaultOpen = false,
  count,
}: {
  title: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
  count?: number;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className={cx("mc-disclosure", open && "is-open")}>
      <button type="button" className="mc-disclosure__head" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="mc-disclosure__chev" aria-hidden>
          ▸
        </span>
        <span className="label">{title}</span>
        {count !== undefined && <span className="mc-count">{count}</span>}
      </button>
      {open && <div className="mc-disclosure__body">{children}</div>}
    </div>
  );
}

export function CloseX({ onClick, label }: { onClick: () => void; label: string }) {
  return (
    <button type="button" className="mc-ibtn mc-ibtn--xs" aria-label={label} data-tip={label} onClick={onClick}>
      <X size={12} strokeWidth={1.75} aria-hidden />
    </button>
  );
}
