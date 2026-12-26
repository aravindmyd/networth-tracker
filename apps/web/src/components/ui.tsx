import {
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { createPortal } from 'react-dom';
import { Link } from 'react-router-dom';
import { formatDate } from '../format';
import {
  IconChevronLeft,
  IconClose,
  IconMoreHorizontal,
} from './icons';

/** Page header: optional back link, title, context line, and primary actions. */
export function PageHead({
  title,
  sub,
  actions,
  back,
}: {
  title: string;
  sub?: ReactNode;
  actions?: ReactNode;
  back?: { to: string; label: string };
}) {
  return (
    <header className="pagehead">
      <div className="pagehead-text">
        {back && (
          <Link to={back.to} className="back-link">
            <IconChevronLeft size={16} />
            {back.label}
          </Link>
        )}
        <h1>{title}</h1>
        {sub && <p className="sub">{sub}</p>}
      </div>
      {actions && <div className="pagehead-actions">{actions}</div>}
    </header>
  );
}

export interface TabOption<T extends string> {
  value: T;
  label: string;
  count?: number;
}

/** Filter tabs. `line` is the underlined section tab; `pills` is the compact filter chip row. */
export function Tabs<T extends string>({
  label,
  value,
  options,
  onChange,
  bare = false,
  variant = 'line',
  className,
}: {
  label: string;
  value: T;
  options: TabOption<T>[];
  onChange: (value: T) => void;
  bare?: boolean;
  variant?: 'line' | 'pills';
  className?: string;
}) {
  const pills = variant === 'pills';
  return (
    <div
      className={`${pills ? 'pills' : `tabs${bare ? ' tabs-bare' : ''}`}${className ? ` ${className}` : ''}`}
      role="group"
      aria-label={label}
    >
      {options.map((option) => {
        const active = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            className={`${pills ? 'pill' : 'tab'}${active ? ' current' : ''}`}
            aria-current={active ? 'true' : undefined}
            aria-pressed={pills ? active : undefined}
            onClick={() => onChange(option.value)}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

/** Compact summary card with an icon tile, label, figure and optional hint. */
export function StatCard({
  label,
  value,
  hint,
  icon,
  tone = 'blue',
  hintTone = 'muted',
  className,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  icon: ReactNode;
  tone?: 'blue' | 'red' | 'green' | 'neutral';
  hintTone?: 'positive' | 'negative' | 'muted';
  className?: string;
}) {
  return (
    <div className={`stat-card stat-card-${tone}${className ? ` ${className}` : ''}`}>
      <span className="stat-card-icon" aria-hidden="true">
        {icon}
      </span>
      <div className="stat-card-body">
        <div className="stat-card-label">{label}</div>
        <div className="stat-card-value fig">{value}</div>
        {hint && <div className={`stat-card-hint is-${hintTone}`}>{hint}</div>}
      </div>
    </div>
  );
}

/** Labelled form control with optional hint and inline error. */
export function Field({
  label,
  htmlFor,
  hint,
  error,
  children,
  className,
}: {
  label: string;
  htmlFor: string;
  hint?: ReactNode;
  error?: string | null;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={`field${className ? ` ${className}` : ''}`}>
      <label className="field-label" htmlFor={htmlFor}>
        {label}
      </label>
      {children}
      {hint && !error && <p className="hint">{hint}</p>}
      {error && (
        <p className="hint field-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

export function ErrorNote({ message }: { message: string }) {
  return (
    <p className="form-error" role="alert">
      {message}
    </p>
  );
}

export function Notice({ children }: { children: ReactNode }) {
  return (
    <p className="notice" role="status">
      {children}
    </p>
  );
}

/** Amber warning badge for stale asset valuations; the visible text carries the signal. */
export function StaleValuationBadge({
  stale,
  ageDays,
  valuationOn,
}: {
  stale: boolean;
  ageDays: number | null;
  valuationOn?: string | null;
}) {
  if (!stale || ageDays === null) return null;
  const ageLabel = `${ageDays} ${ageDays === 1 ? 'day' : 'days'} old`;
  const dateLabel = valuationOn ? formatDate(valuationOn) : null;
  return (
    <span className="warning-tag">
      <span>Valuation stale · {ageLabel}</span>
      {dateLabel && <span className="warning-tag-date">Last valued on {dateLabel}</span>}
    </span>
  );
}

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return (
    <p className="loading muted" role="status">
      {label}
    </p>
  );
}

export function ErrorBlock({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="error-block">
      <ErrorNote message={message} />
      {onRetry && (
        <button type="button" className="btn-quiet" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <p className="empty-title">{title}</p>
      {children && <div className="empty-body muted">{children}</div>}
    </div>
  );
}

/** 2px progress line in rule colour, filled in blue. Shows % on hover and to assistive tech. */
export function Meter({
  value,
  className,
  label,
}: {
  value: number;
  className?: string;
  label?: string;
}) {
  const width = Math.max(0, Math.min(100, Number.isFinite(value) ? value : 0));
  const rounded = Number.isInteger(width) ? String(width) : width.toFixed(1);
  const text = label ?? `${rounded}%`;
  return (
    <div
      className={`meter${className ? ` ${className}` : ''}`}
      role="img"
      aria-label={text}
      title={text}
    >
      <i style={{ width: `${width}%` }} />
    </div>
  );
}

export interface MenuAction {
  label: string;
  icon?: ReactNode;
  onSelect?: () => void;
  to?: string;
  danger?: boolean;
  disabled?: boolean;
}

/**
 * Overflow / action dropdown rendered in a portal so it is never clipped by table wrappers.
 * The menu closes on outside press, Escape, scroll and resize.
 */
export function ActionMenu({
  label,
  actions,
  trigger,
  className,
  buttonClassName = 'icon-btn',
  align = 'end',
  menuWidth = 212,
}: {
  label: string;
  actions: MenuAction[];
  trigger?: ReactNode;
  className?: string;
  buttonClassName?: string;
  align?: 'start' | 'end';
  menuWidth?: number;
}) {
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<{ top: number; left: number; width: number } | null>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  function openMenu() {
    const button = buttonRef.current;
    if (!button) return;
    const rect = button.getBoundingClientRect();
    const width = menuWidth;
    const estimatedHeight = actions.length * 44 + 12;
    let left = align === 'end' ? rect.right - width : rect.left;
    left = Math.max(8, Math.min(left, window.innerWidth - width - 8));
    let top = rect.bottom + 6;
    if (top + estimatedHeight > window.innerHeight - 8) {
      top = Math.max(8, rect.top - estimatedHeight - 6);
    }
    setCoords({ top, left, width });
    setOpen(true);
  }

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node;
      if (menuRef.current?.contains(target) || buttonRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false);
        buttonRef.current?.focus();
      }
    };
    const close = () => setOpen(false);
    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('keydown', onKeyDown);
    window.addEventListener('resize', close);
    window.addEventListener('scroll', close, true);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true);
      document.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('resize', close);
      window.removeEventListener('scroll', close, true);
    };
  }, [open]);

  return (
    <span className={`action-menu-wrap${className ? ` ${className}` : ''}`}>
      <button
        ref={buttonRef}
        type="button"
        className={`${buttonClassName}${open ? ' is-open' : ''}`}
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => (open ? setOpen(false) : openMenu())}
      >
        {trigger ?? <IconMoreHorizontal size={18} />}
      </button>
      {open &&
        coords &&
        createPortal(
          <div
            ref={menuRef}
            className="action-menu"
            role="menu"
            aria-label={label}
            style={{ top: coords.top, left: coords.left, width: coords.width }}
          >
            {actions.map((action) => {
              const content = (
                <>
                  {action.icon && <span className="action-menu-icon">{action.icon}</span>}
                  <span>{action.label}</span>
                </>
              );
              const itemClass = `action-menu-item${action.danger ? ' is-danger' : ''}`;
              if (action.to && !action.disabled) {
                return (
                  <Link
                    key={action.label}
                    to={action.to}
                    role="menuitem"
                    className={itemClass}
                    onClick={() => setOpen(false)}
                  >
                    {content}
                  </Link>
                );
              }
              return (
                <button
                  key={action.label}
                  type="button"
                  role="menuitem"
                  className={itemClass}
                  disabled={action.disabled}
                  onClick={() => {
                    setOpen(false);
                    action.onSelect?.();
                  }}
                >
                  {content}
                </button>
              );
            })}
          </div>,
          document.body,
        )}
    </span>
  );
}

/** Bottom sheet on mobile, centred dialog on desktop. */
export function Sheet({
  open,
  title,
  onClose,
  children,
  size = 'default',
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  size?: 'default' | 'wide';
}) {
  const titleId = useId();
  const closeRef = useRef<HTMLButtonElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onCloseRef.current();
    };
    document.addEventListener('keydown', onKey);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    closeRef.current?.focus();
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = previousOverflow;
    };
  }, [open]);

  if (!open) return null;

  return (
    <div className="sheet-backdrop" onClick={() => onCloseRef.current()}>
      <div
        className={`sheet${size === 'wide' ? ' sheet-wide' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="sheet-head">
          <h2 id={titleId}>{title}</h2>
          <button
            ref={closeRef}
            type="button"
            className="sheet-close"
            aria-label="Close dialog"
            onClick={onClose}
          >
            <IconClose size={18} />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
