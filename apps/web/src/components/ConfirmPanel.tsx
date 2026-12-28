import {
  useEffect,
  useId,
  useRef,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
  type RefObject,
} from 'react';
import { restoreFocus } from '../focus';

export interface ConfirmPanelProps {
  title: string;
  headingId?: string;
  onCancel: () => void;
  busy?: boolean;
  /** Element to restore focus to when the confirmation closes. Defaults to the element active before mount. */
  returnFocusRef?: RefObject<HTMLElement | null>;
  headingLevel?: 2 | 3;
  className?: string;
  children: ReactNode;
}

/**
 * Shared confirmation surface with the same focus contract as FormPanel:
 * focus moves to the heading on open, Escape cancels, and focus returns to the trigger on close.
 */
export function ConfirmPanel({
  title,
  headingId,
  onCancel,
  busy = false,
  returnFocusRef,
  headingLevel = 2,
  className,
  children,
}: ConfirmPanelProps) {
  const generatedId = useId();
  const resolvedHeadingId = headingId ?? `confirm-panel-title-${generatedId}`;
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

    const focusFrame = window.requestAnimationFrame(() => {
      headingRef.current?.focus({ preventScroll: true });
    });

    return () => {
      window.cancelAnimationFrame(focusFrame);
      restoreFrameRef.current = window.requestAnimationFrame(() => {
        restoreFrameRef.current = undefined;
        const target = returnFocusRefLatest.current?.current ?? previousFocusRef.current;
        restoreFocus(target);
      });
    };
  }, []);

  useEffect(() => {
    if (!busy) return;
    headingRef.current?.focus({ preventScroll: true });
  }, [busy]);

  function handleKeyDown(event: ReactKeyboardEvent<HTMLElement>) {
    if (event.key !== 'Escape' || event.defaultPrevented) return;
    const target = event.target;
    if (
      target instanceof HTMLElement &&
      target.closest('[role="menu"], [role="listbox"]')
    ) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    if (!busy) onCancel();
  }

  const Heading = headingLevel === 3 ? 'h3' : 'h2';

  return (
    <section
      className={
        className ??
        'panel confirm-panel confirm-panel-danger'
      }
      role="group"
      aria-labelledby={resolvedHeadingId}
      aria-busy={busy || undefined}
      onKeyDown={handleKeyDown}
    >
      <Heading
        id={resolvedHeadingId}
        ref={headingRef}
        tabIndex={-1}
        className={headingLevel === 3 ? 'serif form-subhead' : 'serif'}
      >
        {title}
      </Heading>
      {children}
    </section>
  );
}
