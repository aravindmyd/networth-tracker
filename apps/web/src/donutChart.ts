/** Pure geometry, hit-testing and tooltip placement helpers for the allocation donut. */

export interface DonutShareInput {
  share: number;
  value?: number;
}

export interface DonutGeometrySegment {
  fraction: number;
  startFraction: number;
  endFraction: number;
  startAngle: number;
  endAngle: number;
  midAngle: number;
  dashLength: number;
  gapLength: number;
  offset: number;
  fullCircle: boolean;
  midX: number;
  midY: number;
}

export interface DonutGeometry {
  circumference: number;
  entries: DonutGeometrySegment[];
}

export interface DonutTooltipPlacementInput {
  anchorX: number;
  anchorY: number;
  tooltipWidth: number;
  tooltipHeight: number;
  viewportWidth: number;
  viewportHeight: number;
  margin?: number;
  gap?: number;
  headerBottom?: number;
}

export interface DonutTooltipPosition {
  left: number;
  top: number;
  placement: 'above' | 'below';
}

const FULL_CIRCLE_EPSILON = 1e-9;
const NORMALIZED_SHARE_EPSILON = 1e-9;
const TOOLTIP_MARGIN = 8;
const TOOLTIP_GAP = 10;
const STICKY_HEADER_FALLBACK_HEIGHT = 56;
const STICKY_HEADER_GAP = 8;
const STICKY_HEADER_BOTTOM = STICKY_HEADER_FALLBACK_HEIGHT + STICKY_HEADER_GAP;
export const DONUT_VIEWBOX_SIZE = 160;
export const DONUT_CENTER = DONUT_VIEWBOX_SIZE / 2;
export const DONUT_RADIUS = 56;
export const DONUT_ROTATION_DEGREES = -90;

function safeNonNegative(value: number | undefined): number {
  return typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : 0;
}

/** Normalize slice shares to fractions summing to 1; falls back to values, then zero. */
export function normalizeDonutFractions(segments: readonly DonutShareInput[]): number[] {
  if (!Array.isArray(segments) || segments.length === 0) return [];
  const shares = segments.map((segment) => safeNonNegative(segment.share));
  const shareTotal = shares.reduce((sum, value) => sum + value, 0);
  if (shareTotal > 0) {
    // Avoid tiny floating-point drift when callers already supply normalized fractions.
    if (Math.abs(shareTotal - 1) <= NORMALIZED_SHARE_EPSILON) return shares;
    return shares.map((share) => share / shareTotal);
  }
  const values = segments.map((segment) => safeNonNegative(segment.value));
  const valueTotal = values.reduce((sum, value) => sum + value, 0);
  if (valueTotal > 0) return values.map((value) => value / valueTotal);
  return shares.map(() => 0);
}

/**
 * Build SVG dash/offset geometry and arc midpoints for a donut ring.
 * Fractions are normalized, zero/negative/NaN shares are ignored safely, and
 * a single full-circle slice is marked so callers can skip dash arrays.
 */
export function computeDonutGeometry(
  segments: readonly DonutShareInput[],
  radius = DONUT_RADIUS,
  center = DONUT_CENTER,
): DonutGeometry {
  const r = Number.isFinite(radius) && radius > 0 ? radius : DONUT_RADIUS;
  const c = Number.isFinite(center) ? center : DONUT_CENTER;
  const circumference = 2 * Math.PI * r;
  const fractions = normalizeDonutFractions(segments);
  const entries: DonutGeometrySegment[] = [];
  let cumulative = 0;
  for (const fraction of fractions) {
    const safeFraction = Math.max(0, Math.min(1, fraction));
    const startFraction = cumulative;
    const endFraction = Math.min(1, cumulative + safeFraction);
    const startAngle = startFraction * 360;
    const endAngle = endFraction * 360;
    const midAngle = startAngle + (endAngle - startAngle) / 2;
    const dashLength = safeFraction * circumference;
    const gapLength = Math.max(0, circumference - dashLength);
    const offset = startFraction * circumference;
    const radians = (midAngle * Math.PI) / 180;
    entries.push({
      fraction: safeFraction,
      startFraction,
      endFraction,
      startAngle,
      endAngle,
      midAngle,
      dashLength,
      gapLength,
      offset,
      fullCircle: safeFraction >= 1 - FULL_CIRCLE_EPSILON,
      midX: c + r * Math.sin(radians),
      midY: c - r * Math.cos(radians),
    });
    cumulative += safeFraction;
  }
  return { circumference, entries };
}

