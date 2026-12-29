import type {
  ExpenseBucket,
  ExpenseCategory,
  ExpenseCategorySummary,
} from './api';

export interface CategoryBudgetRow {
  categoryId: number;
  name: string;
  bucket: ExpenseBucket;
  color: string | null;
  budgetPaise: number;
  spentPaise: number;
  remainingPaise: number;
  overBudget: boolean;
  overByPaise: number;
  percentUsed: number;
  barWidthPct: number;
}

export interface CategoryBudgetSummary {
  rows: CategoryBudgetRow[];
  totalBudgetPaise: number;
  budgetedSpentPaise: number;
  unbudgetedPaise: number;
  uncategorizedPaise: number;
}

export type BudgetCategoryInput = Pick<
  ExpenseCategory,
  'id' | 'name' | 'bucket' | 'color' | 'monthly_budget_paise'
>;

export type BudgetSpendInput = Pick<
  ExpenseCategorySummary,
  'category_id' | 'amount_paise'
>;

/** Only Needs and Wants categories contribute to Spent, so only they can show budget progress. */
export function isBudgetTrackedBucket(bucket: ExpenseBucket): boolean {
  return bucket === 'needs' || bucket === 'wants';
}

/** Clamp a progress percentage into the 0–100 range used by progress bars. */
export function clampBudgetPercent(percentUsed: number): number {
  if (!Number.isFinite(percentUsed)) return 0;
  return Math.min(100, Math.max(0, percentUsed));
}

/** Compact percent label: whole values without decimals, otherwise one decimal place. */
export function formatBudgetPercent(percentUsed: number): string {
  if (!Number.isFinite(percentUsed)) return '0%';
  const rounded = Math.round(percentUsed * 10) / 10;
  return `${Number.isInteger(rounded) ? rounded : rounded.toFixed(1)}%`;
}

/**
 * Build monthly budget rows from household categories and the selected month's
 * `summary.by_category` spending totals. Budgeted categories with no spending still get a row.
 */
export function buildCategoryBudgetSummary(
  categories: readonly BudgetCategoryInput[],
  byCategory: readonly BudgetSpendInput[],
): CategoryBudgetSummary {
  const spendingByCategory = new Map<number, number>();
  let uncategorizedPaise = 0;
  for (const item of byCategory) {
    const amount = Math.max(0, Math.trunc(item.amount_paise || 0));
    if (item.category_id === null || item.category_id === undefined) {
      uncategorizedPaise += amount;
      continue;
    }
    spendingByCategory.set(
      item.category_id,
      (spendingByCategory.get(item.category_id) ?? 0) + amount,
    );
  }

  const budgetedIds = new Set<number>();
  const rows: CategoryBudgetRow[] = [];
  let totalBudgetPaise = 0;
  let budgetedSpentPaise = 0;

  for (const category of categories) {
    if (category.monthly_budget_paise === null || category.monthly_budget_paise === undefined) {
      continue;
    }
    if (!isBudgetTrackedBucket(category.bucket)) {
      continue;
    }
    const budgetPaise = Math.max(0, Math.trunc(category.monthly_budget_paise));
    const spentPaise = spendingByCategory.get(category.id) ?? 0;
    const overBudget = spentPaise > budgetPaise;
    const percentUsed =
      budgetPaise > 0 ? (spentPaise / budgetPaise) * 100 : spentPaise > 0 ? 100 : 0;
    budgetedIds.add(category.id);
    totalBudgetPaise += budgetPaise;
    budgetedSpentPaise += spentPaise;
    rows.push({
      categoryId: category.id,
      name: category.name,
      bucket: category.bucket,
      color: category.color,
      budgetPaise,
      spentPaise,
      remainingPaise: budgetPaise - spentPaise,
      overBudget,
      overByPaise: overBudget ? spentPaise - budgetPaise : 0,
      percentUsed,
      barWidthPct: clampBudgetPercent(percentUsed),
    });
  }

  let unbudgetedPaise = 0;
  for (const item of byCategory) {
    const amount = Math.max(0, Math.trunc(item.amount_paise || 0));
    if (item.category_id === null || item.category_id === undefined) {
      unbudgetedPaise += amount;
    } else if (!budgetedIds.has(item.category_id)) {
      unbudgetedPaise += amount;
    }
  }

  // Reports order budgets for decisions: over-budget first, then Needs before Wants,
  // then highest percent used, with names as a deterministic tie-breaker.
  const bucketRank = (bucket: ExpenseBucket) => (bucket === 'needs' ? 0 : 1);
  rows.sort((a, b) => {
    if (a.overBudget !== b.overBudget) return a.overBudget ? -1 : 1;
    const bucketDiff = bucketRank(a.bucket) - bucketRank(b.bucket);
    if (bucketDiff !== 0) return bucketDiff;
    const percentDiff = b.percentUsed - a.percentUsed;
    if (percentDiff !== 0) return percentDiff;
    return a.name.localeCompare(b.name);
  });

  return {
    rows,
    totalBudgetPaise,
    budgetedSpentPaise,
    unbudgetedPaise,
    uncategorizedPaise,
  };
}
