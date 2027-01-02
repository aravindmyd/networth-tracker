// Pure client-side analytics helpers for cashflow trends, emergency runway,
// and loan prepayment "what-if" simulation. Zero backend migrations required.

import { currentMonthKolkata, formatMonthShort, formatMonthTick } from './format.ts';

export type CashflowRange = '6M' | '12M' | 'FY' | 'All';

export interface CashflowBasis {
  includeLoans: boolean;
  includeInsurance: boolean;
  includeInvestments: boolean;
}

export const DEFAULT_CASHFLOW_BASIS: CashflowBasis = {
  includeLoans: true,
  includeInsurance: true,
  includeInvestments: false,
};

export const CASHFLOW_BASIS_STORAGE_KEY = 'wt_cashflow_basis_v1';
export const CASHFLOW_BASIS_EVENT = 'wt:cashflow-basis-changed';

export interface CashflowOutflowSummary {
  spent_paise: number;
  needs_paise?: number;
  wants_paise?: number;
  loan_repayment_paise?: number;
  insurance_paise?: number;
  invested_paise?: number;
  excluded_investment_paise?: number;
  excluded_loan_paise?: number;
  excluded_other_paise?: number;
}

export interface CashflowMonthBreakdown {
  livingPaise: number;
  needsPaise: number;
  wantsPaise: number;
  loanPaise: number;
  insurancePaise: number;
  investmentsPaise: number;
  excludedPaise: number;
}

export interface CashflowMonthPoint {
  month: string;
  label: string;
  incomePaise: number;
  expensePaise: number;
  savingsPaise: number;
  savingsRatePct: number | null;
  breakdown?: CashflowMonthBreakdown;
}

export interface CashflowTrendOptions {
  range?: CashflowRange;
  referenceMonth?: string;
  breakdownByMonth?: Readonly<Record<string, CashflowMonthBreakdown | undefined>>;
}

export interface CashflowTrendResult {
  points: CashflowMonthPoint[];
  totalIncomePaise: number;
  totalExpensePaise: number;
  totalSavingsPaise: number;
  avgMonthlyIncomePaise: number;
  avgMonthlyExpensePaise: number;
  avgSavingsRatePct: number | null;
  hasData: boolean;
}

export type EmergencyRunwayStatus = 'strong' | 'moderate' | 'low' | 'unknown';
export type RunwayBasis = 'essential' | 'total';
export type RunwayTargetMonths = 3 | 6 | 9 | 12;

export interface EmergencyRunwayOptions {
  targetMonths?: RunwayTargetMonths;
  basis?: RunwayBasis;
}

export interface EmergencyRunwayResult {
  months: number | null;
  status: EmergencyRunwayStatus;
  targetMonths: RunwayTargetMonths;
  basis: RunwayBasis;
  gapPaise: number;
  surplusPaise: number;
}

export interface LiquidAssetInput {
  id?: number;
  name?: string;
  category: string;
  status?: string;
  current_value_paise: number;
  current_value_available?: boolean;
  details?: Record<string, unknown> | null;
}

export interface LiquidAssetBreakdown {
  totalPaise: number;
  fixedDepositTotalPaise: number;
  items: LiquidAssetInput[];
}

export interface LoanPrepaymentInput {
  outstandingPaise: number;
  annualRatePct: number;
  emiPaise: number;
  lumpSumPaise: number;
  extraMonthlyPaise: number;
  startMonth?: string;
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

export interface LoanAmortizationPoint {
  monthIndex: number;
  month: string;
  label: string;
  baselineBalancePaise: number;
  scenarioBalancePaise: number;
  baselineInterestPaise: number;
  scenarioInterestPaise: number;
  cumulativeInterestSavedPaise: number;
}

export interface LoanAmortizationResult {
  points: LoanAmortizationPoint[];
  baselineMonths: number | null;
  newMonths: number | null;
  baselinePayoffMonth: string | null;
  baselinePayoffLabel: string | null;
  newPayoffMonth: string | null;
  newPayoffLabel: string | null;
  baselineInterestPaise: number | null;
  newInterestPaise: number | null;
  interestSavedPaise: number;
  monthsSaved: number;
  nonAmortizing: boolean;
}

const MAX_SIMULATION_MONTHS = 600;
const MONTH_KEY_RE = /^\d{4}-\d{2}$/;
const LIQUID_ASSET_CATEGORIES = new Set(['cash', 'bank', 'fd', 'rd']);
const FIXED_DEPOSIT_CATEGORIES = new Set(['fd', 'rd']);

function toSafePaise(value: number | null | undefined): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) return 0;
  return Math.max(0, Math.trunc(value));
}

