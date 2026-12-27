import test from 'node:test';
import assert from 'node:assert/strict';
import {
  inviteEmailSummary,
  inviteTokenFromHash,
  inviteTokenFromLocation,
  inviteTokenFromSearch,
  isOwnerRole,
  isValidEmail,
  resolveInviteLink,
  stripInviteToken,
  validateAcceptInviteForm,
} from '../src/invite.ts';

test('owner role check', () => {
  assert.equal(isOwnerRole('owner'), true);
  assert.equal(isOwnerRole('member'), false);
  assert.equal(isOwnerRole(undefined), false);
});

test('email validation', () => {
  assert.equal(isValidEmail('member@example.com'), true);
  assert.equal(isValidEmail('  member@example.com '), true);
  assert.equal(isValidEmail('not-an-email'), false);
  assert.equal(isValidEmail('a@b'), false);
});

test('invite link uses trusted absolute url when present and origin fallback otherwise', () => {
  assert.equal(
    resolveInviteLink('http://localhost:5173', {
      accept_path: '/accept-invite#token=abc',
      accept_url: 'https://wealth.example.com/accept-invite#token=abc',
    }),
    'https://wealth.example.com/accept-invite#token=abc',
  );
  assert.equal(
    resolveInviteLink('http://localhost:5173/', {
      accept_path: '/accept-invite#token=abc',
      accept_url: '/accept-invite#token=abc',
    }),
    'http://localhost:5173/accept-invite#token=abc',
  );
  assert.equal(
    resolveInviteLink('http://localhost:5173', {
      accept_path: 'accept-invite#token=abc',
      accept_url: '',
    }),
    'http://localhost:5173/accept-invite#token=abc',
  );
});

test('invite email summaries describe sent, failed and skipped states without leaking tokens', () => {
  const sent = inviteEmailSummary({
    email: 'a@example.com',
    email_status: 'sent',
    email_detail: null,
  });
  assert.match(sent, /sent to a@example\.com/);
  const failed = inviteEmailSummary({
    email: 'a@example.com',
    email_status: 'failed',
    email_detail: 'timeout',
  });
  assert.match(failed, /failed \(timeout\)/);
  const skipped = inviteEmailSummary({
    email: 'a@example.com',
    email_status: 'skipped',
    email_detail: 'not_configured',
  });
  assert.match(skipped, /not configured/);
  const noBaseUrl = inviteEmailSummary({
    email: 'a@example.com',
    email_status: 'skipped',
    email_detail: 'no_public_base_url',
  });
  assert.match(noBaseUrl, /public base URL/);
  assert.doesNotMatch(noBaseUrl, /is not configured/);
  for (const text of [sent, failed, skipped, noBaseUrl]) {
    assert.ok(!text.includes('token'));
  }
});

test('accept invite form validation', () => {
  const ok = validateAcceptInviteForm({
    name: 'Family Member',
    password: 'LedgerVault#2026',
    confirmPassword: 'LedgerVault#2026',
  });
  assert.equal(ok, null);
  assert.equal(
    validateAcceptInviteForm({
      name: ' ',
      password: 'LedgerVault#2026',
      confirmPassword: 'LedgerVault#2026',
    }),
    'Enter your name.',
  );
  assert.match(
    validateAcceptInviteForm({
      name: 'Family Member',
      password: 'short',
      confirmPassword: 'short',
    }) ?? '',
    /at least 12/,
  );
  assert.match(
    validateAcceptInviteForm({
      name: 'Family Member',
      password: 'LedgerVault#2026',
      confirmPassword: 'Different#2026',
    }) ?? '',
    /do not match/,
  );
  assert.match(
    validateAcceptInviteForm({
      name: 'Family Member',
      password: 'A#1' + 'x'.repeat(130),
      confirmPassword: 'A#1' + 'x'.repeat(130),
    }) ?? '',
    /at most 128/,
  );
});


test('invite token is read from the URL fragment and scrubbed safely', () => {
  assert.equal(inviteTokenFromHash('#token=secret-token-value'), 'secret-token-value');
  assert.equal(inviteTokenFromHash('token=encoded%2Btoken'), 'encoded+token');
  assert.equal(inviteTokenFromHash('#'), '');
  assert.equal(inviteTokenFromHash(''), '');
  assert.equal(
    stripInviteToken('http://localhost:5173/accept-invite#token=secret-token-value'),
    '/accept-invite',
  );
  assert.equal(
    stripInviteToken('http://localhost:5173/accept-invite?next=%2Fassets#token=secret&keep=1'),
    '/accept-invite?next=%2Fassets#keep=1',
  );
  assert.equal(
    stripInviteToken('http://localhost:5173/accept-invite?token=legacy&next=%2Fassets'),
    '/accept-invite?next=%2Fassets',
  );
  assert.equal(
    stripInviteToken('http://localhost:5173/accept-invite?next=%2Fassets#section'),
    'http://localhost:5173/accept-invite?next=%2Fassets#section',
  );
});


test('invite token prefers fragment and falls back to legacy query token', () => {
  assert.equal(inviteTokenFromLocation('#token=fragment-token', '?token=query-token'), 'fragment-token');
  assert.equal(inviteTokenFromLocation('', '?token=legacy-query-token'), 'legacy-query-token');
  assert.equal(inviteTokenFromLocation('#', '?next=%2Fassets&token=legacy-query-token'), 'legacy-query-token');
  assert.equal(inviteTokenFromSearch('?token=legacy-query-token&next=%2F'), 'legacy-query-token');
  assert.equal(inviteTokenFromSearch('?next=%2F'), '');
  assert.equal(inviteTokenFromLocation('', ''), '');
});
