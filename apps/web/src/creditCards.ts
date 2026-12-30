import type { CreditCard, CreditCardBill, Owner } from './api';
import { daysUntil, formatShortDate, relativeDueLabel } from './format.ts';

/** Common credit card issuers shown in the Add/Edit card dropdown. */
export const CREDIT_CARD_ISSUERS = [
  'American Express',
  'AU Small Finance Bank',
  'Axis Bank',
  'Equitas',
  'Federal Bank',
  'HDFC Bank',
  'HSBC',
  'ICICI Bank',
  'IDFC First Bank',
  'IndusInd Bank',
  'Kotak Mahindra Bank',
  'OneCard',
  'PNB',
  'RBL Bank',
  'SBI Card',
  'Slice',
  'Standard Chartered',
  'Yes Bank',
] as const;

export const OTHER_ISSUER_OPTION = '__other__';

/** Built-in payment app choices shown in the Paid via app dropdown. */
export const PAID_VIA_APPS = [
  'Bank app',
  'UPI app',
  'Bill-pay app',
  'Auto-debit',
  'Net banking',
] as const;

export const OTHER_PAID_VIA_OPTION = '__other__';

/**
 * Build Paid via app dropdown options:
 * - Starts with built-in presets in their existing order.
 * - Appends unique non-empty trimmed `bill.paid_via_app` values from loaded bills
 *   (case-insensitively deduplicated against both presets and other saved names,
 *   preserving first-seen casing, sorted alphabetically for the custom tail).
 * - Ignores blank strings, `'Other'`, and the sentinel `OTHER_PAID_VIA_OPTION`.
 */
export function paidViaAppOptions(
  bills: readonly Pick<CreditCardBill, 'paid_via_app'>[],
  presets: readonly string[] = PAID_VIA_APPS,
): string[] {
  const result: string[] = [...presets];
  const seen = new Set<string>(presets.map((item) => item.trim().toLowerCase()));
  seen.add('other');
  seen.add(OTHER_PAID_VIA_OPTION.toLowerCase());

  const custom: string[] = [];
  for (const bill of bills) {
    const trimmed = bill.paid_via_app?.trim() ?? '';
    if (!trimmed) continue;
    const key = trimmed.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    custom.push(trimmed);
  }
  custom.sort((a, b) => a.localeCompare(b, 'en', { sensitivity: 'base' }));
  return [...result, ...custom];
}

/** Return true when the issuer matches one of the preset bank names. */
export function isPresetIssuer(issuer: string | null | undefined): boolean {
  const trimmed = issuer?.trim() ?? '';
  if (!trimmed) return false;
  return (CREDIT_CARD_ISSUERS as readonly string[]).includes(trimmed);
}

/**
 * Pick the default primary holder for a new credit card:
 * 1. Active owner matching the logged-in user's name (case-insensitive)
 * 2. Active owner matching the current owner-filter default
 * 3. First active owner
 */
export function defaultCardOwner(
  owners: readonly Pick<Owner, 'name' | 'active'>[],
  userName: string | null | undefined,
  defaultOwnerName?: string | null,
): string {
  const active = owners.filter((item) => item.active);
  const normalizedUser = userName?.trim().toLowerCase() ?? '';
  if (normalizedUser) {
    const matched = active.find((item) => item.name.trim().toLowerCase() === normalizedUser);
    if (matched) return matched.name;
  }
  const normalizedDefault = defaultOwnerName?.trim() ?? '';
  if (normalizedDefault) {
    const matched = active.find((item) => item.name === normalizedDefault);
    if (matched) return matched.name;
  }
  return active[0]?.name ?? '';
}

export const MONTH_NAMES = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
] as const;

/** Shift a "YYYY-MM" string by delta calendar months. */
export function shiftMonth(month: string, delta: number): string {
  const match = /^(\d{4})-(\d{2})$/.exec(month);
  if (!match) return month;
  const year = Number(match[1]);
  const monthIndex = Number(match[2]) - 1 + delta;
  const targetYear = year + Math.floor(monthIndex / 12);
  const targetMonth = ((monthIndex % 12) + 12) % 12;
  return `${targetYear}-${String(targetMonth + 1).padStart(2, '0')}`;
}

const BILLING_MONTH_RE = /^\d{4}-(0[1-9]|1[0-2])$/;

/** True when value is a valid "YYYY-MM" billing month string. */
export function isValidBillingMonth(value: string): boolean {
  return BILLING_MONTH_RE.test(value);
}

