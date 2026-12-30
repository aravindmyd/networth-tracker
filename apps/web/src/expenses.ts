import type { Expense, ExpenseBucket, ExpensePaymentMethod, MoneyFlowSummary } from './api';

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

/** Compact month label for narrow mobile steppers, e.g. "Dec 2026". */
export function formatMonthShortLabel(monthKey: string): string {
  const match = /^(\d{4})-(\d{2})$/.exec(monthKey);
  if (!match) return monthKey;
  const year = Number(match[1]);
  const monthIndex = Number(match[2]) - 1;
  if (monthIndex < 0 || monthIndex > 11) return monthKey;
  return `${MONTH_SHORT[monthIndex]} ${year}`;
}

export type ExpenseCalendarView = 'month' | 'week';

const ISO_DATE = /^(\d{4})-(\d{2})-(\d{2})$/;
const MONTH_SHORT = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
] as const;

function parseIsoDateParts(iso: string): [number, number, number] | null {
  const match = ISO_DATE.exec(iso);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const date = new Date(Date.UTC(year, month - 1, day));
  if (
    date.getUTCFullYear() !== year ||
    date.getUTCMonth() !== month - 1 ||
    date.getUTCDate() !== day
  ) {
    return null;
  }
  return [year, month, day];
}

function isoFromUtc(date: Date): string {
  const year = String(date.getUTCFullYear()).padStart(4, '0');
  const month = String(date.getUTCMonth() + 1).padStart(2, '0');
  const day = String(date.getUTCDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

/** True only for a real calendar date in YYYY-MM-DD form. */
export function isValidIsoDate(iso: string): boolean {
  return parseIsoDateParts(iso) !== null;
}

/** Add whole days to an ISO date without local-timezone drift. */
export function addDaysIso(iso: string, delta: number): string {
  const parts = parseIsoDateParts(iso);
  if (!parts) return iso;
  const date = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2] + delta));
  return isoFromUtc(date);
}

/** Shift an ISO date by months, clamping the day to the target month's last day. */
export function addMonthsClampedIso(iso: string, delta: number): string {
  const parts = parseIsoDateParts(iso);
  if (!parts) return iso;
  const [year, month, day] = parts;
  const totalMonths = year * 12 + (month - 1) + delta;
  const targetYear = Math.floor(totalMonths / 12);
  const targetMonthIndex = ((totalMonths % 12) + 12) % 12;
  const lastDay = new Date(Date.UTC(targetYear, targetMonthIndex + 1, 0)).getUTCDate();
  const clampedDay = Math.min(day, lastDay);
  const target = new Date(Date.UTC(targetYear, targetMonthIndex, clampedDay));
  return isoFromUtc(target);
}

/** Monday that starts the week containing an ISO date. */
export function startOfWeekIso(iso: string): string {
  const parts = parseIsoDateParts(iso);
  if (!parts) return iso;
  const date = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
  const offset = (date.getUTCDay() + 6) % 7;
  return addDaysIso(iso, -offset);
}

/** Seven ISO dates (Monday through Sunday) for the week containing an ISO date. */
export function weekDatesIso(iso: string): string[] {
  const start = startOfWeekIso(iso);
  if (!parseIsoDateParts(start)) return [];
  return Array.from({ length: 7 }, (_, index) => addDaysIso(start, index));
}

/** Full Monday-start calendar rows covering an entire YYYY-MM month. */
export function monthCalendarDatesIso(monthKey: string): string[] {
  const match = /^(\d{4})-(\d{2})$/.exec(monthKey);
  if (!match) return [];
  const year = Number(match[1]);
  const month = Number(match[2]);
  if (month < 1 || month > 12) return [];
  const firstIso = `${match[1]}-${match[2]}-01`;
  const lastDay = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const lastIso = `${match[1]}-${match[2]}-${String(lastDay).padStart(2, '0')}`;
  const dates: string[] = [];
  let cursor = startOfWeekIso(firstIso);
  while (cursor <= lastIso) {
    dates.push(cursor);
    cursor = addDaysIso(cursor, 1);
  }
  while (dates.length % 7 !== 0) {
    dates.push(cursor);
    cursor = addDaysIso(cursor, 1);
  }
  return dates;
}

