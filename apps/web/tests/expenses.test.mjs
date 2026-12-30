import assert from 'node:assert/strict';
import test from 'node:test';
import {
  DEFAULT_PAYMENT_METHOD_STORAGE_KEY,
  addDaysIso,
  addMonthsClampedIso,
  buildCalendarTotalsMap,
  buildCombinedExpenseRows,
  buildExpenseCalendarRange,
  buildMoneyFlowSegments,
  canCreateExpenseCategory,
  expenseCategoryColor,
  filterEntriesForScope,
  filterExpenseCategories,
  formatCalendarDayTotal,
  formatCompactInr,
  formatExpenseCalendarDate,
  formatExpenseCalendarPeriodLabel,
  formatExpenseCalendarShortDate,
  formatPctOfIncome,
  isBusinessAsset,
  isExpenseBucket,
  isExpensePaymentMethod,
  isValidIsoDate,
  loadDefaultPaymentMethod,
  monthCalendarDatesIso,
  parseDefaultPaymentMethod,
  reportExpenseDefaultDate,
  saveDefaultPaymentMethod,
  shiftExpenseCalendarAnchor,
  shiftMonthKey,
  sortEntriesByDateDesc,
  startOfWeekIso,
  suggestExpenseCategoryId,
  sumEntryAmounts,
  weekDatesIso,
} from '../src/expenses.ts';

function baseSummary(overrides = {}) {
  return {
    month: '2026-12',
    scope: 'month',
    owner: null,
    income_paise: 100000,
    needs_paise: 30000,
    wants_paise: 15000,
    spent_paise: 45000,
    insurance_paise: 5000,
    loan_repayment_paise: 20000,
    invested_paise: 20000,
    total_outflow_paise: 90000,
    cash_in_hand_paise: 10000,
    excluded_loan_paise: 0,
    excluded_investment_paise: 0,
    excluded_other_paise: 0,
    expense_count: 3,
    total_expense_count: 3,
    needs_pct: 30,
    wants_pct: 15,
    spent_pct: 45,
    insurance_pct: 5,
    loan_repayment_pct: 20,
    invested_pct: 20,
    cash_in_hand_pct: 10,
    by_category: [],
    top_categories: [],
    ...overrides,
  };
}

test('shiftMonthKey wraps year boundaries cleanly', () => {
  assert.equal(shiftMonthKey('2026-01', -1), '2025-12');
  assert.equal(shiftMonthKey('2026-12', 1), '2027-01');
  assert.equal(shiftMonthKey('2026-06', 2), '2026-08');
});

test('calendar date helpers do UTC-safe day and month arithmetic', () => {
  assert.equal(addDaysIso('2026-12-31', 1), '2027-01-01');
  assert.equal(addDaysIso('2024-03-01', -1), '2024-02-29');
  assert.equal(addMonthsClampedIso('2026-01-31', 1), '2026-02-28');
  assert.equal(addMonthsClampedIso('2024-01-31', 1), '2024-02-29');
  assert.equal(addMonthsClampedIso('2026-03-31', -1), '2026-02-28');
  assert.equal(addMonthsClampedIso('2026-12-29', 1), '2027-01-29');
});

test('week and month grids start on Monday and cover complete weeks', () => {
  assert.equal(startOfWeekIso('2026-12-29'), '2026-12-28');
  assert.equal(startOfWeekIso('2027-01-03'), '2026-12-28');
  assert.deepEqual(weekDatesIso('2026-12-31'), [
    '2026-12-28',
    '2026-12-29',
    '2026-12-30',
    '2026-12-31',
    '2027-01-01',
    '2027-01-02',
    '2027-01-03',
  ]);

  const december = monthCalendarDatesIso('2026-12');
  assert.equal(december.length, 35);
  assert.equal(december[0], '2026-11-30');
  assert.equal(december.at(-1), '2027-01-03');
  assert.ok(december.includes('2026-12-01'));
  assert.ok(december.includes('2026-12-31'));
  assert.ok(!december.includes('2027-01-04'));

  const february = monthCalendarDatesIso('2027-02');
  assert.equal(february.length % 7, 0);
  assert.equal(february[0], '2027-02-01');
  assert.equal(february.at(-1), '2027-02-28');
  assert.deepEqual(monthCalendarDatesIso('2026-13'), []);
});