const YEAR_PART_RE = /^\d{4}$/;
const MONTH_PART_RE = /^(0[1-9]|1[0-2])$/;

/**
 * Sorted list of selectable billing years covering at least
 * `min(2020, currentYear - 5, selectedYear)` through
 * `max(currentYear + 2, selectedYear)` plus any years present in loaded bills.
 */
export function billingYearOptions(
  currentMonth: string,
  selectedMonth: string,
  bills: readonly Pick<CreditCardBill, 'billing_month'>[] = [],
): number[] {
  const currentYear = Number(currentMonth.slice(0, 4));
  const fallbackYear = Number.isInteger(currentYear) && currentYear > 0
    ? currentYear
    : new Date().getFullYear();
  const parsedSelected = Number(selectedMonth.slice(0, 4));
  const selectedYear = Number.isInteger(parsedSelected) && parsedSelected > 0
    ? parsedSelected
    : fallbackYear;

  const minYear = Math.min(2020, fallbackYear - 5, selectedYear);
  const maxYear = Math.max(fallbackYear + 2, selectedYear);

  const years = new Set<number>();
  for (let year = minYear; year <= maxYear; year += 1) {
    years.add(year);
  }
  for (const bill of bills) {
    const billYearRaw = bill.billing_month.slice(0, 4);
    if (!YEAR_PART_RE.test(billYearRaw)) continue;
    const billYear = Number(billYearRaw);
    if (billYear > 0) years.add(billYear);
  }
  return [...years].sort((a, b) => a - b);
}

/** Update either the "year" ("YYYY") or "month" ("01".."12") part of a "YYYY-MM" string. */
export function setBillingMonthPart(
  billingMonth: string,
  part: 'month' | 'year',
  value: string,
): string {
  if (!isValidBillingMonth(billingMonth)) return billingMonth;
  const [year, month] = billingMonth.split('-');
  if (part === 'month') {
    if (!MONTH_PART_RE.test(value)) return billingMonth;
    return `${year}-${value}`;
  }
  if (!YEAR_PART_RE.test(value)) return billingMonth;
  return `${value}-${month}`;
}

/**
 * Whether a card should appear in a month-scoped billing view ("YYYY-MM").
 * Active cards are always visible. Closed cards with a recorded `closed_on` date
 * stay visible in billing months strictly prior to the closure month and are hidden
 * from the closure month onward. Closed cards without `closed_on` are hidden.
 */
export function isCardVisibleInMonth(
  card: Pick<CreditCard, 'status' | 'closed_on'>,
  billingMonth: string,
): boolean {
  if (card.status !== 'closed') return true;
  if (!card.closed_on) return false;
  return billingMonth < card.closed_on.slice(0, 7);
}

/** Clamp a day-of-month (1..31) to the last valid day of the given year and 1-based month. */
function clampedDateISO(year: number, month1Based: number, day: number): string {
  const lastDay = new Date(year, month1Based, 0).getDate();
  const safeDay = Math.max(1, Math.min(day, lastDay));
  return `${year}-${String(month1Based).padStart(2, '0')}-${String(safeDay).padStart(2, '0')}`;
}

/** Compute default statement and due ISO dates for a billing month ("YYYY-MM"). */
export function defaultBillDates(
  card: Pick<CreditCard, 'statement_day' | 'due_day'>,
  billingMonth: string,
): { statementDate: string | null; dueDate: string } {
  const match = /^(\d{4})-(\d{2})$/.exec(billingMonth);
  if (!match) return { statementDate: null, dueDate: '' };
  const year = Number(match[1]);
  const month = Number(match[2]);
  const statementDate =
    card.statement_day !== null && card.statement_day !== undefined
      ? clampedDateISO(year, month, card.statement_day)
      : null;

  let dueYear = year;
  let dueMonth = month;
  if (card.statement_day !== null && card.due_day <= card.statement_day) {
    const next = shiftMonth(billingMonth, 1).split('-');
    dueYear = Number(next[0]);
    dueMonth = Number(next[1]);
  }
  const dueDate = clampedDateISO(dueYear, dueMonth, card.due_day);
  return { statementDate, dueDate };
}

/** Unpaid balance for a bill in paise (never negative). */
export function billUnpaidPaise(
  bill: Pick<CreditCardBill, 'statement_amount_paise' | 'paid_amount_paise' | 'status'>,
): number {
  if (bill.status === 'paid') return 0;
  return Math.max(0, bill.statement_amount_paise - bill.paid_amount_paise);
}

