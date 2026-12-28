import type { ExpenseBucket, ExpensePaymentMethod, MoneyFlowSummary } from './api';

export const EXPENSE_BUCKET_OPTIONS: readonly {
  value: ExpenseBucket;
  label: string;
  hint: string;
}[] = [
  { value: 'needs', label: 'Needs', hint: 'Essential living costs' },
  { value: 'wants', label: 'Wants', hint: 'Discretionary spending' },
  { value: 'loan', label: 'Loan (excluded)', hint: 'Tracked in Loans ledger' },
  { value: 'investment', label: 'Investment (excluded)', hint: 'Tracked in Assets ledger' },
  { value: 'excluded', label: 'Excluded', hint: 'Transfers or duplicates' },
];

export const EXPENSE_PAYMENT_OPTIONS: readonly {
  value: ExpensePaymentMethod;
  label: string;
}[] = [
  { value: 'upi', label: 'UPI' },
  { value: 'bank', label: 'Bank transfer' },
  { value: 'cash', label: 'Cash' },
  { value: 'credit_card', label: 'Credit card' },
  { value: 'debit_card', label: 'Debit card' },
  { value: 'other', label: 'Other' },
];

export const BUCKET_LABELS: Record<ExpenseBucket, string> = {
  needs: 'Needs',
  wants: 'Wants',
  loan: 'Loan',
  investment: 'Investment',
  excluded: 'Excluded',
};

export const PAYMENT_METHOD_LABELS: Record<ExpensePaymentMethod, string> = {
  upi: 'UPI',
  bank: 'Bank',
  cash: 'Cash',
  credit_card: 'Credit card',
  debit_card: 'Debit card',
  other: 'Other',
};

export const CHART_PALETTE = [
  '#2b6cb0',
  '#2f855a',
  '#c05621',
  '#6b46c1',
  '#b83280',
  '#0d9488',
  '#b7791f',
  '#4a5568',
] as const;

export function currentMonthKey(now: Date = new Date()): string {
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, '0');
  return `${year}-${month}`;
}

