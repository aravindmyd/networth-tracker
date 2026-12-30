import assert from 'node:assert/strict';
import test from 'node:test';
import {
  BILL_SORT_OPTIONS,
  CARD_COLUMNS_STORAGE_KEY,
  CARD_OPTIONAL_COLUMNS,
  CARD_SORT_OPTIONS,
  CREDIT_CARD_ISSUERS,
  DEFAULT_CARD_COLUMN_VISIBILITY,
  DEFAULT_CREDIT_CARD_STORAGE_KEY,
  OTHER_ISSUER_OPTION,
  OTHER_PAID_VIA_OPTION,
  PAID_VIA_APPS,
  billDueUrgency,
  billSortFromOption,
  billSortOptionValue,
  billStatusSortRank,
  billingYearOptions,
  cardAccessibleName,
  cardHasFeeWaiver,
  cardHistoryBills,
  cardSortFromOption,
  cardSortOptionValue,
  cardSpendingStats,
  cardStatusDisplayLabel,
  carryOverUnpaidBills,
  creditCardUtilization,
  defaultCardOwner,
  expenseCreditCardOptions,
  isCardVisibleInMonth,
  isPresetIssuer,
  isValidBillingMonth,
  loadCardColumnVisibility,
  loadDefaultCreditCardId,
  paidViaAppOptions,
  parseCardColumnVisibility,
  parseDefaultCreditCardId,
  resolveDefaultCreditCardId,
  saveCardColumnVisibility,
  saveDefaultCreditCardId,
  setBillingMonthPart,
  sortCreditCardBillRows,
  sortCreditCards,
  toggleSort,
  unpaidBillTotals,
} from '../src/creditCards.ts';

test('CREDIT_CARD_ISSUERS includes expected banks without duplicates', () => {
  const unique = new Set(CREDIT_CARD_ISSUERS);
  assert.equal(unique.size, CREDIT_CARD_ISSUERS.length);
  for (const bank of [
    'Axis Bank',
    'HDFC Bank',
    'ICICI Bank',
    'SBI Card',
    'Kotak Mahindra Bank',
    'HSBC',
    'American Express',
    'Equitas',
    'IndusInd Bank',
    'IDFC First Bank',
    'RBL Bank',
    'Standard Chartered',
    'Yes Bank',
    'Federal Bank',
    'AU Small Finance Bank',
    'OneCard',
    'PNB',
    'Slice',
  ]) {
    assert.ok(unique.has(bank), `missing issuer: ${bank}`);
  }
  assert.ok(!unique.has('Citi'));
  assert.ok(!unique.has(OTHER_ISSUER_OPTION));
});

test('isPresetIssuer matches preset banks and rejects custom or empty values', () => {
  assert.equal(isPresetIssuer('HDFC Bank'), true);
  assert.equal(isPresetIssuer('  Axis Bank  '), true);
  assert.equal(isPresetIssuer('OneCard'), true);
  assert.equal(isPresetIssuer('Local Co-op Bank'), false);
  assert.equal(isPresetIssuer('hdfc bank'), false);
  assert.equal(isPresetIssuer(''), false);
  assert.equal(isPresetIssuer('   '), false);
  assert.equal(isPresetIssuer(null), false);
  assert.equal(isPresetIssuer(undefined), false);
});

test('defaultCardOwner matches logged-in user case-insensitively among active owners', () => {
  const owners = [
    { name: 'Priya', active: true },
    { name: 'Aravind', active: true },
    { name: 'Inactive', active: false },
  ];
  assert.equal(defaultCardOwner(owners, 'aravind', 'Priya'), 'Aravind');
  assert.equal(defaultCardOwner(owners, '  PRIYA  ', 'Aravind'), 'Priya');
  assert.equal(defaultCardOwner(owners, 'inactive', 'Priya'), 'Priya');
});

test('defaultCardOwner falls back to defaultOwnerName then first active owner', () => {
  const owners = [
    { name: 'Old Member', active: false },
    { name: 'Priya', active: true },
    { name: 'Aravind', active: true },
  ];
  assert.equal(defaultCardOwner(owners, 'Unknown User', 'Aravind'), 'Aravind');
  assert.equal(defaultCardOwner(owners, 'Unknown User', 'Old Member'), 'Priya');
  assert.equal(defaultCardOwner(owners, null, ''), 'Priya');
  assert.equal(defaultCardOwner([{ name: 'Only Inactive', active: false }], 'Only Inactive'), '');
  assert.equal(defaultCardOwner([], 'Aravind', 'Priya'), '');
});

