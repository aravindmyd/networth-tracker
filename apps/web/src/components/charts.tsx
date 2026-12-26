import { formatCompact, formatMonthTick } from '../format';

export interface DonutSegment {
  label: string;
  value: number;
  share: number;
  color: string;
}

/** Lightweight SVG donut used for asset allocation. */
export function DonutChart({
  segments,
  centerValue,
  centerLabel,
  ariaLabel,
}: {
  segments: DonutSegment[];
  centerValue: string;
  centerLabel: string;
  ariaLabel: string;
}) {
  const total = segments.reduce((sum, segment) => sum + Math.max(0, segment.share), 0);
  const radius = 56;
  const circumference = 2 * Math.PI * radius;
  let offset = 0;

  return (
    <div className="donut-wrap">
      <svg
        className="donut-svg"
        viewBox="0 0 160 160"
        role="img"
        aria-label={ariaLabel}
      >
        <circle cx="80" cy="80" r={radius} fill="none" stroke="#EEF2F7" strokeWidth="20" />
        {total > 0 &&
          segments.map((segment) => {
            const fraction = Math.max(0, segment.share) / total;
            const dash = fraction * circumference;
            const element = (
              <circle
                key={segment.label}
                cx="80"
                cy="80"
                r={radius}
                fill="none"
                stroke={segment.color}
                strokeWidth="20"
                strokeDasharray={`${dash} ${circumference - dash}`}
                strokeDashoffset={-offset}
                transform="rotate(-90 80 80)"
              >
                <title>{`${segment.label}: ${segment.share.toFixed(1)}%`}</title>
              </circle>
            );
            offset += dash;
            return element;
          })}
      </svg>
      <div className="donut-center">
        <span className="donut-value fig">{centerValue}</span>
        <span className="donut-label">{centerLabel}</span>
      </div>
    </div>
  );
}

export interface ProfitPoint {
  month: string;
  value: number;
}

function niceStep(value: number): number {
  if (value <= 0) return 1;
  const exponent = Math.floor(Math.log10(value));
  const magnitude = 10 ** exponent;
  const fraction = value / magnitude;
  let nice: number;
  if (fraction <= 1) nice = 1;
  else if (fraction <= 2) nice = 2;
  else if (fraction <= 2.5) nice = 2.5;
  else if (fraction <= 5) nice = 5;
  else nice = 10;
  return nice * magnitude;
}

/** Monthly profit columns with compact rupee ticks, used on the business overview. */
export function ProfitBarChart({
  points,
  ariaLabel,
}: {
  points: ProfitPoint[];
  ariaLabel: string;
}) {
  const WIDTH = 520;
  const HEIGHT = 230;
  const TOP = 14;
  const BOTTOM = 190;
  const LEFT = 56;
  const RIGHT = 10;

  if (points.length === 0) return null;

  const maxRaw = Math.max(...points.map((point) => Math.max(0, point.value)), 0);
  const step = maxRaw > 0 ? niceStep(maxRaw / 4) : 100_000;
  const axisMax = step * 4;
  const plotWidth = WIDTH - LEFT - RIGHT;
  const plotHeight = BOTTOM - TOP;
  const slot = plotWidth / points.length;
  const barWidth = Math.min(34, Math.max(12, slot * 0.54));
  const ticks = [0, 1, 2, 3, 4];

  return (
    <figure className="bar-chart">
      <svg
        className="bar-chart-svg"
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-label={ariaLabel}
        preserveAspectRatio="xMidYMid meet"
      >
        {ticks.map((tick) => {
          const value = tick * step;
          const y = BOTTOM - (tick / 4) * plotHeight;
          return (
            <g key={tick}>
              <line x1={LEFT} y1={y} x2={WIDTH - RIGHT} y2={y} stroke="#EAEAEA" strokeWidth="1" />
              <text x={LEFT - 8} y={y + 4} textAnchor="end" className="bar-chart-tick">
                {tick === 0 ? '0' : formatCompact(value).replace('₹', '')}
              </text>
            </g>
          );
        })}
        {points.map((point, index) => {
          const value = Math.max(0, point.value);
          const height = axisMax > 0 ? (value / axisMax) * plotHeight : 0;
          const x = LEFT + index * slot + (slot - barWidth) / 2;
          const y = BOTTOM - height;
          return (
            <g key={point.month}>
              <rect
                x={x}
                y={y}
                width={barWidth}
                height={Math.max(height, 0)}
                rx="3"
                fill="var(--primary)"
              >
                <title>{`${formatMonthTick(point.month)}: ${formatCompact(value)}`}</title>
              </rect>
              <text
                x={LEFT + index * slot + slot / 2}
                y={BOTTOM + 24}
                textAnchor="middle"
                className="bar-chart-month"
              >
                {formatMonthTick(point.month)}
              </text>
            </g>
          );
        })}
      </svg>
    </figure>
  );
}
