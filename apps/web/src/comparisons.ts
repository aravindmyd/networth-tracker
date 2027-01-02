import { formatInr, formatInrSummary, formatMonth, formatMonthTick } from './format.ts';

export interface MomComparison {
  hint?: string;
  hintTone: 'positive' | 'negative' | 'muted';
  title?: string;
}

/**
 * Picks the latest snapshot strictly before `currentMonth` (YYYY-MM).
 * Returns null when no completed-month baseline exists.
 */
export function previousMonthBaseline<T extends { month: string }>(
  history: ReadonlyArray<T>,
  currentMonth: string,
): T | null {
  let latest: T | null = null;
  for (const snapshot of history) {
    if (snapshot.month < currentMonth) {
      if (latest === null || snapshot.month > latest.month) {
        latest = snapshot;
      }
    }
  }
  return latest;
}

/**
 * Formats a month-over-month comparison showing both the rupee amount and percentage
 * (e.g., `↓ ₹45,000 (2.1%) vs Dec`, `↑ ₹50,000 (3.2%) vs Dec`, or `No change vs Dec`).
 * When `higherIsBetter` is false (liabilities / loan outstanding), decreases are positive.
 */
export function formatMomComparison(
  current: number,
  previous: number | undefined,
  month: string | undefined,
  higherIsBetter = true,
): MomComparison {
  if (
    previous === undefined ||
    month === undefined ||
    !Number.isFinite(current) ||
    !Number.isFinite(previous)
  ) {
    return { hintTone: 'muted' };
  }
  const diff = current - previous;
  const monthLabel = formatMonthTick(month);
  if (diff === 0) {
    return { hint: `No change vs ${monthLabel}`, hintTone: 'muted' };
  }
  const arrow = diff > 0 ? '↑' : '↓';
  const absDiff = Math.abs(diff);
  const amount = formatInrSummary(absDiff);
  const pct = previous !== 0 ? (absDiff / Math.abs(previous)) * 100 : null;
  const pctText = pct !== null ? ` (${pct.toFixed(1)}%)` : '';
  return {
    hint: `${arrow} ${amount}${pctText} vs ${monthLabel}`,
    hintTone: (diff > 0) === higherIsBetter ? 'positive' : 'negative',
    title: `${formatInr(absDiff)} ${diff > 0 ? 'higher' : 'lower'} than ${formatMonth(month)}`,
  };
}