function makeCard(overrides = {}) {
  return {
    id: 1,
    household_id: 1,
    name: 'Alpha',
    issuer: 'Example Bank',
    last4: null,
    owner: null,
    credit_limit_paise: null,
    statement_day: 5,
    due_day: 15,
    annual_fee_paise: 0,
    fee_waiver_spend_paise: null,
    fee_renewal_month: null,
    has_statement_password: false,
    notes: null,
    status: 'active',
    closed_on: null,
    created_at: '2026-01-01T00:00:00Z',
    ...overrides,
  };
}

function makeBill(overrides = {}) {
  return {
    id: 1,
    household_id: 1,
    credit_card_id: 1,
    billing_month: '2026-12',
    statement_date: '2026-12-05',
    due_date: '2026-12-20',
    statement_amount_paise: 10000,
    paid_amount_paise: 0,
    paid_on: null,
    paid_via_app: null,
    paid_from_asset_id: null,
    status: 'unpaid',
    note: null,
    own_pocket_paise: 10000,
    splits: [],
    created_at: '2026-12-05T00:00:00Z',
    ...overrides,
  };
}

test('toggleSort toggles direction for the active column and starts ascending otherwise', () => {
  assert.deepEqual(toggleSort(null, 'card'), { key: 'card', direction: 'asc' });
  assert.deepEqual(toggleSort({ key: 'card', direction: 'asc' }, 'card'), {
    key: 'card',
    direction: 'desc',
  });
  assert.deepEqual(toggleSort({ key: 'card', direction: 'desc' }, 'due'), {
    key: 'due',
    direction: 'asc',
  });
});

test('billDueUrgency marks unpaid and partial bills urgent below 7 days and never paid bills', () => {
  assert.deepEqual(billDueUrgency(makeBill({ status: 'unpaid' }), 6), {
    days: 6,
    label: 'Due in 6 days',
    overdue: false,
    urgent: true,
  });
  assert.equal(billDueUrgency(makeBill({ status: 'unpaid' }), 7).urgent, false);
  assert.equal(billDueUrgency(makeBill({ status: 'partial' }), 0).urgent, true);
  assert.equal(billDueUrgency(makeBill({ status: 'partial' }), 0).label, 'Due today');
  assert.deepEqual(billDueUrgency(makeBill({ status: 'unpaid' }), -2), {
    days: -2,
    label: 'Overdue by 2 days',
    overdue: true,
    urgent: true,
  });
  assert.deepEqual(billDueUrgency(makeBill({ status: 'paid' }), 1), {
    days: 1,
    label: null,
    overdue: false,
    urgent: false,
  });
  assert.deepEqual(billDueUrgency(makeBill({ status: 'paid' }), -4), {
    days: -4,
    label: null,
    overdue: false,
    urgent: false,
  });
  assert.deepEqual(billDueUrgency(makeBill({ status: 'unpaid' }), null), {
    days: null,
    label: null,
    overdue: false,
    urgent: false,
  });
});

test('billStatusSortRank follows displayed status order without marking paid bills overdue', () => {
  assert.equal(billStatusSortRank(null), 4);
  assert.equal(billStatusSortRank(makeBill({ status: 'paid' }), -2), 3);
  assert.equal(billStatusSortRank(makeBill({ status: 'unpaid' }), -1), 0);
  assert.equal(billStatusSortRank(makeBill({ status: 'partial' }), -1), 0);
  assert.equal(billStatusSortRank(makeBill({ status: 'partial' }), 3), 1);
  assert.equal(billStatusSortRank(makeBill({ status: 'unpaid' }), 3), 2);
  assert.equal(billStatusSortRank(makeBill({ status: 'unpaid' }), 7), 2);
});

