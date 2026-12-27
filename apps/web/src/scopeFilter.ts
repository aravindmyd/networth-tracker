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

export interface ScopeBannerState {
  mode: 'active' | 'inactive';
  badge: string;
  message: string;
}

/**
 * Describes the banner shown above page content when a non-household scope
 * (member or custom view) is selected. Returns null for the default Household view.
 */
export function describeScopeBanner(
  pathname: string,
  owner: string | null,
  viewName: string | null,
): ScopeBannerState | null {
  const name = viewName ?? owner;
  if (!name) return null;

  if (isScopeFilteredPath(pathname)) {
    const scopeLabel = viewName ? `${viewName} combined` : `${name}’s share`;
    return {
      mode: 'active',
      badge: `Viewing: ${scopeLabel}`,
      message: 'Showing figures filtered to this scope.',
    };
  }

  return {
    mode: 'inactive',
    badge: 'Household-wide',
    message: `This page ignores the “${name}” filter. It applies on ${SCOPED_PAGES_LABEL}.`,
  };
}