export interface ExpenseCalendarRange {
  dates: string[];
  date_from: string;
  date_to: string;
  monthKey: string;
}

/** Displayed calendar dates and inclusive API bounds for the active view. */
export function buildExpenseCalendarRange(
  view: ExpenseCalendarView,
  anchorIso: string,
): ExpenseCalendarRange {
  const monthKey = anchorIso.slice(0, 7);
  const dates =
    view === 'week' ? weekDatesIso(anchorIso) : monthCalendarDatesIso(monthKey);
  return {
    dates,
    date_from: dates[0] ?? anchorIso,
    date_to: dates[dates.length - 1] ?? anchorIso,
    monthKey,
  };
}

/** Navigate the calendar anchor: weeks shift by 7 days, months clamp to month-end. */
export function shiftExpenseCalendarAnchor(
  view: ExpenseCalendarView,
  anchorIso: string,
  delta: number,
): string {
  return view === 'week'
    ? addDaysIso(anchorIso, delta * 7)
    : addMonthsClampedIso(anchorIso, delta);
}

/** Accessible period label for the month or week toolbar. */
export function formatExpenseCalendarPeriodLabel(
  view: ExpenseCalendarView,
  anchorIso: string,
): string {
  if (view === 'month') return formatMonthLabel(anchorIso.slice(0, 7));
  const dates = weekDatesIso(anchorIso);
  if (dates.length === 0) return anchorIso;
  const first = parseIsoDateParts(dates[0]);
  const last = parseIsoDateParts(dates[dates.length - 1]);
  if (!first || !last) return anchorIso;
  const [firstYear, firstMonth, firstDay] = first;
  const [lastYear, lastMonth, lastDay] = last;
  if (firstYear === lastYear && firstMonth === lastMonth) {
    return `${firstDay} - ${lastDay} ${MONTH_SHORT[firstMonth - 1]} ${firstYear}`;
  }
  if (firstYear === lastYear) {
    return `${firstDay} ${MONTH_SHORT[firstMonth - 1]} - ${lastDay} ${MONTH_SHORT[lastMonth - 1]} ${firstYear}`;
  }
  return `${firstDay} ${MONTH_SHORT[firstMonth - 1]} ${firstYear} - ${lastDay} ${MONTH_SHORT[lastMonth - 1]} ${lastYear}`;
}

/** Compact period label for narrow mobile month/week steppers. */
export function formatExpenseCalendarPeriodShortLabel(
  view: ExpenseCalendarView,
  anchorIso: string,
): string {
  if (view === 'month') return formatMonthShortLabel(anchorIso.slice(0, 7));
  return formatExpenseCalendarPeriodLabel(view, anchorIso);
}

/** Long accessible heading for the selected day, e.g. "Tuesday, 29 December 2026". */
export function formatExpenseCalendarDate(iso: string): string {
  const parts = parseIsoDateParts(iso);
  if (!parts) return iso;
  const date = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2], 12));
  return new Intl.DateTimeFormat('en-IN', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
    timeZone: 'UTC',
  }).format(date);
}

/** Compact selected-day heading, e.g. "Tue, 15 Dec 2026" (no trailing comma after month). */
export function formatExpenseCalendarShortDate(iso: string): string {
  const parts = parseIsoDateParts(iso);
  if (!parts) return iso;
  const date = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2], 12));
  const formatted = new Intl.DateTimeFormat('en-IN', {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    timeZone: 'UTC',
  }).formatToParts(date);
  const part = (type: Intl.DateTimeFormatPartTypes) =>
    formatted.find((item) => item.type === type)?.value ?? '';
  return `${part('weekday')}, ${part('day')} ${part('month')} ${part('year')}`.trim();
}

function compactNumber(value: number): string {
  const rounded = value >= 100 ? Math.round(value) : Math.round(value * 10) / 10;
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
}

