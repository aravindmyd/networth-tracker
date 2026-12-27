import {
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { createPortal } from 'react-dom';
import { IconInfo } from './icons';

export const XIRR_HELP_COPY = {
  title: 'Annualised return (XIRR)',
  triggerLabel: 'What is annualised return (XIRR)?',
  meaning:
    'Your yearly return rate accounting for the exact dates and amounts of your deposits, withdrawals and current value.',
  blankReasonLabel: 'Why it can be blank (—):',
  blankReason:
    'Needs a purchase date (or dated cash flows) and at least one day of history.',
} as const;

export interface InfoHintProps {
  /** Accessible name for icon triggers and region label for the panel. */
  label: string;
  /** Visible trigger label when using the inline disclosure variant. */
  triggerLabel?: string;
  /** Icon-only floating popover or inline expandable disclosure. */
  variant?: 'icon' | 'inline';
  /** Horizontal alignment of the floating popover relative to the trigger. */
  align?: 'start' | 'end';
  className?: string;
  children: ReactNode;
}

/**
 * Accessible click/tap/keyboard disclosure and popover hint.
 * Opens on activation, closes on Escape (restoring trigger focus), outside press, scroll or resize.
 * Floating icon popovers render in a portal so table/card overflow wrappers never clip them.
 */
export function InfoHint({
  label,
  triggerLabel,
  variant = 'icon',
  align = 'end',
  className,
  children,
}: InfoHintProps) {
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<{ top: number; left: number; width: number } | null>(null);
  const panelId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);

  function openPopover() {
    const button = triggerRef.current;
    if (!button) return;
    const rect = button.getBoundingClientRect();
    const width = Math.min(290, window.innerWidth - 16);
    let left = align === 'end' ? rect.right - width : rect.left;
    left = Math.max(8, Math.min(left, window.innerWidth - width - 8));
    let top = rect.bottom + 6;
    const estimatedHeight = 148;
    if (top + estimatedHeight > window.innerHeight - 8 && rect.top - estimatedHeight - 6 >= 8) {
      top = rect.top - estimatedHeight - 6;
    }
    setCoords({ top, left, width });
    setOpen(true);
  }

  useEffect(() => {
    if (!open) return;

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key !== 'Escape') return;
      event.stopPropagation();
      setOpen(false);
      triggerRef.current?.focus();
    }

    function handlePointerDown(event: PointerEvent) {
      const target = event.target;
      if (!(target instanceof Node)) return;
      if (
        rootRef.current?.contains(target) ||
        popoverRef.current?.contains(target)
      ) {
        return;
      }
      setOpen(false);
    }

    const close = () => setOpen(false);
    document.addEventListener('keydown', handleKeyDown);
    document.addEventListener('pointerdown', handlePointerDown, true);
    if (variant === 'icon') {
      window.addEventListener('resize', close);
      window.addEventListener('scroll', close, true);
    }
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      document.removeEventListener('pointerdown', handlePointerDown, true);
      if (variant === 'icon') {
        window.removeEventListener('resize', close);
        window.removeEventListener('scroll', close, true);
      }
    };
  }, [open, variant]);

  if (variant === 'inline') {
    return (
      <div
        ref={rootRef}
        className={`info-hint info-hint-inline${className ? ` ${className}` : ''}`}
      >
        <button
          ref={triggerRef}
          type="button"
          className="info-hint-trigger"
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() => setOpen((current) => !current)}
        >
          <IconInfo size={14} />
          <span>{triggerLabel ?? label}</span>
        </button>
        {open && (
          <div
            id={panelId}
            className="info-hint-panel"
            role="region"
            aria-label={label}
          >
            {children}
          </div>
        )}
      </div>
    );
  }

  return (
    <div
      ref={rootRef}
      className={`info-hint${className ? ` ${className}` : ''}`}
    >
      <button
        ref={triggerRef}
        type="button"
        className="info-hint-icon-btn"
        aria-label={label}
        aria-expanded={open}
        aria-controls={panelId}
        onClick={(event) => {
          event.stopPropagation();
          if (open) setOpen(false);
          else openPopover();
        }}
      >
        <IconInfo size={14} />
      </button>
      {open &&
        coords &&
        createPortal(
          <div
            ref={popoverRef}
            id={panelId}
            className="info-hint-popover"
            role="region"
            aria-label={label}
            style={{ top: coords.top, left: coords.left, width: coords.width }}
          >
            {children}
          </div>,
          document.body,
        )}
    </div>
  );
}

export function XirrHint({
  variant = 'icon',
  align = 'end',
  triggerLabel = XIRR_HELP_COPY.triggerLabel,
  extraNote,
  className,
}: {
  variant?: 'icon' | 'inline';
  align?: 'start' | 'end';
  triggerLabel?: string;
  extraNote?: string | null;
  className?: string;
}) {
  return (
    <InfoHint
      label={XIRR_HELP_COPY.title}
      triggerLabel={triggerLabel}
      variant={variant}
      align={align}
      className={className}
    >
      <p className="info-hint-title">{XIRR_HELP_COPY.title}</p>
      <p className="info-hint-body">{XIRR_HELP_COPY.meaning}</p>
      <p className="info-hint-body">
        <strong>{XIRR_HELP_COPY.blankReasonLabel}</strong> {XIRR_HELP_COPY.blankReason}
      </p>
      {extraNote && <p className="info-hint-note">{extraNote}</p>}
    </InfoHint>
  );
}
