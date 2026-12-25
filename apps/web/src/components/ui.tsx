import { useEffect, useId, useRef, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { formatDate, todayKolkata } from '../format';

/** Page header: back link, serif title, context line, and the date/timezone meta shown once per screen. */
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
          <Link to={back.to} className="lnk back-link">
            {back.label}
          </Link>
        )}
        <h1 className="serif">{title}</h1>
        {sub && <p className="sub">{sub}</p>}
        <p className="sub muted">{formatDate(todayKolkata())}, Asia/Kolkata</p>
      </div>
      {actions && <div className="pagehead-actions">{actions}</div>}
    </header>
  );
}

export interface TabOption<T extends string> {
  value: T;
  label: string;
}

/** Text tabs. The active tab is ink with an indigo underline. */
export function Tabs<T extends string>({
  label,
  value,
  options,
  onChange,
  bare = false,
}: {
  label: string;
  value: T;
  options: TabOption<T>[];
  onChange: (value: T) => void;
  bare?: boolean;
}) {
  return (
    <div className={`tabs${bare ? ' tabs-bare' : ''}`} role="group" aria-label={label}>
      {options.map((option) => {
        const active = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            className={`tab${active ? ' current' : ''}`}
            aria-current={active ? 'true' : undefined}
            onClick={() => onChange(option.value)}
          >
            {option.label}
          </button>
        );
      })}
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
      <p className="empty-title serif">{title}</p>
      {children && <div className="empty-body muted">{children}</div>}
    </div>
  );
}

/** 2px progress line in rule colour, filled in indigo. Shows % on hover and to assistive tech. */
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

/** Bottom sheet on mobile, centred dialog on desktop. Square corners, hairline rules. */
export function Sheet({
  open,
  title,
  onClose,
  children,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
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
        className="sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="sheet-head">
          <h2 id={titleId} className="serif">
            {title}
          </h2>
          <button ref={closeRef} type="button" className="lnk-btn" onClick={onClose}>
            Close
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
