import {
  useEffect,
  useId,
  useRef,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
  type RefObject,
} from 'react';

export interface FormPanelProps {
  title: string;
  eyebrow?: ReactNode;
  intro?: ReactNode;
  headingId?: string;
  onCancel: () => void;
  cancelLabel?: string;
  busy?: boolean;
  /** Move focus to the panel heading when it mounts. Defaults to true. */
  focusHeading?: boolean;
  /** Element to restore focus to when the panel closes. Defaults to the element active before mount. */
  returnFocusRef?: RefObject<HTMLElement | null>;
  /** Render a Cancel button in the panel header. Defaults to true. Pass false when the form footer renders Cancel. */
  showHeaderCancel?: boolean;
  className?: string;
  children: ReactNode;
}

/**
 * Inline panel for non-sheet detail workflows (for example Edit asset).
 * Create/edit list forms now use FormSheet; this stays as the reusable inline
 * panel with heading focus on open, focus restoration on close, and Escape-to-cancel.
 */
export function FormPanel({
  title,
  eyebrow,
  intro,
  headingId,
  onCancel,
  cancelLabel = 'Cancel',
  busy = false,
  focusHeading = true,
  returnFocusRef,
  showHeaderCancel = true,
  className,
  children,
}: FormPanelProps) {
  const generatedId = useId();
  const resolvedHeadingId = headingId ?? `form-panel-title-${generatedId}`;
  const headingRef = useRef<HTMLHeadingElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const restoreFrameRef = useRef<number | undefined>(undefined);
  const returnFocusRefLatest = useRef(returnFocusRef);
  returnFocusRefLatest.current = returnFocusRef;

  useEffect(() => {
    if (restoreFrameRef.current !== undefined) {
      window.cancelAnimationFrame(restoreFrameRef.current);
      restoreFrameRef.current = undefined;
    }

    const active = document.activeElement;
    if (active instanceof HTMLElement && active !== document.body) {
      previousFocusRef.current = active;
    }

    return () => {
      restoreFrameRef.current = window.requestAnimationFrame(() => {
        restoreFrameRef.current = undefined;
        const target = returnFocusRefLatest.current?.current ?? previousFocusRef.current;
        if (target && target.isConnected && target !== document.body) {
          target.focus();
        }
      });
    };
  }, []);

  useEffect(() => {
    if (!focusHeading) return;
    const focusFrame = window.requestAnimationFrame(() => {
      headingRef.current?.focus({ preventScroll: true });
    });
    return () => {
      window.cancelAnimationFrame(focusFrame);
    };
  }, [focusHeading]);

  function handleKeyDown(event: ReactKeyboardEvent<HTMLElement>) {
    if (event.key !== 'Escape' || event.defaultPrevented || busy) return;
    const target = event.target;
    if (
      target instanceof HTMLElement &&
      target.closest('[role="dialog"], [role="menu"], [role="listbox"]')
    ) {
      return;
    }
    event.preventDefault();
    onCancel();
  }

  return (
    <section
      className={className ? `panel edit-panel ${className}` : 'panel edit-panel'}
      aria-labelledby={resolvedHeadingId}
      onKeyDown={handleKeyDown}
    >
      <div className="edit-panel-header">
        <div className="edit-panel-title">
          {eyebrow && <p className="edit-panel-eyebrow">{eyebrow}</p>}
          <h2 id={resolvedHeadingId} ref={headingRef} className="serif" tabIndex={-1}>
            {title}
          </h2>
        </div>
        {showHeaderCancel && (
          <button
            type="button"
            className="btn-quiet btn-sm edit-panel-close"
            onClick={onCancel}
            disabled={busy}
          >
            {cancelLabel}
          </button>
        )}
      </div>
      {intro && <p className="panel-intro edit-panel-intro">{intro}</p>}
      {children}
    </section>
  );
}