/** Utilization percentage (0..100+) or null when credit limit is missing or zero. */
export function utilizationPct(
  unpaidPaise: number,
  limitPaise: number | null | undefined,
): number | null {
  if (!limitPaise || limitPaise <= 0) return null;
  return (Math.max(0, unpaidPaise) / limitPaise) * 100;
}

/** Format a utilization ratio to 1 decimal place with % sign. */
export function formatUtilization(pct: number | null): string {
  if (pct === null || !Number.isFinite(pct)) return '-';
  return `${pct.toFixed(1)}%`;
}

/** Semantic tone for utilization stat card and hints. */
export function utilizationTone(pct: number | null): {
  cardTone: 'blue' | 'red' | 'amber' | 'neutral';
  hintTone: 'muted' | 'negative';
  label: string;
} {
  if (pct === null) {
    return { cardTone: 'neutral', hintTone: 'muted', label: 'Add credit limits to track' };
  }
  if (pct > 50) {
    return { cardTone: 'red', hintTone: 'negative', label: 'High utilization (above 50%)' };
  }
  if (pct >= 30) {
    return { cardTone: 'amber', hintTone: 'muted', label: 'Moderate (30% to 50%)' };
  }
  return { cardTone: 'blue', hintTone: 'muted', label: 'Healthy (under 30%)' };
}

/** True when the card should appear in the Fee waivers tab. */
export function cardHasFeeWaiver(
  card: Pick<CreditCard, 'annual_fee_paise' | 'fee_waiver_spend_paise'>,
): boolean {
  return card.annual_fee_paise > 0 || (card.fee_waiver_spend_paise ?? 0) > 0;
}

/** Short label for renewal month (1..12). */
export function renewalMonthLabel(month: number | null | undefined): string {
  if (!month || month < 1 || month > 12) return '-';
  return MONTH_NAMES[month - 1].slice(0, 3);
}

/** Display label for card status. */
export function cardStatusLabel(status: string): string {
  return status === 'closed' ? 'Closed' : 'Active';
}

/** Display label for bill status. */
export function billStatusLabel(status: string): string {
  if (status === 'paid') return 'Paid';
  if (status === 'partial') return 'Partial';
  return 'Unpaid';
}

/** Display title for a card with optional last4 indicator. */
export function cardDisplayName(card: Pick<CreditCard, 'name' | 'last4'>): string {
  return card.last4 ? `${card.name} ••${card.last4}` : card.name;
}

/** Accessible card name: reads "ending in NNNN" instead of masked bullets. */
export function cardAccessibleName(card: Pick<CreditCard, 'name' | 'last4'>): string {
  return card.last4 ? `${card.name}, ending in ${card.last4}` : card.name;
}

/** Prior billing months' unpaid/partial bills for cards that still exist. */
export function carryOverUnpaidBills<T extends CreditCardBill>(
  bills: readonly T[],
  cards: readonly Pick<CreditCard, 'id'>[],
  billingMonth: string,
): T[] {
  const cardIds = new Set(cards.map((card) => card.id));
  return bills
    .filter(
      (bill) =>
        cardIds.has(bill.credit_card_id) &&
        bill.billing_month < billingMonth &&
        billUnpaidPaise(bill) > 0,
    )
    .sort(
      (a, b) =>
        a.billing_month.localeCompare(b.billing_month) ||
        a.due_date.localeCompare(b.due_date) ||
        a.id - b.id,
    );
}

/** Sum unpaid balances and count bills with a remaining balance. */
export function unpaidBillTotals(
  rows: readonly { bill: Pick<CreditCardBill, 'statement_amount_paise' | 'paid_amount_paise' | 'status'> | null }[],
): { unpaidTotalPaise: number; pendingCount: number } {
  let unpaidTotalPaise = 0;
  let pendingCount = 0;
  for (const row of rows) {
    if (!row.bill) continue;
    const unpaid = billUnpaidPaise(row.bill);
    if (unpaid <= 0) continue;
    unpaidTotalPaise += unpaid;
    pendingCount += 1;
  }
  return { unpaidTotalPaise, pendingCount };
}

export interface CreditCardUtilization {
  totalLimitPaise: number;
  unpaidOnLimitedCardsPaise: number;
  pct: number | null;
}

/**
 * Household utilization across active cards, including every unpaid/partial bill
 * up to and including the selected billing month (carried-over bills included).
 */
