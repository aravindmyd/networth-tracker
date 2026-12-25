export interface ChartPoint {
  label: string;
  value: number;
}

/**
 * Hand-rolled SVG line chart: a single ink line on hairline gridlines, with an
 * indigo end point. No fill, no legend, no axes chrome. Points are spaced evenly.
 */
export function NetWorthChart({ points, ariaLabel }: { points: ChartPoint[]; ariaLabel: string }) {
  const WIDTH = 680;
  const HEIGHT = 240;
  const TOP = 20;
  const BOTTOM = 212;
  const LEFT = 4;
  const RIGHT = 6;

  if (points.length === 0) return null;

  const values = points.map((point) => point.value);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min;
  const pad = span === 0 ? Math.max(Math.abs(max) * 0.1, 1) : span * 0.12;
  const low = min - pad;
  const high = max + pad;

  const x = (index: number) =>
    points.length === 1 ? WIDTH / 2 : LEFT + (index * (WIDTH - LEFT - RIGHT)) / (points.length - 1);
  const y = (value: number) => BOTTOM - ((value - low) / (high - low)) * (BOTTOM - TOP);

  const polyline = points
    .map((point, index) => `${x(index).toFixed(1)},${y(point.value).toFixed(1)}`)
    .join(' ');
  const last = points[points.length - 1];
  const gridLines = [0, 1, 2, 3].map((i) => TOP + (i * (BOTTOM - TOP)) / 3);

  return (
    <figure className="chart">
      <svg
        className="chart-svg"
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-label={ariaLabel}
        preserveAspectRatio="xMidYMid meet"
      >
        <g stroke="var(--rule)" strokeWidth="1">
          {gridLines.map((gy) => (
            <line key={gy} x1="0" y1={gy} x2={WIDTH} y2={gy} />
          ))}
        </g>
        {points.length > 1 && (
          <polyline
            points={polyline}
            fill="none"
            stroke="var(--ink)"
            strokeWidth="2"
            strokeLinejoin="round"
            strokeLinecap="round"
          />
        )}
        <circle cx={x(points.length - 1)} cy={y(last.value)} r="5" fill="var(--indigo)" />
      </svg>
      <figcaption className="chart-foot">
        <span>{points[0].label}</span>
        {points.length > 1 && <span>{last.label}</span>}
      </figcaption>
    </figure>
  );
}