export function todayIsoDate(now: Date = new Date()): string {
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, '0');
  const day = String(now.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

export function shiftMonthKey(monthKey: string, delta: number): string {
  const match = /^(\d{4})-(\d{2})$/.exec(monthKey);
  if (!match) return currentMonthKey();
  const year = Number(match[1]);
  const monthIndex = Number(match[2]) - 1;
  const shifted = new Date(year, monthIndex + delta, 1);
  return currentMonthKey(shifted);
}

export function formatMonthLabel(monthKey: string): string {
  const match = /^(\d{4})-(\d{2})$/.exec(monthKey);
  if (!match) return monthKey;
  const date = new Date(Number(match[1]), Number(match[2]) - 1, 1);
  return new Intl.DateTimeFormat('en-IN', { month: 'long', year: 'numeric' }).format(date);
}

export function formatPctOfIncome(pct: number | null | undefined): string {
  if (pct === null || pct === undefined || !Number.isFinite(pct)) return '—';
  return `${Math.abs(pct).toFixed(1)}% of income`;
}

export interface MoneyFlowSegment {
  key: 'needs' | 'wants' | 'insurance' | 'loan' | 'invested' | 'surplus' | 'overspent';
  label: string;
  amount_paise: number;
  widthPct: number;
  color: string;
}

/** Build proportional stacked-bar segments for Money Flow without NaN/negative widths. */
export function buildMoneyFlowSegments(summary: MoneyFlowSummary): MoneyFlowSegment[] {
  const base = Math.max(summary.income_paise, summary.total_outflow_paise, 0);
  if (base <= 0) return [];

  const raw: Omit<MoneyFlowSegment, 'widthPct'>[] = [
    { key: 'needs', label: 'Needs', amount_paise: Math.max(0, summary.needs_paise), color: '#2b6cb0' },
    { key: 'wants', label: 'Wants', amount_paise: Math.max(0, summary.wants_paise), color: '#d97706' },
    { key: 'insurance', label: 'Insurance', amount_paise: Math.max(0, summary.insurance_paise), color: '#6b46c1' },
    { key: 'loan', label: 'Loan repayment', amount_paise: Math.max(0, summary.loan_repayment_paise), color: '#c53030' },
    { key: 'invested', label: 'Invested', amount_paise: Math.max(0, summary.invested_paise), color: '#2f855a' },
  ];

  if (summary.cash_in_hand_paise > 0) {
    raw.push({
      key: 'surplus',
      label: 'Cash in hand',
      amount_paise: summary.cash_in_hand_paise,
      color: '#38a169',
    });
  } else if (summary.cash_in_hand_paise < 0) {
    raw.push({
      key: 'overspent',
      label: 'Overspent',
      amount_paise: Math.abs(summary.cash_in_hand_paise),
      color: '#9b2c2c',
    });
  }

  // Exclude overspent from base denominator when outflow already exceeds income.
  const denom = raw
    .filter((seg) => seg.key !== 'overspent')
    .reduce((sum, seg) => sum + seg.amount_paise, 0);
  if (denom <= 0) return [];

  return raw
    .filter((seg) => seg.amount_paise > 0)
    .map((seg) => ({
      ...seg,
      widthPct: seg.key === 'overspent' ? 0 : Math.max(0, (seg.amount_paise / denom) * 100),
    }));
}

export function expenseCategoryColor(color: string | null | undefined, index: number): string {
  const trimmed = color?.trim();
  if (trimmed && /^#[0-9a-fA-F]{3,8}$/.test(trimmed)) return trimmed;
  return CHART_PALETTE[index % CHART_PALETTE.length];
}

export function isExpenseBucket(value: string | null | undefined): value is ExpenseBucket {
  return value === 'needs' || value === 'wants' || value === 'loan' || value === 'investment' || value === 'excluded';
}

export function isExpensePaymentMethod(value: string | null | undefined): value is ExpensePaymentMethod {
  return (
    value === 'upi' ||
    value === 'bank' ||
    value === 'cash' ||
    value === 'credit_card' ||
    value === 'debit_card' ||
    value === 'other'
  );
}

/** Sort ledger entries newest-first by ISO date (YYYY-MM-DD), breaking ties by descending id. */
export function sortEntriesByDateDesc<T extends { on: string; id?: number }>(
  entries: readonly T[],
): T[] {
  return [...entries].sort((a, b) => {
    if (a.on !== b.on) return b.on.localeCompare(a.on);
    return (b.id ?? 0) - (a.id ?? 0);
  });
}

/**
 * Filter ledger entries to the active YYYY-MM month (newest-first), or return
 * the most recent `limit` entries when `activeMonth` is null (`All time` mode).
 */
export function filterEntriesForScope<T extends { on: string; id?: number }>(
  entries: readonly T[],
  activeMonth: string | null,
  limit = 15,
): T[] {
  const sorted = sortEntriesByDateDesc(entries);
  if (activeMonth) {
    const prefix = `${activeMonth}-`;
    return sorted.filter((entry) => entry.on.startsWith(prefix));
  }
  return sorted.slice(0, Math.max(0, limit));
}

export function sumEntryAmounts(entries: readonly { amount_paise: number }[]): number {
  return entries.reduce((sum, entry) => sum + (Number.isFinite(entry.amount_paise) ? entry.amount_paise : 0), 0);
}

export function isBusinessAsset(asset: { category: string } | null | undefined): boolean {
  return asset?.category === 'business';
}

/** Case-insensitive substring filter for expense categories. */
export function filterExpenseCategories<T extends { name: string }>(
  categories: readonly T[],
  query: string,
): T[] {
  const needle = query.trim().toLowerCase();
  if (!needle) return [...categories];
  return categories.filter((category) => category.name.toLowerCase().includes(needle));
}

/** Return true when trimmed query is non-empty and does not match any existing category name. */
export function canCreateExpenseCategory<T extends { name: string }>(
  categories: readonly T[],
  query: string,
): boolean {
  const trimmed = query.trim().toLowerCase();
  if (!trimmed) return false;
  return !categories.some((category) => category.name.trim().toLowerCase() === trimmed);
}
