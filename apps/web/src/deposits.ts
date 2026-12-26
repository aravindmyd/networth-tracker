// FD/RD deposit preview helpers mirroring wealthtracker.domain.deposits.
// Money is integer paise. Compound maths uses fixed-point BigInt (40 decimal digits) so the
// live preview matches the server's Decimal/ROUND_HALF_UP result (the backend is authoritative).
// Conventions: tenure months via calendar add_months, ACT/365 day count, quarterly default
// compounding, cumulative payout (periodic non-cumulative FD holds principal at value).

import type { DepositSummary } from './api';

export type DepositCategory = 'fd' | 'rd';
export type CompoundingFrequency =
  | 'simple'
  | 'annual'
  | 'half_yearly'
  | 'quarterly'
  | 'monthly';
export type PayoutFrequency = 'cumulative' | 'periodic';

export const COMPOUNDING_OPTIONS: { value: CompoundingFrequency; label: string }[] = [
  { value: 'simple', label: 'Simple interest' },
  { value: 'annual', label: 'Annual' },
  { value: 'half_yearly', label: 'Half-yearly' },
  { value: 'quarterly', label: 'Quarterly' },
  { value: 'monthly', label: 'Monthly' },
];

export const PAYOUT_OPTIONS: { value: PayoutFrequency; label: string }[] = [
  { value: 'cumulative', label: 'At maturity (cumulative)' },
  { value: 'periodic', label: 'Periodic payout (non-cumulative)' },
];

export const COMPOUNDING_PER_YEAR: Record<CompoundingFrequency, number> = {
  simple: 0,
  annual: 1,
  half_yearly: 2,
  quarterly: 4,
  monthly: 12,
};

export const DEFAULT_COMPOUNDING_FREQUENCY: CompoundingFrequency = 'quarterly';
export const DEFAULT_PAYOUT_FREQUENCY: PayoutFrequency = 'cumulative';
export const MAX_ANNUAL_RATE_PCT = 100;
export const MAX_PERIODIC_RATE_DECIMALS = 4;
export const MAX_TENURE_MONTHS = 600;
export const MAX_DEPOSIT_AMOUNT_PAISE = 9_000_000_000_000_000;
export const MAX_DEPOSIT_VALUE_PAISE = 9_000_000_000_000_000;
const DAYS_PER_YEAR = 365n;
const RATE_SCALE = 10_000n; // percent with up to 4 decimals
const RATE_DENOMINATOR = 100n * RATE_SCALE;

const SCALE_DIGITS = 40;
const SCALE = 10n ** BigInt(SCALE_DIGITS);
const HALF_SCALE = SCALE / 2n;

export function compoundingLabel(value: string): string {
  return COMPOUNDING_OPTIONS.find((option) => option.value === value)?.label ?? value;
}

export function payoutLabel(value: string): string {
  return PAYOUT_OPTIONS.find((option) => option.value === value)?.label ?? value;
}

export function depositCategoryLabel(category: string): string {
  if (category === 'fd') return 'Fixed deposit';
  if (category === 'rd') return 'Recurring deposit';
  return category.toUpperCase();
}

/** Parse a non-negative annual percentage (0–100, up to 4 decimals) to canonical text. */
export function parseDepositRatePct(input: string): string | null {
  const trimmed = input.trim();
  if (!/^(?:\d+(?:\.\d+)?|\.\d+)$/.test(trimmed)) return null;
  const value = Number(trimmed);
  if (!Number.isFinite(value) || value < 0 || value > MAX_ANNUAL_RATE_PCT) return null;
  const [rawWhole, rawFraction] = trimmed.split('.');
  const whole = (rawWhole || '0').replace(/^0+(?=\d)/, '') || '0';
  const fraction = rawFraction ? rawFraction.replace(/0+$/, '') : '';
  const decimals = fraction.length;
  if (decimals > MAX_PERIODIC_RATE_DECIMALS) return null;
  return fraction ? `${whole}.${fraction}` : whole;
}

