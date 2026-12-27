// Pure helpers for household invites and member access UI.

export type HouseholdRole = 'owner' | 'member';

export function isOwnerRole(role: string | null | undefined): boolean {
  return role === 'owner';
}

export function isValidEmail(value: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim());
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
