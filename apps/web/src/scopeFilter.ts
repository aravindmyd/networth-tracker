export const SCOPED_PAGES_LABEL = 'Dashboard, Assets, Loans, Insurance and Businesses';

const SCOPED_PATHS = new Set(['/', '/assets', '/loans', '/insurance', '/businesses']);

function normalizePath(pathname: string): string {
  if (!pathname) return '/';
  const clean = pathname.split('?')[0].split('#')[0] || '/';
  if (clean.length > 1 && clean.endsWith('/')) {
    return clean.replace(/\/+$/, '') || '/';
  }
  return clean;
}

/**
 * Returns true for routes whose main figures and lists respond to the global
 * owner / custom-view filter in the topbar.
 */
export function isScopeFilteredPath(pathname: string): boolean {
  return SCOPED_PATHS.has(normalizePath(pathname));
}

/** Scope chips and banners only make sense where the household filter changes page data. */
export function isScopeChipVisible(pathname: string): boolean {
  return isScopeFilteredPath(pathname);
}

export interface ScopeBannerState {
  mode: 'active' | 'inactive';
  badge: string;
  message: string;
}

/**
 * Describes the banner shown above page content when a non-household scope
 * (member or custom view) is selected on a scoped route. Returns null for the
 * default Household view and for household-only routes that ignore the filter.
 */
export function describeScopeBanner(
  pathname: string,
  owner: string | null,
  viewName: string | null,
): ScopeBannerState | null {
  const name = viewName ?? owner;
  if (!name || !isScopeFilteredPath(pathname)) return null;

  const scopeLabel = viewName ? `${viewName} combined` : `${name}’s share`;
  return {
    mode: 'active',
    badge: `Viewing: ${scopeLabel}`,
    message: 'Showing figures filtered to this scope.',
  };
}
