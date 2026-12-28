import assert from 'node:assert/strict';
import test from 'node:test';
import {
  buildMoneyFlowSegments,
  expenseCategoryColor,
  formatPctOfIncome,
  isExpenseBucket,
  isExpensePaymentMethod,
  shiftMonthKey,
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