/** Parse a whole-number tenure in months (1–600). */
export function parseTenureMonths(input: string): number | null {
  const trimmed = input.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const value = Number(trimmed);
  if (!Number.isSafeInteger(value) || value < 1 || value > MAX_TENURE_MONTHS) return null;
  return value;
}

function utcDateFromParts(year: number, monthIndex: number, day: number): Date {
  const date = new Date(0);
  date.setUTCHours(0, 0, 0, 0);
  date.setUTCFullYear(year, monthIndex, day);
  return date;
}

/** Validate an ISO calendar date (YYYY-MM-DD, years 0001–9999 like Python date). */
export function parseIsoDate(input: string): string | null {
  const trimmed = input.trim();
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  if (year < 1 || year > 9999) return null;
  const date = utcDateFromParts(year, month - 1, day);
  if (
    date.getUTCFullYear() !== year ||
    date.getUTCMonth() !== month - 1 ||
    date.getUTCDate() !== day
  ) {
    return null;
  }
  return trimmed;
}

function isoToUtcDay(iso: string): number {
  const [year, month, day] = iso.split('-').map(Number);
  const date = utcDateFromParts(year, month - 1, day);
  return Math.round(date.getTime() / 86_400_000);
}

export function daysBetweenIso(fromIso: string, toIso: string): number {
  return isoToUtcDay(toIso) - isoToUtcDay(fromIso);
}