/** Extract line-item breakdown metadata from a MoneyFlowSummary-like object. */
export function summaryToBreakdown(summary: CashflowOutflowSummary): CashflowMonthBreakdown {
  return {
    livingPaise: toSafePaise(summary.spent_paise),
    needsPaise: toSafePaise(summary.needs_paise),
    wantsPaise: toSafePaise(summary.wants_paise),
    loanPaise: toSafePaise(summary.loan_repayment_paise),
    insurancePaise: toSafePaise(summary.insurance_paise),
    investmentsPaise: toSafePaise(summary.invested_paise),
    excludedPaise:
      toSafePaise(summary.excluded_investment_paise) +
      toSafePaise(summary.excluded_loan_paise) +
      toSafePaise(summary.excluded_other_paise),
  };
}

/** Compute monthly outflow in paise according to the active CashflowBasis toggles. */
export function computeOutflowPaise(
  summary: CashflowOutflowSummary,
  basis: CashflowBasis = DEFAULT_CASHFLOW_BASIS,
): number {
  return (
    toSafePaise(summary.spent_paise) +
    (basis.includeLoans ? toSafePaise(summary.loan_repayment_paise) : 0) +
    (basis.includeInsurance ? toSafePaise(summary.insurance_paise) : 0) +
    (basis.includeInvestments ? toSafePaise(summary.invested_paise) : 0)
  );
}

/** Compute monthly outflow in paise directly from a normalized breakdown object. */
export function computeBreakdownOutflowPaise(
  breakdown: CashflowMonthBreakdown,
  basis: CashflowBasis = DEFAULT_CASHFLOW_BASIS,
): number {
  return (
    toSafePaise(breakdown.livingPaise) +
    (basis.includeLoans ? toSafePaise(breakdown.loanPaise) : 0) +
    (basis.includeInsurance ? toSafePaise(breakdown.insurancePaise) : 0) +
    (basis.includeInvestments ? toSafePaise(breakdown.investmentsPaise) : 0)
  );
}

/** Return true if the given basis matches the default (Living + Loan EMIs + Insurance). */
export function isDefaultCashflowBasis(basis: CashflowBasis): boolean {
  return (
    basis.includeLoans === DEFAULT_CASHFLOW_BASIS.includeLoans &&
    basis.includeInsurance === DEFAULT_CASHFLOW_BASIS.includeInsurance &&
    basis.includeInvestments === DEFAULT_CASHFLOW_BASIS.includeInvestments
  );
}

/** Return semantic labels switched automatically when Investments are included. */
export function cashflowSavingsLabels(basis: CashflowBasis): {
  outflowLabel: string;
  netLabel: string;
  rateLabel: string;
  positiveLabel: string;
} {
  if (basis.includeInvestments) {
    return {
      outflowLabel: 'Outflow',
      netLabel: 'Free cash',
      rateLabel: 'Free cash rate',
      positiveLabel: 'Positive free cash',
    };
  }
  return {
    outflowLabel: 'Outflow',
    netLabel: 'Net savings',
    rateLabel: 'Savings rate',
    positiveLabel: 'Positive savings',
  };
}

