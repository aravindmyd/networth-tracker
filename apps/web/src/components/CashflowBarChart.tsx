import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from 'react';
import { Link } from 'react-router-dom';
import {
  buildCashflowTrend,
  type CashflowMonthPoint,
  type CashflowRange,
} from '../analytics';
import { niceChartScale } from '../chartScale';
import { formatCompact, formatInrSummary, formatMonth } from '../format';
import { hasOpenModal } from '../modalStack';
import './AnalyticsCharts.css';

export type CashflowSeriesMode = 'cashflow' | 'savings' | 'rate';

const RANGE_OPTIONS: readonly CashflowRange[] = ['6M', '12M', 'FY', 'All'];
const SERIES_OPTIONS: ReadonlyArray<{ id: CashflowSeriesMode; label: string }> = [
  { id: 'cashflow', label: 'Cashflow' },
  { id: 'savings', label: 'Savings' },
  { id: 'rate', label: 'Rate %' },
];

export interface CashflowBarChartProps {
  months: readonly string[];
  incomeByMonth: Readonly<Record<string, number>>;
  expenseByMonth: Readonly<Record<string, number>>;
  title?: string;
  subtitle?: string;
  variant?: 'full' | 'compact';
  className?: string;
  defaultRange?: CashflowRange;
  referenceMonth?: string;
  showSavingsOverlay?: boolean;
  emptyActionTo?: string;
  emptyActionLabel?: string;
  footerLinkTo?: string;
  footerLinkLabel?: string;
  onSelectMonth?: (month: string | null) => void;
}