test('sortCreditCardBillRows preserves default unpaid-first order until a header is chosen', () => {
  const cards = [
    makeCard({ id: 1, name: 'Alpha', due_day: 20 }),
    makeCard({ id: 2, name: 'Bravo', due_day: 5 }),
    makeCard({ id: 3, name: 'Charlie', due_day: 25 }),
    makeCard({ id: 4, name: 'Delta', due_day: 15 }),
  ];
  const rows = [
    { card: cards[0], bill: makeBill({ id: 1, credit_card_id: 1, due_date: '2099-01-10', statement_date: '2098-12-20', status: 'unpaid' }) },
    { card: cards[1], bill: makeBill({ id: 2, credit_card_id: 2, due_date: '2000-01-05', statement_date: '1999-12-10', status: 'partial' }) },
    { card: cards[2], bill: makeBill({ id: 3, credit_card_id: 3, due_date: '2099-01-01', statement_date: '2099-01-01', status: 'paid' }) },
    { card: cards[3], bill: null },
  ];
  assert.deepEqual(
    sortCreditCardBillRows(rows, null, '2026-12').map((row) => row.card.name),
    ['Bravo', 'Alpha', 'Delta', 'Charlie'],
  );
  assert.deepEqual(
    sortCreditCardBillRows(rows, { key: 'card', direction: 'asc' }).map((row) => row.card.name),
    ['Alpha', 'Bravo', 'Charlie', 'Delta'],
  );
  assert.deepEqual(
    sortCreditCardBillRows(rows, { key: 'card', direction: 'desc' }).map((row) => row.card.name),
    ['Delta', 'Charlie', 'Bravo', 'Alpha'],
  );
  assert.deepEqual(
    sortCreditCardBillRows(rows, { key: 'statement', direction: 'asc' }).map((row) => row.card.name),
    ['Bravo', 'Alpha', 'Charlie', 'Delta'],
  );
  assert.deepEqual(
    sortCreditCardBillRows(rows, { key: 'statement', direction: 'desc' }).map((row) => row.card.name),
    ['Charlie', 'Alpha', 'Bravo', 'Delta'],
  );
  assert.deepEqual(
    sortCreditCardBillRows(rows, { key: 'due', direction: 'asc' }, '2026-12').map((row) => row.card.name),
    ['Bravo', 'Delta', 'Charlie', 'Alpha'],
  );
  assert.deepEqual(
    sortCreditCardBillRows(rows, { key: 'due', direction: 'desc' }, '2026-12').map((row) => row.card.name),
    ['Alpha', 'Charlie', 'Delta', 'Bravo'],
  );
  assert.deepEqual(
    sortCreditCardBillRows(rows, { key: 'status', direction: 'asc' }).map((row) => row.card.name),
    ['Bravo', 'Alpha', 'Charlie', 'Delta'],
  );
  assert.deepEqual(
    sortCreditCardBillRows(rows, { key: 'status', direction: 'desc' }).map((row) => row.card.name),
    ['Delta', 'Charlie', 'Alpha', 'Bravo'],
  );
});

test('sortCreditCards sorts by card name, statement/due day and status', () => {
  const cards = [
    makeCard({ id: 1, name: 'Alpha', statement_day: 20, due_day: 5, status: 'active' }),
    makeCard({ id: 2, name: 'Bravo', statement_day: null, due_day: 10, status: 'closed' }),
    makeCard({ id: 3, name: 'Charlie', statement_day: 5, due_day: 25, status: 'active' }),
  ];
  assert.deepEqual(sortCreditCards(cards, null).map((card) => card.name), [
    'Alpha',
    'Bravo',
    'Charlie',
  ]);
  assert.deepEqual(
    sortCreditCards(cards, { key: 'card', direction: 'desc' }).map((card) => card.name),
    ['Charlie', 'Bravo', 'Alpha'],
  );
  assert.deepEqual(
    sortCreditCards(cards, { key: 'billingDays', direction: 'asc' }).map((card) => card.name),
    ['Charlie', 'Alpha', 'Bravo'],
  );
  assert.deepEqual(
    sortCreditCards(cards, { key: 'billingDays', direction: 'desc' }).map((card) => card.name),
    ['Alpha', 'Charlie', 'Bravo'],
  );
});

test('sortCreditCards status ascending puts active cards before closed cards', () => {
  const cards = [
    makeCard({ id: 1, name: 'Alpha', status: 'closed' }),
    makeCard({ id: 2, name: 'Bravo', status: 'active' }),
    makeCard({ id: 3, name: 'Charlie', status: 'active' }),
  ];
  // Closed card status rank is 1; active rank is 0.
  assert.deepEqual(
    sortCreditCards(cards, { key: 'status', direction: 'asc' }).map((card) => card.name),
    ['Bravo', 'Charlie', 'Alpha'],
  );
  assert.deepEqual(
    sortCreditCards(cards, { key: 'status', direction: 'desc' }).map((card) => card.name),
    ['Alpha', 'Charlie', 'Bravo'],
  );
});

test('expenseCreditCardOptions keeps active cards and only the currently linked closed card', () => {
  const cards = [
    makeCard({ id: 1, name: 'Active One', status: 'active' }),
    makeCard({ id: 2, name: 'Closed One', status: 'closed' }),
    makeCard({ id: 3, name: 'Closed Two', status: 'closed' }),
    makeCard({ id: 4, name: 'Active Two', status: 'active' }),
  ];
  assert.deepEqual(
    expenseCreditCardOptions(cards, '').map((card) => card.name),
    ['Active One', 'Active Two'],
  );
  assert.deepEqual(
    expenseCreditCardOptions(cards, null).map((card) => card.name),
    ['Active One', 'Active Two'],
  );
  assert.deepEqual(
    expenseCreditCardOptions(cards, '2').map((card) => card.name),
    ['Active One', 'Closed One', 'Active Two'],
  );
  assert.deepEqual(
    expenseCreditCardOptions(cards, 3).map((card) => card.name),
    ['Active One', 'Closed Two', 'Active Two'],
  );
  assert.deepEqual(
    expenseCreditCardOptions(cards, 'not-a-number').map((card) => card.name),
    ['Active One', 'Active Two'],
  );
  assert.deepEqual(
    expenseCreditCardOptions(cards, 4).map((card) => card.name),
    ['Active One', 'Active Two'],
  );
});

