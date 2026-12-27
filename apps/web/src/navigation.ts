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
