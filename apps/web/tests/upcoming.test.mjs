import test from 'node:test';
import assert from 'node:assert/strict';
import {
  countUpcomingAttention,
  filterDismissedUpcoming,
  groupUpcomingItems,
  notificationItemKey,
  selectUpcomingAttention,
  uniqueUpcomingItems,
  upcomingBadgeAriaLabel,
  upcomingDueLabel,
  upcomingGroup,
  upcomingHref,
  upcomingItemId,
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

test('upcomingHref links to loan, insurance policy, asset detail, or credit cards', () => {
  assert.equal(upcomingHref({ loan_id: 42, policy_id: null }), '/loans/42');
  assert.equal(upcomingHref({ loan_id: null, policy_id: 9 }), '/insurance');
  assert.equal(upcomingHref({ loan_id: null, policy_id: null, asset_id: 7 }), '/assets/7');
  assert.equal(
    upcomingHref({ loan_id: null, policy_id: null, credit_card_id: 3 }),
    '/credit-cards',
  );
  assert.equal(
    upcomingHref({ loan_id: null, policy_id: null, kind: 'credit_card_bill' }),
    '/credit-cards',
  );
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

test('uniqueUpcomingItems deduplicates by kind, source and due date', () => {
  const first = makeItem({ source_id: 7, title: 'Home Loan EMI' });
  const duplicate = makeItem({ source_id: 7, title: 'Home Loan EMI duplicate' });
  const nextMonth = makeItem({
    source_id: 7,
    due_date: '2027-01-30',
    days_until: 34,
    title: 'Home Loan EMI next',
  });
  const otherKind = makeItem({
    kind: 'loan_maturity',
    source_id: 7,
    title: 'Home Loan closing',
  });

  assert.equal(upcomingItemId(first), 'emi:7:2026-12-30');
  const unique = uniqueUpcomingItems([first, duplicate, nextMonth, otherKind]);
  assert.deepEqual(
    unique.map((item) => item.title),
    ['Home Loan EMI', 'Home Loan EMI next', 'Home Loan closing'],
  );
});

test('selectUpcomingAttention orders overdue first, dedupes, limits and drops beyond 30 days', () => {
  const items = [
    makeItem({ kind: 'loan_maturity', source_id: 9, days_until: 45, title: 'Later' }),
    makeItem({ kind: 'loan_maturity', source_id: 8, days_until: 20, title: 'Month item' }),
    makeItem({ kind: 'insurance_premium', source_id: 6, days_until: 6, title: 'Week item' }),
    makeItem({ kind: 'emi', source_id: 5, days_until: -1, overdue: true, title: 'Late one' }),
    makeItem({ kind: 'emi', source_id: 4, days_until: -6, overdue: true, title: 'Late two' }),
    makeItem({ kind: 'emi', source_id: 4, days_until: -6, overdue: true, title: 'Late duplicate' }),
    makeItem({ kind: 'insurance_premium', source_id: 3, days_until: 2, title: 'Due today-ish' }),
    makeItem({ kind: 'loan_maturity', source_id: 2, days_until: 28, title: 'Month later' }),
  ];

  const top = selectUpcomingAttention(items);

  assert.deepEqual(
    top.map((item) => item.title),
    ['Late two', 'Late one', 'Due today-ish', 'Week item', 'Month item'],
  );
  assert.equal(selectUpcomingAttention(items, 2).length, 2);
  assert.equal(selectUpcomingAttention(items, 0).length, 0);
  assert.deepEqual(selectUpcomingAttention([]), []);
});

test('upcomingBadgeAriaLabel describes count and overdue state accessibly', () => {
  assert.equal(upcomingBadgeAriaLabel({ total: 0, overdue: 0 }), 'Notifications');
  assert.equal(upcomingBadgeAriaLabel({ total: 3, overdue: 0 }), 'Notifications (3 due)');
  assert.equal(
    upcomingBadgeAriaLabel({ total: 3, overdue: 1 }),
    'Notifications (3 due, 1 overdue)',
  );
});

test('notificationItemKey matches backend kind:entity_type:entity_id:due_date format', () => {
  assert.equal(
    notificationItemKey({
      kind: 'emi',
      source_type: 'loan',
      source_id: 12,
      due_date: '2027-01-05',
    }),
    'emi:loan:12:2027-01-05',
  );
  assert.equal(
    notificationItemKey({
      kind: 'insurance_premium',
      source_id: 9,
      due_date: '2027-02-01',
    }),
    'insurance_premium:insurance_policy:9:2027-02-01',
  );
  assert.equal(
    notificationItemKey({
      kind: 'stale_valuation',
      source_type: 'asset',
      source_id: 7,
      due_date: null,
      period: '2026-12',
    }),
    'stale_valuation:asset:7:2026-12',
  );
  assert.equal(
    notificationItemKey({
      kind: 'valuation',
      source_id: 4,
      due_date: null,
      period: null,
    }),
    'valuation:asset:4:none',
  );
  assert.equal(
    notificationItemKey({
      kind: 'credit_card_bill',
      source_id: 15,
      due_date: '2027-01-20',
    }),
    'credit_card_bill:credit_card_bill:15:2027-01-20',
  );
});

test('filterDismissedUpcoming removes dismissed keys and keeps rescheduled due dates', () => {
  const first = makeItem({ source_type: 'loan', source_id: 12, due_date: '2027-01-05' });
  const rescheduled = makeItem({ source_type: 'loan', source_id: 12, due_date: '2027-01-12' });
  const premium = makeItem({
    kind: 'insurance_premium',
    source_type: 'insurance_policy',
    source_id: 3,
    due_date: '2027-01-09',
  });
  const dismissed = new Set(['emi:loan:12:2027-01-05']);

  assert.deepEqual(
    filterDismissedUpcoming([first, rescheduled, premium], dismissed),
    [rescheduled, premium],
  );
  assert.equal(filterDismissedUpcoming([first, premium], new Set()).length, 2);
});