/** Calendar add months, clamping to the last day of the target month (mirrors backend). */
export function addDepositMonths(dateISO: string, months: number): string | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateISO);
  const base = parseIsoDate(dateISO);
  if (!match || !base) return null;
  const year = Number(match[1]);
  const monthIndex = Number(match[2]) - 1 + months;
  const targetYear = year + Math.floor(monthIndex / 12);
  const targetMonth = ((monthIndex % 12) + 12) % 12;
  if (targetYear < 1 || targetYear > 9999) return null;
  const lastDay = utcDateFromParts(targetYear, targetMonth + 1, 0).getUTCDate();
  const day = Math.min(Number(match[3]), lastDay);
  return `${String(targetYear).padStart(4, '0')}-${String(targetMonth + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

// --- Fixed-point BigInt helpers (non-negative values) -------------------------------------

function bnMul(a: bigint, b: bigint): bigint {
  return (a * b) / SCALE;
}

function bnLn(x: bigint): bigint {
  // ln(x / SCALE) for x >= SCALE, using ln(1+u) = 2 atanh(u/(2+u)).
  const u = x - SCALE;
  if (u <= 0n) return 0n;
  const z = (u * SCALE) / (2n * SCALE + u);
  const z2 = bnMul(z, z);
  let term = z;
  let sum = z;
  for (let k = 3n; k <= 400n; k += 2n) {
    term = bnMul(term, z2);
    const part = term / k;
    if (part === 0n) break;
    sum += part;
  }
  return 2n * sum;
}

const LN2 = bnLn(2n * SCALE);

function bnExp(x: bigint): bigint {
  if (x <= 0n) return SCALE;
  const k = x / LN2;
  const remainder = x - k * LN2;
  let sum = SCALE;
  let term = SCALE;
  for (let n = 1n; n <= 200n; n += 1n) {
    term = (term * remainder) / (n * SCALE);
    if (term === 0n) break;
    sum += term;
  }
  const shift = Number(k);
  if (shift > 400) return SCALE * (1n << 400n);
  return sum << BigInt(shift);
}

function parseRateScaled(ratePct: string): bigint {
  const [whole, fraction = ''] = ratePct.split('.');
  const frac = (fraction + '0000').slice(0, 4);
  return BigInt(whole || '0') * RATE_SCALE + BigInt(frac || '0');
}

type GrowthFactor = (days: number) => bigint;

function makeGrowthFactor(rateScaled: bigint, compounding: CompoundingFrequency): GrowthFactor {
  if (rateScaled === 0n) return () => SCALE;
  if (compounding === 'simple') {
    return (days) => {
      if (days <= 0) return SCALE;
      return (
        SCALE +
        (rateScaled * BigInt(days) * SCALE) / (RATE_DENOMINATOR * DAYS_PER_YEAR)
      );
    };
  }
  const periods = BigInt(COMPOUNDING_PER_YEAR[compounding]);
  const baseScaled = SCALE + (rateScaled * SCALE) / (periods * RATE_DENOMINATOR);
  const lnBase = bnLn(baseScaled);
  return (days) => {
    if (days <= 0) return SCALE;
    const exponentScaled = (SCALE * periods * BigInt(days)) / DAYS_PER_YEAR;
    return bnExp(bnMul(exponentScaled, lnBase));
  };
}

function principalTimesFactor(principalPaise: number, factorScaled: bigint): bigint {
  return (BigInt(principalPaise) * factorScaled + HALF_SCALE) / SCALE;
}

function sumPrincipalTimesFactor(principalPaise: number, factorSumScaled: bigint): bigint {
  return (BigInt(principalPaise) * factorSumScaled + HALF_SCALE) / SCALE;
}

function formatProgressPct(days: number, totalDays: number): string {
  if (totalDays <= 0 || days <= 0) return '0.0%';
  if (days >= totalDays) return '100.0%';
  const num = BigInt(days) * 1000n;
  const den = BigInt(totalDays);
  const tenths = (2n * num + den) / (2n * den);
  return `${(Number(tenths) / 10).toFixed(1)}%`;
}

function parseAmount(value: unknown): number | null {
  if (typeof value === 'number') {
    return Number.isSafeInteger(value) &&
      value > 0 &&
      value <= MAX_DEPOSIT_AMOUNT_PAISE
      ? value
      : null;
  }
  if (typeof value === 'string' && /^\d+$/.test(value.trim())) {
    const parsed = Number(value.trim());
    return Number.isSafeInteger(parsed) &&
      parsed > 0 &&
      parsed <= MAX_DEPOSIT_AMOUNT_PAISE
      ? parsed
      : null;
  }
  return null;
}

interface ParsedTerms {
  category: DepositCategory;
  principalPaise: number | null;
  monthlyInstallmentPaise: number | null;
  annualRatePct: string;
  rateScaled: bigint;
  startOn: string;
  maturityOn: string;
  tenureMonths: number;
  compounding: CompoundingFrequency;
  payout: PayoutFrequency;
}

const DEPOSIT_KEYS = [
  'principal_paise',
  'monthly_installment_paise',
  'annual_rate_pct',
  'start_on',
  'tenure_months',
  'maturity_on',
  'compounding_frequency',
  'payout_frequency',
] as const;

function isBlank(value: unknown): boolean {
  return value === null || value === undefined || (typeof value === 'string' && !value.trim());
}

function parseTerms(details: unknown, category: DepositCategory): ParsedTerms | null {
  if (!details || typeof details !== 'object' || Array.isArray(details)) return null;
  const record = details as Record<string, unknown>;
  if (!DEPOSIT_KEYS.some((key) => !isBlank(record[key]))) return null;
  let principalPaise: number | null = null;
  let monthlyInstallmentPaise: number | null = null;
  if (category === 'fd') {
    if (!isBlank(record.monthly_installment_paise)) return null;
    principalPaise = parseAmount(record.principal_paise);
    if (principalPaise === null) return null;
  } else {
    if (!isBlank(record.principal_paise)) return null;
    monthlyInstallmentPaise = parseAmount(record.monthly_installment_paise);
    if (monthlyInstallmentPaise === null) return null;
  }
  const rawRate = record.annual_rate_pct;
  if (isBlank(rawRate)) return null;
  const annualRatePct = parseDepositRatePct(String(rawRate));
  if (annualRatePct === null) return null;
  const startOn = parseIsoDate(String(record.start_on ?? ''));
  if (startOn === null) return null;

  let tenureMonths: number | null = null;
  let maturityOn: string | null = null;
  if (!isBlank(record.tenure_months)) {
    tenureMonths = parseTenureMonths(String(record.tenure_months));
    if (tenureMonths === null) return null;
    maturityOn = addDepositMonths(startOn, tenureMonths);
    if (maturityOn === null) return null;
  }
  if (!isBlank(record.maturity_on)) {
    const supplied = parseIsoDate(String(record.maturity_on));
    if (supplied === null) return null;
    if (tenureMonths === null) {
      if (daysBetweenIso(startOn, supplied) <= 0) return null;
      for (let candidate = 1; candidate <= MAX_TENURE_MONTHS; candidate++) {
        if (addDepositMonths(startOn, candidate) === supplied) {
          tenureMonths = candidate;
          break;
        }
      }
      if (tenureMonths === null) return null;
      maturityOn = supplied;
    } else if (supplied !== maturityOn) {
      return null;
    }
  }
  if (tenureMonths === null || maturityOn === null) return null;
  if (daysBetweenIso(startOn, maturityOn) <= 0) return null;

  const rawPayout = isBlank(record.payout_frequency)
    ? DEFAULT_PAYOUT_FREQUENCY
    : String(record.payout_frequency).trim().toLowerCase();
  if (rawPayout !== 'cumulative' && rawPayout !== 'periodic') return null;
  const payout = rawPayout as PayoutFrequency;
  if (category === 'rd' && payout !== 'cumulative') return null;

  const rawCompounding = isBlank(record.compounding_frequency)
    ? payout === 'periodic'
      ? 'simple'
      : DEFAULT_COMPOUNDING_FREQUENCY
    : String(record.compounding_frequency).trim().toLowerCase();
  if (!(rawCompounding in COMPOUNDING_PER_YEAR)) return null;
  const compounding = rawCompounding as CompoundingFrequency;
  if (payout === 'periodic' && compounding !== 'simple') return null;

  return {
    category,
    principalPaise,
    monthlyInstallmentPaise,
    annualRatePct,
    rateScaled: parseRateScaled(annualRatePct),
    startOn,
    maturityOn,
    tenureMonths,
    compounding,
    payout,
  };
}

function activeStatus(asOf: string, startOn: string, maturityOn: string): string {
  if (daysBetweenIso(startOn, asOf) < 0) return 'upcoming';
  if (daysBetweenIso(maturityOn, asOf) >= 0) return 'matured';
  return 'active';
}

/** Compute the FD/RD summary as of an ISO date (defaults to caller-provided today). */
export function computeDepositSummary(
  details: Record<string, unknown> | null | undefined,
  category: DepositCategory,
  asOfIso: string,
): DepositSummary | null {
  if (parseIsoDate(asOfIso) === null) return null;
  const terms = parseTerms(details, category);
  if (!terms) return null;
  const totalDays = daysBetweenIso(terms.startOn, terms.maturityOn);
  let elapsedDays = 0;
  if (daysBetweenIso(terms.maturityOn, asOfIso) >= 0) elapsedDays = totalDays;
  else if (daysBetweenIso(terms.startOn, asOfIso) > 0) {
    elapsedDays = daysBetweenIso(terms.startOn, asOfIso);
  }
  const progressPct = formatProgressPct(elapsedDays, totalDays);
  const status = activeStatus(asOfIso, terms.startOn, terms.maturityOn);
  const factor = makeGrowthFactor(terms.rateScaled, terms.compounding);

  if (category === 'fd' && terms.principalPaise !== null) {
    const principal = terms.principalPaise;
    let maturityValue: bigint;
    let currentValue: bigint;
    let totalInterest: bigint;
    let accruedInterest: bigint;
    if (terms.payout === 'periodic') {
      // round_half_up(principal × rate × days / (100 × 365)).
      const interestNum = BigInt(principal) * terms.rateScaled * BigInt(totalDays);
      const interestDen = RATE_DENOMINATOR * DAYS_PER_YEAR;
      totalInterest = (2n * interestNum + interestDen) / (2n * interestDen);
      maturityValue = BigInt(principal);
      currentValue = BigInt(principal);
      accruedInterest = 0n;
    } else {
      maturityValue = principalTimesFactor(principal, factor(totalDays));
      currentValue = principalTimesFactor(principal, factor(elapsedDays));
      if (currentValue > maturityValue) currentValue = maturityValue;
      totalInterest = maturityValue - BigInt(principal);
      accruedInterest = currentValue - BigInt(principal);
    }
    const maxValue = BigInt(MAX_DEPOSIT_VALUE_PAISE);
    if (
      maturityValue > maxValue ||
      currentValue > maxValue ||
      totalInterest > maxValue ||
      accruedInterest > maxValue
    ) {
      return null;
    }
    return {
      kind: 'fd',
      principal_paise: principal,
      monthly_installment_paise: null,
      annual_rate_pct: terms.annualRatePct,
      start_on: terms.startOn,
      maturity_on: terms.maturityOn,
      tenure_months: terms.tenureMonths,
      compounding_frequency: terms.compounding,
      payout_frequency: terms.payout,
      maturity_value_paise: Number(maturityValue),
      current_value_paise: Number(currentValue),
      invested_paise: principal,
      total_committed_paise: principal,
      accrued_interest_paise: Number(accruedInterest),
      total_interest_paise: Number(totalInterest),
      installments_paid: null,
      installments_total: null,
      progress_pct: progressPct,
      status,
    };
  }

  if (category === 'rd' && terms.monthlyInstallmentPaise !== null) {
    const installment = terms.monthlyInstallmentPaise;
    const months = terms.tenureMonths;
    const maxValue = BigInt(MAX_DEPOSIT_VALUE_PAISE);
    const totalCommittedBig = BigInt(installment) * BigInt(months);
    if (totalCommittedBig > maxValue) return null;
    const totalCommitted = Number(totalCommittedBig);
    const dueDates: string[] = [];
    for (let index = 0; index < months; index++) {
      const due = addDepositMonths(terms.startOn, index);
      if (due === null) return null;
      dueDates.push(due);
    }
    let maturityFactorSum = 0n;
    for (const due of dueDates) {
      maturityFactorSum += factor(daysBetweenIso(due, terms.maturityOn));
    }
    const maturityValue = sumPrincipalTimesFactor(installment, maturityFactorSum);
    if (maturityValue > maxValue) return null;
    let paid = 0;
    let currentValue: bigint;
    if (daysBetweenIso(terms.maturityOn, asOfIso) >= 0) {
      paid = months;
      currentValue = maturityValue;
    } else {
      let currentFactorSum = 0n;
      for (const due of dueDates) {
        if (daysBetweenIso(due, asOfIso) >= 0) {
          paid += 1;
          currentFactorSum += factor(daysBetweenIso(due, asOfIso));
        }
      }
      currentValue = sumPrincipalTimesFactor(installment, currentFactorSum);
      if (currentValue > maturityValue) currentValue = maturityValue;
    }
    const investedBig = BigInt(installment) * BigInt(paid);
    if (currentValue > maxValue || investedBig > maxValue) return null;
    const invested = Number(investedBig);
    return {
      kind: 'rd',
      principal_paise: null,
      monthly_installment_paise: installment,
      annual_rate_pct: terms.annualRatePct,
      start_on: terms.startOn,
      maturity_on: terms.maturityOn,
      tenure_months: months,
      compounding_frequency: terms.compounding,
      payout_frequency: terms.payout,
      maturity_value_paise: Number(maturityValue),
      current_value_paise: Number(currentValue),
      invested_paise: invested,
      total_committed_paise: totalCommitted,
      accrued_interest_paise: Number(currentValue) - invested,
      total_interest_paise: Number(maturityValue) - totalCommitted,
      installments_paid: paid,
      installments_total: months,
      progress_pct: progressPct,
      status,
    };
  }
  return null;
}
