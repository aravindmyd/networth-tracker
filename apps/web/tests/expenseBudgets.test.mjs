import assert from 'node:assert/strict';
import test from 'node:test';
import {
  buildCategoryBudgetSummary,
  clampBudgetPercent,
  formatBudgetPercent,
  isBudgetTrackedBucket,
} from '../src/expenseBudgets.ts';

function category(id, name, monthly_budget_paise, bucket = 'needs') {
  return {
    id,
    name,
    bucket,
    color: null,
    monthly_budget_paise,
  };
}

test('buildCategoryBudgetSummary includes budgeted categories with zero spend', () => {
  const summary = buildCategoryBudgetSummary(
    [
      category(1, 'Groceries', 1_000_000),
      category(2, 'Dining', 500_000, 'wants'),
      category(3, 'Rent', null),
    ],
    [],
  );
  assert.equal(summary.rows.length, 2);
  assert.deepEqual(
    summary.rows.map((row) => ({
      name: row.name,
      spent: row.spentPaise,
      budget: row.budgetPaise,
      remaining: row.remainingPaise,
      pct: row.percentUsed,
      width: row.barWidthPct,
      over: row.overBudget,
    })),
    [
      {
        name: 'Groceries',
        spent: 0,
        budget: 1_000_000,
        remaining: 1_000_000,
        pct: 0,
        width: 0,
        over: false,
      },
      {
        name: 'Dining',
        spent: 0,
        budget: 500_000,
        remaining: 500_000,
        pct: 0,
        width: 0,
        over: false,
      },
    ],
  );
  assert.equal(summary.totalBudgetPaise, 1_500_000);
  assert.equal(summary.budgetedSpentPaise, 0);
  assert.equal(summary.unbudgetedPaise, 0);
  assert.equal(summary.uncategorizedPaise, 0);
});

test('buildCategoryBudgetSummary computes spent, remaining and over-budget rows', () => {
  const summary = buildCategoryBudgetSummary(
    [
      category(1, 'Groceries', 1_000_000),
      category(2, 'Dining', 500_000, 'wants'),
    ],
    [
      { category_id: 1, amount_paise: 250_000 },
      { category_id: 2, amount_paise: 750_000 },
    ],
  );
  const groceries = summary.rows.find((row) => row.categoryId === 1);
  const dining = summary.rows.find((row) => row.categoryId === 2);
  assert.ok(groceries);
  assert.ok(dining);
  assert.equal(groceries.spentPaise, 250_000);
  assert.equal(groceries.remainingPaise, 750_000);
  assert.equal(groceries.percentUsed, 25);
  assert.equal(groceries.barWidthPct, 25);
  assert.equal(groceries.overBudget, false);
  assert.equal(groceries.overByPaise, 0);
  assert.equal(dining.spentPaise, 750_000);
  assert.equal(dining.remainingPaise, -250_000);
  assert.equal(dining.percentUsed, 150);
  assert.equal(dining.barWidthPct, 100);
  assert.equal(dining.overBudget, true);
  assert.equal(dining.overByPaise, 250_000);
  assert.equal(summary.budgetedSpentPaise, 1_000_000);
});

test('buildCategoryBudgetSummary separates uncategorized and unbudgeted spending', () => {
  const summary = buildCategoryBudgetSummary(
    [category(1, 'Groceries', 1_000_000)],
    [
      { category_id: 1, amount_paise: 100_000 },
      { category_id: 9, amount_paise: 40_000 },
      { category_id: null, amount_paise: 25_000 },
    ],
  );
  assert.equal(summary.rows.length, 1);
  assert.equal(summary.budgetedSpentPaise, 100_000);
  assert.equal(summary.unbudgetedPaise, 65_000);
  assert.equal(summary.uncategorizedPaise, 25_000);
});

test('buildCategoryBudgetSummary omits budgets on excluded buckets', () => {
  const summary = buildCategoryBudgetSummary(
    [
      category(1, 'Groceries', 1_000_000, 'needs'),
      category(2, 'Investments', 500_000, 'investment'),
      category(3, 'Legacy Loan', 200_000, 'loan'),
      category(4, 'Own Transfers', 100_000, 'excluded'),
    ],
    [{ category_id: 1, amount_paise: 250_000 }],
  );
  assert.deepEqual(
    summary.rows.map((row) => row.name),
    ['Groceries'],
  );
  assert.equal(summary.totalBudgetPaise, 1_000_000);
  assert.equal(summary.budgetedSpentPaise, 250_000);
  assert.equal(summary.unbudgetedPaise, 0);
});

test('isBudgetTrackedBucket only allows Needs and Wants', () => {
  assert.equal(isBudgetTrackedBucket('needs'), true);
  assert.equal(isBudgetTrackedBucket('wants'), true);
  assert.equal(isBudgetTrackedBucket('loan'), false);
  assert.equal(isBudgetTrackedBucket('investment'), false);
  assert.equal(isBudgetTrackedBucket('excluded'), false);
});

test('buildCategoryBudgetSummary handles a zero budget and duplicate spend rows', () => {
  const summary = buildCategoryBudgetSummary(
    [category(1, 'Zero budget', 0)],
    [
      { category_id: 1, amount_paise: 10_000 },
      { category_id: 1, amount_paise: 5_000 },
    ],
  );
  const row = summary.rows[0];
  assert.equal(row.spentPaise, 15_000);
  assert.equal(row.percentUsed, 100);
  assert.equal(row.barWidthPct, 100);
  assert.equal(row.overBudget, true);
  assert.equal(row.overByPaise, 15_000);
});

test('budget percent helpers clamp and format safely', () => {
  assert.equal(clampBudgetPercent(-5), 0);
  assert.equal(clampBudgetPercent(42.5), 42.5);
  assert.equal(clampBudgetPercent(150), 100);
  assert.equal(clampBudgetPercent(Number.NaN), 0);
  assert.equal(formatBudgetPercent(0), '0%');
  assert.equal(formatBudgetPercent(50), '50%');
  assert.equal(formatBudgetPercent(66.666), '66.7%');
  assert.equal(formatBudgetPercent(150), '150%');
  assert.equal(formatBudgetPercent(Number.POSITIVE_INFINITY), '0%');
});


test('buildCategoryBudgetSummary orders over-budget first, then Needs before Wants', () => {
  const summary = buildCategoryBudgetSummary(
    [
      category(1, 'Wants over', 100_000, 'wants'),
      category(2, 'Needs under', 1_000_000, 'needs'),
      category(3, 'Needs over', 100_000, 'needs'),
      category(4, 'Wants zero', 500_000, 'wants'),
      category(5, 'Wants under', 1_000_000, 'wants'),
    ],
    [
      { category_id: 1, amount_paise: 150_000 },
      { category_id: 2, amount_paise: 250_000 },
      { category_id: 3, amount_paise: 200_000 },
      { category_id: 5, amount_paise: 500_000 },
    ],
  );
  assert.deepEqual(
    summary.rows.map((row) => row.name),
    ['Needs over', 'Wants over', 'Needs under', 'Wants under', 'Wants zero'],
  );
});