/** Compact Indian rupee label for tight calendar cells, e.g. "₹1.2k" or "₹1.2L". */
export function formatCompactInr(paise: number): string {
  if (!Number.isFinite(paise) || paise === 0) return '₹0';
  const sign = paise < 0 ? '-' : '';
  const rupees = Math.round(Math.abs(paise) / 100);
  if (rupees >= 1_00_00_000) return `${sign}₹${compactNumber(rupees / 1_00_00_000)}Cr`;
  if (rupees >= 1_00_000) return `${sign}₹${compactNumber(rupees / 1_00_000)}L`;
  if (rupees >= 1_000) return `${sign}₹${compactNumber(rupees / 1_000)}k`;
  return `${sign}₹${rupees}`;
}

/**
 * Narrow calendar-cell label without the rupee glyph so 390px cells never ellipsize.
 * The full formatted amount stays in the day button's aria-label and title.
 */
export function formatCalendarDayTotal(paise: number): string {
  return formatCompactInr(paise).replace('₹', '');
}

/**
 * Default expense date when opening Add expense from Reports. Monthly reports use today
 * when viewing the current month, otherwise a date clamped inside the viewed month;
 * All-time reports use today.
 */
export function reportExpenseDefaultDate(
  scopeMode: 'month' | 'all',
  viewedMonth: string,
  selectedDate: string,
  todayIso: string,
): string {
  if (scopeMode === 'all') return todayIso;
  if (viewedMonth === todayIso.slice(0, 7)) return todayIso;
  if (selectedDate.slice(0, 7) === viewedMonth) return selectedDate;
  return `${viewedMonth}-01`;
}