test('cardStatusDisplayLabel includes the closed date when present', () => {
  assert.equal(cardStatusDisplayLabel({ status: 'active', closed_on: null }), 'Active');
  assert.equal(
    cardStatusDisplayLabel({ status: 'closed', closed_on: '2026-12-29' }),
    'Closed 29 Dec 2026',
  );
  assert.equal(cardStatusDisplayLabel({ status: 'closed', closed_on: null }), 'Closed');
});

test('cardSpendingStats aggregates total, YTD, selected month, paid and outstanding amounts', () => {
  const bills = [
    makeBill({
      id: 1,
      billing_month: '2025-12',
      statement_date: '2025-12-05',
      due_date: '2025-12-20',
      statement_amount_paise: 5000,
      paid_amount_paise: 5000,
      status: 'paid',
      own_pocket_paise: 5000,
      splits: [],
    }),
    makeBill({
      id: 2,
      billing_month: '2026-11',
      statement_date: '2026-11-05',
      due_date: '2026-11-20',
      statement_amount_paise: 10000,
      paid_amount_paise: 4000,
      status: 'partial',
      own_pocket_paise: 8000,
      splits: [{ id: 1, bill_id: 2, member_label: 'Others', amount_paise: 2000, reimbursed: false, note: null }],
    }),
    makeBill({
      id: 3,
      billing_month: '2026-12',
      statement_date: '2026-12-05',
      due_date: '2026-12-20',
      statement_amount_paise: 20000,
      paid_amount_paise: 20000,
      status: 'paid',
      own_pocket_paise: 17000,
      splits: [{ id: 2, bill_id: 3, member_label: 'Others', amount_paise: 3000, reimbursed: true, note: null }],
    }),
    makeBill({
      id: 4,
      billing_month: '2027-01',
      statement_date: '2027-01-05',
      due_date: '2027-01-20',
      statement_amount_paise: 4000,
      paid_amount_paise: 0,
      status: 'unpaid',
      own_pocket_paise: 4000,
      splits: [],
    }),
    makeBill({ id: 5, credit_card_id: 99, billing_month: '2026-12', statement_amount_paise: 999999 }),
  ];
  assert.deepEqual(cardSpendingStats(1, bills, '2026-12'), {
    billCount: 4,
    paidBillCount: 2,
    unpaidBillCount: 2,
    totalStatementPaise: 39000,
    ytdStatementPaise: 30000,
    selectedMonthStatementPaise: 20000,
    hasSelectedMonthBill: true,
    paidAmountPaise: 29000,
    outstandingPaise: 10000,
    averageStatementPaise: 9750,
    splitsTotalPaise: 5000,
    ownPocketTotalPaise: 34000,
    lastBill: bills[3],
  });
  const empty = cardSpendingStats(42, bills, '2026-12');
  assert.equal(empty.billCount, 0);
  assert.equal(empty.averageStatementPaise, null);
  assert.equal(empty.lastBill, null);
  assert.equal(empty.hasSelectedMonthBill, false);
});

test('cardHasFeeWaiver keeps cards with an annual fee or waiver spend target', () => {
  assert.equal(
    cardHasFeeWaiver({ annual_fee_paise: 200000, fee_waiver_spend_paise: null }),
    true,
  );
  assert.equal(
    cardHasFeeWaiver({ annual_fee_paise: 0, fee_waiver_spend_paise: 100000 }),
    true,
  );
  assert.equal(
    cardHasFeeWaiver({ annual_fee_paise: 200000, fee_waiver_spend_paise: 100000 }),
    true,
  );
  assert.equal(
    cardHasFeeWaiver({ annual_fee_paise: 0, fee_waiver_spend_paise: 0 }),
    false,
  );
  assert.equal(
    cardHasFeeWaiver({ annual_fee_paise: 0, fee_waiver_spend_paise: null }),
    false,
  );
});

