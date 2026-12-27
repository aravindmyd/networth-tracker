/** Move focus to the next/previous tabbable control relative to a trigger. */

const TABBABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

function isTabbable(element: HTMLElement): boolean {
  if (element.hasAttribute('inert')) return false;
  if (element.getAttribute('aria-hidden') === 'true') return false;
  if (element.closest('[aria-hidden="true"]')) return false;
  if (element.closest('[role="menu"]')) return false;
  if (element.tabIndex < 0) return false;
  const rect = element.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return false;
  const style = window.getComputedStyle(element);
  return style.display !== 'none' && style.visibility !== 'hidden';
}

export function prefersReducedMotion(): boolean {
  return window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
}

/** Scroll a page to its top, honouring the user's reduced-motion preference. */
export function scrollToTop(): void {
  window.scrollTo({ top: 0, behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
}

export function focusMainContent(): void {
  document.getElementById('main-content')?.focus({ preventScroll: true });
}

export function restoreFocus(target: HTMLElement | null | undefined): void {
  if (target && target.isConnected && target !== document.body) {
    target.focus({ preventScroll: true });
    return;
  }
  const active = document.activeElement;
  if (!active || active === document.body || active === document.documentElement) {
    focusMainContent();
  }
}

export function focusAdjacentTabStop(
  from: HTMLElement | null,
  direction: 1 | -1,
): boolean {
  if (!from) return false;
  const tabbables = Array.from(
    document.querySelectorAll<HTMLElement>(TABBABLE_SELECTOR),
  ).filter(isTabbable);
  const index = tabbables.indexOf(from);
  if (index < 0) return false;
  const target = tabbables[index + direction];
  if (target) {
    target.focus();
    return true;
  }
  from.focus();
  return true;
}
