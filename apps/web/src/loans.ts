// Pure loan summary, due-urgency and sorting helpers shared by the Loans page and unit tests.

import { daysUntil } from './format.ts';

export interface LoanRateInput {
  outstanding_principal_paise: number;
  annual_rate_pct?: number | string | null;
}

export interface LoanSortInput {
  id: number;
  name: string;
  lender?: string | null;
  type: string;
  status: string;
  principal_paise: number;
  outstanding_principal_paise: number;
  emi_paise: number;
  next_due_on?: string | null;
  last_payment_on?: string | null;
  closed_on?: string | null;
}

export type LoanSortKey =
  | 'name'
  | 'lender'
  | 'outstanding'
  | 'emi'
  | 'due'
  | 'progress'
  | 'last_payment';

export type LoanSortDirection = 'asc' | 'desc';

export interface LoanSortState {
  key: LoanSortKey;
  direction: LoanSortDirection;
}

export const DEFAULT_LOAN_SORT: LoanSortState = { key: 'name', direction: 'asc' };

export const LOAN_SORT_OPTIONS: readonly { value: LoanSortKey; label: string }[] = [
  { value: 'name', label: 'Loan' },
  { value: 'lender', label: 'Lender / type' },
  { value: 'outstanding', label: 'Outstanding' },
  { value: 'emi', label: 'EMI' },
  { value: 'due', label: 'Due date' },
  { value: 'progress', label: 'Progress' },
  { value: 'last_payment', label: 'Last payment' },
];

export function defaultLoanSortDirection(key: LoanSortKey): LoanSortDirection {
  switch (key) {
    case 'name':
    case 'lender':
    case 'due':
      return 'asc';
    case 'outstanding':
    case 'emi':
    case 'progress':
    case 'last_payment':
      return 'desc';
  }
}

export function toggleLoanSort(current: LoanSortState, key: LoanSortKey): LoanSortState {
  if (current.key === key) {
    return { key, direction: current.direction === 'asc' ? 'desc' : 'asc' };
  }
  return { key, direction: defaultLoanSortDirection(key) };
}

/** Repaid percentage in [0, 100], returning 0 when principal_paise <= 0 on active loans. */
export function loanRepaidPercent(
  loan: Pick<LoanSortInput, 'status' | 'principal_paise' | 'outstanding_principal_paise'>,
): number {
  if (loan.principal_paise <= 0) {
    return loan.status === 'closed' ? 100 : 0;
  }
  if (loan.status !== 'active') {
    return loan.status === 'closed' ? 100 : 0;
  }
  return Math.max(
    0,
    Math.min(100, ((loan.principal_paise - loan.outstanding_principal_paise) / loan.principal_paise) * 100),
  );
}

export interface LoanDueUrgency {
  overdue: boolean;
  urgent: boolean;
  label: string | null;
}

/** Urgency metadata for an active loan's next due date (within 7 days or overdue). */
export function loanDueUrgency(
  loan: Pick<LoanSortInput, 'status' | 'next_due_on'>,
  daysOverride?: number | null,
): LoanDueUrgency {
  if (loan.status !== 'active' || !loan.next_due_on) {
    return { overdue: false, urgent: false, label: null };
  }
  const days = daysOverride === undefined ? daysUntil(loan.next_due_on) : daysOverride;
  if (days === null) return { overdue: false, urgent: false, label: null };
  if (days < 0) return { overdue: true, urgent: true, label: 'Overdue' };
  if (days === 0) return { overdue: false, urgent: true, label: 'Today' };
  if (days <= 7) return { overdue: false, urgent: true, label: `In ${days}d` };
  return { overdue: false, urgent: false, label: null };
}

function compareNullableIsoDate(
  a: string | null | undefined,
  b: string | null | undefined,
  dir: number,
): number {
  const aVal = a || null;
  const bVal = b || null;
  if (aVal === null && bVal === null) return 0;
  // Nulls always sort last in both ascending and descending directions.
  if (aVal === null) return 1;
  if (bVal === null) return -1;
  return aVal.localeCompare(bVal) * dir;
}

function compareText(a: string, b: string): number {
  return a.localeCompare(b, 'en', { sensitivity: 'base' });
}

function effectiveLastPaymentDate(loan: LoanSortInput): string | null {
  if (loan.status === 'closed') {
    return loan.closed_on ?? loan.last_payment_on ?? null;
  }
  return loan.last_payment_on ?? null;
}

/** Sort loans by the selected column. Null due/payment dates always appear last. */
export function sortLoans<T extends LoanSortInput>(
  loans: readonly T[],
  sort: LoanSortState,
): T[] {
  const dir = sort.direction === 'asc' ? 1 : -1;
  return [...loans].sort((a, b) => {
    let cmp = 0;
    switch (sort.key) {
      case 'name':
        cmp = compareText(a.name, b.name) * dir;
        break;
      case 'lender': {
        const lenderA = (a.lender ?? '').trim();
        const lenderB = (b.lender ?? '').trim();
        if (lenderA !== lenderB) {
          cmp = compareText(lenderA, lenderB) * dir;
        } else {
          cmp = compareText(a.type, b.type) * dir;
        }
        break;
      }
      case 'outstanding':
        cmp = ((a.outstanding_principal_paise ?? 0) - (b.outstanding_principal_paise ?? 0)) * dir;
        break;
      case 'emi':
        cmp = ((a.emi_paise ?? 0) - (b.emi_paise ?? 0)) * dir;
        break;
      case 'due':
        cmp = compareNullableIsoDate(
          a.status === 'active' ? a.next_due_on : null,
          b.status === 'active' ? b.next_due_on : null,
          dir,
        );
        break;
      case 'progress':
        cmp = (loanRepaidPercent(a) - loanRepaidPercent(b)) * dir;
        break;
      case 'last_payment':
        cmp = compareNullableIsoDate(
          effectiveLastPaymentDate(a),
          effectiveLastPaymentDate(b),
          dir,
        );
        break;
    }
    if (cmp !== 0) return cmp;
    const byName = compareText(a.name, b.name);
    if (byName !== 0) return byName;
    return a.id - b.id;
  });
}

/**
 * Outstanding-principal-weighted average annual interest rate (% p.a.).
 *
 * Includes only loans with positive outstanding principal and a finite
 * non-negative numeric rate (0% loans with positive balance count in the
 * denominator). Returns null when total weighted principal is zero.
 */
export function weightedInterestRate(loans: readonly LoanRateInput[]): number | null {
  let weightedSum = 0;
  let totalPrincipal = 0;

  for (const loan of loans) {
    const principal = loan.outstanding_principal_paise;
    if (typeof principal !== 'number' || !Number.isFinite(principal) || principal <= 0) {
      continue;
    }
    const rawRate = loan.annual_rate_pct;
    if (
      rawRate === null ||
      rawRate === undefined ||
      (typeof rawRate === 'string' && !rawRate.trim())
    ) {
      continue;
    }
    const rate = typeof rawRate === 'number' ? rawRate : Number(rawRate);
    if (!Number.isFinite(rate) || rate < 0) {
      continue;
    }
    weightedSum += principal * rate;
    totalPrincipal += principal;
  }

  if (totalPrincipal <= 0) return null;
  return weightedSum / totalPrincipal;
}