test('carryOverUnpaidBills surfaces prior-month unpaid and partial bills only', () => {
  const cards = [makeCard({ id: 1 }), makeCard({ id: 2 })];
  const bills = [
    makeBill({
      id: 1,
      credit_card_id: 1,
      billing_month: '2026-11',
      due_date: '2026-11-20',
      status: 'unpaid',
      statement_amount_paise: 100000,
      paid_amount_paise: 0,
    }),
    makeBill({
      id: 2,
      credit_card_id: 2,
      billing_month: '2026-10',
      due_date: '2026-10-20',
      status: 'partial',
      statement_amount_paise: 200000,
      paid_amount_paise: 50000,
    }),
    makeBill({
      id: 3,
      credit_card_id: 1,
      billing_month: '2026-09',
      due_date: '2026-09-20',
      status: 'paid',
      statement_amount_paise: 300000,
      paid_amount_paise: 300000,
    }),
    makeBill({
      id: 4,
      credit_card_id: 1,
      billing_month: '2026-12',
      due_date: '2026-12-20',
      status: 'unpaid',
      statement_amount_paise: 400000,
      paid_amount_paise: 0,
    }),
    makeBill({
      id: 5,
      credit_card_id: 99,
      billing_month: '2026-11',
      due_date: '2026-11-20',
      status: 'unpaid',
    }),
  ];
  const result = carryOverUnpaidBills(bills, cards, '2026-12');
  assert.deepEqual(result.map((bill) => bill.id), [2, 1]);
});

test('unpaidBillTotals includes carry-over balances in unpaid total and pending count', () => {
  const rows = [
    {
      bill: makeBill({
        billing_month: '2026-11',
        status: 'unpaid',
        statement_amount_paise: 4520000,
        paid_amount_paise: 0,
      }),
    },
    {
      bill: makeBill({
        billing_month: '2026-12',
        status: 'partial',
        statement_amount_paise: 1000000,
        paid_amount_paise: 400000,
      }),
    },
    {
      bill: makeBill({
        billing_month: '2026-12',
        status: 'paid',
        statement_amount_paise: 500000,
        paid_amount_paise: 500000,
      }),
    },
    { bill: null },
  ];
  assert.deepEqual(unpaidBillTotals(rows), {
    unpaidTotalPaise: 4520000 + 600000,
    pendingCount: 2,
  });
});

test('creditCardUtilization uses all outstanding unpaid across active cards through the month', () => {
  const cards = [
    makeCard({ id: 1, status: 'active', credit_limit_paise: 10000000 }),
    makeCard({ id: 2, status: 'active', credit_limit_paise: 10000000 }),
    makeCard({ id: 3, status: 'closed', credit_limit_paise: 5000000 }),
    makeCard({ id: 4, status: 'active', credit_limit_paise: null }),
  ];
  const bills = [
    makeBill({
      id: 1,
      credit_card_id: 1,
      billing_month: '2026-11',
      status: 'unpaid',
      statement_amount_paise: 1000000,
      paid_amount_paise: 0,
    }),
    makeBill({
      id: 2,
      credit_card_id: 2,
      billing_month: '2026-10',
      status: 'partial',
      statement_amount_paise: 2000000,
      paid_amount_paise: 500000,
    }),
    makeBill({
      id: 3,
      credit_card_id: 1,
      billing_month: '2026-12',
      status: 'paid',
      statement_amount_paise: 3000000,
      paid_amount_paise: 3000000,
    }),
    makeBill({
      id: 4,
      credit_card_id: 1,
      billing_month: '2027-01',
      status: 'unpaid',
      statement_amount_paise: 9999999,
      paid_amount_paise: 0,
    }),
    makeBill({
      id: 5,
      credit_card_id: 3,
      billing_month: '2026-11',
      status: 'unpaid',
      statement_amount_paise: 9999999,
      paid_amount_paise: 0,
    }),
    makeBill({
      id: 6,
      credit_card_id: 4,
      billing_month: '2026-12',
      status: 'unpaid',
      statement_amount_paise: 9999999,
      paid_amount_paise: 0,
    }),
  ];
  const result = creditCardUtilization(cards, bills, '2026-12');
  assert.equal(result.totalLimitPaise, 20000000);
  assert.equal(result.unpaidOnLimitedCardsPaise, 2500000);
  assert.equal(result.pct, 12.5);
});

test('cardHistoryBills sorts newest first and stops closed cards at closure month', () => {
  const openCard = makeCard({ id: 1, status: 'active', closed_on: null });
  const closedCard = makeCard({ id: 1, status: 'closed', closed_on: '2026-11-25' });
  const bills = [
    makeBill({ id: 1, credit_card_id: 1, billing_month: '2026-09' }),
    makeBill({ id: 2, credit_card_id: 1, billing_month: '2026-12' }),
    makeBill({ id: 3, credit_card_id: 1, billing_month: '2026-11' }),
    makeBill({ id: 4, credit_card_id: 2, billing_month: '2026-12' }),
  ];
  assert.deepEqual(
    cardHistoryBills(openCard, bills).map((bill) => bill.billing_month),
    ['2026-12', '2026-11', '2026-09'],
  );
  assert.deepEqual(
    cardHistoryBills(closedCard, bills).map((bill) => bill.billing_month),
    ['2026-11', '2026-09'],
  );
});

