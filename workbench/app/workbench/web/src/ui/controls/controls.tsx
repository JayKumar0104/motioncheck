/**
 * Compact controls (DESIGN principles 3, 6, 7). Every disabled control carries the reason in its tooltip; icon-only
 * buttons carry a label and the keyboard shortcut. Tooltips use data-tip / data-tip-kbd (see Tooltip.tsx).
 */
import { useEffect, useRef, useState, type ComponentType, type KeyboardEvent, type ReactNode } from "react";
import { Check, CircleDashed, CircleQuestionMark, History, OctagonExclamationPoint, Search, X } from "lucide-react";
import { fmtVerdict, verdictKey } from "../../format";

export type Icon = ComponentType<{ size?: number; strokeWidth?: number; className?: string; "aria-hidden"?: boolean }>;

function cx(...xs: (string | false | null | undefined)[]): string {
  return xs.filter(Boolean).join(" ");
}
export { cx };

// ------------------------------------------------------------------------------------------------ Kbd

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="mc-kbd">{children}</kbd>;
}

const IS_MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
/** "Mod+K" → "⌘K" on macOS, "Ctrl+K" elsewhere. */
export function kbdText(k: string): string {
  if (IS_MAC)
    return k
      .replace(/Mod\+/g, "⌘")
      .replace(/Shift\+/g, "⇧")
      .replace(/Alt\+/g, "⌥");
  return k.replace(/Mod\+/g, "Ctrl+");
}

// ------------------------------------------------------------------------------------------------ Button

export interface ButtonProps {
  children?: ReactNode;
  icon?: Icon;
  variant?: "default" | "primary" | "ghost" | "subtle";
  size?: "sm" | "md";
  onClick?: (e: React.MouseEvent<HTMLButtonElement>) => void;
  /** When set, the button is disabled and this explains why (tooltip). */
  disabledReason?: string | null | false;
  tip?: string;
  kbd?: string;
  active?: boolean;
  className?: string;
  type?: "button" | "submit";
  ariaLabel?: string;
  busy?: boolean;
}

export function Button({
  children,
  icon: I,
  variant = "default",
  size = "md",
  onClick,
  disabledReason,
  tip,
  kbd,
  active,
  className,
  type = "button",
  ariaLabel,
  busy,
}: ButtonProps) {
  const disabled = !!disabledReason;
  return (
    <button
      type={type}
      className={cx(
        "mc-btn",
        `mc-btn--${variant}`,
        `mc-btn--${size}`,
        active && "is-active",
        disabled && "is-disabled",
        className,
      )}
      aria-disabled={disabled || undefined}
      aria-label={ariaLabel}
      aria-pressed={active === undefined ? undefined : active}
      data-tip={disabled ? disabledReason || undefined : tip}
      data-tip-kbd={kbd ? kbdText(kbd) : undefined}
      onClick={(e) => {
        if (disabled || busy) {
          e.preventDefault();
          return;
        }
        onClick?.(e);
      }}
    >
      {busy ? <Spinner size={12} /> : I ? <I size={14} strokeWidth={1.75} aria-hidden /> : null}
      {children !== undefined && <span className="mc-btn__text">{children}</span>}
    </button>
  );
}

// ------------------------------------------------------------------------------------------------ IconButton

export interface IconButtonProps {
  icon: Icon;
  label: string;
  kbd?: string;
  onClick?: (e: React.MouseEvent<HTMLButtonElement>) => void;
  active?: boolean;
  disabledReason?: string | null | false;
  size?: "sm" | "md";
  className?: string;
  tip?: string;
  tone?: "default" | "warn";
}

export function IconButton({
  icon: I,
  label,
  kbd,
  onClick,
  active,
  disabledReason,
  size = "md",
  className,
  tip,
  tone,
}: IconButtonProps) {
  const disabled = !!disabledReason;
  return (
    <button
      type="button"
      className={cx(
        "mc-ibtn",
        `mc-ibtn--${size}`,
        active && "is-active",
        disabled && "is-disabled",
        tone === "warn" && "is-warn",
        className,
      )}
      aria-label={label}
      aria-pressed={active === undefined ? undefined : active}
      aria-disabled={disabled || undefined}
      data-tip={disabled ? `${label}: ${disabledReason}` : (tip ?? label)}
      data-tip-kbd={kbd ? kbdText(kbd) : undefined}
      onClick={(e) => {
        if (disabled) return;
        onClick?.(e);
      }}
    >
      <I size={size === "sm" ? 14 : 16} strokeWidth={1.75} aria-hidden />
    </button>
  );
}