export function creditCardUtilization(
  cards: readonly Pick<CreditCard, 'id' | 'status' | 'credit_limit_paise'>[],
  bills: readonly CreditCardBill[],
  throughMonth?: string,
): CreditCardUtilization {
  const active = cards.filter((card) => card.status === 'active');
  const totalLimitPaise = active.reduce(
    (sum, card) => sum + (card.credit_limit_paise ?? 0),
    0,
  );
  const limitedIds = new Set(
    active
      .filter((card) => (card.credit_limit_paise ?? 0) > 0)
      .map((card) => card.id),
  );
  const unpaidOnLimitedCardsPaise = bills.reduce((sum, bill) => {
    if (!limitedIds.has(bill.credit_card_id)) return sum;
    if (throughMonth && bill.billing_month > throughMonth) return sum;
    return sum + billUnpaidPaise(bill);
  }, 0);
  return {
    totalLimitPaise,
    unpaidOnLimitedCardsPaise,
    pct: utilizationPct(unpaidOnLimitedCardsPaise, totalLimitPaise),
  };
}

/**
 * Bills for one card in newest-first order. Closed cards stop at their closure
 * month so history never implies ongoing spend after closure.
 */
export function cardHistoryBills<T extends CreditCardBill>(
  card: Pick<CreditCard, 'id' | 'status' | 'closed_on'>,
  bills: readonly T[],
): T[] {
  const cutoff =
    card.status === 'closed' && card.closed_on ? card.closed_on.slice(0, 7) : null;
  return bills
    .filter(
      (bill) =>
        bill.credit_card_id === card.id &&
        (cutoff === null || bill.billing_month <= cutoff),
    )
    .sort((a, b) => b.billing_month.localeCompare(a.billing_month) || b.id - a.id);
}

/** Auto-compute own pocket share from statement amount and split amounts. */
export function computeOwnPocketPaise(
  statementAmountPaise: number,
  splitAmountsPaise: readonly number[],
): number {
  const splitSum = splitAmountsPaise.reduce((sum, value) => sum + value, 0);
  return statementAmountPaise - splitSum;
}

/** A bill becomes urgent when it is unpaid/partial and due in fewer than 7 days. */
export const DUE_SOON_DAYS = 7;

export type SortDirection = 'asc' | 'desc';

export interface SortState<K extends string> {
  key: K;
  direction: SortDirection;
}

/** Toggle ascending/descending for the active column, or start ascending on a new column. */
export function toggleSort<K extends string>(
  current: SortState<K> | null,
  key: K,
): SortState<K> {
  if (current?.key === key) {
    return { key, direction: current.direction === 'asc' ? 'desc' : 'asc' };
  }
  return { key, direction: 'asc' };
}

export interface BillDueUrgency {
  days: number | null;
  label: string | null;
  overdue: boolean;
  urgent: boolean;
}

/**
 * Relative due label and urgency for a bill. Paid bills never produce a due label or
 * urgency hint; unpaid and partial bills are urgent when due in under 7 days.
 */
export function billDueUrgency(
  bill: Pick<CreditCardBill, 'status' | 'due_date'>,
  days: number | null = daysUntil(bill.due_date),
): BillDueUrgency {
  if (bill.status === 'paid' || days === null) {
    return { days, label: null, overdue: false, urgent: false };
  }
  return {
    days,
    label: relativeDueLabel(days),
    overdue: days < 0,
    urgent: days < DUE_SOON_DAYS,
  };
}

export type BillSortKey = 'card' | 'statement' | 'due' | 'status';
export type CardSortKey =
  | 'card'
  | 'issuer'
  | 'limit'
  | 'billingDays'
  | 'renewal'
  | 'annualFee'
  | 'status';

export interface CreditCardBillRow {
  card: CreditCard;
  bill: CreditCardBill | null;
}

function compareCardNames(
  a: Pick<CreditCard, 'name' | 'last4'> & { id?: number },
  b: Pick<CreditCard, 'name' | 'last4'> & { id?: number },
): number {
  const byName = cardDisplayName(a).localeCompare(cardDisplayName(b), 'en', {
    sensitivity: 'base',
    numeric: true,
  });
  if (byName !== 0) return byName;
  return (a.id ?? 0) - (b.id ?? 0);
}

/**
 * Status column sort order: Overdue, Partial, Unpaid, Paid, No bill.
 * Paid bills never count as overdue even when their due date has passed.
 */
export function billStatusSortRank(
  bill: Pick<CreditCardBill, 'status' | 'due_date'> | null,
  days: number | null = bill ? daysUntil(bill.due_date) : null,
): number {
  if (!bill) return 4;
  if (bill.status === 'paid') return 3;
  if (billDueUrgency(bill, days).overdue) return 0;
  if (bill.status === 'partial') return 1;
  return 2;
}