test('cardAccessibleName reads ending in last4 instead of masked bullets', () => {
  assert.equal(
    cardAccessibleName({ name: 'HDFC Infinia', last4: '4821' }),
    'HDFC Infinia, ending in 4821',
  );
  assert.equal(cardAccessibleName({ name: 'HDFC Infinia', last4: null }), 'HDFC Infinia');
});

test('bill and card sort option helpers include default urgency and round-trip', () => {
  assert.ok(BILL_SORT_OPTIONS.some((option) => option.value === 'urgency'));
  assert.equal(BILL_SORT_OPTIONS[0].label, 'Urgency (default)');
  assert.ok(CARD_SORT_OPTIONS.some((option) => option.value === 'default'));
  assert.equal(billSortOptionValue(null), 'urgency');
  assert.equal(billSortFromOption('urgency'), null);
  assert.equal(billSortOptionValue({ key: 'due', direction: 'desc' }), 'due:desc');
  assert.deepEqual(billSortFromOption('due:desc'), { key: 'due', direction: 'desc' });
  assert.equal(billSortFromOption('unknown'), null);
  assert.equal(cardSortOptionValue(null), 'default');
  assert.equal(cardSortFromOption('default'), null);
  assert.deepEqual(cardSortFromOption('billingDays:asc'), {
    key: 'billingDays',
    direction: 'asc',
  });
  assert.equal(cardSortOptionValue({ key: 'status', direction: 'asc' }), 'status:asc');
  assert.equal(cardSortFromOption('card:sideways'), null);
});

test('isValidBillingMonth accepts valid YYYY-MM strings only', () => {
  assert.equal(isValidBillingMonth('2026-01'), true);
  assert.equal(isValidBillingMonth('2026-12'), true);
  assert.equal(isValidBillingMonth('2026-00'), false);
  assert.equal(isValidBillingMonth('2026-13'), false);
  assert.equal(isValidBillingMonth('2026-1'), false);
  assert.equal(isValidBillingMonth(''), false);
  assert.equal(isValidBillingMonth('2026-12-01'), false);
});

test('isCardVisibleInMonth keeps closed cards visible only in months prior to closure', () => {
  const active = makeCard({ id: 1, status: 'active', closed_on: null });
  const closed = makeCard({ id: 2, status: 'closed', closed_on: '2026-12-15' });
  const legacyClosed = makeCard({ id: 3, status: 'closed', closed_on: null });

  assert.equal(isCardVisibleInMonth(active, '2026-11'), true);
  assert.equal(isCardVisibleInMonth(active, '2026-12'), true);
  assert.equal(isCardVisibleInMonth(active, '2027-01'), true);

  assert.equal(isCardVisibleInMonth(closed, '2026-10'), true);
  assert.equal(isCardVisibleInMonth(closed, '2026-11'), true);
  assert.equal(isCardVisibleInMonth(closed, '2026-12'), false);
  assert.equal(isCardVisibleInMonth(closed, '2027-01'), false);

  assert.equal(isCardVisibleInMonth(legacyClosed, '2026-11'), false);
  assert.equal(isCardVisibleInMonth(legacyClosed, '2026-12'), false);
});

