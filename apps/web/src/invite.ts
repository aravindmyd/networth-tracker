// Pure helpers for household invites and member access UI.

export type HouseholdRole = 'owner' | 'member';

export function isOwnerRole(role: string | null | undefined): boolean {
  return role === 'owner';
}

export function isValidEmail(value: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim());
}

/** Extract the one-time invite token from the URL fragment (#token=...). */
export function inviteTokenFromHash(hash: string): string {
  const cleaned = hash.startsWith('#') ? hash.slice(1) : hash;
  if (!cleaned) return '';
  return (new URLSearchParams(cleaned).get('token') ?? '').trim();
}

/** Legacy query-token fallback for links from pre-fix unmerged branch builds. */
export function inviteTokenFromSearch(search: string): string {
  const cleaned = search.startsWith('?') ? search.slice(1) : search;
  if (!cleaned) return '';
  return (new URLSearchParams(cleaned).get('token') ?? '').trim();
}

/** Prefer the fragment token; fall back to a legacy query token when no fragment token exists. */
export function inviteTokenFromLocation(hash: string, search: string): string {
  return inviteTokenFromHash(hash) || inviteTokenFromSearch(search);
}

/** Remove a token from both query and fragment while preserving other URL parts. */
export function stripInviteToken(href: string): string {
  const url = new URL(href);
  let changed = false;
  if (url.searchParams.has('token')) {
    url.searchParams.delete('token');
    changed = true;
  }
  const rawHash = url.hash.startsWith('#') ? url.hash.slice(1) : url.hash;
  if (rawHash) {
    const hashParams = new URLSearchParams(rawHash);
    if (hashParams.has('token')) {
      hashParams.delete('token');
      changed = true;
      const remaining = hashParams.toString();
      url.hash = remaining ? `#${remaining}` : '';
    }
  }
  if (!changed) return href;
  return `${url.pathname}${url.search}${url.hash}`;
}

/** Build a copyable absolute invite link from the current page origin + API accept_path. */
export function resolveInviteLink(
  origin: string,
  invite: { accept_path: string; accept_url?: string | null },
): string {
  const absolute = invite.accept_url?.trim();
  if (absolute && /^https?:\/\//i.test(absolute)) return absolute;
  const base = origin.replace(/\/+$/, '');
  const path = invite.accept_path.startsWith('/')
    ? invite.accept_path
    : `/${invite.accept_path}`;
  return `${base}${path}`;
}

export function inviteEmailSummary(
  invite: { email: string; email_status: string; email_detail?: string | null },
): string {
  if (invite.email_status === 'sent') {
    return `Invite email sent to ${invite.email}. You can also copy the one-time link below.`;
  }
  if (invite.email_status === 'failed') {
    return `Email delivery failed${invite.email_detail ? ` (${invite.email_detail})` : ''}. Share the one-time link below instead.`;
  }
  if (invite.email_detail === 'no_public_base_url') {
    return 'Email was not sent because no trusted public base URL is configured. Share the one-time link below instead.';
  }
  return 'Email is not configured, so no email was sent. Share the one-time link below instead.';
}

export function validateAcceptInviteForm(input: {
  name: string;
  password: string;
  confirmPassword: string;
}): string | null {
  if (!input.name.trim()) return 'Enter your name.';
  if (input.password.length < 12) return 'Use at least 12 characters for your password.';
  if (input.password.length > 128) return 'Use at most 128 characters for your password.';
  if (input.password !== input.confirmPassword) {
    return 'The password and confirmation do not match.';
  }
  return null;
}
