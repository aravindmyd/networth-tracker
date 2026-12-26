import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent as ReactPointerEvent,
} from 'react';
import { niceChartScale, nearestPointIndex } from '../chartScale';
import { formatCompact, formatInr } from '../format';
import { hasOpenModal } from '../modalStack';

export interface ChartPoint {
  label: string;
  value: number;
  /** Full month label for the interactive tooltip; falls back to `label`. */
  fullLabel?: string;
}

/**
 * Hand-rolled SVG line chart: clean ink/blue line on hairline gridlines, with
 * compact INR Y-axis ticks, visible snapshot markers and accessible hover/focus
 * tooltips. Pointer selection uses nearest-x hit testing (no overlapping hit
 * circles); keyboard users get one roving tab stop with arrow-key navigation.
 * No chart library, gradients, heavy shadows or duplicate native title tooltips.
 */
export function NetWorthChart({ points, ariaLabel }: { points: ChartPoint[]; ariaLabel: string }) {
  const chartRef = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const pointRefs = useRef<Array<SVGGElement | null>>([]);
  const [width, setWidth] = useState(680);
  const [activeIndex, setActiveIndex] = useState<number | null>(null);
  const [focusedIndex, setFocusedIndex] = useState(0);
  const tooltipId = useId();

  const dataKey = useMemo(
    () =>
      points
        .map((point) => `${point.label}\u0000${point.fullLabel ?? ''}\u0000${point.value}`)
        .join('\u0001'),
    [points],
  );

  useEffect(() => {
    const element = chartRef.current;
    if (!element) return;
    const update = () => {
      const next = Math.round(element.clientWidth);
      if (next > 0) setWidth(next);
    };
    update();
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', update);
      return () => window.removeEventListener('resize', update);
    }
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const { min, max, ticks } = useMemo(
    () => niceChartScale(points.map((point) => point.value), 4, formatCompact),
    // The string key keeps the scale stable across unrelated parent re-renders.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [dataKey],
  );

  useEffect(() => {
    setActiveIndex(null);
    setFocusedIndex(0);
  }, [dataKey]);

  // Escape dismisses the tooltip without moving pointer or focus (WCAG 1.4.13).
  useEffect(() => {
    if (activeIndex === null) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || hasOpenModal()) return;
      event.preventDefault();
      event.stopPropagation();
      setActiveIndex(null);
    };
    document.addEventListener('keydown', onKeyDown, true);
    return () => document.removeEventListener('keydown', onKeyDown, true);
  }, [activeIndex]);

  if (points.length === 0) return null;

  const compact = width < 480;
  const WIDTH = Math.max(240, width);
  const HEIGHT = compact ? 210 : 260;
  const RIGHT = compact ? 12 : 18;
  const TOP = compact ? 18 : 22;
  const BOTTOM = compact ? 14 : 16;
  const leftPadding = Math.min(
    compact ? 68 : 78,
    Math.max(
      compact ? 46 : 54,
      Math.max(...ticks.map((tick) => formatCompact(tick).length)) * (compact ? 6 : 6.6) + 14,
    ),
  );
  const plotLeft = leftPadding;
  const plotRight = Math.max(plotLeft + 40, WIDTH - RIGHT);
  const plotTop = TOP;
  const plotBottom = HEIGHT - BOTTOM;
  const plotHeight = Math.max(40, plotBottom - plotTop);
  const domainMin = Number.isFinite(min) ? min : 0;
  const domainMax =
    Number.isFinite(max) && max > domainMin ? max : domainMin + 1;
  const domainSpan = domainMax - domainMin;

  const clampValue = (value: number) =>
    Number.isFinite(value) ? Math.max(domainMin, Math.min(domainMax, value)) : domainMin;
  const xFor = (index: number) =>
    points.length === 1
      ? plotLeft + (plotRight - plotLeft) / 2
      : plotLeft + (index * (plotRight - plotLeft)) / (points.length - 1);
  const yFor = (value: number) =>
    plotBottom - ((clampValue(value) - domainMin) / domainSpan) * plotHeight;

  const polyline = points
    .map((point, index) => `${xFor(index).toFixed(1)},${yFor(point.value).toFixed(1)}`)
    .join(' ');
  const dotRadius = points.length > 20 ? 2.6 : points.length > 10 ? 3.2 : 4;
  const rovingIndex = Math.min(focusedIndex, points.length - 1);

  const activePoint = activeIndex !== null ? (points[activeIndex] ?? null) : null;
  const activeX = activeIndex !== null && activePoint ? xFor(activeIndex) : 0;
  const activeY = activePoint ? yFor(activePoint.value) : 0;
  const tooltipHalf = compact ? 68 : 78;
  const tooltipLeft = Math.min(
    Math.max(activeX, tooltipHalf),
    Math.max(tooltipHalf, WIDTH - tooltipHalf),
  );
  const chartTop = activePoint ? (chartRef.current?.getBoundingClientRect().top ?? 0) : 0;
  const approxTooltipHeight = compact ? 44 : 50;
  const aboveTop = chartTop + activeY - 12 - approxTooltipHeight;
  const belowBottom = chartTop + activeY + 12 + approxTooltipHeight;
  const canShowAbove = aboveTop >= 60;
  const canShowBelow = belowBottom <= window.innerHeight - 8;
  const tooltipBelow = activeY < 64 || (!canShowAbove && canShowBelow);

  function showPoint(index: number) {
    setActiveIndex(index);
  }

  function clearPoint(index: number) {
    setActiveIndex((current) => (current === index ? null : current));
  }

  function localPoint(clientX: number, clientY: number): { x: number; y: number } | null {
    const svg = svgRef.current;
    if (!svg) return null;
    const ctm = svg.getScreenCTM();
    if (!ctm) return null;
    const point = svg.createSVGPoint();
    point.x = clientX;
    point.y = clientY;
    const local = point.matrixTransform(ctm.inverse());
    return Number.isFinite(local.x) && Number.isFinite(local.y)
      ? { x: local.x, y: local.y }
      : null;
  }

  function indexAtPointer(clientX: number, clientY: number): number | null {
    const local = localPoint(clientX, clientY);
    if (!local) return null;
    if (local.y < plotTop - 10 || local.y > plotBottom + 10) return null;
    return nearestPointIndex(points.length, local.x, plotLeft, plotRight);
  }

  function handlePointerMove(event: ReactPointerEvent<SVGSVGElement>) {
    if (event.pointerType === 'touch') return;
    setActiveIndex(indexAtPointer(event.clientX, event.clientY));
  }

  function handlePointerLeave(event: ReactPointerEvent<SVGSVGElement>) {
    if (event.pointerType === 'touch') return;
    setActiveIndex(null);
  }

  function handleClick(event: ReactMouseEvent<SVGSVGElement>) {
    const index = indexAtPointer(event.clientX, event.clientY);
    if (index === null) {
      setActiveIndex(null);
      return;
    }
    setFocusedIndex(index);
    setActiveIndex(index);
    pointRefs.current[index]?.focus({ preventScroll: true });
  }

  function handleKeyDown(event: ReactKeyboardEvent<SVGSVGElement>) {
    if (!['ArrowRight', 'ArrowLeft', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const current = rovingIndex;
    let next = current;
    if (event.key === 'ArrowRight') next = Math.min(points.length - 1, current + 1);
    else if (event.key === 'ArrowLeft') next = Math.max(0, current - 1);
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = points.length - 1;
    setFocusedIndex(next);
    setActiveIndex(next);
    pointRefs.current[next]?.focus({ preventScroll: true });
  }

  return (
    <figure className="chart">
      <div className="nw-chart" ref={chartRef}>
        <svg
          ref={svgRef}
          className="chart-svg nw-chart-svg"
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          role="group"
          aria-label={ariaLabel}
          preserveAspectRatio="xMidYMid meet"
          onPointerMove={handlePointerMove}
          onPointerLeave={handlePointerLeave}
          onClick={handleClick}
          onKeyDown={handleKeyDown}
        >
          <g aria-hidden="true">
            {ticks.map((tick) => {
              const y = yFor(tick);
              return (
                <line
                  key={`grid-${tick}`}
                  className="nw-grid-line"
                  x1={plotLeft}
                  y1={y}
                  x2={plotRight}
                  y2={y}
                />
              );
            })}
            {ticks.map((tick) => (
              <text
                key={`tick-${tick}`}
                className="nw-axis-label"
                x={plotLeft - 9}
                y={yFor(tick) + 3.5}
                textAnchor="end"
              >
                {formatCompact(tick)}
              </text>
            ))}
          </g>
          {points.length > 1 && (
            <polyline className="nw-line" points={polyline} stroke="var(--primary)" />
          )}
          {points.map((point, index) => {
            const cx = xFor(index);
            const cy = yFor(point.value);
            const month = point.fullLabel ?? point.label;
            const description = `${month}: ${formatInr(point.value)}`;
            const active = activeIndex === index;
            return (
              <g
                key={`${point.label}-${index}`}
                ref={(node) => {
                  pointRefs.current[index] = node;
                }}
                className={`nw-point${active ? ' is-active' : ''}`}
                tabIndex={index === rovingIndex ? 0 : -1}
                role="img"
                aria-label={description}
                aria-describedby={active ? tooltipId : undefined}
                onFocus={() => {
                  setFocusedIndex(index);
                  showPoint(index);
                }}
                onBlur={() => clearPoint(index)}
              >
                <circle
                  className="nw-point-dot"
                  cx={cx}
                  cy={cy}
                  r={active ? dotRadius + 1.5 : dotRadius}
                />
              </g>
            );
          })}
        </svg>
        {activePoint && (
          <div
            id={tooltipId}
            className="nw-tooltip"
            role="tooltip"
            data-placement={tooltipBelow ? 'below' : 'above'}
            style={{
              left: `${tooltipLeft}px`,
              top: `${activeY + (tooltipBelow ? 12 : -12)}px`,
              transform: `translate(-50%, ${tooltipBelow ? '0' : '-100%'})`,
            }}
          >
            <span className="nw-tooltip-label">{activePoint.fullLabel ?? activePoint.label}</span>
            <span className="nw-tooltip-value fig">{formatInr(activePoint.value)}</span>
          </div>
        )}
      </div>
      <figcaption className="chart-foot">
        <span>{points[0].label}</span>
        {points.length > 1 && <span>{points[points.length - 1].label}</span>}
      </figcaption>
    </figure>
  );
}