test('sortCreditCards sorts by issuer, limit, renewal month and annual fee with nulls last', () => {
  const cards = [
    makeCard({
      id: 1,
      name: 'Alpha',
      issuer: 'SBI Card',
      credit_limit_paise: 5000000,
      fee_renewal_month: 11,
      annual_fee_paise: 50000,
    }),
    makeCard({
      id: 2,
      name: 'Bravo',
      issuer: null,
      credit_limit_paise: null,
      fee_renewal_month: null,
      annual_fee_paise: 0,
    }),
    makeCard({
      id: 3,
      name: 'Charlie',
      issuer: 'Axis Bank',
      credit_limit_paise: 20000000,
      fee_renewal_month: 3,
      annual_fee_paise: 250000,
    }),
    makeCard({
      id: 4,
      name: 'Delta',
      issuer: 'HDFC Bank',
      credit_limit_paise: 10000000,
      fee_renewal_month: 6,
      annual_fee_paise: 100000,
    }),
  ];

  assert.deepEqual(
    sortCreditCards(cards, { key: 'issuer', direction: 'asc' }).map((c) => c.name),
    ['Charlie', 'Delta', 'Alpha', 'Bravo'],
  );
  assert.deepEqual(
    sortCreditCards(cards, { key: 'issuer', direction: 'desc' }).map((c) => c.name),
    ['Alpha', 'Delta', 'Charlie', 'Bravo'],
  );

  assert.deepEqual(
    sortCreditCards(cards, { key: 'limit', direction: 'asc' }).map((c) => c.name),
    ['Alpha', 'Delta', 'Charlie', 'Bravo'],
  );
  assert.deepEqual(
    sortCreditCards(cards, { key: 'limit', direction: 'desc' }).map((c) => c.name),
    ['Charlie', 'Delta', 'Alpha', 'Bravo'],
  );

  assert.deepEqual(
    sortCreditCards(cards, { key: 'renewal', direction: 'asc' }).map((c) => c.name),
    ['Charlie', 'Delta', 'Alpha', 'Bravo'],
  );
  assert.deepEqual(
    sortCreditCards(cards, { key: 'renewal', direction: 'desc' }).map((c) => c.name),
    ['Alpha', 'Delta', 'Charlie', 'Bravo'],
  );

  assert.deepEqual(
    sortCreditCards(cards, { key: 'annualFee', direction: 'asc' }).map((c) => c.name),
    ['Bravo', 'Alpha', 'Delta', 'Charlie'],
  );
  assert.deepEqual(
    sortCreditCards(cards, { key: 'annualFee', direction: 'desc' }).map((c) => c.name),
    ['Charlie', 'Delta', 'Alpha', 'Bravo'],
  );
});

test('cardSortFromOption and CARD_SORT_OPTIONS support issuer, limit, renewal and annualFee', () => {
  for (const opt of ['issuer:asc', 'limit:desc', 'renewal:asc', 'annualFee:desc']) {
    assert.ok(
      CARD_SORT_OPTIONS.some((option) => option.value === opt),
      `missing option: ${opt}`,
    );
    const parsed = cardSortFromOption(opt);
    assert.ok(parsed !== null);
    assert.equal(cardSortOptionValue(parsed), opt);
  }
  assert.equal(cardSortFromOption('unknown:asc'), null);
});

test('card column visibility persistence helpers handle valid, partial, corrupt and throwing storage', () => {
  assert.equal(CARD_OPTIONAL_COLUMNS.length, 4);
  assert.deepEqual(
    CARD_OPTIONAL_COLUMNS.map((column) => column.key),
    ['limit', 'billingDays', 'annualFee', 'pdfPassword'],
  );
  assert.deepEqual(parseCardColumnVisibility(null), DEFAULT_CARD_COLUMN_VISIBILITY);
  assert.deepEqual(parseCardColumnVisibility('not-json'), DEFAULT_CARD_COLUMN_VISIBILITY);
  assert.deepEqual(parseCardColumnVisibility('[]'), DEFAULT_CARD_COLUMN_VISIBILITY);
  assert.deepEqual(
    parseCardColumnVisibility(JSON.stringify({ pdfPassword: false, limit: 'bad', issuer: false, extra: false })),
    {
      ...DEFAULT_CARD_COLUMN_VISIBILITY,
      pdfPassword: false,
    },
  );

  const backing = new Map();
  const mockStorage = {
    getItem: (key) => (backing.has(key) ? backing.get(key) : null),
    setItem: (key, value) => backing.set(key, value),
  };
  const updated = { ...DEFAULT_CARD_COLUMN_VISIBILITY, annualFee: false, pdfPassword: false };
  saveCardColumnVisibility(updated, mockStorage);
  assert.ok(backing.has(CARD_COLUMNS_STORAGE_KEY));
  assert.deepEqual(loadCardColumnVisibility(mockStorage), updated);

  const throwingStorage = {
    getItem: () => {
      throw new Error('storage blocked');
    },
    setItem: () => {
      throw new Error('quota exceeded');
    },
  };
  assert.deepEqual(loadCardColumnVisibility(throwingStorage), DEFAULT_CARD_COLUMN_VISIBILITY);
  assert.doesNotThrow(() => saveCardColumnVisibility(updated, throwingStorage));
});

