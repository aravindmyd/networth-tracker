import type { MetalRates } from './api';

/** Per-gram rupee rate for a metal category + purity from the latest stored rates. */
export function metalRateForPurity(
  rates: MetalRates | null | undefined,
  category: string,
  purity: string,
): number | null {
  if (!rates) return null;
  if (category === 'gold') {
    if (purity === '999') return rates.gold24k_per_gram;
    if (purity === '916') {
      if (rates.gold22k_per_gram !== null) return rates.gold22k_per_gram;
      return rates.gold24k_per_gram !== null ? (rates.gold24k_per_gram * 916) / 999 : null;
    }
    if (purity === '750') {
      if (rates.gold18k_per_gram !== null) return rates.gold18k_per_gram;
      return rates.gold24k_per_gram !== null ? (rates.gold24k_per_gram * 750) / 999 : null;
    }
    return null;
  }
  if (category === 'silver') {
    if (rates.silver999_per_gram === null) return null;
    if (purity === '999') return rates.silver999_per_gram;
    if (purity === '925') return (rates.silver999_per_gram * 925) / 999;
    if (purity === '800') return (rates.silver999_per_gram * 800) / 999;
    return null;
  }
  if (category === 'platinum') {
    const fine = rates.platinum999_per_gram;
    if (fine === null || fine === undefined) return null;
    if (purity === '999') return fine;
    if (purity === '950') return (fine * 950) / 999;
    if (purity === '900') return (fine * 900) / 999;
    return null;
  }
  return null;
}

/** Value in paise = grams × rupees-per-gram × 100. */
export function metalValuePaise(grams: number, ratePerGram: number): number {
  return Math.round(grams * ratePerGram * 100);
}

export function parseNonNegativeNumber(input: string): number | null {
  const trimmed = input.trim();
  if (!/^\d+(\.\d+)?$/.test(trimmed)) return null;
  const value = Number(trimmed);
  return Number.isFinite(value) && value >= 0 ? value : null;
}

export function parsePositiveNumber(input: string): number | null {
  const trimmed = input.trim();
  if (!/^\d+(\.\d+)?$/.test(trimmed)) return null;
  const value = Number(trimmed);
  return Number.isFinite(value) && value > 0 ? value : null;
}