function compareDefaultBillRows(a: CreditCardBillRow, b: CreditCardBillRow): number {
  const aUnpaid = a.bill ? billUnpaidPaise(a.bill) > 0 : false;
  const bUnpaid = b.bill ? billUnpaidPaise(b.bill) > 0 : false;
  if (aUnpaid !== bUnpaid) return aUnpaid ? -1 : 1;
  if (a.bill && b.bill) {
    const byDueDate = a.bill.due_date.localeCompare(b.bill.due_date);
    if (byDueDate !== 0) return byDueDate;
    return compareCardNames(a.card, b.card);
  }
  const byDueDay = a.card.due_day - b.card.due_day;
  if (byDueDay !== 0) return byDueDay;
  return compareCardNames(a.card, b.card);
}

function billRowDueDate(row: CreditCardBillRow, billingMonth: string): string {
  if (row.bill) return row.bill.due_date;
  return defaultBillDates(row.card, billingMonth).dueDate;
}

/**
 * Sort Bills due rows. A null sort preserves the default order of unpaid bills first
 * (including partial), then by due date.
 */
export function sortCreditCardBillRows<T extends CreditCardBillRow>(
  rows: readonly T[],
  sort: SortState<BillSortKey> | null,
  billingMonth = '',
): T[] {
  const result = [...rows];
  if (!sort) return result.sort(compareDefaultBillRows);
  const direction = sort.direction === 'asc' ? 1 : -1;
  return result.sort((a, b) => {
    let cmp = 0;
    switch (sort.key) {
      case 'card':
        cmp = compareCardNames(a.card, b.card) * direction;
        break;
      case 'statement': {
        const aDate = a.bill?.statement_date ?? '';
        const bDate = b.bill?.statement_date ?? '';
        if (!aDate && !bDate) cmp = 0;
        else if (!aDate) return 1;
        else if (!bDate) return -1;
        else cmp = aDate.localeCompare(bDate) * direction;
        break;
      }
      case 'due': {
        const aDate = billRowDueDate(a, billingMonth);
        const bDate = billRowDueDate(b, billingMonth);
        if (!aDate && !bDate) cmp = 0;
        else if (!aDate) return 1;
        else if (!bDate) return -1;
        else cmp = aDate.localeCompare(bDate) * direction;
        break;
      }
      case 'status':
        cmp =
          (billStatusSortRank(a.bill) - billStatusSortRank(b.bill)) * direction;
        break;
    }
    if (cmp === 0) cmp = compareDefaultBillRows(a, b) * direction;
    return cmp;
  });
}

function compareCardBillingDays(
  a: Pick<CreditCard, 'statement_day' | 'due_day'>,
  b: Pick<CreditCard, 'statement_day' | 'due_day'>,
  direction: SortDirection,
): number {
  const dir = direction === 'asc' ? 1 : -1;
  const aStmt = a.statement_day;
  const bStmt = b.statement_day;
  if (aStmt == null || bStmt == null) {
    if (aStmt != null) return -1;
    if (bStmt != null) return 1;
  } else {
    const byStmt = (aStmt - bStmt) * dir;
    if (byStmt !== 0) return byStmt;
  }
  const byDue = (a.due_day - b.due_day) * dir;
  if (byDue !== 0) return byDue;
  return 0;
}

function compareNullableStrings(
  a: string | null | undefined,
  b: string | null | undefined,
  direction: SortDirection,
): number {
  const aVal = a?.trim() ?? '';
  const bVal = b?.trim() ?? '';
  if (!aVal && !bVal) return 0;
  if (!aVal) return 1;
  if (!bVal) return -1;
  const dir = direction === 'asc' ? 1 : -1;
  return aVal.localeCompare(bVal, 'en', { sensitivity: 'base', numeric: true }) * dir;
}

function compareNullableNumbers(
  a: number | null | undefined,
  b: number | null | undefined,
  direction: SortDirection,
): number {
  const aMissing = a === null || a === undefined;
  const bMissing = b === null || b === undefined;
  if (aMissing && bMissing) return 0;
  if (aMissing) return 1;
  if (bMissing) return -1;
  const dir = direction === 'asc' ? 1 : -1;
  return (a - b) * dir;
}

