import test from 'node:test';
import assert from 'node:assert/strict';
import {
  countUpcomingAttention,
  groupUpcomingItems,
  upcomingBadgeAriaLabel,
  upcomingDueLabel,
  upcomingGroup,
  upcomingHref,
  upcomingSeverity,
} from '../src/upcoming.ts';

function makeItem(overrides = {}) {
  return {
    kind: 'emi',
    source_id: 1,
    title: 'Home Loan EMI',
    due_date: '2026-12-30',
    days_until: 3,
    overdue: false,
    amount_paise: 5000000,
    loan_id: 1,
    policy_id: null,
    ...overrides,
  };
}

test('upcomingGroup buckets items consistently within 30 days', () => {
  assert.equal(upcomingGroup(makeItem({ overdue: true, days_until: -2 })), 'Overdue');
  assert.equal(upcomingGroup(makeItem({ overdue: false, days_until: -1 })), 'Overdue');
  assert.equal(upcomingGroup(makeItem({ overdue: false, days_until: 0 })), 'Next 7 days');
  assert.equal(upcomingGroup(makeItem({ overdue: false, days_until: 7 })), 'Next 7 days');
  assert.equal(upcomingGroup(makeItem({ overdue: false, days_until: 8 })), 'Next 30 days');
  assert.equal(upcomingGroup(makeItem({ overdue: false, days_until: 30 })), 'Next 30 days');
  assert.equal(upcomingGroup(makeItem({ overdue: false, days_until: 31 })), null);
});

test('upcomingSeverity maps overdue, soon and normal tones', () => {
  assert.equal(upcomingSeverity(makeItem({ overdue: true, days_until: 0 })), 'overdue');
  assert.equal(upcomingSeverity(makeItem({ overdue: false, days_until: -3 })), 'overdue');
  assert.equal(upcomingSeverity(makeItem({ overdue: false, days_until: 0 })), 'soon');
  assert.equal(upcomingSeverity(makeItem({ overdue: false, days_until: 7 })), 'soon');
  assert.equal(upcomingSeverity(makeItem({ overdue: false, days_until: 8 })), 'normal');
  assert.equal(upcomingSeverity(makeItem({ overdue: false, days_until: 45 })), 'normal');
});

test('upcomingDueLabel formats singular, plural, today and tomorrow', () => {
  assert.equal(upcomingDueLabel({ days_until: -1 }), 'Overdue by 1 day');
  assert.equal(upcomingDueLabel({ days_until: -5 }), 'Overdue by 5 days');
  assert.equal(upcomingDueLabel({ days_until: 0 }), 'Due today');
  assert.equal(upcomingDueLabel({ days_until: 1 }), 'Due tomorrow');
  assert.equal(upcomingDueLabel({ days_until: 14 }), 'Due in 14 days');
});

test('upcomingHref links to loan, insurance policy, or asset detail', () => {
  assert.equal(upcomingHref({ loan_id: 42, policy_id: null }), '/loans/42');
  assert.equal(upcomingHref({ loan_id: null, policy_id: 9 }), '/insurance');
  assert.equal(upcomingHref({ loan_id: null, policy_id: null, asset_id: 7 }), '/assets/7');
  assert.equal(upcomingHref({ loan_id: null, policy_id: null }), null);
});

test('groupUpcomingItems orders groups and drops items beyond 30 days', () => {
  const items = [
    makeItem({ source_id: 4, days_until: 45, title: 'Later item' }),
    makeItem({ source_id: 3, days_until: 15, title: 'Month item' }),
    makeItem({ source_id: 2, days_until: 2, title: 'Week item' }),
    makeItem({ source_id: 1, days_until: -4, overdue: true, title: 'Late item' }),
  ];

  const groups = groupUpcomingItems(items);
  assert.deepEqual(
    groups.map((g) => g.label),
    ['Overdue', 'Next 7 days', 'Next 30 days'],
  );
  assert.equal(groups.flatMap((g) => g.items).length, 3);
});

test('countUpcomingAttention tallies overdue, next 7 and next 30 excluding beyond 30', () => {
  const items = [
    makeItem({ overdue: true, days_until: -5 }),
    makeItem({ overdue: false, days_until: -1 }),
    makeItem({ overdue: false, days_until: 0 }),
    makeItem({ overdue: false, days_until: 7 }),
    makeItem({ overdue: false, days_until: 8 }),
    makeItem({ overdue: false, days_until: 30 }),
    makeItem({ overdue: false, days_until: 31 }),
  ];

  assert.deepEqual(countUpcomingAttention(items), {
    total: 6,
    overdue: 2,
    next7: 2,
    next30: 2,
  });
});

test('upcomingBadgeAriaLabel describes count and overdue state accessibly', () => {
  assert.equal(upcomingBadgeAriaLabel({ total: 0, overdue: 0 }), 'Notifications');
  assert.equal(upcomingBadgeAriaLabel({ total: 3, overdue: 0 }), 'Notifications (3 due)');
  assert.equal(
    upcomingBadgeAriaLabel({ total: 3, overdue: 1 }),
    'Notifications (3 due, 1 overdue)',
  );
});
