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
export type CardSortKey = 'card' | 'billingDays' | 'status';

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

/** Sort the All cards table by card name, statement/due day, or status. */
export function sortCreditCards<
  T extends Pick<
    CreditCard,
    'id' | 'name' | 'last4' | 'statement_day' | 'due_day' | 'status'
  >,
>(cards: readonly T[], sort: SortState<CardSortKey> | null): T[] {
  const result = [...cards];
  if (!sort) return result;
  const direction = sort.direction === 'asc' ? 1 : -1;
  const statusRank = (card: Pick<CreditCard, 'status'>) =>
    card.status === 'closed' ? 1 : 0;
  return result.sort((a, b) => {
    switch (sort.key) {
      case 'card':
        return compareCardNames(a, b) * direction;
      case 'billingDays': {
        const cmp = compareCardBillingDays(a, b, sort.direction);
        if (cmp !== 0) return cmp;
        return compareCardNames(a, b) * direction;
      }
      case 'status': {
        const cmp = (statusRank(a) - statusRank(b)) * direction;
        if (cmp !== 0) return cmp;
        return compareCardNames(a, b) * direction;
      }
    }
  });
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
