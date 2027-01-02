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
import { Link } from 'react-router-dom';
import { buildLoanAmortizationSeries } from '../analytics';
import { nearestPointIndex, niceChartScale } from '../chartScale';
import { formatCompact, formatInr, formatInrSummary, paiseToRupeesInput, rupeesToPaise } from '../format';
import { hasOpenModal } from '../modalStack';
import './AnalyticsCharts.css';

export interface PrepaymentLoanOption {
  id: number;
  name: string;
  lender?: string | null;
  outstanding_principal_paise: number;
  annual_rate_pct: number;
  emi_paise: number;
}

export interface PrepaymentCurveChartProps {
  loan: PrepaymentLoanOption;
  loans?: readonly PrepaymentLoanOption[];
  onSelectLoan?: (loanId: number) => void;
  title?: string;
  subtitle?: string;
  variant?: 'full' | 'compact';
  initialExtraMonthlyPaise?: number;
  initialLumpSumPaise?: number;
  lumpSumInputId?: string;
  extraMonthlyInputId?: string;
  footerLinkTo?: string;
  footerLinkLabel?: string;
}

function formatMonthsSpan(totalMonths: number): string {
  const safe = Math.max(0, Math.round(totalMonths));
  const years = Math.floor(safe / 12);
  const months = safe % 12;
  if (years === 0) return `${months} ${months === 1 ? 'mo' : 'mos'}`;
  if (months === 0) return `${years} ${years === 1 ? 'yr' : 'yrs'}`;
  return `${years}y ${months}m`;
}