// ------------------------------------------------------------------------------------------------ SegmentedControl

export interface Segment<T extends string> {
  value: T;
  label: ReactNode;
  tip?: string;
  disabledReason?: string | null;
  ariaLabel?: string;
}

export function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
  ariaLabel,
  size = "md",
}: {
  options: Segment<T>[];
  value: T;
  onChange: (v: T) => void;
  ariaLabel: string;
  size?: "sm" | "md";
}) {
  return (
    <div className={cx("mc-seg", `mc-seg--${size}`)} role="radiogroup" aria-label={ariaLabel}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={o.value === value}
          aria-label={o.ariaLabel}
          aria-disabled={o.disabledReason ? true : undefined}
          className={cx("mc-seg__opt", o.value === value && "is-on", o.disabledReason && "is-disabled")}
          data-tip={o.disabledReason ?? o.tip}
          onClick={() => !o.disabledReason && onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ Tabs

export interface TabDef<T extends string> {
  id: T;
  label: string;
  badge?: ReactNode;
  tip?: string;
}

export function Tabs<T extends string>({
  tabs,
  active,
  onChange,
  ariaLabel,
  right,
  idPrefix,
}: {
  tabs: TabDef<T>[];
  active: T;
  onChange: (id: T) => void;
  ariaLabel: string;
  right?: ReactNode;
  idPrefix: string;
}) {
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    e.stopPropagation();
    const i = tabs.findIndex((t) => t.id === active);
    const n = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
    onChange(n.id);
    document.getElementById(`${idPrefix}-tab-${n.id}`)?.focus();
  };
  return (
    <div className="mc-tabs">
      <div className="mc-tabs__list" role="tablist" aria-label={ariaLabel} onKeyDown={onKey}>
        {tabs.map((t) => (
          <button
            key={t.id}
            id={`${idPrefix}-tab-${t.id}`}
            type="button"
            role="tab"
            aria-selected={t.id === active}
            aria-controls={`${idPrefix}-panel`}
            tabIndex={t.id === active ? 0 : -1}
            className={cx("mc-tab", t.id === active && "is-on")}
            data-tip={t.tip}
            onClick={() => onChange(t.id)}
          >
            {t.label}
            {t.badge !== undefined && t.badge !== null && t.badge !== false && (
              <span className="mc-tab__badge">{t.badge}</span>
            )}
          </button>
        ))}
      </div>
      {right && <div className="mc-tabs__right">{right}</div>}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ inputs

export function SearchInput({
  value,
  onChange,
  placeholder,
  kbd,
  inputRef,
  onKeyDown,
  ariaLabel,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  kbd?: string;
  inputRef?: React.Ref<HTMLInputElement>;
  onKeyDown?: (e: KeyboardEvent<HTMLInputElement>) => void;
  ariaLabel: string;
}) {
  return (
    <div className="mc-search">
      <Search size={13} strokeWidth={1.75} className="mc-search__icon" aria-hidden />
      <input
        ref={inputRef}
        className="mc-search__input"
        value={value}
        placeholder={placeholder}
        aria-label={ariaLabel}
        spellCheck={false}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            if (value) {
              e.stopPropagation();
              onChange("");
            } else (e.target as HTMLInputElement).blur();
          }
          onKeyDown?.(e);
        }}
      />
      {value ? (
        <button type="button" className="mc-search__clear" aria-label="Clear search" onClick={() => onChange("")}>
          <X size={12} strokeWidth={1.75} aria-hidden />
        </button>
      ) : kbd ? (
        <Kbd>{kbd}</Kbd>
      ) : null}
    </div>
  );
}

export function TextInput({
  value,
  onChange,
  onCommit,
  placeholder,
  ariaLabel,
  mono,
  className,
}: {
  value: string;
  onChange: (v: string) => void;
  onCommit?: () => void;
  placeholder?: string;
  ariaLabel: string;
  mono?: boolean;
  className?: string;
}) {
  return (
    <input
      className={cx("mc-input", mono && "mono", className)}
      value={value}
      placeholder={placeholder}
      aria-label={ariaLabel}
      spellCheck={false}
      onChange={(e) => onChange(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter") onCommit?.();
      }}
    />
  );
}

/** Numeric field that commits on Enter or blur; shows the canonical value when not focused. */
export function NumberInput({
  value,
  format,
  onCommit,
  ariaLabel,
  suffix,
  width = 96,
  tip,
}: {
  value: number;
  format: (v: number) => string;
  onCommit: (v: number) => void;
  ariaLabel: string;
  suffix?: string;
  width?: number;
  tip?: string;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const shown = draft ?? format(value);
  const commit = () => {
    if (draft === null) return;
    const v = Number(draft.replace("−", "-").replace(/[^\d.eE+-]/g, ""));
    if (draft.trim() !== "" && Number.isFinite(v)) onCommit(v);
    setDraft(null);
  };
  return (
    <span className="mc-num" style={{ width }} data-tip={tip}>
      <input
        className="mc-num__input mono"
        value={shown}
        aria-label={ariaLabel}
        inputMode="decimal"
        spellCheck={false}
        onFocus={(e) => {
          setDraft(format(value));
          requestAnimationFrame(() => e.target.select());
        }}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            commit();
            (e.target as HTMLInputElement).blur();
          } else if (e.key === "Escape") {
            e.stopPropagation();
            setDraft(null);
            (e.target as HTMLInputElement).blur();
          }
        }}
      />
      {suffix && <span className="mc-num__suffix">{suffix}</span>}
    </span>
  );
}