/** Return the compact badge label describing the active basis. */
export function cashflowBasisShortLabel(basis: CashflowBasis): string {
  const parts = ['Living'];
  if (basis.includeLoans) parts.push('EMIs');
  if (basis.includeInsurance) parts.push('Ins.');
  if (basis.includeInvestments) parts.push('Inv.');
  return parts.length === 1 ? 'Living only' : parts.join(' + ');
}

/** Build the live human-readable formula caption for the active CashflowBasis. */
export function cashflowBasisFormula(basis: CashflowBasis): string {
  const included: string[] = [];
  if (basis.includeLoans) included.push('Loan EMIs');
  if (basis.includeInsurance) included.push('Insurance');
  if (basis.includeInvestments) included.push('Investments');
  const outflowTerms =
    included.length === 0 ? 'Living (Needs + Wants)' : `Living + ${included.join(' + ')}`;
  const { netLabel } = cashflowSavingsLabels(basis);
  return `Outflow = ${outflowTerms} · ${netLabel} = Income − Outflow`;
}

/** Safely parse a JSON string or raw object into a valid CashflowBasis. */
export function parseCashflowBasis(raw: unknown): CashflowBasis {
  let candidate: unknown = raw;
  if (typeof raw === 'string') {
    if (!raw.trim()) return { ...DEFAULT_CASHFLOW_BASIS };
    try {
      candidate = JSON.parse(raw);
    } catch {
      return { ...DEFAULT_CASHFLOW_BASIS };
    }
  }
  if (!candidate || typeof candidate !== 'object' || Array.isArray(candidate)) {
    return { ...DEFAULT_CASHFLOW_BASIS };
  }
  const obj = candidate as Record<string, unknown>;
  return {
    includeLoans:
      typeof obj.includeLoans === 'boolean'
        ? obj.includeLoans
        : DEFAULT_CASHFLOW_BASIS.includeLoans,
    includeInsurance:
      typeof obj.includeInsurance === 'boolean'
        ? obj.includeInsurance
        : DEFAULT_CASHFLOW_BASIS.includeInsurance,
    includeInvestments:
      typeof obj.includeInvestments === 'boolean'
        ? obj.includeInvestments
        : DEFAULT_CASHFLOW_BASIS.includeInvestments,
  };
}

/** Safely load the persisted CashflowBasis from localStorage (never throws in SSR/restricted storage). */
export function loadCashflowBasis(): CashflowBasis {
  try {
    if (typeof window === 'undefined' || !window.localStorage) {
      return { ...DEFAULT_CASHFLOW_BASIS };
    }
    return parseCashflowBasis(window.localStorage.getItem(CASHFLOW_BASIS_STORAGE_KEY));
  } catch {
    return { ...DEFAULT_CASHFLOW_BASIS };
  }
}

/** Safely persist CashflowBasis to localStorage (never throws in SSR/restricted storage). */
export function saveCashflowBasis(basis: CashflowBasis): void {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return;
    window.localStorage.setItem(CASHFLOW_BASIS_STORAGE_KEY, JSON.stringify(basis));
  } catch {
    // Ignore storage quota or security errors in restricted browsing contexts.
  }
}

