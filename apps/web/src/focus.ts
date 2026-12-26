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
