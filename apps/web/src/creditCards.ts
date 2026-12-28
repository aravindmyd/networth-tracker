import type { CreditCard, CreditCardBill, Owner } from './api';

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