/** Sort the All cards table by card name, issuer, limit, statement/due day, renewal, annual fee, or status. */
export function sortCreditCards<
  T extends Pick<
    CreditCard,
    | 'id'
    | 'name'
    | 'last4'
    | 'issuer'
    | 'credit_limit_paise'
    | 'statement_day'
    | 'due_day'
    | 'fee_renewal_month'
    | 'annual_fee_paise'
    | 'status'
  >,
>(cards: readonly T[], sort: SortState<CardSortKey> | null): T[] {
  const result = [...cards];
  if (!sort) return result;
  const direction = sort.direction === 'asc' ? 1 : -1;
  const statusRank = (card: Pick<CreditCard, 'status'>) =>
    card.status === 'closed' ? 1 : 0;
  return result.sort((a, b) => {
    let cmp = 0;
    switch (sort.key) {
      case 'card':
        return compareCardNames(a, b) * direction;
      case 'issuer':
        cmp = compareNullableStrings(a.issuer, b.issuer, sort.direction);
        break;
      case 'limit':
        cmp = compareNullableNumbers(
          a.credit_limit_paise,
          b.credit_limit_paise,
          sort.direction,
        );
        break;
      case 'billingDays':
        cmp = compareCardBillingDays(a, b, sort.direction);
        break;
      case 'renewal':
        cmp = compareNullableNumbers(
          a.fee_renewal_month,
          b.fee_renewal_month,
          sort.direction,
        );
        break;
      case 'annualFee':
        cmp = ((a.annual_fee_paise ?? 0) - (b.annual_fee_paise ?? 0)) * direction;
        break;
      case 'status':
        cmp = (statusRank(a) - statusRank(b)) * direction;
        break;
    }
    if (cmp !== 0) return cmp;
    return compareCardNames(a, b) * direction;
  });
}

export interface SortOption {
  value: string;
  label: string;
}

/** Sort choices for bills, including the default urgency order. */
export const BILL_SORT_OPTIONS: readonly SortOption[] = [
  { value: 'urgency', label: 'Urgency (default)' },
  { value: 'due:asc', label: 'Due date (soonest first)' },
  { value: 'due:desc', label: 'Due date (latest first)' },
  { value: 'statement:asc', label: 'Statement date (earliest first)' },
  { value: 'statement:desc', label: 'Statement date (latest first)' },
  { value: 'card:asc', label: 'Card (A-Z)' },
  { value: 'card:desc', label: 'Card (Z-A)' },
  { value: 'status:asc', label: 'Status (overdue first)' },
  { value: 'status:desc', label: 'Status (reverse)' },
];

/** Sort choices for the All cards list, including the default order. */
export const CARD_SORT_OPTIONS: readonly SortOption[] = [
  { value: 'default', label: 'Default order' },
  { value: 'card:asc', label: 'Card (A-Z)' },
  { value: 'card:desc', label: 'Card (Z-A)' },
  { value: 'issuer:asc', label: 'Issuer (A-Z)' },
  { value: 'issuer:desc', label: 'Issuer (Z-A)' },
  { value: 'limit:desc', label: 'Limit (high to low)' },
  { value: 'limit:asc', label: 'Limit (low to high)' },
  { value: 'billingDays:asc', label: 'Stmt / Due day (low to high)' },
  { value: 'billingDays:desc', label: 'Stmt / Due day (high to low)' },
  { value: 'renewal:asc', label: 'Renewal month (Jan-Dec)' },
  { value: 'renewal:desc', label: 'Renewal month (Dec-Jan)' },
  { value: 'annualFee:asc', label: 'Annual fee (low to high)' },
  { value: 'annualFee:desc', label: 'Annual fee (high to low)' },
  { value: 'status:asc', label: 'Status (active first)' },
  { value: 'status:desc', label: 'Status (closed first)' },
];

export function billSortOptionValue(sort: SortState<BillSortKey> | null): string {
  return sort ? `${sort.key}:${sort.direction}` : 'urgency';
}

export function billSortFromOption(value: string): SortState<BillSortKey> | null {
  if (value === 'urgency') return null;
  const [key, direction] = value.split(':');
  if (
    (key === 'card' || key === 'statement' || key === 'due' || key === 'status') &&
    (direction === 'asc' || direction === 'desc')
  ) {
    return { key, direction };
  }
  return null;
}

export function cardSortOptionValue(sort: SortState<CardSortKey> | null): string {
  return sort ? `${sort.key}:${sort.direction}` : 'default';
}

const CARD_SORT_KEYS: ReadonlySet<string> = new Set<CardSortKey>([
  'card',
  'issuer',
  'limit',
  'billingDays',
  'renewal',
  'annualFee',
  'status',
]);