function addMonthsToKey(monthKey: string, offset: number): string {
  const match = /^(\d{4})-(\d{2})/.exec(monthKey);
  if (!match) return monthKey;
  const total = Number(match[1]) * 12 + (Number(match[2]) - 1) + offset;
  const year = Math.floor(total / 12);
  const month = (total % 12) + 1;
  return `${year}-${String(month).padStart(2, '0')}`;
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

/** Return the 12 YYYY-MM keys (Apr to Mar) for the Indian financial year containing `referenceMonth`. */
export function indianFinancialYearMonths(referenceMonth: string): string[] {
  const match = /^(\d{4})-(\d{2})/.exec(referenceMonth);
  if (!match) return [];
  const year = Number(match[1]);
  const month = Number(match[2]);
  const fyStartYear = month >= 4 ? year : year - 1;
  const keys: string[] = [];
  for (let i = 0; i < 12; i += 1) {
    const total = fyStartYear * 12 + 3 + i; // April is month index 3
    const y = Math.floor(total / 12);
    const m = (total % 12) + 1;
    keys.push(`${y}-${String(m).padStart(2, '0')}`);
  }
  return keys;
}

/** Filter unique valid YYYY-MM months according to the selected cashflow range. */
export function filterCashflowMonths(
  months: readonly string[],
  range: CashflowRange = '12M',
  referenceMonth?: string,
): string[] {
  const uniqueSorted = [...new Set(months.filter((m) => MONTH_KEY_RE.test(m)))].sort();
  if (range === 'All') return uniqueSorted;
  if (range === '6M') return uniqueSorted.slice(-6);
  if (range === 'FY') {
    const ref =
      referenceMonth && MONTH_KEY_RE.test(referenceMonth)
        ? referenceMonth
        : (uniqueSorted[uniqueSorted.length - 1] ?? currentMonthKolkata());
    const fySet = new Set(indianFinancialYearMonths(ref));
    return uniqueSorted.filter((m) => fySet.has(m));
  }
  return uniqueSorted.slice(-12);
}

/** Sum active liquid assets (cash, bank, FD, RD, or explicit cash asset_class). */
export function liquidAssetsTotalPaise(
  assets: ReadonlyArray<LiquidAssetInput>,
): number {
  return liquidAssetsBreakdown(assets).totalPaise;
}

/** Return active liquid assets plus total, with optional exclusion of FDs and RDs. */
export function liquidAssetsBreakdown(
  assets: ReadonlyArray<LiquidAssetInput>,
  options?: { excludeFixedDeposits?: boolean },
): LiquidAssetBreakdown {
  const excludeFds = options?.excludeFixedDeposits === true;
  let totalPaise = 0;
  let fixedDepositTotalPaise = 0;
  const items: LiquidAssetInput[] = [];

  for (const asset of assets) {
    if (asset.status && asset.status !== 'active') continue;
    if (asset.current_value_available === false) continue;
    const classOverride =
      typeof asset.details?.asset_class === 'string' ? asset.details.asset_class : null;
    if (!LIQUID_ASSET_CATEGORIES.has(asset.category) && classOverride !== 'cash') continue;

    const value = toSafePaise(asset.current_value_paise);
    const isFdOrRd = FIXED_DEPOSIT_CATEGORIES.has(asset.category) && classOverride !== 'cash';
    if (isFdOrRd) fixedDepositTotalPaise += value;
    if (excludeFds && isFdOrRd) continue;

    totalPaise += value;
    items.push(asset);
  }

  return { totalPaise, fixedDepositTotalPaise, items };
}

/**
 * Build a cashflow trend from month keys and per-month income/expense maps.
 * Defaults to the last 12 unique valid YYYY-MM months in chronological order.
 */
export function buildCashflowTrend(
  months: readonly string[],
  incomeByMonth: Readonly<Record<string, number>>,
  expenseByMonth: Readonly<Record<string, number>>,
  options?: CashflowTrendOptions,
): CashflowTrendResult {
  const range = options?.range ?? '12M';
  const windowMonths = filterCashflowMonths(months, range, options?.referenceMonth);

  let totalIncomePaise = 0;
  let totalExpensePaise = 0;
  let activeIncomeMonths = 0;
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
    if (incomePaise > 0) activeIncomeMonths += 1;
    if (expensePaise > 0) activeExpenseMonths += 1;
    if (incomePaise > 0) {
      incomeForSavingsRate += incomePaise;
      savingsForRate += savingsPaise;
    }

    const breakdown = options?.breakdownByMonth?.[month];
    return {
      month,
      label: formatMonthTick(month),
      incomePaise,
      expensePaise,
      savingsPaise,
      savingsRatePct,
      ...(breakdown ? { breakdown } : {}),
    };
  });

  const avgMonthlyIncomePaise =
    activeIncomeMonths > 0 ? Math.round(totalIncomePaise / activeIncomeMonths) : 0;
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
    totalSavingsPaise: totalIncomePaise - totalExpensePaise,
    avgMonthlyIncomePaise,
    avgMonthlyExpensePaise,
    avgSavingsRatePct,
    hasData,
  };
}

