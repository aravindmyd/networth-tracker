import {
  Fragment,
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
  type RefObject,
} from 'react';
import { createPortal } from 'react-dom';
import { Link } from 'react-router-dom';
import { formatShortDate } from '../format';
import { focusAdjacentTabStop, restoreFocus } from '../focus';
import { isTopModal, pushModal, removeModal } from '../modalStack';
import { orderRowMenuActions } from '../tableLayout';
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
    <>
      <nav className="breadcrumb-row" aria-label="Breadcrumb">
        <ol>
          {back ? (
            <>
              <li>
                <Link to={back.to} className="back-link">
                  <IconChevronLeft size={16} />
                  {back.label}
                </Link>
              </li>
              <li className="breadcrumb-current" aria-current="page">
                {title}
              </li>
            </>
          ) : (
            <>
              <li>
                <Link to="/" className="breadcrumb-link">
                  Home
                </Link>
              </li>
              <li className="breadcrumb-current" aria-current="page">
                {title}
              </li>
            </>
          )}
        </ol>
      </nav>
      <header className="pagehead">
        <div className="pagehead-text">
          <h1>{title}</h1>
          {sub && <p className="sub">{sub}</p>}
        </div>
        {actions && <div className="pagehead-actions">{actions}</div>}
      </header>
    </>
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
            {option.count !== undefined && option.count > 0 && (
              <span
                className="badge badge-accent"
                style={{
                  marginLeft: '0.4rem',
                  fontSize: '0.72rem',
                  lineHeight: 1.2,
                  padding: '0.1rem 0.42rem',
                  minWidth: '1.25rem',
                  textAlign: 'center',
                }}
              >
                {option.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

/** Money text with break opportunities only after Indian group commas. */
export function Money({ value }: { value: string }) {
  const parts = value.split(',');
  if (parts.length === 1) return <>{value}</>;
  return (
    <>
      {parts.map((part, index) => (
        <Fragment key={index}>
          {index > 0 ? (
            <>
              ,<wbr />
            </>
          ) : null}
          {part}
        </Fragment>
      ))}
    </>
  );
}

/** Compact summary card with an icon tile, label, figure and optional hint. */
export function StatCard({
  label,
  labelAction,
  value,
  hint,
  icon,
  tone = 'blue',
  hintTone = 'muted',
  className,
}: {
  label: string;
  labelAction?: ReactNode;
  value: ReactNode;
  hint?: ReactNode;
  icon: ReactNode;
  tone?: 'blue' | 'red' | 'green' | 'amber' | 'neutral';
  hintTone?: 'positive' | 'negative' | 'muted';
  className?: string;
}) {
  return (
    <div className={`stat-card stat-card-${tone}${className ? ` ${className}` : ''}`}>
      <span className="stat-card-icon" aria-hidden="true">
        {icon}
      </span>
      <div className="stat-card-body">
        {labelAction ? (
          <div className="stat-card-label-row">
            <div className="stat-card-label">{label}</div>
            {labelAction}
          </div>
        ) : (
          <div className="stat-card-label">{label}</div>
        )}
        <div className="stat-card-value fig">
          {typeof value === 'string' ? <Money value={value} /> : value}
        </div>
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
        <p id={`${htmlFor}-error`} className="hint field-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

function focusLostToBody(): boolean {
  const active = document.activeElement;
  return !active || active === document.body || active === document.documentElement;
}

export function ErrorNote({ message }: { message: string }) {
  const ref = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    // Only recover focus when a disabled submit dropped it to <body>; never
    // steal focus from a field or button the user is still on. role=alert
    // provides the announcement either way.
    if (focusLostToBody()) ref.current?.focus();
  }, [message]);
  return (
    <p ref={ref} className="form-error" role="alert" tabIndex={-1}>
      {message}
    </p>
  );
}

export function Notice({ children, id }: { children: ReactNode; id?: string }) {
  const ref = useRef<HTMLParagraphElement>(null);
  const contentKey =
    typeof children === 'string' || typeof children === 'number' ? String(children) : '';
  useEffect(() => {
    if (!contentKey) return;
    if (focusLostToBody()) ref.current?.focus();
  }, [contentKey]);
  return (
    <p ref={ref} id={id} className="notice" role="status" tabIndex={-1}>
      {children}
    </p>
  );
}

/** Amber warning badge for stale asset valuations; details stay in the tooltip. */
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
  const dateLabel = valuationOn ? formatShortDate(valuationOn) : null;
  const tooltip = dateLabel
    ? `Valuation stale · ${ageLabel} (last valued on ${dateLabel})`
    : `Valuation stale · ${ageLabel}`;
  return (
    <span className="warning-tag" title={tooltip} aria-label={tooltip}>
      Stale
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

export interface EmptyStateAction {
  label: string;
  onClick?: () => void;
  to?: string;
  variant?: 'primary' | 'secondary';
}

function EmptyStateActionControl({
  action,
  variant,
}: {
  action: EmptyStateAction;
  variant: 'primary' | 'secondary';
}) {
  const className =
    action.variant === 'secondary'
      ? 'btn-outline'
      : variant === 'primary'
        ? 'btn'
        : 'lnk-btn';
  if (action.to) {
    return (
      <Link to={action.to} className={className}>
        {action.label}
      </Link>
    );
  }
  return (
    <button type="button" className={className} onClick={action.onClick}>
      {action.label}
    </button>
  );
}

export function EmptyState({
  title,
  children,
  action,
  secondaryAction,
}: {
  title: string;
  children?: ReactNode;
  action?: EmptyStateAction;
  secondaryAction?: EmptyStateAction;
}) {
  return (
    <div className="empty">
      <p className="empty-title">{title}</p>
      {children && <div className="empty-body muted">{children}</div>}
      {(action || secondaryAction) && (
        <div className="empty-actions">
          {action && <EmptyStateActionControl action={action} variant="primary" />}
          {secondaryAction && (
            <EmptyStateActionControl action={secondaryAction} variant="secondary" />
          )}
        </div>
      )}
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
  const orderedActions = orderRowMenuActions(actions);

  function openMenu() {
    const button = buttonRef.current;
    if (!button) return;
    const rect = button.getBoundingClientRect();
    const width = menuWidth;
    const estimatedHeight = orderedActions.length * 44 + 12;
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
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      setOpen(false);
      buttonRef.current?.focus();
    };
    const close = () => setOpen(false);
    const openedScrollX = window.scrollX;
    const openedScrollY = window.scrollY;
    // A scroll event queued by the click that opened the menu can arrive with
    // the page still at the same position; only close when the page moved or
    // an inner scroller changed.
    const onScroll = (event: Event) => {
      if (
        event.target === document &&
        window.scrollX === openedScrollX &&
        window.scrollY === openedScrollY
      ) {
        return;
      }
      setOpen(false);
    };
    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('keydown', onKeyDown, true);
    window.addEventListener('resize', close);
    window.addEventListener('scroll', onScroll, true);
    const focusFrame = window.requestAnimationFrame(() => {
      menuRef.current
        ?.querySelector<HTMLElement>('[role="menuitem"]:not([disabled])')
        ?.focus();
    });
    return () => {
      window.cancelAnimationFrame(focusFrame);
      document.removeEventListener('pointerdown', onPointerDown, true);
      document.removeEventListener('keydown', onKeyDown, true);
      window.removeEventListener('resize', close);
      window.removeEventListener('scroll', onScroll, true);
    };
  }, [open]);

  function handleMenuKeyDown(event: ReactKeyboardEvent<HTMLDivElement>) {
    const items = Array.from(
      menuRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]:not([disabled])') ?? [],
    );
    if (items.length === 0) return;
    const index = items.indexOf(document.activeElement as HTMLElement);
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      items[(index + 1 + items.length) % items.length].focus();
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      items[(index - 1 + items.length) % items.length].focus();
    } else if (event.key === 'Home') {
      event.preventDefault();
      items[0].focus();
    } else if (event.key === 'End') {
      event.preventDefault();
      items[items.length - 1].focus();
    } else if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
      buttonRef.current?.focus();
    } else if (event.key === 'Tab') {
      event.preventDefault();
      const direction = event.shiftKey ? -1 : 1;
      setOpen(false);
      focusAdjacentTabStop(buttonRef.current, direction);
    }
  }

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
            onKeyDown={handleMenuKeyDown}
          >
            {orderedActions.map((action) => {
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
                    buttonRef.current?.focus();
                    action.onSelect?.();
                    setOpen(false);
                  }}
                >
                  {content}
                </button>
              );
            })}
          </div>,
          document.getElementById('main-content') ?? document.body,
        )}
    </span>
  );
}

