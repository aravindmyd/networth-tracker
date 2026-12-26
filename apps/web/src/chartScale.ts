/** Pure Y-axis scale and pointer helpers for the hand-rolled net-worth line chart. */

export interface ChartScale {
  min: number;
  max: number;
  ticks: number[];
}

const EMPTY_SCALE: ChartScale = { min: 0, max: 0, ticks: [0] };
const SAFE_SCALE: ChartScale = { min: -1, max: 1, ticks: [0] };
const MAX_TICKS = 64;
const MAX_STEP_ATTEMPTS = 40;

function niceStep(raw: number): number {
  if (!Number.isFinite(raw) || raw <= 0) return 1;
  const exponent = Math.floor(Math.log10(raw));
  if (!Number.isFinite(exponent) || exponent < -324 || exponent > 308) return raw;
  const magnitude = 10 ** exponent;
  if (!Number.isFinite(magnitude) || magnitude <= 0) return raw;
  const fraction = raw / magnitude;
  let nice: number;
  if (fraction <= 1) nice = 1;
  else if (fraction <= 2) nice = 2;
  else if (fraction <= 2.5) nice = 2.5;
  else if (fraction <= 5) nice = 5;
  else nice = 10;
  const step = nice * magnitude;
  return Number.isFinite(step) && step > 0 ? step : raw;
}

/** Next step in the 1, 2, 2.5, 5, 10 sequence without overflowing to Infinity. */
function nextNiceStep(step: number): number {
  if (!Number.isFinite(step) || step <= 0) return Infinity;
  const exponent = Math.floor(Math.log10(step));
  if (!Number.isFinite(exponent) || exponent < -324 || exponent > 308) return Infinity;
  const magnitude = 10 ** exponent;
  if (!Number.isFinite(magnitude) || magnitude <= 0) return Infinity;
  const normalized = step / magnitude;
  let next: number;
  if (normalized < 1.5) next = 2;
  else if (normalized < 2.25) next = 2.5;
  else if (normalized < 3.5) next = 5;
  else if (normalized < 7.5) next = 10;
  else next = 20;
  const result = next * magnitude;
  if (Number.isFinite(result) && result > step) return result;
  const doubled = step * 2;
  return Number.isFinite(doubled) && doubled > step ? doubled : Infinity;
}

function buildTicks(domainMin: number, domainMax: number, step: number): number[] {
  if (!Number.isFinite(step) || step <= 0) return [];
  const first = Math.ceil(domainMin / step - 1e-10);
  const last = Math.floor(domainMax / step + 1e-10);
  if (!Number.isFinite(first) || !Number.isFinite(last)) return [];
  const count = last - first;
  if (!Number.isFinite(count) || count < 0 || count > MAX_TICKS) return [];
  const ticks: number[] = [];
  for (let index = 0; index <= count; index += 1) {
    const raw = (first + index) * step;
    if (!Number.isFinite(raw)) return [];
    const value = step >= 1 ? Math.round(raw) : raw;
    if (!Number.isFinite(value)) return [];
    if (value < domainMin - step * 1e-9 || value > domainMax + step * 1e-9) continue;
    if (ticks.length === 0 || value !== ticks[ticks.length - 1]) ticks.push(value);
  }
  return ticks;
}

/** Safe single-tick fallback for overflowing / non-finite / zero-span input. */
function fallbackScale(dataMin: number, dataMax: number): ChartScale {
  if (!Number.isFinite(dataMin) || !Number.isFinite(dataMax)) return SAFE_SCALE;
  if (!(dataMax > dataMin)) return SAFE_SCALE;
  const span = dataMax - dataMin;
  if (!Number.isFinite(span) || span <= 0) return SAFE_SCALE;
  const mid = dataMin + span / 2;
  const tick = Number.isFinite(mid) ? Math.round(mid) : 0;
  return { min: dataMin, max: dataMax, ticks: [tick] };
}

/**
 * Build a readable axis range with rounded tick values inside the padded
 * data range. Labels are deduplicated by widening the tick step (rather than
 * expanding the data range) and finally falling back to a single safe tick.
 *
 * Handles negative values, an all-zero series (one centred ₹0 tick), single
 * values and huge/non-finite inputs without hanging or returning NaN/Infinity.
 */