export function cardSortFromOption(value: string): SortState<CardSortKey> | null {
  if (value === 'default') return null;
  const [key, direction] = value.split(':');
  if (CARD_SORT_KEYS.has(key) && (direction === 'asc' || direction === 'desc')) {
    return { key: key as CardSortKey, direction };
  }
  return null;
}

export type OptionalCardColumnKey =
  | 'limit'
  | 'billingDays'
  | 'annualFee'
  | 'pdfPassword';

export interface CardColumnOption {
  key: OptionalCardColumnKey;
  label: string;
}

export const CARD_OPTIONAL_COLUMNS: readonly CardColumnOption[] = [
  { key: 'limit', label: 'Limit' },
  { key: 'billingDays', label: 'Stmt / Due day' },
  { key: 'annualFee', label: 'Annual fee' },
  { key: 'pdfPassword', label: 'PDF password' },
];

export type CardColumnVisibility = Record<OptionalCardColumnKey, boolean>;

export const DEFAULT_CARD_COLUMN_VISIBILITY: CardColumnVisibility = {
  limit: true,
  billingDays: true,
  annualFee: true,
  pdfPassword: true,
};

export const CARD_COLUMNS_STORAGE_KEY = 'wt_cc_visible_columns_v1';

/** Parse persisted column visibility JSON safely, defaulting unknown or missing keys to visible. */
export function parseCardColumnVisibility(raw: string | null): CardColumnVisibility {
  const result: CardColumnVisibility = { ...DEFAULT_CARD_COLUMN_VISIBILITY };
  if (!raw) return result;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return result;
    }
    const record = parsed as Record<string, unknown>;
    for (const column of CARD_OPTIONAL_COLUMNS) {
      if (typeof record[column.key] === 'boolean') {
        result[column.key] = record[column.key] as boolean;
      }
    }
  } catch {
    return { ...DEFAULT_CARD_COLUMN_VISIBILITY };
  }
  return result;
}

/** Load column visibility from storage safely (returns defaults when unavailable). */
export function loadCardColumnVisibility(
  storage?: Pick<Storage, 'getItem'> | null,
): CardColumnVisibility {
  try {
    const target =
      storage !== undefined
        ? storage
        : typeof window !== 'undefined'
          ? window.localStorage
          : null;
    if (!target) return { ...DEFAULT_CARD_COLUMN_VISIBILITY };
    return parseCardColumnVisibility(target.getItem(CARD_COLUMNS_STORAGE_KEY));
  } catch {
    return { ...DEFAULT_CARD_COLUMN_VISIBILITY };
  }
}

/** Save column visibility to storage safely (ignores quota/privacy errors). */
export function saveCardColumnVisibility(
  visibility: CardColumnVisibility,
  storage?: Pick<Storage, 'setItem'> | null,
): void {
  try {
    const target =
      storage !== undefined
        ? storage
        : typeof window !== 'undefined'
          ? window.localStorage
          : null;
    if (!target) return;
    target.setItem(CARD_COLUMNS_STORAGE_KEY, JSON.stringify(visibility));
  } catch {
    // Ignore storage errors (private browsing, disabled storage, quota exceeded).
  }
}

export const DEFAULT_CREDIT_CARD_STORAGE_KEY = 'wt_cc_default_card_id_v1';

/** Parse a persisted default credit card ID safely. Returns null for empty or invalid values. */
export function parseDefaultCreditCardId(raw: string | null): number | null {
  if (!raw) return null;
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const parsed = Number(trimmed);
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : null;
}

/** Load the default credit card ID from storage safely (returns null when unavailable). */
export function loadDefaultCreditCardId(
  storage?: Pick<Storage, 'getItem'> | null,
): number | null {
  try {
    const target =
      storage !== undefined
        ? storage
        : typeof window !== 'undefined'
          ? window.localStorage
          : null;
    if (!target) return null;
    return parseDefaultCreditCardId(target.getItem(DEFAULT_CREDIT_CARD_STORAGE_KEY));
  } catch {
    return null;
  }
}

/** Save or clear the default credit card ID in storage safely (ignores quota/privacy errors). */
export function saveDefaultCreditCardId(
  cardId: number | null,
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
    if (cardId !== null && Number.isSafeInteger(cardId) && cardId > 0) {
      target.setItem(DEFAULT_CREDIT_CARD_STORAGE_KEY, String(cardId));
    } else {
      target.removeItem(DEFAULT_CREDIT_CARD_STORAGE_KEY);
    }
  } catch {
    // Ignore storage errors (private browsing, disabled storage, quota exceeded).
  }
}

