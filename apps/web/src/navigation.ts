export type NavIconKey =
  | 'dashboard'
  | 'analytics'
  | 'assets'
  | 'loans'
  | 'insurance'
  | 'business'
  | 'expenses'
  | 'credit_cards'
  | 'goals'
  | 'history'
  | 'activity'
  | 'notifications'
  | 'members'
  | 'views'
  | 'settings';

export interface NavItem {
  to: string;
  label: string;
  icon: NavIconKey;
}

export interface NavGroup {
  id: 'home' | 'wealth' | 'spending' | 'records' | 'household';
  label: string;
  items: readonly NavItem[];
}

export const NAV_GROUPS: readonly NavGroup[] = [
  {
    id: 'home',
    label: 'Home',
    items: [
      { to: '/', label: 'Dashboard', icon: 'dashboard' },
      { to: '/analytics', label: 'Analytics', icon: 'analytics' },
    ],
  },
  {
    id: 'wealth',
    label: 'Wealth',
    items: [
      { to: '/assets', label: 'Assets', icon: 'assets' },
      { to: '/loans', label: 'Loans', icon: 'loans' },
      { to: '/insurance', label: 'Insurance', icon: 'insurance' },
      { to: '/businesses', label: 'Businesses', icon: 'business' },
      { to: '/goals', label: 'Goals', icon: 'goals' },
    ],
  },
  {
    id: 'spending',
    label: 'Spending',
    items: [
      { to: '/expenses', label: 'Expenses', icon: 'expenses' },
      { to: '/credit-cards', label: 'Credit cards', icon: 'credit_cards' },
    ],
  },
  {
    id: 'records',
    label: 'Records',
    items: [
      { to: '/history', label: 'History', icon: 'history' },
      { to: '/history?tab=activity', label: 'Activity', icon: 'activity' },
      { to: '/notifications', label: 'Notifications', icon: 'notifications' },
    ],
  },
  {
    id: 'household',
    label: 'Household',
    items: [
      { to: '/settings#members', label: 'Members', icon: 'members' },
      { to: '/settings#views', label: 'Views', icon: 'views' },
      { to: '/settings', label: 'Settings', icon: 'settings' },
    ],
  },
];

export interface QuickAddItem {
  to: string;
  label: string;
  icon: NavIconKey;
}

export const QUICK_ADD_ITEMS: readonly QuickAddItem[] = [
  { to: '/expenses?new=1', label: 'Add expense', icon: 'expenses' },
  { to: '/assets?new=1', label: 'Add asset', icon: 'assets' },
  { to: '/loans?new=1', label: 'Add loan', icon: 'loans' },
  { to: '/insurance?new=1', label: 'Add policy', icon: 'insurance' },
  { to: '/history?new=1', label: 'Add snapshot', icon: 'history' },
  { to: '/businesses?new=1', label: 'Add business', icon: 'business' },
  { to: '/goals?new=1', label: 'Add goal', icon: 'goals' },
];

export interface NavLocation {
  pathname: string;
  search: string;
  hash: string;
}

/** Resolve the active sidebar/mobile state for a link, including query and hash sections. */
export function isNavHrefActive(to: string, location: NavLocation): boolean {
  const target = new URL(to, 'http://localhost');
  const current = new URL(
    `${location.pathname}${location.search}${location.hash}`,
    'http://localhost',
  );
  const exactPath = current.pathname === target.pathname;
  const nestedPath =
    target.pathname !== '/' && current.pathname.startsWith(`${target.pathname}/`);
  if (!exactPath && !nestedPath) return false;

  if (target.pathname === '/settings') {
    const sectionHashes = new Set(['#members', '#views']);
    if (target.hash) return exactPath && current.hash === target.hash;
    return !sectionHashes.has(current.hash);
  }

  if (target.pathname === '/history') {
    const activityTab =
      current.searchParams.get('tab') === 'activity' || current.hash === '#activity';
    if (target.searchParams.get('tab') === 'activity') return exactPath && activityTab;
    return exactPath && !activityTab;
  }

  if (target.search || target.hash) {
    if (!exactPath) return false;
    for (const [key, value] of target.searchParams) {
      if (current.searchParams.get(key) !== value) return false;
    }
    if (target.hash && current.hash !== target.hash) return false;
    return true;
  }

  if (to === '/') return exactPath;
  return true;
}

export function safeNextPath(raw: string | null | undefined): string | null {
  if (!raw || !raw.startsWith('/') || raw.startsWith('//')) return null;
  if (raw.includes('\\') || /[\x00-\x1f\x7f]/.test(raw)) return null;
  if (/%0[0-9a-f]|%1[0-9a-f]|%7f/i.test(raw)) return null;
  let parsed: URL;
  try {
    parsed = new URL(raw, 'http://localhost');
  } catch {
    return null;
  }
  if (parsed.origin !== 'http://localhost') return null;
  const path = parsed.pathname;
  if (
    path === '/login' ||
    path === '/register' ||
    path === '/forgot-password' ||
    path === '/reset-password' ||
    path === '/accept-invite'
  ) {
    return null;
  }
  if (
    path.startsWith('/login/') ||
    path.startsWith('/register/') ||
    path.startsWith('/forgot-password/') ||
    path.startsWith('/reset-password/') ||
    path.startsWith('/accept-invite/')
  ) {
    return null;
  }
  return `${parsed.pathname}${parsed.search}${parsed.hash}`;
}

/** Remove one query parameter (e.g. a reset token) while preserving other params/hash. */
export function stripQueryParam(href: string, name: string): string {
  const url = new URL(href);
  if (!url.searchParams.has(name)) return href;
  url.searchParams.delete(name);
  const search = url.searchParams.toString();
  return `${url.pathname}${search ? `?${search}` : ''}${url.hash}`;
}

export function isBackendNavigationPath(path: string): boolean {
  try {
    const url = new URL(path, 'http://localhost');
    if (url.origin !== 'http://localhost') return false;
    const pathname = url.pathname;
    return (
      pathname === '/oauth/authorize' ||
      pathname === '/oauth/register' ||
      pathname === '/oauth/token' ||
      pathname === '/oauth/revoke' ||
      pathname === '/mcp' ||
      pathname.startsWith('/mcp/') ||
      pathname === '/api' ||
      pathname.startsWith('/api/') ||
      pathname.startsWith('/.well-known/')
    );
  } catch {
    return false;
  }
}

export function completeAuthNavigation(
  target: string,
  navigate: (to: string, options?: { replace?: boolean }) => void,
): void {
  if (isBackendNavigationPath(target)) {
    window.location.assign(target);
    return;
  }
  navigate(target, { replace: true });
}