export function CashflowBarChart({
  months,
  incomeByMonth,
  expenseByMonth,
  title = 'Cashflow & savings',
  subtitle,
  variant = 'full',
  className,
  defaultRange = '12M',
  referenceMonth,
  showSavingsOverlay = true,
  emptyActionTo = '/expenses?new=1',
  emptyActionLabel = 'Add expense',
  footerLinkTo,
  footerLinkLabel,
  onSelectMonth,
}: CashflowBarChartProps) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const slotRefs = useRef<Array<SVGGElement | null>>([]);
  const [width, setWidth] = useState(680);
  const [range, setRange] = useState<CashflowRange>(defaultRange);
  const [series, setSeries] = useState<CashflowSeriesMode>('cashflow');
  const [showAvg, setShowAvg] = useState(true);
  const [showOverlay, setShowOverlay] = useState(showSavingsOverlay && variant === 'full');
  const [activeIndex, setActiveIndex] = useState<number | null>(null);
  const [focusedIndex, setFocusedIndex] = useState(0);
  const [selectedMonth, setSelectedMonth] = useState<string | null>(null);
  const tooltipId = useId();

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const update = () => {
      const next = Math.round(el.clientWidth);
      if (next > 0) setWidth(next);
    };
    update();
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', update);
      return () => window.removeEventListener('resize', update);
    }
    const observer = new ResizeObserver(update);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const trend = useMemo(
    () =>
      buildCashflowTrend(months, incomeByMonth, expenseByMonth, {
        range,
        referenceMonth,
      }),
    [months, incomeByMonth, expenseByMonth, range, referenceMonth],
  );

  const points = trend.points;
  const availableRanges = useMemo(
    () =>
      variant === 'compact'
        ? (['6M', '12M', 'FY'] as readonly CashflowRange[])
        : RANGE_OPTIONS,
    [variant],
  );

  useEffect(() => {
    setActiveIndex(null);
    setFocusedIndex((prev) => Math.min(prev, Math.max(0, points.length - 1)));
    if (selectedMonth && !points.some((p) => p.month === selectedMonth)) {
      setSelectedMonth(null);
      onSelectMonth?.(null);
    }
  }, [range, series, points, selectedMonth, onSelectMonth]);

  // Escape dismisses tooltip first, then closes the selected month drawer.
  useEffect(() => {
    if (activeIndex === null && selectedMonth === null) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || hasOpenModal()) return;
      event.preventDefault();
      event.stopPropagation();
      if (activeIndex !== null) {
        setActiveIndex(null);
      } else if (selectedMonth !== null) {
        setSelectedMonth(null);
        onSelectMonth?.(null);
      }
    };
    document.addEventListener('keydown', onKeyDown, true);
    return () => document.removeEventListener('keydown', onKeyDown, true);
  }, [activeIndex, selectedMonth, onSelectMonth]);

  const compact = width < 480;
  const svgWidth = Math.max(260, width);
  const svgHeight = compact ? 210 : variant === 'compact' ? 235 : 275;
  const topPad = 18;
  const bottomPad = 28;
  const rightPad = 14;

  const scaleValues = useMemo(() => {
    if (points.length === 0) return [0];
    if (series === 'rate') {
      const vals = points
        .map((p) => p.savingsRatePct)
        .filter((v): v is number => v !== null);
      return vals.length > 0 ? [0, ...vals] : [0, 100];
    }
    if (series === 'savings') {
      return [0, ...points.map((p) => p.savingsPaise)];
    }
    const vals: number[] = [0];
    for (const p of points) {
      vals.push(p.incomePaise, p.expensePaise);
      if (showOverlay) vals.push(p.savingsPaise);
    }
    return vals;
  }, [points, series, showOverlay]);

  const formatTick = useMemo(
    () => (value: number) => (series === 'rate' ? `${Math.round(value)}%` : formatCompact(value)),
    [series],
  );

  const scale = useMemo(
    () => niceChartScale(scaleValues, 4, formatTick),
    [scaleValues, formatTick],
  );

  const leftPad = Math.min(
    compact ? 64 : 76,
    Math.max(
      compact ? 42 : 52,
      Math.max(...scale.ticks.map((t) => formatTick(t).length)) * (compact ? 6 : 6.6) + 14,
    ),
  );
  const plotLeft = leftPad;
  const plotRight = Math.max(plotLeft + 60, svgWidth - rightPad);
  const plotWidth = plotRight - plotLeft;
  const plotTop = topPad;
  const plotBottom = svgHeight - bottomPad;
  const plotHeight = Math.max(40, plotBottom - plotTop);

  const domainMin = Math.min(scale.min, 0);
  const domainMax = Math.max(scale.max, domainMin + 1);
  const domainSpan = domainMax - domainMin;
  const yFor = (value: number) => {
    const clamped = Math.max(domainMin, Math.min(domainMax, Number.isFinite(value) ? value : 0));
    return plotBottom - ((clamped - domainMin) / domainSpan) * plotHeight;
  };
  const zeroY = yFor(0);

  const slotCount = Math.max(1, points.length);
  const slotWidth = plotWidth / slotCount;
  const barGap = compact ? 2 : 4;
  const pairBarWidth = Math.max(
    4,
    Math.min(compact ? 12 : 20, (slotWidth - (compact ? 6 : 14) - barGap) / 2),
  );
  const singleBarWidth = Math.max(6, Math.min(compact ? 18 : 28, slotWidth * 0.56));

  const avgValue = useMemo(() => {
    if (series === 'rate') return trend.avgSavingsRatePct;
    if (series === 'savings') {
      const active = points.filter((p) => p.incomePaise > 0 || p.expensePaise > 0);
      if (active.length === 0) return null;
      return Math.round(active.reduce((s, p) => s + p.savingsPaise, 0) / active.length);
    }
    return trend.avgMonthlyExpensePaise > 0 ? trend.avgMonthlyExpensePaise : null;
  }, [series, trend, points]);

  const avgLabel =
    avgValue === null
      ? null
      : series === 'rate'
        ? `Avg ${avgValue.toFixed(1)}%`
        : series === 'savings'
          ? `Avg ${formatCompact(avgValue)}`
          : `Avg spend ${formatCompact(avgValue)}`;

  const activePoint: CashflowMonthPoint | null =
    activeIndex !== null ? (points[activeIndex] ?? null) : null;
  const selectedPoint: CashflowMonthPoint | null =
    selectedMonth !== null ? (points.find((p) => p.month === selectedMonth) ?? null) : null;
  const touchPoint: CashflowMonthPoint | null =
    activePoint ?? selectedPoint ?? (points.length > 0 ? points[points.length - 1] : null);

  const rovingIndex = Math.min(focusedIndex, Math.max(0, points.length - 1));
  const labelStride = compact && points.length > 8 ? 2 : points.length > 14 ? 2 : 1;

  function toggleSelectMonth(month: string) {
    setSelectedMonth((current) => {
      const next = current === month ? null : month;
      onSelectMonth?.(next);
      return next;
    });
  }

  function handleKeyDown(event: ReactKeyboardEvent<SVGSVGElement>) {
    if (points.length === 0) return;
    if (event.key === 'ArrowRight' || event.key === 'ArrowLeft' || event.key === 'Home' || event.key === 'End') {
      event.preventDefault();
      let next = rovingIndex;
      if (event.key === 'ArrowRight') next = Math.min(points.length - 1, rovingIndex + 1);
      else if (event.key === 'ArrowLeft') next = Math.max(0, rovingIndex - 1);
      else if (event.key === 'Home') next = 0;
      else if (event.key === 'End') next = points.length - 1;
      setFocusedIndex(next);
      setActiveIndex(next);
      slotRefs.current[next]?.focus({ preventScroll: true });
      return;
    }
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      const target = points[rovingIndex];
      if (target) toggleSelectMonth(target.month);
    }
  }

  const tooltipLeft = activeIndex !== null
    ? Math.min(
        Math.max(plotLeft + (activeIndex + 0.5) * slotWidth, 96),
        Math.max(96, svgWidth - 96),
      )
    : 96;

  const computedSubtitle =
    subtitle ??
    (trend.hasData
      ? `Avg monthly spend ${formatInrSummary(trend.avgMonthlyExpensePaise)}${
          trend.avgSavingsRatePct !== null
            ? ` · Avg savings rate ${trend.avgSavingsRatePct.toFixed(1)}%`
            : ''
        }`
      : 'Track monthly income, expenses, and savings rate.');

  const overlayPolyline =
    series === 'cashflow' && showOverlay && points.length > 1
      ? points
          .map(
            (p, idx) =>
              `${(plotLeft + (idx + 0.5) * slotWidth).toFixed(1)},${yFor(p.savingsPaise).toFixed(1)}`,
          )
          .join(' ')
      : '';

  const ratePolyline =
    series === 'rate' && points.length > 1
      ? points
          .map((p, idx) =>
            p.savingsRatePct !== null
              ? `${(plotLeft + (idx + 0.5) * slotWidth).toFixed(1)},${yFor(p.savingsRatePct).toFixed(1)}`
              : null,
          )
          .filter((s): s is string => s !== null)
          .join(' ')
      : '';

  return (
    <section
      className={`anl-card${variant === 'compact' ? ' anl-card-compact' : ''}${className ? ` ${className}` : ''}`}
      aria-label={title}
    >
      <div className="anl-card-head">
        <div className="anl-card-title-group">
          <h2 className="anl-card-title serif">{title}</h2>
          <p className="anl-card-sub">{computedSubtitle}</p>
        </div>

        <div className="anl-controls">
          <div className="anl-seg" role="group" aria-label="Cashflow date range">
            {availableRanges.map((option) => (
              <button
                key={option}
                type="button"
                className="anl-seg-btn"
                aria-pressed={range === option}
                onClick={() => setRange(option)}
              >
                {option}
              </button>
            ))}
          </div>

          <div className="anl-seg" role="group" aria-label="Cashflow series view">
            {SERIES_OPTIONS.map((option) => (
              <button
                key={option.id}
                type="button"
                className="anl-seg-btn"
                aria-pressed={series === option.id}
                onClick={() => setSeries(option.id)}
              >
                {option.label}
              </button>
            ))}
          </div>

          {variant === 'full' && series === 'cashflow' && (
            <button
              type="button"
              className="anl-toggle-btn"
              aria-pressed={showOverlay}
              onClick={() => setShowOverlay((v) => !v)}
            >
              Savings line
            </button>
          )}

          <button
            type="button"
            className="anl-toggle-btn"
            aria-pressed={showAvg}
            onClick={() => setShowAvg((v) => !v)}
          >
            Avg line
          </button>
        </div>
      </div>

      {!trend.hasData ? (
        <div className="anl-empty">
          <p className="strong">No cashflow records for this period yet.</p>
          <p className="muted small">
            Add income or expense entries to compare monthly savings trends.
          </p>
          <div className="form-actions">
            <Link to={emptyActionTo} className="btn btn-sm">
              {emptyActionLabel}
            </Link>
            <Link to="/settings#income" className="btn-quiet btn-sm">
              Add income
            </Link>
          </div>
        </div>
      ) : (
        <>
          <div className="anl-legend" aria-hidden="true">
            {series === 'cashflow' && (
              <>
                <span className="anl-legend-item">
                  <span className="anl-swatch is-income" />
                  Income
                </span>
                <span className="anl-legend-item">
                  <span className="anl-swatch is-expense" />
                  Expenses
                </span>
                {showOverlay && (
                  <span className="anl-legend-item">
                    <span className="anl-swatch is-savings" />
                    Net savings
                  </span>
                )}
              </>
            )}
            {series === 'savings' && (
              <>
                <span className="anl-legend-item">
                  <span className="anl-swatch is-savings" />
                  Positive savings
                </span>
                <span className="anl-legend-item">
                  <span className="anl-swatch is-expense" />
                  Deficit
                </span>
              </>
            )}
            {series === 'rate' && (
              <span className="anl-legend-item">
                <span className="anl-swatch is-savings" />
                Savings rate %
              </span>
            )}
            {showAvg && avgLabel && (
              <span className="anl-legend-item">
                <span className="anl-swatch is-avg" />
                {avgLabel}
              </span>
            )}
          </div>

          {touchPoint && (
            <div className="anl-touch-readout" aria-live="polite">
              <span className="strong">{formatMonth(touchPoint.month)}</span>
              <span className="fig">
                In {formatCompact(touchPoint.incomePaise)} · Out {formatCompact(touchPoint.expensePaise)} ·{' '}
                <strong className={touchPoint.savingsPaise < 0 ? 'loss' : 'gain'}>
                  {touchPoint.savingsPaise >= 0 ? '+' : ''}
                  {formatCompact(touchPoint.savingsPaise)}
                </strong>
              </span>
            </div>
          )}

          <div
            className={`anl-plot-wrap${activeIndex !== null ? ' anl-has-active' : ''}`}
            ref={wrapRef}
          >
            <svg
              className="anl-plot-svg"
              viewBox={`0 0 ${svgWidth} ${svgHeight}`}
              role="group"
              aria-label={`${title} interactive chart showing ${points.length} months for range ${range}`}
              onPointerLeave={() => setActiveIndex(null)}
              onKeyDown={handleKeyDown}
            >
              <g aria-hidden="true">
                {scale.ticks.map((tick) => {
                  const y = yFor(tick);
                  return (
                    <line
                      key={`grid-${tick}`}
                      className={tick === 0 ? 'anl-zero-line' : 'anl-grid-line'}
                      x1={plotLeft}
                      y1={y}
                      x2={plotRight}
                      y2={y}
                    />
                  );
                })}
                {scale.ticks.map((tick) => (
                  <text
                    key={`tick-${tick}`}
                    className="anl-axis-label"
                    x={plotLeft - 8}
                    y={yFor(tick) + 4}
                    textAnchor="end"
                  >
                    {formatTick(tick)}
                  </text>
                ))}
              </g>

              {points.map((pt, index) => {
                const slotX = plotLeft + index * slotWidth;
                const centerX = slotX + slotWidth / 2;
                const isActive = activeIndex === index;
                const isSelected = selectedMonth === pt.month;
                const rateText =
                  pt.savingsRatePct !== null
                    ? `${pt.savingsRatePct.toFixed(1)}%`
                    : 'N/A';
                const description = `${formatMonth(pt.month)}: Income ${formatInrSummary(pt.incomePaise)}, Expenses ${formatInrSummary(pt.expensePaise)}, Savings ${formatInrSummary(pt.savingsPaise)}, Savings rate ${rateText}`;

                return (
                  <g
                    key={pt.month}
                    ref={(node) => {
                      slotRefs.current[index] = node;
                    }}
                    className={`anl-slot${isActive ? ' is-active' : ''}${isSelected ? ' is-selected' : ''}`}
                    tabIndex={index === rovingIndex ? 0 : -1}
                    role="img"
                    aria-label={description}
                    aria-describedby={isActive ? tooltipId : undefined}
                    onPointerEnter={(e) => {
                      if (e.pointerType !== 'touch') setActiveIndex(index);
                    }}
                    onFocus={() => {
                      setFocusedIndex(index);
                      setActiveIndex(index);
                    }}
                    onBlur={() => {
                      setActiveIndex((cur) => (cur === index ? null : cur));
                    }}
                    onClick={() => {
                      setFocusedIndex(index);
                      setActiveIndex(index);
                      toggleSelectMonth(pt.month);
                    }}
                  >
                    <rect
                      className="anl-hover-band"
                      x={slotX + 1}
                      y={plotTop}
                      width={Math.max(4, slotWidth - 2)}
                      height={plotHeight}
                      rx={4}
                    />

                    {series === 'cashflow' && (
                      <>
                        {pt.incomePaise > 0 && (
                          <rect
                            className="anl-bar-income"
                            x={centerX - barGap / 2 - pairBarWidth}
                            y={yFor(pt.incomePaise)}
                            width={pairBarWidth}
                            height={Math.max(2, zeroY - yFor(pt.incomePaise))}
                            rx={3}
                          />
                        )}
                        {pt.expensePaise > 0 && (
                          <rect
                            className="anl-bar-expense"
                            x={centerX + barGap / 2}
                            y={yFor(pt.expensePaise)}
                            width={pairBarWidth}
                            height={Math.max(2, zeroY - yFor(pt.expensePaise))}
                            rx={3}
                          />
                        )}
                      </>
                    )}

                    {series === 'savings' && (
                      <rect
                        className={pt.savingsPaise >= 0 ? 'anl-bar-savings-pos' : 'anl-bar-savings-neg'}
                        x={centerX - singleBarWidth / 2}
                        y={pt.savingsPaise >= 0 ? yFor(pt.savingsPaise) : zeroY}
                        width={singleBarWidth}
                        height={Math.max(
                          pt.savingsPaise === 0 ? 1 : 2,
                          Math.abs(zeroY - yFor(pt.savingsPaise)),
                        )}
                        rx={3}
                      />
                    )}

                    {(index % labelStride === 0 || index === points.length - 1) && (
                      <text
                        className="anl-axis-label-x"
                        x={centerX}
                        y={plotBottom + 18}
                        textAnchor="middle"
                        aria-hidden="true"
                      >
                        {pt.label}
                      </text>
                    )}
                  </g>
                );
              })}

              {showAvg && avgValue !== null && avgLabel && (
                <g aria-hidden="true">
                  <line
                    className="anl-avg-line"
                    x1={plotLeft}
                    y1={yFor(avgValue)}
                    x2={plotRight}
                    y2={yFor(avgValue)}
                  />
                  {!compact && (
                    <g>
                      <rect
                        className="anl-avg-tag"
                        x={plotRight - Math.max(76, avgLabel.length * 6.4 + 12)}
                        y={Math.max(plotTop, yFor(avgValue) - 20)}
                        width={Math.max(76, avgLabel.length * 6.4 + 12)}
                        height={18}
                        rx={9}
                      />
                      <text
                        className="anl-avg-label"
                        x={plotRight - Math.max(76, avgLabel.length * 6.4 + 12) / 2}
                        y={Math.max(plotTop, yFor(avgValue) - 20) + 12.5}
                        textAnchor="middle"
                      >
                        {avgLabel}
                      </text>
                    </g>
                  )}
                </g>
              )}

              {overlayPolyline && (
                <g aria-hidden="true">
                  <polyline className="anl-overlay-line" points={overlayPolyline} />
                  {points.map((pt, idx) => (
                    <circle
                      key={`ov-${pt.month}`}
                      className={`anl-overlay-dot${activeIndex === idx ? ' is-active' : ''}`}
                      cx={plotLeft + (idx + 0.5) * slotWidth}
                      cy={yFor(pt.savingsPaise)}
                      r={activeIndex === idx ? 4.2 : 3}
                    />
                  ))}
                </g>
              )}

              {series === 'rate' && (
                <g aria-hidden="true">
                  {ratePolyline && <polyline className="anl-overlay-line" points={ratePolyline} />}
                  {points.map((pt, idx) =>
                    pt.savingsRatePct !== null ? (
                      <circle
                        key={`rt-${pt.month}`}
                        className={`anl-overlay-dot${activeIndex === idx ? ' is-active' : ''}`}
                        cx={plotLeft + (idx + 0.5) * slotWidth}
                        cy={yFor(pt.savingsRatePct)}
                        r={activeIndex === idx ? 4.8 : 3.5}
                      />
                    ) : null,
                  )}
                </g>
              )}
            </svg>

            {activePoint && (
              <div
                id={tooltipId}
                className="anl-tooltip"
                role="tooltip"
                style={{
                  left: `${tooltipLeft}px`,
                  top: '10px',
                  transform: 'translateX(-50%)',
                }}
              >
                <p className="anl-tooltip-title">{formatMonth(activePoint.month)}</p>
                <div className="anl-tooltip-row">
                  <span className="anl-tooltip-key">Income</span>
                  <span className="anl-tooltip-val is-pos">
                    {formatInrSummary(activePoint.incomePaise)}
                  </span>
                </div>
                <div className="anl-tooltip-row">
                  <span className="anl-tooltip-key">Expenses</span>
                  <span className="anl-tooltip-val is-neg">
                    {formatInrSummary(activePoint.expensePaise)}
                  </span>
                </div>
                <div className="anl-tooltip-row">
                  <span className="anl-tooltip-key">Net savings</span>
                  <span
                    className={`anl-tooltip-val ${
                      activePoint.savingsPaise < 0 ? 'is-neg' : 'is-pos'
                    }`}
                  >
                    {activePoint.savingsPaise >= 0 ? '+' : ''}
                    {formatInrSummary(activePoint.savingsPaise)}
                  </span>
                </div>
                <div className="anl-tooltip-row">
                  <span className="anl-tooltip-key">Savings rate</span>
                  <span className="anl-tooltip-val">
                    {activePoint.savingsRatePct !== null
                      ? `${activePoint.savingsRatePct.toFixed(1)}%`
                      : 'N/A'}
                  </span>
                </div>
              </div>
            )}
          </div>

          {points.length === 1 && (
            <p className="muted small" style={{ margin: 0 }}>
              Add another month of records to compare trends over time.
            </p>
          )}

          {selectedPoint && (
            <div className="anl-drawer" role="region" aria-label={`${formatMonth(selectedPoint.month)} breakdown`}>
              <div className="anl-drawer-stats">
                <div className="anl-drawer-stat">
                  <span className="anl-drawer-label">{formatMonth(selectedPoint.month)}</span>
                  <span className="anl-drawer-value">Breakdown</span>
                </div>
                <div className="anl-drawer-stat">
                  <span className="anl-drawer-label">Income</span>
                  <span className="anl-drawer-value is-pos">
                    {formatInrSummary(selectedPoint.incomePaise)}
                  </span>
                </div>
                <div className="anl-drawer-stat">
                  <span className="anl-drawer-label">Expenses</span>
                  <span className="anl-drawer-value is-neg">
                    {formatInrSummary(selectedPoint.expensePaise)}
                  </span>
                </div>
                <div className="anl-drawer-stat">
                  <span className="anl-drawer-label">Savings</span>
                  <span
                    className={`anl-drawer-value ${
                      selectedPoint.savingsPaise < 0 ? 'is-neg' : 'is-pos'
                    }`}
                  >
                    {selectedPoint.savingsPaise >= 0 ? '+' : ''}
                    {formatInrSummary(selectedPoint.savingsPaise)}
                  </span>
                </div>
                <div className="anl-drawer-stat">
                  <span className="anl-drawer-label">Savings rate</span>
                  <span className="anl-drawer-value">
                    {selectedPoint.savingsRatePct !== null
                      ? `${selectedPoint.savingsRatePct.toFixed(1)}%`
                      : 'N/A'}
                  </span>
                </div>
              </div>
              <div className="anl-drawer-actions">
                <Link
                  to={`/expenses?month=${selectedPoint.month}`}
                  className="btn-outline btn-sm"
                >
                  Open in Expenses
                </Link>
                <button
                  type="button"
                  className="btn-quiet btn-sm"
                  aria-label="Close month breakdown"
                  onClick={() => {
                    setSelectedMonth(null);
                    onSelectMonth?.(null);
                  }}
                >
                  Close
                </button>
              </div>
            </div>
          )}

          {footerLinkTo && footerLinkLabel && (
            <div className="anl-card-foot">
              <span className="muted small">
                Click or press Enter on any month for a detailed breakdown.
              </span>
              <Link to={footerLinkTo} className="lnk">
                {footerLinkLabel}
              </Link>
            </div>
          )}
        </>
      )}
    </section>
  );
}
