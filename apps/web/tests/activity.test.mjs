import test from 'node:test';
import assert from 'node:assert/strict';
import {
  activityActionGroup,
  activityActors,
  filterActivityItems,
  groupActivityByDate,
} from '../src/activity.ts';

function makeActivity(overrides = {}) {
  return {
    id: 1,
    action: 'asset.updated',
    actor: 'Aravind',
    entity_id: 10,
    entity_type: 'asset',
    occurred_at: '2026-12-27T10:00:00Z',
    source: 'web',
    summary: 'Updated HDFC savings account',
    ...overrides,
  };
}

test('activityActionGroup categorizes actions cleanly', () => {
  assert.equal(activityActionGroup('asset.created'), 'assets');
  assert.equal(activityActionGroup('business.transaction_updated'), 'assets');
  assert.equal(activityActionGroup('investment.recorded'), 'assets');
  assert.equal(activityActionGroup('metal_rate.refreshed'), 'assets');
  assert.equal(activityActionGroup('loan.payment'), 'loans');
  assert.equal(activityActionGroup('loan.prepayment_reversed'), 'loans');
  assert.equal(activityActionGroup('insurance.updated'), 'insurance');
  assert.equal(activityActionGroup('policy.created'), 'insurance');
  assert.equal(activityActionGroup('premium.paid'), 'insurance');
  assert.equal(activityActionGroup('snapshot.generated'), 'snapshots');
  assert.equal(activityActionGroup('household.updated'), 'household');
  assert.equal(activityActionGroup('owner.created'), 'household');
  assert.equal(activityActionGroup('user.role_changed'), 'household');
  assert.equal(activityActionGroup('invite.accepted'), 'household');
  assert.equal(activityActionGroup('view.created'), 'household');
  assert.equal(activityActionGroup('agent.token_created'), 'household');
  assert.equal(activityActionGroup('oauth.client_authorized'), 'household');
  assert.equal(activityActionGroup('auth.password_reset_completed'), 'household');
  assert.equal(activityActionGroup('income.updated'), 'household');
  assert.equal(activityActionGroup('import.completed'), 'household');
  assert.equal(activityActionGroup('document.uploaded'), 'other');
  assert.equal(activityActionGroup('reminders.run'), 'other');
  assert.equal(activityActionGroup(''), 'other');
  assert.equal(activityActionGroup('  LOAN.CLOSED  '), 'loans');
});

test('activityActors returns unique sorted non-empty actors', () => {
  const items = [
    makeActivity({ id: 1, actor: 'Priya' }),
    makeActivity({ id: 2, actor: 'Aravind' }),
    makeActivity({ id: 3, actor: '  Priya ' }),
    makeActivity({ id: 4, actor: null }),
    makeActivity({ id: 5, actor: '   ' }),
  ];
  assert.deepEqual(activityActors(items), ['Aravind', 'Priya']);
});

test('filterActivityItems filters by query, group, and actor', () => {
  const items = [
    makeActivity({
      id: 1,
      action: 'asset.updated',
      actor: 'Aravind',
      summary: 'Updated HDFC savings account',
    }),
    makeActivity({
      id: 2,
      action: 'loan.payment',
      actor: 'Priya',
      summary: 'Paid home loan EMI',
    }),
    makeActivity({
      id: 3,
      action: 'policy.created',
      actor: 'Agent Bot',
      summary: 'Added term life policy',
      source: 'agent',
    }),
  ];

  assert.equal(
    filterActivityItems(items, { query: '', group: 'all', actor: '' }).length,
    3,
  );
  assert.deepEqual(
    filterActivityItems(items, { query: 'home loan', group: 'all', actor: '' }).map((i) => i.id),
    [2],
  );
  assert.deepEqual(
    filterActivityItems(items, { query: 'policy.created', group: 'all', actor: '' }).map((i) => i.id),
    [3],
  );
  assert.deepEqual(
    filterActivityItems(items, { query: 'agent bot', group: 'all', actor: '' }).map((i) => i.id),
    [3],
  );
  assert.deepEqual(
    filterActivityItems(items, { query: '', group: 'loans', actor: '' }).map((i) => i.id),
    [2],
  );
  assert.deepEqual(
    filterActivityItems(items, { query: '', group: 'all', actor: 'Priya' }).map((i) => i.id),
    [2],
  );
  assert.deepEqual(
    filterActivityItems(items, { query: 'updated', group: 'assets', actor: 'Aravind' }).map(
      (i) => i.id,
    ),
    [1],
  );
  assert.deepEqual(
    filterActivityItems(items, { query: 'updated', group: 'loans', actor: '' }),
    [],
  );
});

test('groupActivityByDate groups chronologically with Today, Yesterday, and en-IN labels', () => {
  const items = [
    makeActivity({ id: 1, occurred_at: '2026-12-20T06:00:00Z', summary: 'Older entry' }),
    makeActivity({ id: 2, occurred_at: '2026-12-27T08:00:00Z', summary: 'Earlier today' }),
    makeActivity({ id: 3, occurred_at: '2026-12-27T11:30:00Z', summary: 'Latest today' }),
    // 2026-12-25T20:00:00Z is 2026-12-26 01:30 IST (Yesterday relative to 2026-12-27)
    makeActivity({ id: 4, occurred_at: '2026-12-25T20:00:00Z', summary: 'Yesterday in IST' }),
    makeActivity({ id: 5, occurred_at: 'not-a-date', summary: 'Unknown date' }),
  ];

  const groups = groupActivityByDate(items, '2026-12-27');
  assert.deepEqual(
    groups.map((g) => ({ dateKey: g.dateKey, label: g.label, ids: g.items.map((i) => i.id) })),
    [
      { dateKey: '2026-12-27', label: 'Today', ids: [3, 2] },
      { dateKey: '2026-12-26', label: 'Yesterday', ids: [4] },
      { dateKey: '2026-12-20', label: '20 Dec 2026', ids: [1] },
      { dateKey: 'unknown', label: 'Earlier', ids: [5] },
    ],
  );
});