test('calendar ranges, navigation and labels follow the active view', () => {
  const monthRange = buildExpenseCalendarRange('month', '2026-12-29');
  assert.equal(monthRange.date_from, '2026-11-30');
  assert.equal(monthRange.date_to, '2027-01-03');
  assert.equal(monthRange.monthKey, '2026-12');

  const weekRange = buildExpenseCalendarRange('week', '2026-12-31');
  assert.deepEqual(weekRange.dates, weekDatesIso('2026-12-31'));
  assert.equal(weekRange.date_from, '2026-12-28');
  assert.equal(weekRange.date_to, '2027-01-03');

  assert.equal(shiftExpenseCalendarAnchor('month', '2026-01-31', 1), '2026-02-28');
  assert.equal(shiftExpenseCalendarAnchor('week', '2026-12-29', 1), '2027-01-05');
  assert.equal(formatExpenseCalendarPeriodLabel('month', '2026-12-29'), 'December 2026');
  assert.equal(formatExpenseCalendarPeriodLabel('week', '2026-12-29'), '28 Dec 2026 - 3 Jan 2027');
  assert.match(formatExpenseCalendarDate('2026-12-29'), /29 December 2026/);
  assert.equal(formatExpenseCalendarShortDate('2026-12-15'), 'Tue, 15 Dec 2026');
});

test('calendar compact totals and totals map handle Indian units', () => {
  assert.equal(formatCompactInr(0), '₹0');
  assert.equal(formatCompactInr(12345), '₹123');
  assert.equal(formatCompactInr(123456), '₹1.2k');
  assert.equal(formatCompactInr(12345678), '₹1.2L');
  assert.equal(formatCompactInr(1234567890), '₹1.2Cr');
  assert.equal(formatCalendarDayTotal(3_750_000), '37.5k');
  assert.equal(formatCalendarDayTotal(5_450_000), '54.5k');
  assert.equal(formatCalendarDayTotal(12_500_000), '1.3L');

  const totals = buildCalendarTotalsMap([
    { on: '2026-12-01', total_paise: 1000 },
    { on: '2026-12-01', total_paise: 500 },
    { on: '2026-12-02', total_paise: 2000 },
  ]);
  assert.equal(totals.get('2026-12-01'), 1500);
  assert.equal(totals.get('2026-12-02'), 2000);
  assert.equal(totals.get('2026-12-03'), undefined);
});

test('buildMoneyFlowSegments produces proportional surplus segments', () => {
  const segs = buildMoneyFlowSegments(baseSummary());
  assert.deepEqual(
    segs.map((s) => s.key),
    ['needs', 'wants', 'insurance', 'loan', 'invested', 'surplus'],
  );
  const totalWidth = segs.reduce((sum, s) => sum + s.widthPct, 0);
  assert.ok(Math.abs(totalWidth - 100) < 0.001);
});

test('buildMoneyFlowSegments handles overspent without exceeding 100% bar width', () => {
  const segs = buildMoneyFlowSegments(
    baseSummary({
      income_paise: 50000,
      total_outflow_paise: 90000,
      cash_in_hand_paise: -40000,
    }),
  );
  const overspent = segs.find((s) => s.key === 'overspent');
  assert.ok(overspent);
  assert.equal(overspent.amount_paise, 40000);
  assert.equal(overspent.widthPct, 0);
  const totalBarWidth = segs
    .filter((s) => s.key !== 'overspent')
    .reduce((sum, s) => sum + s.widthPct, 0);
  assert.ok(Math.abs(totalBarWidth - 100) < 0.001);
});

test('buildMoneyFlowSegments returns empty list when income and outflows are zero', () => {
  const segs = buildMoneyFlowSegments(
    baseSummary({
      income_paise: 0,
      needs_paise: 0,
      wants_paise: 0,
      spent_paise: 0,
      insurance_paise: 0,
      loan_repayment_paise: 0,
      invested_paise: 0,
      total_outflow_paise: 0,
      cash_in_hand_paise: 0,
    }),
  );
  assert.deepEqual(segs, []);
});