/**
 * Hit-test a pointer coordinate (relative to the donut center, viewBox units)
 * against the ring. Contiguous angle lookup keeps every slice selectable even
 * when tiny, without overlapping per-slice hit targets.
 */
export function donutSegmentAtPoint(
  dx: number,
  dy: number,
  entries: readonly DonutGeometrySegment[],
  innerRadius = 40,
  outerRadius = 74,
): number | null {
  if (!Number.isFinite(dx) || !Number.isFinite(dy) || entries.length === 0) return null;
  const distance = Math.hypot(dx, dy);
  if (!Number.isFinite(distance)) return null;
  if (distance < innerRadius || distance > outerRadius) return null;
  const rawAngle = (Math.atan2(dy, dx) * 180) / Math.PI + 90;
  const angle = ((rawAngle % 360) + 360) % 360;
  let lastPositive: number | null = null;
  for (let index = 0; index < entries.length; index += 1) {
    const entry = entries[index];
    if (entry.fraction <= 0) continue;
    lastPositive = index;
    if (entry.fullCircle) return index;
    if (angle >= entry.startAngle && angle < entry.endAngle) return index;
  }
  // Floating-point edge at 360° belongs to the last positive slice.
  return lastPositive;
}

/** Format a normalized fraction as a percentage without showing tiny slices as 0.0%. */
export function formatDonutShare(fraction: number): string {
  if (!Number.isFinite(fraction) || fraction <= 0) return '0.0%';
  const pct = fraction * 100;
  if (pct < 0.1) return '<0.1%';
  return `${pct.toFixed(1)}%`;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), Math.max(min, max));
}

/**
 * Place a fixed tooltip above/below its donut anchor, clamped inside the
 * viewport. Flips below when above would collide with the sticky header and
 * there is room below. If neither side can fully clear the header/viewport, it
 * chooses the side with more available space and clamps inside the viewport;
 * the CSS z-index still keeps the tooltip above the sticky header.
 */
export function placeDonutTooltip({
  anchorX,
  anchorY,
  tooltipWidth,
  tooltipHeight,
  viewportWidth,
  viewportHeight,
  margin = TOOLTIP_MARGIN,
  gap = TOOLTIP_GAP,
  headerBottom = STICKY_HEADER_BOTTOM,
}: DonutTooltipPlacementInput): DonutTooltipPosition {
  const width = Number.isFinite(tooltipWidth) ? Math.max(0, tooltipWidth) : 0;
  const height = Number.isFinite(tooltipHeight) ? Math.max(0, tooltipHeight) : 0;
  const vw = Number.isFinite(viewportWidth) ? Math.max(0, viewportWidth) : 0;
  const vh = Number.isFinite(viewportHeight) ? Math.max(0, viewportHeight) : 0;
  const safeMargin = Number.isFinite(margin) && margin >= 0 ? margin : TOOLTIP_MARGIN;
  const safeGap = Number.isFinite(gap) && gap >= 0 ? gap : TOOLTIP_GAP;
  const header =
    Number.isFinite(headerBottom) && headerBottom >= 0 ? headerBottom : STICKY_HEADER_BOTTOM;
  const ax = Number.isFinite(anchorX) ? anchorX : 0;
  const ay = Number.isFinite(anchorY) ? anchorY : 0;

  const maxLeft = Math.max(safeMargin, vw - width - safeMargin);
  const left = clamp(ax - width / 2, safeMargin, maxLeft);
  const aboveTop = ay - height - safeGap;
  const belowTop = ay + safeGap;
  const topBoundary = Math.max(header, safeMargin);
  const fitsAbove = aboveTop >= topBoundary;
  const fitsBelow = belowTop + height <= vh - safeMargin;
  let placement: 'above' | 'below' = 'above';
  if (fitsAbove) {
    placement = 'above';
  } else if (fitsBelow) {
    placement = 'below';
  } else {
    const spaceAbove = ay - safeGap - topBoundary;
    const spaceBelow = vh - safeMargin - (ay + safeGap);
    placement = spaceBelow > spaceAbove ? 'below' : 'above';
  }
  const preferredTop = placement === 'below' ? belowTop : aboveTop;
  const maxTop = Math.max(safeMargin, vh - height - safeMargin);
  const top = clamp(preferredTop, safeMargin, maxTop);
  return { left, top, placement };
}