export function PrepaymentCurveChart({
  loan,
  loans,
  onSelectLoan,
  title = 'Prepayment simulator',
  subtitle,
  variant = 'full',
  initialExtraMonthlyPaise = 0,
  initialLumpSumPaise = 0,
  lumpSumInputId,
  extraMonthlyInputId,
  footerLinkTo,
  footerLinkLabel,
}: PrepaymentCurveChartProps) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const [width, setWidth] = useState(640);
  const [lumpSumInput, setLumpSumInput] = useState(
    initialLumpSumPaise > 0 ? paiseToRupeesInput(initialLumpSumPaise) : '',
  );
  const [extraMonthlyInput, setExtraMonthlyInput] = useState(
    initialExtraMonthlyPaise > 0 ? paiseToRupeesInput(initialExtraMonthlyPaise) : '',
  );
  const [activeIndex, setActiveIndex] = useState<number | null>(null);
  const [focusedIndex, setFocusedIndex] = useState(0);
  const tooltipId = useId();

  useEffect(() => {
    setLumpSumInput(initialLumpSumPaise > 0 ? paiseToRupeesInput(initialLumpSumPaise) : '');
    setExtraMonthlyInput(
      initialExtraMonthlyPaise > 0 ? paiseToRupeesInput(initialExtraMonthlyPaise) : '',
    );
    setActiveIndex(null);
    setFocusedIndex(0);
  }, [loan.id, initialLumpSumPaise, initialExtraMonthlyPaise]);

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

  const maxLumpSumPaise = Math.max(100_000, loan.outstanding_principal_paise);
  const maxExtraMonthlyPaise = Math.max(2_500_000, loan.emi_paise * 2);

  const lumpSumPaise = lumpSumInput.trim()
    ? Math.max(0, Math.min(maxLumpSumPaise, rupeesToPaise(lumpSumInput) ?? 0))
    : 0;
  const extraMonthlyPaise = extraMonthlyInput.trim()
    ? Math.max(0, Math.min(maxExtraMonthlyPaise, rupeesToPaise(extraMonthlyInput) ?? 0))
    : 0;

  const oneExtraEmiPerYearPaise = Math.round(loan.emi_paise / 12);
  const oneLakhPaise = 10_000_000;

  const series = useMemo(
    () =>
      buildLoanAmortizationSeries({
        outstandingPaise: loan.outstanding_principal_paise,
        annualRatePct: loan.annual_rate_pct,
        emiPaise: loan.emi_paise,
        lumpSumPaise,
        extraMonthlyPaise,
      }),
    [
      loan.outstanding_principal_paise,
      loan.annual_rate_pct,
      loan.emi_paise,
      lumpSumPaise,
      extraMonthlyPaise,
    ],
  );

  const points = series.points;
  const compact = width < 480;
  const svgWidth = Math.max(260, width);
  const svgHeight = compact ? 210 : variant === 'compact' ? 235 : 295;
  const topPad = 18;
  const bottomPad = 28;
  const rightPad = 14;

  const scale = useMemo(
    () =>
      niceChartScale(
        points.length > 0 ? [0, loan.outstanding_principal_paise] : [0, 100],
        4,
        formatCompact,
      ),
    [points.length, loan.outstanding_principal_paise],
  );

  const leftPad = Math.min(
    compact ? 64 : 76,
    Math.max(
      compact ? 42 : 52,
      Math.max(...scale.ticks.map((t) => formatCompact(t).length)) * (compact ? 6 : 6.6) + 14,
    ),
  );
  const plotLeft = leftPad;
  const plotRight = Math.max(plotLeft + 60, svgWidth - rightPad);
  const plotWidth = plotRight - plotLeft;
  const plotTop = topPad;
  const plotBottom = svgHeight - bottomPad;
  const plotHeight = Math.max(40, plotBottom - plotTop);

  const domainMin = 0;
  const domainMax = Math.max(scale.max, loan.outstanding_principal_paise, 1);
  const xFor = (idx: number) =>
    points.length <= 1 ? plotLeft : plotLeft + (idx / (points.length - 1)) * plotWidth;
  const yFor = (val: number) =>
    plotBottom - (Math.max(domainMin, Math.min(domainMax, val)) / domainMax) * plotHeight;

  const hasExtras = lumpSumPaise > 0 || extraMonthlyPaise > 0;

  const baselinePath = useMemo(
    () =>
      points
        .map((p, idx) => `${xFor(idx).toFixed(1)},${yFor(p.baselineBalancePaise).toFixed(1)}`)
        .join(' '),
    [points, plotLeft, plotWidth, plotBottom, plotHeight, domainMax],
  );

  const scenarioPath = useMemo(
    () =>
      points
        .map((p, idx) => `${xFor(idx).toFixed(1)},${yFor(p.scenarioBalancePaise).toFixed(1)}`)
        .join(' '),
    [points, plotLeft, plotWidth, plotBottom, plotHeight, domainMax],
  );

  const areaPoints = useMemo(() => {
    if (points.length < 2 || !hasExtras) return '';
    const upper = points.map(
      (p, idx) => `${xFor(idx).toFixed(1)},${yFor(p.baselineBalancePaise).toFixed(1)}`,
    );
    const lower = [...points]
      .reverse()
      .map(
        (p, revIdx) =>
          `${xFor(points.length - 1 - revIdx).toFixed(1)},${yFor(p.scenarioBalancePaise).toFixed(1)}`,
      );
    return [...upper, ...lower].join(' ');
  }, [points, hasExtras, plotLeft, plotWidth, plotBottom, plotHeight, domainMax]);

  const xTicks = useMemo(() => {
    if (points.length === 0) return [];
    const target = compact ? 4 : 5;
    if (points.length <= target) return points.map((_, i) => i);
    const step = (points.length - 1) / (target - 1);
    const indices: number[] = [];
    for (let i = 0; i < target; i += 1) {
      const idx = Math.round(i * step);
      if (indices.length === 0 || indices[indices.length - 1] !== idx) indices.push(idx);
    }
    return indices;
  }, [points.length, compact]);

  const activePoint =
    activeIndex !== null ? (points[activeIndex] ?? null) : null;
  const activeX = activeIndex !== null ? xFor(activeIndex) : 0;
  const tooltipLeft = Math.min(Math.max(activeX, 108), Math.max(108, svgWidth - 108));
  const touchPoint =
    activePoint ?? (points.length > 0 ? points[Math.min(focusedIndex, points.length - 1)] : null);

  const payoffIndex =
    series.newMonths !== null && series.newMonths < points.length ? series.newMonths : null;
  const interestSavedPct =
    series.baselineInterestPaise && series.baselineInterestPaise > 0
      ? Math.round((series.interestSavedPaise / series.baselineInterestPaise) * 1000) / 10
      : 0;

  function indexAtPointer(clientX: number, clientY: number): number | null {
    const svg = svgRef.current;
    if (!svg || points.length === 0) return null;
    const ctm = svg.getScreenCTM();
    if (!ctm) return null;
    const pt = svg.createSVGPoint();
    pt.x = clientX;
    pt.y = clientY;
    const local = pt.matrixTransform(ctm.inverse());
    if (local.y < plotTop - 12 || local.y > plotBottom + 12) return null;
    return nearestPointIndex(points.length, local.x, plotLeft, plotRight);
  }

  function handlePointerMove(event: ReactPointerEvent<SVGSVGElement>) {
    if (event.pointerType === 'touch') return;
    setActiveIndex(indexAtPointer(event.clientX, event.clientY));
  }

  function handleClick(event: ReactMouseEvent<SVGSVGElement>) {
    const idx = indexAtPointer(event.clientX, event.clientY);
    if (idx === null) {
      setActiveIndex(null);
      return;
    }
    setFocusedIndex(idx);
    setActiveIndex(idx);
  }

  function handleKeyDown(event: ReactKeyboardEvent<SVGSVGElement>) {
    if (points.length === 0) return;
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const jump = event.shiftKey ? 12 : 1;
    let next = focusedIndex;
    if (event.key === 'ArrowRight') next = Math.min(points.length - 1, focusedIndex + jump);
    else if (event.key === 'ArrowLeft') next = Math.max(0, focusedIndex - jump);
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = points.length - 1;
    setFocusedIndex(next);
    setActiveIndex(next);
  }

  const controls = (
    <div className="anl-sim-controls">
      {loans && loans.length > 1 && onSelectLoan && (
        <div className="anl-preset-row" role="group" aria-label="Choose loan to simulate">
          {loans.map((item) => (
            <button
              key={item.id}
              type="button"
              className="anl-preset-chip"
              aria-pressed={item.id === loan.id}
              onClick={() => onSelectLoan(item.id)}
            >
              {item.name}
            </button>
          ))}
        </div>
      )}

      <div className={variant === 'compact' ? 'anl-sim-controls-row' : 'form'}>
        <div className="anl-slider-field">
          <div className="anl-slider-head">
            <label htmlFor={lumpSumInputId ?? `anl-lump-${loan.id}`} className="anl-slider-label">
              One-time lump sum (INR)
            </label>
            <input
              id={lumpSumInputId ?? `anl-lump-${loan.id}`}
              type="text"
              inputMode="numeric"
              className="anl-slider-input"
              placeholder="0"
              value={lumpSumInput}
              onChange={(e) => setLumpSumInput(e.target.value)}
            />
          </div>
          <input
            type="range"
            className="anl-range"
            aria-label="One-time lump sum slider"
            min={0}
            max={maxLumpSumPaise}
            step={Math.max(10_000, Math.round(maxLumpSumPaise / 100 / 1000) * 1000)}
            value={lumpSumPaise}
            onChange={(e) => {
              const v = Number(e.target.value);
              setLumpSumInput(v > 0 ? paiseToRupeesInput(v) : '');
            }}
          />
        </div>

        <div className="anl-slider-field">
          <div className="anl-slider-head">
            <label htmlFor={extraMonthlyInputId ?? `anl-extra-${loan.id}`} className="anl-slider-label">
              Extra monthly EMI (INR)
            </label>
            <input
              id={extraMonthlyInputId ?? `anl-extra-${loan.id}`}
              type="text"
              inputMode="numeric"
              className="anl-slider-input"
              placeholder="0"
              value={extraMonthlyInput}
              onChange={(e) => setExtraMonthlyInput(e.target.value)}
            />
          </div>
          <input
            type="range"
            className="anl-range"
            aria-label="Extra monthly EMI slider"
            min={0}
            max={maxExtraMonthlyPaise}
            step={50_000}
            value={extraMonthlyPaise}
            onChange={(e) => {
              const v = Number(e.target.value);
              setExtraMonthlyInput(v > 0 ? paiseToRupeesInput(v) : '');
            }}
          />
        </div>
      </div>

      <div className="anl-preset-row" role="group" aria-label="Prepayment presets">
        <button
          type="button"
          className="anl-preset-chip"
          aria-pressed={extraMonthlyPaise === 500_000 && lumpSumPaise === 0}
          onClick={() => {
            setLumpSumInput('');
            setExtraMonthlyInput('5000');
          }}
        >
          +₹5,000/mo
        </button>
        <button
          type="button"
          className="anl-preset-chip"
          aria-pressed={extraMonthlyPaise === 1_000_000 && lumpSumPaise === 0}
          onClick={() => {
            setLumpSumInput('');
            setExtraMonthlyInput('10000');
          }}
        >
          +₹10,000/mo
        </button>
        <button
          type="button"
          className="anl-preset-chip"
          aria-pressed={
            oneExtraEmiPerYearPaise > 0 &&
            extraMonthlyPaise === oneExtraEmiPerYearPaise &&
            lumpSumPaise === 0
          }
          onClick={() => {
            setLumpSumInput('');
            setExtraMonthlyInput(paiseToRupeesInput(oneExtraEmiPerYearPaise));
          }}
        >
          1 extra EMI/yr
        </button>
        {variant === 'full' && (
          <button
            type="button"
            className="anl-preset-chip"
            disabled={loan.outstanding_principal_paise < oneLakhPaise}
            aria-pressed={lumpSumPaise === oneLakhPaise && extraMonthlyPaise === 0}
            onClick={() => {
              setLumpSumInput('100000');
              setExtraMonthlyInput('');
            }}
          >
            ₹1L lump sum
          </button>
        )}
        <button
          type="button"
          className="anl-preset-chip"
          disabled={!hasExtras}
          onClick={() => {
            setLumpSumInput('');
            setExtraMonthlyInput('');
          }}
        >
          Reset
        </button>
      </div>
    </div>
  );

  const chartColumn = (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-3)', minWidth: 0 }}>
      {series.nonAmortizing ? (
        <div className="anl-warn-box">
          Current EMI ({formatInrSummary(loan.emi_paise)}) does not cover monthly interest on{' '}
          {formatInrSummary(loan.outstanding_principal_paise)} at {loan.annual_rate_pct}%.
          Increase the extra monthly EMI to model payoff savings.
        </div>
      ) : (
        <>
          <div className="anl-kpi-strip-3">
            <div className="anl-kpi-tile anl-kpi-tile-soft">
              <span className="anl-kpi-label">New payoff date</span>
              <span className="anl-kpi-value fig">
                {series.newPayoffLabel ?? 'Paid off'}
              </span>
              <span className="anl-kpi-sub">
                vs. {series.baselinePayoffLabel ?? 'baseline'} ({series.newMonths ?? 0} mos)
              </span>
            </div>
            <div className="anl-kpi-tile anl-kpi-tile-soft">
              <span className="anl-kpi-label">Time saved</span>
              <span className={`anl-kpi-value fig${series.monthsSaved > 0 ? ' is-pos' : ''}`}>
                {series.monthsSaved > 0 ? formatMonthsSpan(series.monthsSaved) : '0 mos'}
              </span>
              <span className="anl-kpi-sub">
                {series.monthsSaved} {series.monthsSaved === 1 ? 'EMI' : 'EMIs'} cut
              </span>
            </div>
            <div className="anl-kpi-tile anl-kpi-tile-soft">
              <span className="anl-kpi-label">Interest saved</span>
              <span
                className={`anl-kpi-value fig${series.interestSavedPaise > 0 ? ' is-pos' : ''}`}
              >
                {formatInrSummary(series.interestSavedPaise)}
              </span>
              <span className="anl-kpi-sub">
                {series.interestSavedPaise > 0
                  ? `${interestSavedPct.toFixed(1)}% of remaining interest`
                  : 'Add extra payment to save interest'}
              </span>
            </div>
          </div>

          <div className="anl-legend" aria-hidden="true">
            <span className="anl-legend-item">
              <span className="anl-swatch is-baseline" />
              Baseline schedule
            </span>
            <span className="anl-legend-item">
              <span className="anl-swatch is-scenario" />
              With prepayment
            </span>
          </div>

          {touchPoint && (
            <div className="anl-touch-readout" aria-live="polite">
              <span className="strong">{touchPoint.label}</span>
              <span className="fig">
                Base {formatCompact(touchPoint.baselineBalancePaise)} · New{' '}
                {formatCompact(touchPoint.scenarioBalancePaise)}
              </span>
            </div>
          )}

          <div className="anl-plot-wrap" ref={wrapRef}>
            <svg
              ref={svgRef}
              className="anl-plot-svg anl-focus-target"
              viewBox={`0 0 ${svgWidth} ${svgHeight}`}
              role="img"
              tabIndex={0}
              aria-label={`Amortization balance curve for ${loan.name}. Baseline payoff ${series.baselinePayoffLabel ?? 'unknown'}, with prepayment ${series.newPayoffLabel ?? 'unknown'}, saving ${formatInrSummary(series.interestSavedPaise)}. Use Left and Right arrow keys to inspect monthly balances.`}
              aria-describedby={activePoint ? tooltipId : undefined}
              onPointerMove={handlePointerMove}
              onPointerLeave={() => setActiveIndex(null)}
              onClick={handleClick}
              onKeyDown={handleKeyDown}
            >
              <g aria-hidden="true">
                {scale.ticks.map((tick) => (
                  <line
                    key={`g-${tick}`}
                    className={tick === 0 ? 'anl-zero-line' : 'anl-grid-line'}
                    x1={plotLeft}
                    y1={yFor(tick)}
                    x2={plotRight}
                    y2={yFor(tick)}
                  />
                ))}
                {scale.ticks.map((tick) => (
                  <text
                    key={`t-${tick}`}
                    className="anl-axis-label"
                    x={plotLeft - 8}
                    y={yFor(tick) + 4}
                    textAnchor="end"
                  >
                    {formatCompact(tick)}
                  </text>
                ))}
                {xTicks.map((idx) => (
                  <text
                    key={`x-${idx}`}
                    className="anl-axis-label-x"
                    x={xFor(idx)}
                    y={plotBottom + 18}
                    textAnchor={idx === 0 ? 'start' : idx === points.length - 1 ? 'end' : 'middle'}
                  >
                    {points[idx]?.label ?? ''}
                  </text>
                ))}
              </g>

              {areaPoints && <polygon className="anl-area-saved" points={areaPoints} />}
              {points.length > 1 && (
                <polyline className="anl-line-baseline" points={baselinePath} />
              )}
              {points.length > 1 && (
                <polyline className="anl-line-scenario" points={scenarioPath} />
              )}

              {payoffIndex !== null && hasExtras && (
                <g aria-hidden="true">
                  <circle
                    className="anl-dot-scenario"
                    cx={xFor(payoffIndex)}
                    cy={yFor(0)}
                    r={5}
                  />
                  <text
                    className="anl-marker-label"
                    x={Math.min(plotRight - 4, Math.max(plotLeft + 4, xFor(payoffIndex)))}
                    y={yFor(0) - 10}
                    textAnchor={payoffIndex > points.length * 0.72 ? 'end' : 'middle'}
                  >
                    {`Paid off ${series.newPayoffLabel ?? ''}`}
                  </text>
                </g>
              )}

              {activePoint && activeIndex !== null && (
                <g aria-hidden="true">
                  <line
                    className="anl-crosshair"
                    x1={activeX}
                    y1={plotTop}
                    x2={activeX}
                    y2={plotBottom}
                  />
                  <circle
                    className="anl-dot-baseline"
                    cx={activeX}
                    cy={yFor(activePoint.baselineBalancePaise)}
                    r={4.5}
                  />
                  <circle
                    className="anl-dot-scenario"
                    cx={activeX}
                    cy={yFor(activePoint.scenarioBalancePaise)}
                    r={5}
                  />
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
                <p className="anl-tooltip-title">
                  {activePoint.label} (Mo {activePoint.monthIndex})
                </p>
                <div className="anl-tooltip-row">
                  <span className="anl-tooltip-key">Baseline</span>
                  <span className="anl-tooltip-val">
                    {formatInrSummary(activePoint.baselineBalancePaise)}
                  </span>
                </div>
                <div className="anl-tooltip-row">
                  <span className="anl-tooltip-key">With extra</span>
                  <span className="anl-tooltip-val is-pos">
                    {formatInrSummary(activePoint.scenarioBalancePaise)}
                  </span>
                </div>
                <div className="anl-tooltip-row">
                  <span className="anl-tooltip-key">Interest saved</span>
                  <span className="anl-tooltip-val is-pos">
                    {formatInrSummary(activePoint.cumulativeInterestSavedPaise)}
                  </span>
                </div>
              </div>
            )}
          </div>

          {!hasExtras && (
            <p className="muted small" style={{ margin: 0 }}>
              Drag a slider or choose a preset chip to simulate an earlier payoff.
            </p>
          )}

          {variant === 'full' && (
            <div className="anl-table-wrap">
              <table className="anl-compare-table">
                <thead>
                  <tr>
                    <th>Metric</th>
                    <th className="num">Baseline</th>
                    <th className="num">With prepayment</th>
                    <th className="num">Difference</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>Remaining principal</td>
                    <td className="num">{formatInr(loan.outstanding_principal_paise)}</td>
                    <td className="num">
                      {formatInr(Math.max(0, loan.outstanding_principal_paise - lumpSumPaise))}
                    </td>
                    <td className="num gain">
                      {lumpSumPaise > 0 ? `-${formatInr(lumpSumPaise)}` : '₹0'}
                    </td>
                  </tr>
                  <tr>
                    <td>Total interest payable</td>
                    <td className="num">{formatInr(series.baselineInterestPaise ?? 0)}</td>
                    <td className="num">{formatInr(series.newInterestPaise ?? 0)}</td>
                    <td className={`num${series.interestSavedPaise > 0 ? ' gain strong' : ''}`}>
                      {series.interestSavedPaise > 0
                        ? `-${formatInr(series.interestSavedPaise)}`
                        : '₹0'}
                    </td>
                  </tr>
                  <tr>
                    <td>Payoff date</td>
                    <td className="num">{series.baselinePayoffLabel ?? 'N/A'}</td>
                    <td className="num">{series.newPayoffLabel ?? 'N/A'}</td>
                    <td className={`num${series.monthsSaved > 0 ? ' gain strong' : ''}`}>
                      {series.monthsSaved > 0 ? `${series.monthsSaved} mos sooner` : 'Same'}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );

  return (
    <section
      className={`anl-card${variant === 'compact' ? ' anl-card-compact' : ''}`}
      aria-label={title}
    >
      <div className="anl-card-head">
        <div className="anl-card-title-group">
          <h2 className="anl-card-title serif">{title}</h2>
          <p className="anl-card-sub">
            {subtitle ??
              `${loan.name} · ${formatInrSummary(loan.outstanding_principal_paise)} outstanding · ${loan.annual_rate_pct}% p.a.`}
          </p>
        </div>
      </div>

      {variant === 'full' ? (
        <div className="anl-sim-grid">
          {controls}
          {chartColumn}
        </div>
      ) : (
        <div className="anl-sim-compact">
          {controls}
          {chartColumn}
        </div>
      )}

      {footerLinkTo && footerLinkLabel && (
        <div className="anl-card-foot">
          <span className="muted small">Estimates assume reducing balance; nothing is saved.</span>
          <Link to={footerLinkTo} className="lnk">
            {footerLinkLabel}
          </Link>
        </div>
      )}
    </section>
  );
}
