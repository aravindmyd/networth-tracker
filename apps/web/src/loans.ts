// Pure loan summary helpers shared by the Loans page and unit tests.

export interface LoanRateInput {
  outstanding_principal_paise: number;
  annual_rate_pct?: number | string | null;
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
