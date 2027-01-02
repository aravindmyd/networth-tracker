// Pure client-side analytics helpers for cashflow trends, emergency runway,
// and loan prepayment "what-if" simulation. Zero backend migrations required.

import { formatMonthTick } from './format.ts';

export interface CashflowMonthPoint {
  month: string;
  label: string;
  incomePaise: number;
  expensePaise: number;
  savingsPaise: number;
  savingsRatePct: number | null;
}

export interface CashflowTrendResult {
  points: CashflowMonthPoint[];
  totalIncomePaise: number;
  totalExpensePaise: number;
  avgMonthlyExpensePaise: number;
  avgSavingsRatePct: number | null;
  hasData: boolean;
}

export type EmergencyRunwayStatus = 'strong' | 'moderate' | 'low' | 'unknown';

export interface EmergencyRunwayResult {
  months: number | null;
  status: EmergencyRunwayStatus;
}

export interface LoanPrepaymentInput {
  outstandingPaise: number;
  annualRatePct: number;
  emiPaise: number;
  lumpSumPaise: number;
  extraMonthlyPaise: number;
}

export interface LoanPrepaymentResult {
  baselineMonths: number | null;
  baselineInterestPaise: number | null;
  newMonths: number | null;
  newInterestPaise: number | null;
  interestSavedPaise: number;
  monthsSaved: number;
  nonAmortizing: boolean;
}

const MAX_SIMULATION_MONTHS = 600;
const MONTH_KEY_RE = /^\d{4}-\d{2}$/;
const LIQUID_ASSET_CATEGORIES = new Set(['cash', 'bank', 'fd', 'rd']);

function toSafePaise(value: number | null | undefined): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) return 0;
  return Math.max(0, Math.trunc(value));
}

/** Generate `count` YYYY-MM keys ending at `endMonth`, ordered oldest to newest. */
export function recentMonthKeys(endMonth: string, count = 12): string[] {
  const match = /^(\d{4})-(\d{2})/.exec(endMonth);
  if (!match || count <= 0) return [];
  const endYear = Number(match[1]);
  const endMonthIndex = Number(match[2]) - 1;
  const totalEnd = endYear * 12 + endMonthIndex;
  const keys: string[] = [];
  for (let offset = count - 1; offset >= 0; offset -= 1) {
    const total = totalEnd - offset;
    const year = Math.floor(total / 12);
    const month = (total % 12) + 1;
    keys.push(`${year}-${String(month).padStart(2, '0')}`);
  }
  return keys;
}

/** Sum active liquid assets (cash, bank, FD, RD, or explicit cash asset_class). */
export function liquidAssetsTotalPaise(
  assets: ReadonlyArray<{
    category: string;
    status?: string;
    current_value_paise: number;
    current_value_available?: boolean;
    details?: Record<string, unknown> | null;
  }>,
): number {
  let total = 0;
  for (const asset of assets) {
    if (asset.status && asset.status !== 'active') continue;
    if (asset.current_value_available === false) continue;
    const classOverride =
      typeof asset.details?.asset_class === 'string' ? asset.details.asset_class : null;
    if (LIQUID_ASSET_CATEGORIES.has(asset.category) || classOverride === 'cash') {
      total += toSafePaise(asset.current_value_paise);
    }
  }
  return total;
}

/**
 * Build a 12-month cashflow trend from month keys and per-month income/expense maps.
 * Keeps up to the last 12 unique valid YYYY-MM months in chronological order.
 */
export function buildCashflowTrend(
  months: readonly string[],
  incomeByMonth: Readonly<Record<string, number>>,
  expenseByMonth: Readonly<Record<string, number>>,
): CashflowTrendResult {
  const uniqueSorted = [...new Set(months.filter((m) => MONTH_KEY_RE.test(m)))].sort();
  const windowMonths = uniqueSorted.slice(-12);

  let totalIncomePaise = 0;
  let totalExpensePaise = 0;
  let activeExpenseMonths = 0;
  let incomeForSavingsRate = 0;
  let savingsForRate = 0;
  let hasData = false;

  const points: CashflowMonthPoint[] = windowMonths.map((month) => {
    const incomePaise = toSafePaise(incomeByMonth[month]);
    const expensePaise = toSafePaise(expenseByMonth[month]);
    const savingsPaise = incomePaise - expensePaise;
    const savingsRatePct =
      incomePaise > 0 ? Math.round((savingsPaise / incomePaise) * 1000) / 10 : null;

    if (incomePaise > 0 || expensePaise > 0) hasData = true;
    totalIncomePaise += incomePaise;
    totalExpensePaise += expensePaise;
    if (expensePaise > 0) activeExpenseMonths += 1;
    if (incomePaise > 0) {
      incomeForSavingsRate += incomePaise;
      savingsForRate += savingsPaise;
    }

    return {
      month,
      label: formatMonthTick(month),
      incomePaise,
      expensePaise,
      savingsPaise,
      savingsRatePct,
    };
  });

  const avgMonthlyExpensePaise =
    activeExpenseMonths > 0 ? Math.round(totalExpensePaise / activeExpenseMonths) : 0;
  const avgSavingsRatePct =
    incomeForSavingsRate > 0
      ? Math.round((savingsForRate / incomeForSavingsRate) * 1000) / 10
      : null;

  return {
    points,
    totalIncomePaise,
    totalExpensePaise,
    avgMonthlyExpensePaise,
    avgSavingsRatePct,
    hasData,
  };
}