test('default credit card persistence helpers handle valid, invalid, clearing and throwing storage', () => {
  assert.equal(parseDefaultCreditCardId(null), null);
  assert.equal(parseDefaultCreditCardId(''), null);
  assert.equal(parseDefaultCreditCardId('0'), null);
  assert.equal(parseDefaultCreditCardId('-3'), null);
  assert.equal(parseDefaultCreditCardId('abc'), null);
  assert.equal(parseDefaultCreditCardId('12abc'), null);
  assert.equal(parseDefaultCreditCardId('42'), 42);
  assert.equal(parseDefaultCreditCardId(' 7 '), 7);

  const backing = new Map();
  const mockStorage = {
    getItem: (key) => (backing.has(key) ? backing.get(key) : null),
    setItem: (key, value) => backing.set(key, value),
    removeItem: (key) => backing.delete(key),
  };

  assert.equal(loadDefaultCreditCardId(mockStorage), null);
  saveDefaultCreditCardId(15, mockStorage);
  assert.equal(backing.get(DEFAULT_CREDIT_CARD_STORAGE_KEY), '15');
  assert.equal(loadDefaultCreditCardId(mockStorage), 15);

  saveDefaultCreditCardId(null, mockStorage);
  assert.equal(backing.has(DEFAULT_CREDIT_CARD_STORAGE_KEY), false);
  assert.equal(loadDefaultCreditCardId(mockStorage), null);

  const throwingStorage = {
    getItem: () => {
      throw new Error('storage blocked');
    },
    setItem: () => {
      throw new Error('quota exceeded');
    },
    removeItem: () => {
      throw new Error('storage blocked');
    },
  };
  assert.equal(loadDefaultCreditCardId(throwingStorage), null);
  assert.doesNotThrow(() => saveDefaultCreditCardId(15, throwingStorage));
  assert.doesNotThrow(() => saveDefaultCreditCardId(null, throwingStorage));
});

test('resolveDefaultCreditCardId falls back to null when card is closed or missing', () => {
  const cards = [
    { id: 1, status: 'active' },
    { id: 2, status: 'closed' },
  ];
  assert.equal(resolveDefaultCreditCardId(cards, 1), 1);
  assert.equal(resolveDefaultCreditCardId(cards, 2), null);
  assert.equal(resolveDefaultCreditCardId(cards, 999), null);
  assert.equal(resolveDefaultCreditCardId(cards, null), null);
});

test('billingYearOptions covers dynamic range and includes selected and historical bill years', () => {
  const years = billingYearOptions('2026-12', '2026-12', []);
  assert.equal(years[0], 2020);
  assert.equal(years[years.length - 1], 2028);
  assert.equal(years.length, 9);

  const withHistorical = billingYearOptions('2026-12', '2019-03', [
    { billing_month: '2015-08' },
    { billing_month: '2030-01' },
    { billing_month: '2026-11' },
    { billing_month: 'invalid' },
  ]);
  assert.ok(withHistorical.includes(2015));
  assert.ok(withHistorical.includes(2019));
  assert.ok(withHistorical.includes(2020));
  assert.ok(withHistorical.includes(2028));
  assert.ok(withHistorical.includes(2030));
  assert.deepEqual(
    withHistorical,
    [...withHistorical].sort((a, b) => a - b),
  );
  assert.equal(new Set(withHistorical).size, withHistorical.length);
});

test('setBillingMonthPart updates month or year safely', () => {
  assert.equal(setBillingMonthPart('2026-12', 'month', '03'), '2026-03');
  assert.equal(setBillingMonthPart('2026-12', 'year', '2024'), '2024-12');
  assert.equal(setBillingMonthPart('2026-12', 'month', '13'), '2026-12');
  assert.equal(setBillingMonthPart('2026-12', 'month', '00'), '2026-12');
  assert.equal(setBillingMonthPart('2026-12', 'month', '3'), '2026-12');
  assert.equal(setBillingMonthPart('2026-12', 'year', '24'), '2026-12');
  assert.equal(setBillingMonthPart('bad-value', 'month', '03'), 'bad-value');
});

test('paidViaAppOptions preserves presets, appends sorted unique custom apps, and ignores blanks/Other', () => {
  const options = paidViaAppOptions([
    { paid_via_app: 'CRED' },
    { paid_via_app: 'cred' },
    { paid_via_app: '  CheQ Custom  ' },
    { paid_via_app: 'bank app' },
    { paid_via_app: '   ' },
    { paid_via_app: '' },
    { paid_via_app: null },
    { paid_via_app: 'Other' },
    { paid_via_app: '  other  ' },
    { paid_via_app: OTHER_PAID_VIA_OPTION },
    { paid_via_app: 'Amazon Pay' },
  ]);

  assert.deepEqual(options, [
    ...PAID_VIA_APPS,
    'Amazon Pay',
    'CheQ Custom',
    'CRED',
  ]);
});

test('paidViaAppOptions supports custom preset list and empty bills', () => {
  assert.deepEqual(paidViaAppOptions([]), [...PAID_VIA_APPS]);
  assert.deepEqual(
    paidViaAppOptions(
      [{ paid_via_app: 'Zeta' }, { paid_via_app: 'alpha' }, { paid_via_app: 'Custom A' }],
      ['Alpha', 'Beta'],
    ),
    ['Alpha', 'Beta', 'Custom A', 'Zeta'],
  );
});