/**
 * Bottom sheet on mobile, centred dialog on desktop. The `side` variant is a
 * right-side desktop sheet / full-height mobile sheet with a sticky footer.
 */
export function Sheet({
  open,
  title,
  onClose,
  children,
  size = 'default',
  variant = 'default',
  eyebrow,
  intro,
  subtitle,
  tabs,
  footer,
  busy = false,
  returnFocusRef,
  bodyRef,
  closeDisabled = false,
  initialFocus = 'default',
  headerActions,
  className,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  size?: 'default' | 'wide';
  variant?: 'default' | 'side' | 'stats';
  eyebrow?: ReactNode;
  intro?: ReactNode;
  /** Optional always-visible context line under the title (stats modal header). */
  subtitle?: ReactNode;
  /** Optional sticky tab bar rendered under the header (stats modal). */
  tabs?: ReactNode;
  footer?: ReactNode;
  busy?: boolean;
  /** Fallback trigger when the active element on open is body, main content or disconnected. */
  returnFocusRef?: RefObject<HTMLElement | null>;
  /** Scrollable body element ref for the stats variant. */
  bodyRef?: RefObject<HTMLDivElement | null>;
  closeDisabled?: boolean;
  /** Move focus to the dialog heading instead of the first field/close button. */
  initialFocus?: 'default' | 'heading';
  /** Optional actions rendered in the dialog header beside the close button. */
  headerActions?: ReactNode;
  /** Extra class on the dialog surface. */
  className?: string;
}) {
  const titleId = useId();
  const closeRef = useRef<HTMLButtonElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const sheetRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const busyRef = useRef(busy);
  busyRef.current = busy;
  const closeDisabledRef = useRef(closeDisabled);
  closeDisabledRef.current = closeDisabled;
  const returnFocusRefLatest = useRef(returnFocusRef);
  returnFocusRefLatest.current = returnFocusRef;
  const side = variant === 'side';
  const stats = variant === 'stats';

  useEffect(() => {
    if (!open) return;
    const modalToken = pushModal();
    previousFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const focusable = () => {
      const root = sheetRef.current;
      if (!root) return [] as HTMLElement[];
      return Array.from(
        root.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      ).filter((element) => element.getClientRects().length > 0);
    };
    const onKey = (event: KeyboardEvent) => {
      if (!isTopModal(modalToken)) return;
      if (event.key === 'Escape') {
        if (event.defaultPrevented) return;
        event.preventDefault();
        if (!busyRef.current && !closeDisabledRef.current) onCloseRef.current();
        return;
      }
      if (event.key !== 'Tab') return;
      const items = focusable();
      if (items.length === 0) {
        event.preventDefault();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      const activeInItems = active instanceof HTMLElement && items.includes(active);
      if (event.shiftKey) {
        if (!activeInItems || active === first) {
          event.preventDefault();
          last.focus();
        }
      } else if (!activeInItems || active === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKey);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const root = sheetRef.current;
    if (!root?.contains(document.activeElement)) {
      if (side || stats || initialFocus === 'heading') {
        headingRef.current?.focus({ preventScroll: true });
      } else {
        const preferred = root?.querySelector<HTMLElement>('[data-autofocus]');
        const field =
          preferred ??
          root?.querySelector<HTMLElement>(
            'input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled])',
          );
        (field ?? closeRef.current)?.focus();
      }
    }
    return () => {
      removeModal(modalToken);
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = previousOverflow;
      const isUsableTarget = (element: HTMLElement | null | undefined) =>
        Boolean(
          element &&
            element.isConnected &&
            element !== document.body &&
            element !== document.documentElement &&
            element.id !== 'main-content',
        );
      const previous = previousFocusRef.current;
      const fallback = returnFocusRefLatest.current?.current ?? null;
      const target = isUsableTarget(previous)
        ? previous
        : isUsableTarget(fallback)
          ? fallback
          : document.getElementById('main-content');
      restoreFocus(target);
      previousFocusRef.current = null;
    };
  }, [open, side, stats, initialFocus]);

  if (!open) return null;

  const requestClose = () => {
    if (!busyRef.current && !closeDisabledRef.current) onCloseRef.current();
  };
  return (
    <div
      className={`sheet-backdrop${side ? ' sheet-backdrop-side' : ''}${stats ? ' sheet-backdrop-stats' : ''}`}
      onClick={requestClose}
    >
      <div
        ref={sheetRef}
        className={`sheet${side ? ' sheet-side' : ''}${stats ? ' sheet-stats' : ''}${size === 'wide' ? ' sheet-wide' : ''}${className ? ` ${className}` : ''}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="sheet-head">
          <div className="sheet-head-title">
            {eyebrow && <p className="edit-panel-eyebrow">{eyebrow}</p>}
            <h2
              ref={headingRef}
              id={titleId}
              tabIndex={side || stats || initialFocus === 'heading' ? -1 : undefined}
            >
              {title}
            </h2>
            {subtitle && <div className="sheet-head-subtitle">{subtitle}</div>}
          </div>
          <div className="sheet-head-actions">
            {headerActions}
            <button
              ref={closeRef}
              type="button"
              className="sheet-close"
              aria-label="Close dialog"
              disabled={busy || closeDisabled}
              onClick={requestClose}
            >
              <IconClose size={18} />
            </button>
          </div>
        </div>
        {side ? (
          <>
            <div className="sheet-side-body">
              {intro && <p className="panel-intro edit-panel-intro">{intro}</p>}
              {children}
            </div>
            {footer && <div className="sheet-side-footer">{footer}</div>}
          </>
        ) : stats ? (
          <>
            {tabs && <div className="sheet-stats-tabs">{tabs}</div>}
            <div ref={bodyRef} className="sheet-stats-body">
              {children}
            </div>
            {footer && <div className="sheet-side-footer">{footer}</div>}
          </>
        ) : (
          children
        )}
      </div>
    </div>
  );
}