/** Convert sparse API day totals into a lookup map keyed by YYYY-MM-DD. */
export function buildCalendarTotalsMap(
  days: readonly { on: string; total_paise: number }[],
): Map<string, number> {
  const totals = new Map<string, number>();
  for (const day of days) {
    totals.set(day.on, (totals.get(day.on) ?? 0) + day.total_paise);
  }
  return totals;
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

export const DEFAULT_PAYMENT_METHOD_STORAGE_KEY = 'wt_exp_default_payment_method_v1';

/** Parse a persisted default payment method safely. Returns null for empty or invalid values. */
export function parseDefaultPaymentMethod(raw: string | null): ExpensePaymentMethod | null {
  if (!raw) return null;
  const trimmed = raw.trim();
  return isExpensePaymentMethod(trimmed) ? trimmed : null;
}

/** Load the default payment method from storage safely (returns null when unavailable). */
export function loadDefaultPaymentMethod(
  storage?: Pick<Storage, 'getItem'> | null,
): ExpensePaymentMethod | null {
  try {
    const target =
      storage !== undefined
        ? storage
        : typeof window !== 'undefined'
          ? window.localStorage
          : null;
    if (!target) return null;
    return parseDefaultPaymentMethod(target.getItem(DEFAULT_PAYMENT_METHOD_STORAGE_KEY));
  } catch {
    return null;
  }
}

/** Save or clear the default payment method in storage safely (ignores quota/privacy errors). */
export function saveDefaultPaymentMethod(
  method: string | null,
  storage?: Pick<Storage, 'setItem' | 'removeItem'> | null,
): void {
  try {
    const target =
      storage !== undefined
        ? storage
        : typeof window !== 'undefined'
          ? window.localStorage
          : null;
    if (!target) return;
    if (method !== null && isExpensePaymentMethod(method.trim())) {
      target.setItem(DEFAULT_PAYMENT_METHOD_STORAGE_KEY, method.trim());
    } else {
      target.removeItem(DEFAULT_PAYMENT_METHOD_STORAGE_KEY);
    }
  } catch {
    // Ignore storage errors (private browsing, disabled storage, quota exceeded).
  }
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

export interface CategorySuggestionCandidate {
  id: number;
  name: string;
  bucket?: ExpenseBucket;
}

export interface ExpenseHistoryEntry {
  label: string;
  category_id: number | null;
  on?: string;
  id?: number;
}

function tokenizeLabel(text: string): string[] {
  return text
    .trim()
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean);
}

function containsTokenSequence(haystack: readonly string[], needle: readonly string[]): boolean {
  if (needle.length === 0 || needle.length > haystack.length) return false;
  for (let start = 0; start <= haystack.length - needle.length; start += 1) {
    let matched = true;
    for (let offset = 0; offset < needle.length; offset += 1) {
      if (haystack[start + offset] !== needle[offset]) {
        matched = false;
        break;
      }
    }
    if (matched) return true;
  }
  return false;
}

/**
 * Infer an expense category ID from an entered label.
 *
 * Resolution order:
 * 1. Exact case-insensitive match against existing category names.
 * 2. Exact case-insensitive match against previously recorded household expenses
 *    (picking the most frequent category, breaking ties by most recent date then id).
 * 3. Unambiguous whole-word/token phrase match against a single category name.
 */
export function suggestExpenseCategoryId(
  label: string,
  categories: readonly CategorySuggestionCandidate[],
  recentExpenses: readonly ExpenseHistoryEntry[] = [],
): number | null {
  const normalized = label.trim().toLowerCase();
  if (!normalized || categories.length === 0) return null;

  const eligibleById = new Map<number, CategorySuggestionCandidate>();
  for (const cat of categories) {
    eligibleById.set(cat.id, cat);
  }

  // 1. Exact case-insensitive match against category names.
  for (const cat of categories) {
    if (cat.name.trim().toLowerCase() === normalized) {
      return cat.id;
    }
  }

  // 2. Exact case-insensitive match against existing loaded expenses.
  const stats = new Map<number, { count: number; latestOn: string; latestId: number }>();
  for (const expense of recentExpenses) {
    if (expense.category_id == null || !eligibleById.has(expense.category_id)) continue;
    if (expense.label.trim().toLowerCase() !== normalized) continue;
    const on = expense.on ?? '';
    const id = expense.id ?? 0;
    const existing = stats.get(expense.category_id);
    if (!existing) {
      stats.set(expense.category_id, { count: 1, latestOn: on, latestId: id });
    } else {
      existing.count += 1;
      if (on > existing.latestOn || (on === existing.latestOn && id > existing.latestId)) {
        existing.latestOn = on;
        existing.latestId = id;
      }
    }
  }
  if (stats.size > 0) {
    let bestId: number | null = null;
    let best = { count: -1, latestOn: '', latestId: -1 };
    for (const [catId, entry] of stats.entries()) {
      const better =
        entry.count > best.count ||
        (entry.count === best.count && entry.latestOn > best.latestOn) ||
        (entry.count === best.count &&
          entry.latestOn === best.latestOn &&
          entry.latestId > best.latestId);
      if (better) {
        best = entry;
        bestId = catId;
      }
    }
    if (bestId !== null) return bestId;
  }

  // 3. Unambiguous whole-word/token match fallback (avoid short 1-2 char false positives).
  const labelTokens = tokenizeLabel(normalized);
  if (labelTokens.length > 0) {
    const matches: number[] = [];
    for (const cat of categories) {
      const catTokens = tokenizeLabel(cat.name);
      if (catTokens.length === 0) continue;
      if (catTokens.length === 1 && catTokens[0].length < 3) continue;
      if (containsTokenSequence(labelTokens, catTokens)) {
        matches.push(cat.id);
      }
    }
    if (matches.length === 1) return matches[0];
  }

  return null;
}

/** Recorded loan payment projected for display alongside regular expenses. */
export interface LoanPaymentRowInput {
  id: number;
  loanId: number;
  loanName: string;
  on: string;
  amount_paise: number;
  is_prepayment: boolean;
  mode: string | null;
  note: string | null;
}

export type ExpenseTableRow =
  | { kind: 'expense'; id: number; on: string; expense: Expense }
  | {
      kind: 'loan_payment';
      id: number;
      on: string;
      loanId: number;
      loanName: string;
      amount_paise: number;
      is_prepayment: boolean;
      mode: string | null;
      note: string | null;
    };

export interface CombinedExpenseRowOptions {
  /** Active YYYY-MM filter, or null for All time. */
  month: string | null;
  /** Local ISO date (YYYY-MM-DD); loan payments dated after this are excluded. */
  todayIso: string;
  search?: string | null;
  categoryId?: string | number | null;
  bucket?: string | null;
  paymentMethod?: string | null;
  /** Optional map of category_id -> bucket for client-side expense bucket filtering. */
  categoryBuckets?: ReadonlyMap<number, ExpenseBucket>;
}

/**
 * Merge regular expenses with recorded loan payments for the Recent expenses table.
 *
 * Rules:
 * - Only loan payments dated `<= todayIso` are included (future/scheduled entries excluded).
 * - When `month` is set (`YYYY-MM`), only loan payments in that month are included.
 * - When `categoryId` is set (a specific expense category), loan payment rows are excluded.
 * - When `bucket` is set and not `'loan'`, loan payment rows are excluded. When
 *   `categoryBuckets` is provided, expense rows are also filtered to match `bucket`.
 * - When `paymentMethod` is set (non-empty), loan payment rows are excluded because
 *   loan payment `mode` is free-form text rather than the normalized expense enum.
 * - When `search` is set, loan payment rows match loan name, payment note, or
 *   `'loan repayment'` case-insensitively.
 * - Combined rows are sorted descending by `on`, then descending by `id`.
 */
export function buildCombinedExpenseRows(
  expenses: readonly Expense[],
  loanPayments: readonly LoanPaymentRowInput[],
  options: CombinedExpenseRowOptions,
): ExpenseTableRow[] {
  const { month, todayIso, search, categoryId, bucket, paymentMethod, categoryBuckets } = options;

  const hasCategoryFilter = categoryId !== null && categoryId !== undefined && String(categoryId).trim() !== '';
  const normalizedBucket = bucket?.trim() || '';
  const normalizedPaymentMethod = paymentMethod?.trim() || '';
  const needle = search?.trim().toLowerCase() || '';

  const filteredExpenses =
    normalizedBucket && categoryBuckets
      ? expenses.filter((expense) => {
          const catBucket =
            expense.category_id != null ? categoryBuckets.get(expense.category_id) : 'wants';
          return catBucket === normalizedBucket;
        })
      : expenses;

  const expenseRows: ExpenseTableRow[] = filteredExpenses.map((expense) => ({
    kind: 'expense',
    id: expense.id,
    on: expense.on,
    expense,
  }));

  const includeLoanRows =
    !hasCategoryFilter &&
    (!normalizedBucket || normalizedBucket === 'loan') &&
    !normalizedPaymentMethod;

  const loanRows: ExpenseTableRow[] = [];
  if (includeLoanRows) {
    const monthPrefix = month ? `${month}-` : null;
    for (const payment of loanPayments) {
      if (payment.on > todayIso) continue;
      if (monthPrefix && !payment.on.startsWith(monthPrefix)) continue;
      if (needle) {
        const haystackFields = [
          payment.loanName,
          payment.note ?? '',
          'loan repayment',
          ...(payment.is_prepayment ? ['prepayment'] : []),
        ];
        if (!haystackFields.some((field) => field.toLowerCase().includes(needle))) continue;
      }
      loanRows.push({
        kind: 'loan_payment',
        id: payment.id,
        on: payment.on,
        loanId: payment.loanId,
        loanName: payment.loanName,
        amount_paise: payment.amount_paise,
        is_prepayment: payment.is_prepayment,
        mode: payment.mode,
        note: payment.note,
      });
    }
  }

  return [...expenseRows, ...loanRows].sort((a, b) => {
    if (a.on !== b.on) return b.on.localeCompare(a.on);
    if (a.id !== b.id) return b.id - a.id;
    if (a.kind === b.kind) return 0;
    return a.kind === 'expense' ? -1 : 1;
  });
}