test('formatPctOfIncome and validators handle edge values', () => {
  assert.equal(formatPctOfIncome(null), '—');
  assert.equal(formatPctOfIncome(25.34), '25.3% of income');
  assert.equal(formatPctOfIncome(-12.5), '12.5% of income');
  assert.equal(isExpenseBucket('needs'), true);
  assert.equal(isExpenseBucket('bogus'), false);
  assert.equal(isExpensePaymentMethod('credit_card'), true);
  assert.equal(isExpensePaymentMethod('crypto'), false);
  assert.equal(expenseCategoryColor('#123456', 0), '#123456');
  assert.match(expenseCategoryColor('not-a-color', 1), /^#[0-9a-fA-F]{6}$/);
});

test('sortEntriesByDateDesc sorts newest first and breaks ties by id', () => {
  const entries = [
    { id: 1, on: '2026-12-01', amount_paise: 100 },
    { id: 3, on: '2026-12-10', amount_paise: 300 },
    { id: 2, on: '2026-12-10', amount_paise: 200 },
    { id: 4, on: '2026-11-28', amount_paise: 400 },
  ];
  assert.deepEqual(
    sortEntriesByDateDesc(entries).map((e) => e.id),
    [3, 2, 1, 4],
  );
});

test('filterEntriesForScope filters by active month and caps all-time mode', () => {
  const entries = Array.from({ length: 20 }, (_, i) => ({
    id: i + 1,
    on: i < 3 ? `2026-12-0${i + 1}` : `2026-11-${String(i + 1).padStart(2, '0')}`,
    amount_paise: (i + 1) * 100,
  }));

  const dec = filterEntriesForScope(entries, '2026-12');
  assert.deepEqual(
    dec.map((e) => e.id),
    [3, 2, 1],
  );
  assert.equal(sumEntryAmounts(dec), 600);

  const recent = filterEntriesForScope(entries, null, 5);
  assert.equal(recent.length, 5);
  assert.deepEqual(
    recent.map((e) => e.id),
    [3, 2, 1, 20, 19],
  );

  assert.deepEqual(filterEntriesForScope([], '2026-12'), []);
  assert.equal(sumEntryAmounts([]), 0);
});

test('isBusinessAsset identifies business category assets', () => {
  assert.equal(isBusinessAsset({ category: 'business' }), true);
  assert.equal(isBusinessAsset({ category: 'mutual_funds' }), false);
  assert.equal(isBusinessAsset(null), false);
});

test('filterExpenseCategories filters case-insensitively by substring', () => {
  const categories = [
    { id: 1, name: 'Groceries' },
    { id: 2, name: 'Dining Out' },
    { id: 3, name: 'Home Maintenance' },
  ];
  assert.deepEqual(
    filterExpenseCategories(categories, '').map((c) => c.id),
    [1, 2, 3],
  );
  assert.deepEqual(
    filterExpenseCategories(categories, '   ').map((c) => c.id),
    [1, 2, 3],
  );
  assert.deepEqual(
    filterExpenseCategories(categories, 'DIN').map((c) => c.id),
    [2],
  );
  assert.deepEqual(
    filterExpenseCategories(categories, 'in').map((c) => c.id),
    [2, 3],
  );
  assert.deepEqual(filterExpenseCategories(categories, 'travel'), []);
});

test('canCreateExpenseCategory checks non-empty unique names case-insensitively', () => {
  const categories = [
    { id: 1, name: 'Groceries' },
    { id: 2, name: 'Dining Out' },
  ];
  assert.equal(canCreateExpenseCategory(categories, ''), false);
  assert.equal(canCreateExpenseCategory(categories, '   '), false);
  assert.equal(canCreateExpenseCategory(categories, 'groceries'), false);
  assert.equal(canCreateExpenseCategory(categories, '  DINING OUT  '), false);
  assert.equal(canCreateExpenseCategory(categories, 'Grocery'), true);
  assert.equal(canCreateExpenseCategory(categories, 'Travel'), true);
});

function sampleExpense(overrides = {}) {
  return {
    id: 1,
    household_id: 1,
    on: '2026-12-10',
    label: 'Groceries',
    amount_paise: 150000,
    category_id: 10,
    owner: null,
    payment_method: 'upi',
    credit_card_id: null,
    note: null,
    source: 'manual',
    external_ref: null,
    asset_id: null,
    created_at: '2026-12-10T10:00:00Z',
    ...overrides,
  };
}

function sampleLoanPayment(overrides = {}) {
  return {
    id: 100,
    loanId: 7,
    loanName: 'Home Loan',
    on: '2026-12-10',
    amount_paise: 2500000,
    is_prepayment: false,
    mode: 'Auto debit',
    note: null,
    ...overrides,
  };
}

test('buildCombinedExpenseRows excludes future-dated loan payments', () => {
  const rows = buildCombinedExpenseRows(
    [sampleExpense({ id: 1, on: '2026-12-10' })],
    [
      sampleLoanPayment({ id: 10, on: '2026-12-10' }),
      sampleLoanPayment({ id: 11, on: '2026-12-15' }),
      sampleLoanPayment({ id: 12, on: '2026-12-16' }),
    ],
    { month: '2026-12', todayIso: '2026-12-15' },
  );
  assert.deepEqual(
    rows.map((r) => `${r.kind}:${r.id}`),
    ['loan_payment:11', 'loan_payment:10', 'expense:1'],
  );
});

test('buildCombinedExpenseRows filters loan payments by month', () => {
  const payments = [
    sampleLoanPayment({ id: 1, on: '2026-11-30' }),
    sampleLoanPayment({ id: 2, on: '2026-12-01' }),
    sampleLoanPayment({ id: 3, on: '2026-12-15' }),
  ];
  const dec = buildCombinedExpenseRows([], payments, { month: '2026-12', todayIso: '2026-12-31' });
  assert.deepEqual(
    dec.map((r) => r.id),
    [3, 2],
  );
  const all = buildCombinedExpenseRows([], payments, { month: null, todayIso: '2026-12-31' });
  assert.deepEqual(
    all.map((r) => r.id),
    [3, 2, 1],
  );
});

test('buildCombinedExpenseRows respects bucket filter for both loan and expense rows', () => {
  const categoryBuckets = new Map([
    [10, 'needs'],
    [20, 'loan'],
  ]);
  const expenses = [
    sampleExpense({ id: 1, category_id: 10, on: '2026-12-05' }),
    sampleExpense({ id: 2, category_id: 20, on: '2026-12-06' }),
  ];
  const payments = [sampleLoanPayment({ id: 50, on: '2026-12-07' })];

  const loanOnly = buildCombinedExpenseRows(expenses, payments, {
    month: '2026-12',
    todayIso: '2026-12-31',
    bucket: 'loan',
    categoryBuckets,
  });
  assert.deepEqual(
    loanOnly.map((r) => `${r.kind}:${r.id}`),
    ['loan_payment:50', 'expense:2'],
  );

  const needsOnly = buildCombinedExpenseRows(expenses, payments, {
    month: '2026-12',
    todayIso: '2026-12-31',
    bucket: 'needs',
    categoryBuckets,
  });
  assert.deepEqual(
    needsOnly.map((r) => `${r.kind}:${r.id}`),
    ['expense:1'],
  );
});

test('buildCombinedExpenseRows excludes loan rows when categoryId or paymentMethod is set', () => {
  const expenses = [sampleExpense({ id: 1, category_id: 10 })];
  const payments = [sampleLoanPayment({ id: 20 })];

  const byCategory = buildCombinedExpenseRows(expenses, payments, {
    month: '2026-12',
    todayIso: '2026-12-31',
    categoryId: '10',
  });
  assert.deepEqual(
    byCategory.map((r) => r.kind),
    ['expense'],
  );

  const byPaymentMethod = buildCombinedExpenseRows(expenses, payments, {
    month: '2026-12',
    todayIso: '2026-12-31',
    paymentMethod: 'upi',
  });
  assert.deepEqual(
    byPaymentMethod.map((r) => r.kind),
    ['expense'],
  );
});

test('buildCombinedExpenseRows search matches loan name, note, and loan repayment', () => {
  const payments = [
    sampleLoanPayment({ id: 1, loanName: 'Home Loan', note: 'Regular EMI' }),
    sampleLoanPayment({ id: 2, loanName: 'Car Loan', note: 'Bonus prepayment' }),
  ];

  assert.deepEqual(
    buildCombinedExpenseRows([], payments, {
      month: '2026-12',
      todayIso: '2026-12-31',
      search: 'home',
    }).map((r) => r.id),
    [1],
  );
  assert.deepEqual(
    buildCombinedExpenseRows([], payments, {
      month: '2026-12',
      todayIso: '2026-12-31',
      search: 'bonus',
    }).map((r) => r.id),
    [2],
  );
  assert.deepEqual(
    buildCombinedExpenseRows([], payments, {
      month: '2026-12',
      todayIso: '2026-12-31',
      search: 'loan repayment',
    }).map((r) => r.id),
    [2, 1],
  );
});

test('buildCombinedExpenseRows sorts combined rows descending by (on, id)', () => {
  const rows = buildCombinedExpenseRows(
    [
      sampleExpense({ id: 5, on: '2026-12-10' }),
      sampleExpense({ id: 2, on: '2026-12-12' }),
    ],
    [
      sampleLoanPayment({ id: 8, on: '2026-12-10' }),
      sampleLoanPayment({ id: 1, on: '2026-12-12' }),
      sampleLoanPayment({ id: 9, on: '2026-12-09' }),
    ],
    { month: '2026-12', todayIso: '2026-12-31' },
  );
  assert.deepEqual(
    rows.map((r) => `${r.on}:${r.kind}:${r.id}`),
    [
      '2026-12-12:expense:2',
      '2026-12-12:loan_payment:1',
      '2026-12-10:loan_payment:8',
      '2026-12-10:expense:5',
      '2026-12-09:loan_payment:9',
    ],
  );
});

test('buildCombinedExpenseRows breaks (on, id) ties with expense before loan_payment', () => {
  const rows = buildCombinedExpenseRows(
    [sampleExpense({ id: 42, on: '2026-12-10' })],
    [sampleLoanPayment({ id: 42, on: '2026-12-10' })],
    { month: '2026-12', todayIso: '2026-12-31' },
  );
  assert.deepEqual(
    rows.map((r) => `${r.kind}:${r.id}`),
    ['expense:42', 'loan_payment:42'],
  );
});

test('buildCombinedExpenseRows does not mutate input arrays', () => {
  const expenses = [
    sampleExpense({ id: 1, on: '2026-12-01' }),
    sampleExpense({ id: 2, on: '2026-12-10' }),
  ];
  const payments = [
    sampleLoanPayment({ id: 10, on: '2026-12-02' }),
    sampleLoanPayment({ id: 11, on: '2026-12-11' }),
  ];
  const expensesSnapshot = expenses.map((e) => e.id);
  const paymentsSnapshot = payments.map((p) => p.id);

  buildCombinedExpenseRows(expenses, payments, { month: '2026-12', todayIso: '2026-12-31' });

  assert.deepEqual(expenses.map((e) => e.id), expensesSnapshot);
  assert.deepEqual(payments.map((p) => p.id), paymentsSnapshot);
});

test('buildCombinedExpenseRows includes uncategorized expenses when bucket is wants', () => {
  const categoryBuckets = new Map([[10, 'wants']]);
  const expenses = [
    sampleExpense({ id: 1, category_id: 10, on: '2026-12-05' }),
    sampleExpense({ id: 2, category_id: null, on: '2026-12-06' }),
  ];
  const payments = [sampleLoanPayment({ id: 50, on: '2026-12-07' })];

  const rows = buildCombinedExpenseRows(expenses, payments, {
    month: '2026-12',
    todayIso: '2026-12-31',
    bucket: 'wants',
    categoryBuckets,
  });
  assert.deepEqual(
    rows.map((r) => `${r.kind}:${r.id}`),
    ['expense:2', 'expense:1'],
  );
});

test('buildCombinedExpenseRows matches prepayment keyword without cross-field matches', () => {
  const payments = [
    sampleLoanPayment({ id: 1, loanName: 'Home Loan', note: 'Regular EMI', is_prepayment: false }),
    sampleLoanPayment({ id: 2, loanName: 'Car Loan', note: 'Extra', is_prepayment: true }),
  ];

  assert.deepEqual(
    buildCombinedExpenseRows([], payments, {
      month: '2026-12',
      todayIso: '2026-12-31',
      search: 'prepayment',
    }).map((r) => r.id),
    [2],
  );
  // Must not match across concatenated "Home Loan" + "Regular EMI" boundary.
  assert.deepEqual(
    buildCombinedExpenseRows([], payments, {
      month: '2026-12',
      todayIso: '2026-12-31',
      search: 'loan regular',
    }).map((r) => r.id),
    [],
  );
});


test('isValidIsoDate validates real calendar dates only', () => {
  assert.equal(isValidIsoDate('2026-12-29'), true);
  assert.equal(isValidIsoDate('2024-02-29'), true);
  assert.equal(isValidIsoDate('2026-02-30'), false);
  assert.equal(isValidIsoDate('2026-13-01'), false);
  assert.equal(isValidIsoDate(''), false);
});

test('reportExpenseDefaultDate keeps reports add-expense inside the viewed month', () => {
  assert.equal(
    reportExpenseDefaultDate('month', '2026-12', '2026-12-15', '2026-12-29'),
    '2026-12-29',
  );
  assert.equal(
    reportExpenseDefaultDate('month', '2026-11', '2026-11-29', '2026-12-29'),
    '2026-11-29',
  );
  assert.equal(
    reportExpenseDefaultDate('month', '2026-02', '2026-03-29', '2026-12-29'),
    '2026-02-01',
  );
  assert.equal(
    reportExpenseDefaultDate('all', '2026-11', '2026-11-29', '2026-12-29'),
    '2026-12-29',
  );
});

test('suggestExpenseCategoryId matches exact category names case-insensitively first', () => {
  const categories = [
    { id: 1, name: 'Groceries', bucket: 'needs' },
    { id: 2, name: 'Outside Food', bucket: 'wants' },
    { id: 3, name: 'Fuel', bucket: 'needs' },
  ];
  const history = [
    { id: 10, on: '2026-12-20', label: 'groceries', category_id: 2 },
    { id: 11, on: '2026-12-21', label: 'groceries', category_id: 2 },
  ];
  assert.equal(suggestExpenseCategoryId('Groceries', categories, history), 1);
  assert.equal(suggestExpenseCategoryId('  fuel  ', categories, history), 3);
  assert.equal(suggestExpenseCategoryId('OUTSIDE FOOD', categories, history), 2);
  assert.equal(suggestExpenseCategoryId('   ', categories, history), null);
  assert.equal(suggestExpenseCategoryId('Groceries', [], history), null);
});

test('suggestExpenseCategoryId uses exact expense history (most frequent, then most recent)', () => {
  const categories = [
    { id: 1, name: 'Groceries', bucket: 'needs' },
    { id: 2, name: 'Outside Food', bucket: 'wants' },
    { id: 3, name: 'Health', bucket: 'needs' },
  ];
  const history = [
    { id: 1, on: '2026-12-01', label: 'Swiggy', category_id: 1 },
    { id: 2, on: '2026-12-02', label: 'swiggy', category_id: 2 },
    { id: 3, on: '2026-12-03', label: 'SWIGGY', category_id: 2 },
    // Tie between category 1 and 3 -> pick most recent (category 3)
    { id: 4, on: '2026-12-05', label: 'Apollo', category_id: 1 },
    { id: 5, on: '2026-12-10', label: 'apollo', category_id: 3 },
    // Deleted/unknown category should be ignored
    { id: 6, on: '2026-12-12', label: 'Clinic', category_id: 999 },
  ];
  assert.equal(suggestExpenseCategoryId('swiggy', categories, history), 2);
  assert.equal(suggestExpenseCategoryId('Apollo', categories, history), 3);
  assert.equal(suggestExpenseCategoryId('Clinic', categories, history), null);
});

test('suggestExpenseCategoryId falls back to unambiguous whole-word token matches only', () => {
  const categories = [
    { id: 1, name: 'Groceries', bucket: 'needs' },
    { id: 2, name: 'Fuel', bucket: 'needs' },
    { id: 3, name: 'Outside Food', bucket: 'wants' },
    { id: 4, name: 'TV', bucket: 'wants' },
  ];
  assert.equal(suggestExpenseCategoryId('Weekly groceries run', categories, []), 1);
  assert.equal(suggestExpenseCategoryId('HP fuel station', categories, []), 2);
  assert.equal(suggestExpenseCategoryId('Weekend outside food bill', categories, []), 3);
  // Ambiguous (matches both Groceries and Fuel) -> null
  assert.equal(suggestExpenseCategoryId('Groceries and fuel', categories, []), null);
  // Short (<3 char) single-word category name should not match as a token
  assert.equal(suggestExpenseCategoryId('Bought TV mount', categories, []), null);
  // Substring inside another word should not match
  assert.equal(suggestExpenseCategoryId('Refueled car', categories, []), null);
});

test('parseDefaultPaymentMethod validates persisted payment methods safely', () => {
  assert.equal(parseDefaultPaymentMethod('upi'), 'upi');
  assert.equal(parseDefaultPaymentMethod(' credit_card '), 'credit_card');
  assert.equal(parseDefaultPaymentMethod('bank'), 'bank');
  assert.equal(parseDefaultPaymentMethod('cash'), 'cash');
  assert.equal(parseDefaultPaymentMethod('debit_card'), 'debit_card');
  assert.equal(parseDefaultPaymentMethod('other'), 'other');
  assert.equal(parseDefaultPaymentMethod(null), null);
  assert.equal(parseDefaultPaymentMethod(''), null);
  assert.equal(parseDefaultPaymentMethod('   '), null);
  assert.equal(parseDefaultPaymentMethod('crypto'), null);
  assert.equal(parseDefaultPaymentMethod('CREDIT_CARD'), null);
});

test('loadDefaultPaymentMethod and saveDefaultPaymentMethod handle persistence, clearing, and invalid values', () => {
  const store = new Map();
  const mockStorage = {
    getItem(key) {
      return store.has(key) ? store.get(key) : null;
    },
    setItem(key, value) {
      store.set(key, String(value));
    },
    removeItem(key) {
      store.delete(key);
    },
  };

  assert.equal(loadDefaultPaymentMethod(mockStorage), null);

  saveDefaultPaymentMethod('credit_card', mockStorage);
  assert.equal(store.get(DEFAULT_PAYMENT_METHOD_STORAGE_KEY), 'credit_card');
  assert.equal(loadDefaultPaymentMethod(mockStorage), 'credit_card');

  saveDefaultPaymentMethod(' cash ', mockStorage);
  assert.equal(store.get(DEFAULT_PAYMENT_METHOD_STORAGE_KEY), 'cash');
  assert.equal(loadDefaultPaymentMethod(mockStorage), 'cash');

  // Invalid values clear stored preference instead of persisting bogus strings.
  saveDefaultPaymentMethod('crypto', mockStorage);
  assert.equal(store.has(DEFAULT_PAYMENT_METHOD_STORAGE_KEY), false);
  assert.equal(loadDefaultPaymentMethod(mockStorage), null);

  saveDefaultPaymentMethod('debit_card', mockStorage);
  assert.equal(loadDefaultPaymentMethod(mockStorage), 'debit_card');
  saveDefaultPaymentMethod(null, mockStorage);
  assert.equal(store.has(DEFAULT_PAYMENT_METHOD_STORAGE_KEY), false);
  assert.equal(loadDefaultPaymentMethod(mockStorage), null);

  // Corrupted value already in storage returns null cleanly.
  store.set(DEFAULT_PAYMENT_METHOD_STORAGE_KEY, 'not_a_method');
  assert.equal(loadDefaultPaymentMethod(mockStorage), null);
});

test('default payment method storage helpers safely handle null and throwing localStorage', () => {
  const throwingStorage = {
    getItem() {
      throw new Error('SecurityError');
    },
    setItem() {
      throw new Error('QuotaExceededError');
    },
    removeItem() {
      throw new Error('SecurityError');
    },
  };

  assert.equal(loadDefaultPaymentMethod(null), null);
  assert.equal(loadDefaultPaymentMethod(throwingStorage), null);
  assert.doesNotThrow(() => saveDefaultPaymentMethod('upi', null));
  assert.doesNotThrow(() => saveDefaultPaymentMethod('upi', throwingStorage));
  assert.doesNotThrow(() => saveDefaultPaymentMethod(null, throwingStorage));
});