/**
 * Resolve a saved default credit card ID against loaded cards.
 * Returns null when the card is missing, deleted, or no longer active.
 */
export function resolveDefaultCreditCardId<T extends Pick<CreditCard, 'id' | 'status'>>(
  cards: readonly T[],
  savedCardId: number | null,
): number | null {
  if (savedCardId === null) return null;
  const match = cards.find((card) => card.id === savedCardId && card.status === 'active');
  return match ? match.id : null;
}

/**
 * Cards offered in the expense form: active cards, plus only the currently linked
 * closed card when editing a historical expense so saving preserves its link.
 */
export function expenseCreditCardOptions<T extends Pick<CreditCard, 'id' | 'status'>>(
  cards: readonly T[],
  linkedCardId?: number | string | null,
): T[] {
  const raw =
    typeof linkedCardId === 'string' ? linkedCardId.trim() : (linkedCardId ?? null);
  const parsed = raw === null || raw === '' ? null : Number(raw);
  const linked = parsed !== null && Number.isInteger(parsed) ? parsed : null;
  return cards.filter(
    (card) => card.status === 'active' || (linked !== null && card.id === linked),
  );
}

/** Status label with the operational closed date when recorded. */
export function cardStatusDisplayLabel(
  card: Pick<CreditCard, 'status'> & { closed_on?: string | null },
): string {
  if (card.status !== 'closed') return cardStatusLabel(card.status);
  return card.closed_on ? `Closed ${formatShortDate(card.closed_on)}` : 'Closed';
}

export interface CardSpendingStats {
  billCount: number;
  paidBillCount: number;
  unpaidBillCount: number;
  totalStatementPaise: number;
  ytdStatementPaise: number;
  selectedMonthStatementPaise: number;
  hasSelectedMonthBill: boolean;
  paidAmountPaise: number;
  outstandingPaise: number;
  averageStatementPaise: number | null;
  splitsTotalPaise: number;
  ownPocketTotalPaise: number;
  lastBill: CreditCardBill | null;
}

/** Aggregate spending stats for one card from loaded bills and the selected billing month. */
export function cardSpendingStats(
  cardId: number,
  bills: readonly CreditCardBill[],
  selectedMonth: string,
): CardSpendingStats {
  const selectedYear = selectedMonth.slice(0, 4);
  let billCount = 0;
  let paidBillCount = 0;
  let totalStatementPaise = 0;
  let ytdStatementPaise = 0;
  let selectedMonthStatementPaise = 0;
  let hasSelectedMonthBill = false;
  let paidAmountPaise = 0;
  let outstandingPaise = 0;
  let splitsTotalPaise = 0;
  let ownPocketTotalPaise = 0;
  let lastBill: CreditCardBill | null = null;

  for (const bill of bills) {
    if (bill.credit_card_id !== cardId) continue;
    billCount += 1;
    totalStatementPaise += bill.statement_amount_paise;
    if (
      selectedYear &&
      bill.billing_month.startsWith(selectedYear) &&
      bill.billing_month <= selectedMonth
    ) {
      ytdStatementPaise += bill.statement_amount_paise;
    }
    if (bill.billing_month === selectedMonth) {
      hasSelectedMonthBill = true;
      selectedMonthStatementPaise += bill.statement_amount_paise;
    }
    if (bill.status === 'paid') paidBillCount += 1;
    paidAmountPaise += bill.paid_amount_paise;
    outstandingPaise += billUnpaidPaise(bill);
    splitsTotalPaise += bill.splits.reduce((sum, split) => sum + split.amount_paise, 0);
    ownPocketTotalPaise += bill.own_pocket_paise;
    if (
      !lastBill ||
      bill.billing_month > lastBill.billing_month ||
      (bill.billing_month === lastBill.billing_month && bill.id > lastBill.id)
    ) {
      lastBill = bill;
    }
  }

  return {
    billCount,
    paidBillCount,
    unpaidBillCount: billCount - paidBillCount,
    totalStatementPaise,
    ytdStatementPaise,
    selectedMonthStatementPaise,
    hasSelectedMonthBill,
    paidAmountPaise,
    outstandingPaise,
    averageStatementPaise:
      billCount > 0 ? Math.round(totalStatementPaise / billCount) : null,
    splitsTotalPaise,
    ownPocketTotalPaise,
    lastBill,
  };
}