export function Toggle({
  checked,
  onChange,
  label,
  tip,
  disabledReason,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: ReactNode;
  tip?: string;
  disabledReason?: string | null;
}) {
  return (
    <label className={cx("mc-toggle", disabledReason && "is-disabled")} data-tip={disabledReason ?? tip}>
      <input
        type="checkbox"
        role="switch"
        checked={checked}
        aria-disabled={disabledReason ? true : undefined}
        onChange={(e) => !disabledReason && onChange(e.target.checked)}
      />
      <span className="mc-toggle__track" aria-hidden>
        <span className="mc-toggle__thumb" />
      </span>
      <span className="mc-toggle__label">{label}</span>
    </label>
  );
}

export function Slider({
  value,
  min,
  max,
  step,
  onChange,
  ariaLabel,
  className,
}: {
  value: number;
  min: number;
  max: number;
  step?: number;
  onChange: (v: number) => void;
  ariaLabel: string;
  className?: string;
}) {
  const pct = max > min ? ((value - min) / (max - min)) * 100 : 0;
  return (
    <input
      type="range"
      className={cx("mc-range", className)}
      min={min}
      max={max}
      step={step ?? "any"}
      value={value}
      aria-label={ariaLabel}
      style={{ ["--pct" as string]: `${pct}%` }}
      onChange={(e) => onChange(Number(e.target.value))}
    />
  );
}

// ------------------------------------------------------------------------------------------------ VerdictBadge

const GLYPH = {
  PASS: Check,
  FAIL: X,
  INCONCLUSIVE: CircleQuestionMark,
  ERROR: OctagonExclamationPoint,
  NOT_RUN: CircleDashed,
} as const;

/**
 * A checker verdict: text + colour + glyph, so it is never colour-only. ERROR is violet. Unknown strings are shown
 * verbatim in the neutral style (never recoloured as a verdict). `recorded` (Phase 17, P8): not confirmed as the current
 * verdict; the word stays, the verdict's colour and glyph do not, and "as recorded" is part of the text at every size
 * ("stated": the words already stand beside the badge, in its table head or its status).
 */