/**
 * Compute emergency fund runway in months from liquid assets and average monthly expense.
 * Strong: >= targetMonths, Moderate: >= targetMonths / 2, Low: < targetMonths / 2,
 * Unknown: no expense baseline.
 */
export function computeEmergencyRunway(
  liquidAssetsPaise: number,
  avgMonthlyExpensePaise: number,
  options?: EmergencyRunwayOptions,
): EmergencyRunwayResult {
  const targetMonths: RunwayTargetMonths = options?.targetMonths ?? 6;
  const basis: RunwayBasis = options?.basis ?? 'total';

  if (
    !Number.isFinite(liquidAssetsPaise) ||
    !Number.isFinite(avgMonthlyExpensePaise) ||
    avgMonthlyExpensePaise <= 0
  ) {
    return {
      months: null,
      status: 'unknown',
      targetMonths,
      basis,
      gapPaise: 0,
      surplusPaise: 0,
    };
  }

  const safeLiquid = Math.max(0, liquidAssetsPaise);
  const safeExpense = Math.max(1, avgMonthlyExpensePaise);
  const targetPaise = Math.round(safeExpense * targetMonths);
  const months = Math.round((safeLiquid / safeExpense) * 10) / 10;

  let status: EmergencyRunwayStatus = 'low';
  if (months >= targetMonths) {
    status = 'strong';
  } else if (months >= targetMonths / 2) {
    status = 'moderate';
  }

  const diff = safeLiquid - targetPaise;
  return {
    months,
    status,
    targetMonths,
    basis,
    gapPaise: diff < 0 ? Math.abs(Math.round(diff)) : 0,
    surplusPaise: diff > 0 ? Math.round(diff) : 0,
  };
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

function runAmortizationSchedule(
  principalPaise: number,
  monthlyRate: number,
  monthlyPaymentPaise: number,
): {
  months: number;
  totalInterestPaise: number;
  balances: number[];
  interests: number[];
} | null {
  if (principalPaise <= 0) {
    return { months: 0, totalInterestPaise: 0, balances: [0], interests: [0] };
  }
  if (monthlyPaymentPaise <= 0) return null;

  let balance = principalPaise;
  let totalInterest = 0;
  let months = 0;
  const balances: number[] = [Math.round(principalPaise)];
  const interests: number[] = [0];

  while (balance > 0.5) {
    if (months >= MAX_SIMULATION_MONTHS) return null;
    const interest = balance * monthlyRate;
    if (monthlyRate > 0 && monthlyPaymentPaise <= interest + 1e-6) {
      return null;
    }
    const principalPaid = Math.min(balance, monthlyPaymentPaise - interest);
    if (principalPaid <= 0) return null;
    balance = Math.max(0, balance - principalPaid);
    totalInterest += interest;
    months += 1;
    balances.push(Math.round(balance));
    interests.push(Math.round(totalInterest));
  }

  return {
    months,
    totalInterestPaise: Math.round(totalInterest),
    balances,
    interests,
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

/**
 * Build a month-by-month reducing-balance amortization curve comparing Baseline vs.
 * With Prepayment (lump sum applied today + extra monthly EMI).
 */
export function buildLoanAmortizationSeries({
  outstandingPaise,
  annualRatePct,
  emiPaise,
  lumpSumPaise,
  extraMonthlyPaise,
  startMonth,
}: LoanPrepaymentInput): LoanAmortizationResult {
  const principal = toSafePaise(outstandingPaise);
  const ratePct =
    typeof annualRatePct === 'number' && Number.isFinite(annualRatePct)
      ? Math.max(0, annualRatePct)
      : 0;
  const emi = toSafePaise(emiPaise);
  const lumpSum = toSafePaise(lumpSumPaise);
  const extraMonthly = toSafePaise(extraMonthlyPaise);
  const originMonth =
    startMonth && MONTH_KEY_RE.test(startMonth) ? startMonth : currentMonthKolkata();

  if (principal === 0) {
    return {
      points: [],
      baselineMonths: 0,
      newMonths: 0,
      baselinePayoffMonth: originMonth,
      baselinePayoffLabel: formatMonthShort(originMonth),
      newPayoffMonth: originMonth,
      newPayoffLabel: formatMonthShort(originMonth),
      baselineInterestPaise: 0,
      newInterestPaise: 0,
      interestSavedPaise: 0,
      monthsSaved: 0,
      nonAmortizing: false,
    };
  }

  const monthlyRate = ratePct / 100 / 12;
  const baseline = runAmortizationSchedule(principal, monthlyRate, emi);
  const reducedPrincipal = Math.max(0, principal - lumpSum);
  const accelerated =
    reducedPrincipal === 0
      ? { months: 0, totalInterestPaise: 0, balances: [0], interests: [0] }
      : runAmortizationSchedule(reducedPrincipal, monthlyRate, emi + extraMonthly);

  if (!baseline || !accelerated) {
    return {
      points: [],
      baselineMonths: baseline ? baseline.months : null,
      newMonths: accelerated ? accelerated.months : null,
      baselinePayoffMonth: baseline ? addMonthsToKey(originMonth, baseline.months) : null,
      baselinePayoffLabel: baseline
        ? formatMonthShort(addMonthsToKey(originMonth, baseline.months))
        : null,
      newPayoffMonth: accelerated ? addMonthsToKey(originMonth, accelerated.months) : null,
      newPayoffLabel: accelerated
        ? formatMonthShort(addMonthsToKey(originMonth, accelerated.months))
        : null,
      baselineInterestPaise: baseline ? baseline.totalInterestPaise : null,
      newInterestPaise: accelerated ? accelerated.totalInterestPaise : null,
      interestSavedPaise: 0,
      monthsSaved: 0,
      nonAmortizing: true,
    };
  }

  const horizon = Math.max(baseline.months, accelerated.months);
  const points: LoanAmortizationPoint[] = [];
  for (let i = 0; i <= horizon; i += 1) {
    const month = addMonthsToKey(originMonth, i);
    const baselineBalancePaise = baseline.balances[i] ?? 0;
    const scenarioBalancePaise = accelerated.balances[i] ?? 0;
    const baselineInterestPaise =
      baseline.interests[i] ?? baseline.totalInterestPaise;
    const scenarioInterestPaise =
      accelerated.interests[i] ?? accelerated.totalInterestPaise;
    points.push({
      monthIndex: i,
      month,
      label: formatMonthShort(month),
      baselineBalancePaise,
      scenarioBalancePaise,
      baselineInterestPaise,
      scenarioInterestPaise,
      cumulativeInterestSavedPaise: Math.max(
        0,
        baselineInterestPaise - scenarioInterestPaise,
      ),
    });
  }

  const baselinePayoffMonth = addMonthsToKey(originMonth, baseline.months);
  const newPayoffMonth = addMonthsToKey(originMonth, accelerated.months);

  return {
    points,
    baselineMonths: baseline.months,
    newMonths: accelerated.months,
    baselinePayoffMonth,
    baselinePayoffLabel: formatMonthShort(baselinePayoffMonth),
    newPayoffMonth,
    newPayoffLabel: formatMonthShort(newPayoffMonth),
    baselineInterestPaise: baseline.totalInterestPaise,
    newInterestPaise: accelerated.totalInterestPaise,
    interestSavedPaise: Math.max(
      0,
      baseline.totalInterestPaise - accelerated.totalInterestPaise,
    ),
    monthsSaved: Math.max(0, baseline.months - accelerated.months),
    nonAmortizing: false,
  };
}