/**
 * Compute emergency fund runway in months from liquid assets and average monthly expense.
 * Strong: >= 6 months, Moderate: >= 3 months, Low: < 3 months, Unknown: no expense baseline.
 */
export function computeEmergencyRunway(
  liquidAssetsPaise: number,
  avgMonthlyExpensePaise: number,
): EmergencyRunwayResult {
  if (
    !Number.isFinite(liquidAssetsPaise) ||
    !Number.isFinite(avgMonthlyExpensePaise) ||
    avgMonthlyExpensePaise <= 0
  ) {
    return { months: null, status: 'unknown' };
  }
  const safeLiquid = Math.max(0, liquidAssetsPaise);
  const months = Math.round((safeLiquid / avgMonthlyExpensePaise) * 10) / 10;
  let status: EmergencyRunwayStatus = 'low';
  if (months >= 6) {
    status = 'strong';
  } else if (months >= 3) {
    status = 'moderate';
  }
  return { months, status };
}

function runAmortization(
  principalPaise: number,
  monthlyRate: number,
  monthlyPaymentPaise: number,
): { months: number; totalInterestPaise: number } | null {
  let balance = principalPaise;
  if (balance <= 0) return { months: 0, totalInterestPaise: 0 };
  if (monthlyPaymentPaise <= 0) return null;

  let totalInterest = 0;
  let months = 0;

  while (balance > 0.5) {
    if (months >= MAX_SIMULATION_MONTHS) return null;
    const interest = balance * monthlyRate;
    if (monthlyRate > 0 && monthlyPaymentPaise <= interest + 1e-6) {
      return null;
    }
    const principalPaid = Math.min(balance, monthlyPaymentPaise - interest);
    if (principalPaid <= 0) return null;
    balance -= principalPaid;
    totalInterest += interest;
    months += 1;
  }

  return {
    months,
    totalInterestPaise: Math.round(totalInterest),
  };
}

/**
 * Pure client-side reducing-balance loan prepayment simulator.
 * Safely handles zero interest, lump sums >= outstanding principal, and non-amortizing inputs.
 */
export function simulateLoanPrepayment({
  outstandingPaise,
  annualRatePct,
  emiPaise,
  lumpSumPaise,
  extraMonthlyPaise,
}: LoanPrepaymentInput): LoanPrepaymentResult {
  const principal = toSafePaise(outstandingPaise);
  const ratePct =
    typeof annualRatePct === 'number' && Number.isFinite(annualRatePct)
      ? Math.max(0, annualRatePct)
      : 0;
  const emi = toSafePaise(emiPaise);
  const lumpSum = toSafePaise(lumpSumPaise);
  const extraMonthly = toSafePaise(extraMonthlyPaise);

  if (principal === 0) {
    return {
      baselineMonths: 0,
      baselineInterestPaise: 0,
      newMonths: 0,
      newInterestPaise: 0,
      interestSavedPaise: 0,
      monthsSaved: 0,
      nonAmortizing: false,
    };
  }

  const monthlyRate = ratePct / 100 / 12;
  const baseline = runAmortization(principal, monthlyRate, emi);

  const reducedPrincipal = Math.max(0, principal - lumpSum);
  const accelerated =
    reducedPrincipal === 0
      ? { months: 0, totalInterestPaise: 0 }
      : runAmortization(reducedPrincipal, monthlyRate, emi + extraMonthly);

  if (!baseline && !accelerated) {
    return {
      baselineMonths: null,
      baselineInterestPaise: null,
      newMonths: null,
      newInterestPaise: null,
      interestSavedPaise: 0,
      monthsSaved: 0,
      nonAmortizing: true,
    };
  }

  if (!baseline) {
    return {
      baselineMonths: null,
      baselineInterestPaise: null,
      newMonths: accelerated ? accelerated.months : null,
      newInterestPaise: accelerated ? accelerated.totalInterestPaise : null,
      interestSavedPaise: 0,
      monthsSaved: 0,
      nonAmortizing: true,
    };
  }

  if (!accelerated) {
    return {
      baselineMonths: baseline.months,
      baselineInterestPaise: baseline.totalInterestPaise,
      newMonths: null,
      newInterestPaise: null,
      interestSavedPaise: 0,
      monthsSaved: 0,
      nonAmortizing: true,
    };
  }

  return {
    baselineMonths: baseline.months,
    baselineInterestPaise: baseline.totalInterestPaise,
    newMonths: accelerated.months,
    newInterestPaise: accelerated.totalInterestPaise,
    interestSavedPaise: Math.max(0, baseline.totalInterestPaise - accelerated.totalInterestPaise),
    monthsSaved: Math.max(0, baseline.months - accelerated.months),
    nonAmortizing: false,
  };
}