export function VerdictBadge({
  verdict,
  prefix,
  size = "sm",
  tip,
  short,
  conditional,
  recorded,
}: {
  verdict: string | null | undefined;
  prefix?: string;
  size?: "xs" | "sm" | "md";
  tip?: string;
  short?: boolean;
  /** The checker's verdict depends on an unmet prerequisite (P11-E2): suffix, dashed outline; never recoloured. */
  conditional?: boolean;
  recorded?: boolean | "stated";
}) {
  const k = verdictKey(verdict);
  const G = recorded ? History : GLYPH[k];
  let text = fmtVerdict(verdict);
  if (short && k === "INCONCLUSIVE") text = "INCONCL.";
  const suffix = conditional ? (short ? " (cond.)" : " (conditional)") : "";
  const condTip = conditional
    ? "Conditional: this verdict depends on a prerequisite that is not met (still the checker's verdict)"
    : "";
  return (
    <span
      className={cx(
        "mc-verdict",
        `mc-verdict--${recorded ? "recorded" : k.toLowerCase()}`,
        `mc-verdict--${size}`,
        conditional && "is-conditional",
      )}
      data-tip={
        [recorded ? "As recorded: not confirmed as the current verdict" : "", tip, condTip].filter(Boolean).join("\n") ||
        undefined
      }
      aria-label={`${prefix ? prefix + " " : ""}${fmtVerdict(verdict)}${conditional ? " (conditional)" : ""}${recorded ? ", as recorded" : ""}`}
    >
      <G size={size === "md" ? 12 : 11} strokeWidth={2.25} aria-hidden />
      {prefix && <span className="mc-verdict__prefix">{prefix}</span>}
      <span className="mc-verdict__text">
        {text}
        {suffix}
      </span>
      {recorded === true && <span className="mc-verdict__recorded">as recorded</span>}
    </span>
  );
}

// ------------------------------------------------------------------------------------------------ misc

export function Spinner({ size = 14, label }: { size?: number; label?: string }) {
  return (
    <span className="mc-spinner" style={{ width: size, height: size }} role="status" aria-label={label ?? "Loading"} />
  );
}

export function Progress({ value, label }: { value: number | null; label?: string }) {
  return (
    <div
      className={cx("mc-progress", value === null && "is-indeterminate")}
      role="progressbar"
      aria-label={label}
      aria-valuenow={value === null ? undefined : Math.round(value * 100)}
      aria-valuemin={0}
      aria-valuemax={100}
    >
      <div
        className="mc-progress__bar"
        style={value === null ? undefined : { width: `${Math.max(0, Math.min(1, value)) * 100}%` }}
      />
    </div>
  );
}

export function EmptyState({
  icon: I,
  title,
  children,
  actions,
  compact,
}: {
  icon?: Icon;
  title: string;
  children?: ReactNode;
  actions?: ReactNode;
  compact?: boolean;
}) {
  return (
    <div className={cx("mc-empty", compact && "mc-empty--compact")}>
      {I && <I size={18} strokeWidth={1.5} className="mc-empty__icon" aria-hidden />}
      <div className="mc-empty__title">{title}</div>
      {children && <div className="mc-empty__body">{children}</div>}
      {actions && <div className="mc-empty__actions">{actions}</div>}
    </div>
  );
}

export function SectionLabel({ children, right }: { children: ReactNode; right?: ReactNode }) {
  return (
    <div className="mc-section-label">
      <span className="label">{children}</span>
      {right && <span className="mc-section-label__right">{right}</span>}
    </div>
  );
}

/** Small code chip (reason codes, kinds). */
export function Code({ children, tone, tip }: { children: ReactNode; tone?: string; tip?: string }) {
  return (
    <code className={cx("mc-code", tone && `mc-code--${tone}`)} data-tip={tip}>
      {children}
    </code>
  );
}

/** Amber marker for unsupported / ambiguous / warning items (DESIGN principle 5). */
export function WarnDot({ tip }: { tip: string }) {
  return <span className="mc-warn-dot" data-tip={tip} aria-label={tip} role="img" />;
}

/** A number from the result JSON, with its json_path in the tooltip. */
export function JsonNum({
  children,
  path,
  className,
}: {
  children: ReactNode;
  path?: string | null;
  className?: string;
}) {
  return (
    <span className={cx("num", className)} data-tip={path ? `result JSON: ${path}` : undefined}>
      {children}
    </span>
  );
}

/** Copy-to-clipboard text button. */
export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  const t = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => void (t.current && clearTimeout(t.current)), []);
  return (
    <button
      type="button"
      className="mc-link-btn"
      data-tip={done ? "Copied" : `${label} to the clipboard`}
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => {
          setDone(true);
          t.current = setTimeout(() => setDone(false), 1200);
        });
      }}
    >
      {done ? "copied" : label.toLowerCase()}
    </button>
  );
}