export function niceChartScale(
  values: number[],
  tickCount = 4,
  formatLabel?: (value: number) => string,
): ChartScale {
  const finite = values.filter((value) => Number.isFinite(value));
  if (finite.length === 0) return EMPTY_SCALE;

  const dataMin = Math.min(...finite);
  const dataMax = Math.max(...finite);
  if (!Number.isFinite(dataMax - dataMin)) return fallbackScale(dataMin, dataMax);

  let lo = dataMin;
  let hi = dataMax;
  if (lo === hi) {
    if (lo === 0) return { min: -1, max: 1, ticks: [0] };
    const pad = Math.abs(lo) * 0.15;
    const nextLo = lo - pad;
    const nextHi = hi + pad;
    if (!Number.isFinite(pad) || !Number.isFinite(nextLo) || !Number.isFinite(nextHi)) {
      return fallbackScale(dataMin, dataMax);
    }
    lo = nextLo;
    hi = nextHi;
    if (dataMin > 0 && lo < 0) lo = 0;
    if (dataMax < 0 && hi > 0) hi = 0;
  } else {
    const span = dataMax - dataMin;
    const pad = span * 0.08;
    const nextLo = dataMin - pad;
    const nextHi = dataMax + pad;
    if (!Number.isFinite(pad) || !Number.isFinite(nextLo) || !Number.isFinite(nextHi)) {
      return fallbackScale(dataMin, dataMax);
    }
    lo = nextLo;
    hi = nextHi;
  }

  const span = hi - lo;
  if (!Number.isFinite(span) || span <= 0) return fallbackScale(dataMin, dataMax);
  const targetTicks = Number.isFinite(tickCount)
    ? Math.max(1, Math.min(12, Math.floor(tickCount)))
    : 4;

  let step = niceStep(span / targetTicks);
  if (!Number.isFinite(step) || step <= 0) return fallbackScale(dataMin, dataMax);
  let ticks: number[] = [];

  for (let attempt = 0; attempt < MAX_STEP_ATTEMPTS; attempt += 1) {
    const candidate = buildTicks(lo, hi, step);
    if (candidate.length > 0) {
      if (!formatLabel) {
        ticks = candidate;
        break;
      }
      const labels = candidate.map(formatLabel);
      if (new Set(labels).size === labels.length) {
        ticks = candidate;
        break;
      }
    }
    const next = nextNiceStep(step);
    if (!Number.isFinite(next) || next <= step) break;
    step = next;
  }

  if (ticks.length === 0) {
    const mid = lo + span / 2;
    const single = Number.isFinite(mid) ? (step >= 1 ? Math.round(mid) : mid) : 0;
    ticks = [single];
  }

  const safeTicks = ticks.filter((tick) => Number.isFinite(tick) && tick >= lo && tick <= hi);
  if (safeTicks.length === 0) {
    const mid = lo + span / 2;
    safeTicks.push(Number.isFinite(mid) ? mid : 0);
  }
  return { min: lo, max: hi, ticks: safeTicks };
}

/**
 * Nearest snapshot index for a pointer/touch x coordinate inside the plot
 * area, independent of individual marker hit-circle overlap. Returns null
 * when the pointer is clearly outside the plot (with a small edge margin).
 */
export function nearestPointIndex(
  count: number,
  x: number,
  plotLeft: number,
  plotRight: number,
): number | null {
  if (!Number.isFinite(count) || count <= 0 || !Number.isFinite(x)) return null;
  const total = Math.floor(count);
  if (
    !Number.isFinite(plotLeft) ||
    !Number.isFinite(plotRight) ||
    plotRight <= plotLeft
  ) {
    return total === 1 ? 0 : null;
  }
  if (x < plotLeft - 12 || x > plotRight + 12) return null;
  if (total === 1) return 0;
  const ratio = Math.min(1, Math.max(0, (x - plotLeft) / (plotRight - plotLeft)));
  return Math.round(ratio * (total - 1));
}
