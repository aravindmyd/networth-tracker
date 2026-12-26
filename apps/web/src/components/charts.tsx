import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent as ReactPointerEvent,
} from 'react';
import { createPortal } from 'react-dom';
import {
  DONUT_CENTER,
  DONUT_RADIUS,
  DONUT_ROTATION_DEGREES,
  DONUT_VIEWBOX_SIZE,
  computeDonutGeometry,
  donutSegmentAtPoint,
  formatDonutShare,
  normalizeDonutFractions,
  placeDonutTooltip,
} from '../donutChart';
import {
  INITIAL_DONUT_INTERACTION,
  activeDonutIndex,
  donutBlur,
  donutClearDismissed,
  donutClick,
  donutEscape,
  donutFocus,
  donutHover,
  donutKeyIndex,
  donutKeyMove,
  donutLeave,
  donutOutsidePointerDown,
  donutPointerCancel,
  donutResetForData,
  donutSyntheticActivate,
  isDonutActivationKey,
  isSyntheticDonutClick,
  resolveDonutActionLabel,
  resolveDonutFocusIndex,
  type DonutInteractionState,
} from '../donutInteraction';
import { formatCompact, formatInr, formatMonthTick } from '../format';
import { hasOpenModal } from '../modalStack';

export interface DonutSegment {
  id?: string;
  label: string;
  value: number;
  share: number;
  color: string;
  /** Formatted percentage shared by legend/tooltip so both show identical text. */
  shareLabel?: string;
  href?: string;
  /** Per-slice action text (for grouped mappings such as Gold & Silver → Other). */
  actionLabel?: string;
}

const DONUT_HIT_INNER = 40;
const DONUT_HIT_OUTER = 74;
const ROTATE_TRANSFORM = `rotate(${DONUT_ROTATION_DEGREES} ${DONUT_CENTER} ${DONUT_CENTER})`;

/** Interactive SVG donut with hover/focus highlight, portal tooltip and optional drill-down. */
export function DonutChart({
  segments,
  centerValue,
  centerLabel,
  ariaLabel,
  actionLabel = 'View assets',
  onSegmentAction,
  externalActiveId = null,
}: {
  segments: DonutSegment[];
  centerValue: string;
  centerLabel: string;
  ariaLabel: string;
  actionLabel?: string;
  onSegmentAction?: (segment: DonutSegment) => void;
  /** Controlled legend hover/focus highlight keyed by segment id (or label). */
  externalActiveId?: string | null;
}) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const tooltipRef = useRef<HTMLDivElement>(null);
  const segmentRefs = useRef<Array<SVGGElement | null>>([]);
  const lastPointerTypeRef = useRef<string>('mouse');
  const focusedKeyRef = useRef<string | null>(null);
  const previousExternalRef = useRef<string | null>(null);
  const [interaction, setInteraction] = useState<DonutInteractionState>(INITIAL_DONUT_INTERACTION);
  const [tooltipPos, setTooltipPos] = useState<{ left: number; top: number } | null>(null);
  const instructionsId = useId();

  const dataKey = useMemo(
    () =>
      segments
        .map(
          (segment, index) =>
            `${segment.id ?? segment.label}\u0000${segment.label}\u0000${segment.value}\u0000${segment.share}\u0000${segment.shareLabel ?? ''}\u0000${segment.color}\u0000${segment.href ?? ''}\u0000${segment.actionLabel ?? ''}\u0000${index}`,
        )
        .join('\u0001'),
    [segments],
  );

  const { geometry, items } = useMemo(() => {
    const fractions = normalizeDonutFractions(segments);
    const visibleSegments = segments.filter((_, index) => fractions[index] > 0);
    const nextGeometry = computeDonutGeometry(visibleSegments, DONUT_RADIUS, DONUT_CENTER);
    const seenIdentities = new Map<string, number>();
    const nextItems = visibleSegments.map((segment, index) => {
      const entry = nextGeometry.entries[index];
      const baseIdentity = segment.id ?? segment.label;
      const seen = seenIdentities.get(baseIdentity) ?? 0;
      seenIdentities.set(baseIdentity, seen + 1);
      const identity = seen === 0 ? baseIdentity : `${baseIdentity}#${seen}`;
      return {
        segment,
        entry,
        identity,
        key: identity,
        shareLabel: segment.shareLabel ?? formatDonutShare(entry.fraction),
      };
    });
    return { geometry: nextGeometry, items: nextItems };
    // dataKey captures the segment fields that affect geometry and labels.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataKey]);

  const externalActiveIndex = useMemo(() => {
    if (!externalActiveId) return null;
    const index = items.findIndex(
      (item) => item.identity === externalActiveId || item.segment.id === externalActiveId,
    );
    return index >= 0 ? index : null;
  }, [items, externalActiveId]);

  const activeIndex = activeDonutIndex(interaction, externalActiveIndex);
  const activeItem = activeIndex !== null ? (items[activeIndex] ?? null) : null;
  const rovingIndex =
    items.length > 0 ? Math.min(interaction.focusedIndex, items.length - 1) : -1;

  // Reset interaction state before paint when segment data changes; restore roving
  // focus by identity if the chart had focus and the slice still exists.
  useLayoutEffect(() => {
    const nextKeys = items.map((item) => item.identity);
    const keepFocus = interaction.focusInside;
    const nextIndex = resolveDonutFocusIndex(
      focusedKeyRef.current,
      interaction.focusedIndex,
      nextKeys,
    );
    segmentRefs.current.length = nextKeys.length;
    setInteraction(donutResetForData(nextIndex, keepFocus));
    focusedKeyRef.current = nextIndex !== null ? nextKeys[nextIndex] : null;
    if (keepFocus && nextIndex !== null) {
      const wrap = wrapRef.current;
      const node = segmentRefs.current[nextIndex];
      if (wrap && node && !wrap.contains(document.activeElement)) {
        node.focus({ preventScroll: true });
      }
    }
    // Only reset on actual data changes; interaction is read from the render that changed it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataKey]);

  // A new legend hover/focus target re-opens the tooltip after an Escape dismissal.
  useEffect(() => {
    const previous = previousExternalRef.current;
    previousExternalRef.current = externalActiveId ?? null;
    if (externalActiveId && externalActiveId !== previous) {
      setInteraction((current) => donutClearDismissed(current));
    }
  }, [externalActiveId]);

  useLayoutEffect(() => {
    if (!activeItem) {
      setTooltipPos(null);
      return;
    }
    const update = () => {
      const wrap = wrapRef.current;
      const tooltip = tooltipRef.current;
      if (!wrap || !tooltip) return;
      const rect = wrap.getBoundingClientRect();
      const anchorX = rect.left + (activeItem.entry.midX / DONUT_VIEWBOX_SIZE) * rect.width;
      const anchorY = rect.top + (activeItem.entry.midY / DONUT_VIEWBOX_SIZE) * rect.height;
      const tipRect = tooltip.getBoundingClientRect();
      const topbar = document.querySelector<HTMLElement>('.topbar');
      let headerBottom = 0;
      if (topbar) {
        const topbarRect = topbar.getBoundingClientRect();
        if (topbarRect.height > 0) headerBottom = Math.max(0, topbarRect.bottom) + 8;
      }
      const next = placeDonutTooltip({
        anchorX,
        anchorY,
        tooltipWidth: tipRect.width,
        tooltipHeight: tipRect.height,
        viewportWidth: window.innerWidth,
        viewportHeight: window.innerHeight,
        headerBottom,
      });
      setTooltipPos((current) =>
        current && current.left === next.left && current.top === next.top
          ? current
          : { left: next.left, top: next.top },
      );
    };
    update();
    window.addEventListener('resize', update);
    window.addEventListener('scroll', update, true);
    return () => {
      window.removeEventListener('resize', update);
      window.removeEventListener('scroll', update, true);
    };
  }, [activeItem]);

  // Escape dismisses the tooltip without moving pointer focus (WCAG 1.4.13).
  useEffect(() => {
    if (activeIndex === null) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || hasOpenModal()) return;
      event.preventDefault();
      event.stopPropagation();
      setInteraction((current) => donutEscape(current));
    };
    document.addEventListener('keydown', onKeyDown, true);
    return () => document.removeEventListener('keydown', onKeyDown, true);
  }, [activeIndex]);

  // Tapping/clicking outside the chart clears the tooltip and stale double-tap state.
  useEffect(() => {
    if (activeIndex === null) return;
    const onPointerDown = (event: PointerEvent) => {
      const wrap = wrapRef.current;
      const target = event.target;
      if (!wrap || !(target instanceof Node) || wrap.contains(target)) return;
      const pointerType = event.pointerType || 'mouse';
      setInteraction((current) => donutOutsidePointerDown(current, pointerType));
      if (pointerType === 'touch') {
        const active = document.activeElement;
        if (active instanceof Element && wrap.contains(active)) {
          (active as Element & { blur?: () => void }).blur?.();
        }
      }
    };
    document.addEventListener('pointerdown', onPointerDown, true);
    return () => document.removeEventListener('pointerdown', onPointerDown, true);
  }, [activeIndex]);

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
    return donutSegmentAtPoint(
      local.x - DONUT_CENTER,
      local.y - DONUT_CENTER,
      geometry.entries,
      DONUT_HIT_INNER,
      DONUT_HIT_OUTER,
    );
  }

  function openItem(index: number) {
    const item = items[index];
    if (!item || !onSegmentAction) return;
    onSegmentAction(item.segment);
  }

  function clearChartSelection(pointerType: string) {
    setInteraction((current) => donutOutsidePointerDown(current, pointerType));
    if (pointerType === 'touch') {
      const wrap = wrapRef.current;
      const active = document.activeElement;
      if (wrap && active instanceof Element && wrap.contains(active)) {
        (active as Element & { blur?: () => void }).blur?.();
      }
    }
  }

  function handlePointerDown(event: ReactPointerEvent<SVGSVGElement>) {
    const pointerType = event.pointerType || 'mouse';
    lastPointerTypeRef.current = pointerType;
    if (pointerType !== 'touch') {
      setInteraction((current) => donutPointerCancel(current));
    }
  }

  function handlePointerCancel() {
    setInteraction((current) => donutPointerCancel(current));
  }

  function handlePointerMove(event: ReactPointerEvent<SVGSVGElement>) {
    if (event.pointerType === 'touch') return;
    const index = indexAtPointer(event.clientX, event.clientY);
    setInteraction((current) => donutHover(current, index));
  }

  function handlePointerLeave(event: ReactPointerEvent<SVGSVGElement>) {
    if (event.pointerType === 'touch') return;
    setInteraction((current) => donutLeave(current));
  }

  function handleClick(event: ReactMouseEvent<SVGSVGElement>) {
    const pointerType = lastPointerTypeRef.current;
    // Real touch clicks always have a fresh pointerdown; reset so later synthetic clicks work.
    lastPointerTypeRef.current = 'mouse';
    const native = event.nativeEvent;
    if (isSyntheticDonutClick(pointerType, native.detail, event.clientX, event.clientY)) {
      if (items.length === 0) return;
      const fallback = Math.max(0, Math.min(items.length - 1, interaction.focusedIndex));
      const targetIndex = activeIndex ?? fallback;
      const targetItem = items[targetIndex];
      if (!targetItem) return;
      focusedKeyRef.current = targetItem.identity;
      setInteraction((current) => donutSyntheticActivate(current, targetIndex));
      openItem(targetIndex);
      return;
    }
    const index = indexAtPointer(event.clientX, event.clientY);
    if (index === null) {
      clearChartSelection(pointerType);
      return;
    }
    const result = donutClick(interaction, index, pointerType);
    focusedKeyRef.current = items[index].identity;
    // Focus first so the previous slice's blur cannot clear the freshly armed touch state.
    segmentRefs.current[index]?.focus({ preventScroll: true });
    setInteraction(result.state);
    if (result.activate) openItem(index);
  }

  function handleKeyDown(event: ReactKeyboardEvent<SVGSVGElement>) {
    if (items.length === 0) return;
    const key = event.key;
    if (isDonutActivationKey(key)) {
      event.preventDefault();
      const target = Math.max(0, rovingIndex);
      focusedKeyRef.current = items[target].identity;
      setInteraction((current) => donutSyntheticActivate(current, target));
      openItem(target);
      return;
    }
    const next = donutKeyIndex(key, rovingIndex, items.length);
    if (next === null) return;
    event.preventDefault();
    focusedKeyRef.current = items[next].identity;
    setInteraction((current) => donutKeyMove(current, next));
    segmentRefs.current[next]?.focus({ preventScroll: true });
  }

  const interactive = items.length > 0;
  const instructions = `Use arrow keys to move between slices${
    onSegmentAction ? '; press Enter to open the selected slice' : ''
  }.`;

  return (
    <div className={`donut-wrap${activeIndex !== null ? ' has-active' : ''}`} ref={wrapRef}>
      <svg
        ref={svgRef}
        className="donut-svg"
        viewBox={`0 0 ${DONUT_VIEWBOX_SIZE} ${DONUT_VIEWBOX_SIZE}`}
        role={interactive ? 'group' : 'img'}
        aria-label={ariaLabel}
        onPointerDown={handlePointerDown}
        onPointerCancel={handlePointerCancel}
        onPointerMove={handlePointerMove}
        onPointerLeave={handlePointerLeave}
        onClick={handleClick}
        onKeyDown={handleKeyDown}
      >
        <circle
          className="donut-track"
          cx={DONUT_CENTER}
          cy={DONUT_CENTER}
          r={DONUT_RADIUS}
          fill="none"
          stroke="#EEF2F7"
          strokeWidth="20"
          aria-hidden="true"
        />
        {items.map((item, index) => {
          const { segment, entry } = item;
          const active = activeIndex === index;
          const safeValue = Number.isFinite(segment.value) ? segment.value : 0;
          const itemActionLabel = resolveDonutActionLabel(segment.actionLabel, actionLabel);
          const description = `${segment.label}: ${formatInr(safeValue)}, ${item.shareLabel} share${
            onSegmentAction ? `. ${itemActionLabel}` : ''
          }`;
          const dashProps = entry.fullCircle
            ? {}
            : {
                strokeDasharray: `${entry.dashLength} ${entry.gapLength}`,
                strokeDashoffset: -entry.offset,
              };
          return (
            <g
              key={item.key}
              ref={(node) => {
                segmentRefs.current[index] = node;
              }}
              className={`donut-segment-group${active ? ' is-active' : ''}`}
              tabIndex={index === rovingIndex ? 0 : -1}
              role={onSegmentAction ? 'link' : 'img'}
              aria-label={description}
              aria-describedby={instructionsId}
              onFocus={() => {
                focusedKeyRef.current = item.identity;
                setInteraction((current) => donutFocus(current, index));
              }}
              onBlur={(event) => {
                const next = event.relatedTarget;
                const movingWithinChart =
                  next instanceof Node && Boolean(svgRef.current?.contains(next));
                setInteraction((current) => donutBlur(current, movingWithinChart));
              }}
            >
              <circle
                className="donut-focus-ring donut-focus-ring-outer"
                cx={DONUT_CENTER}
                cy={DONUT_CENTER}
                r={DONUT_RADIUS}
                fill="none"
                stroke="var(--primary-dark)"
                strokeWidth="34"
                transform={ROTATE_TRANSFORM}
                {...dashProps}
                aria-hidden="true"
              />
              <circle
                className="donut-focus-ring donut-focus-ring-gap"
                cx={DONUT_CENTER}
                cy={DONUT_CENTER}
                r={DONUT_RADIUS}
                fill="none"
                stroke="var(--surface)"
                strokeWidth="30"
                transform={ROTATE_TRANSFORM}
                {...dashProps}
                aria-hidden="true"
              />
              <circle
                className={`donut-segment${active ? ' is-active' : ''}`}
                cx={DONUT_CENTER}
                cy={DONUT_CENTER}
                r={DONUT_RADIUS}
                fill="none"
                stroke={segment.color}
                strokeWidth="20"
                transform={ROTATE_TRANSFORM}
                {...dashProps}
              />
            </g>
          );
        })}
      </svg>
      <span id={instructionsId} className="sr-only">
        {instructions}
      </span>
      <div className="donut-center" aria-hidden="true">
        <span className="donut-value fig">{centerValue}</span>
        <span className="donut-label">{centerLabel}</span>
      </div>
      {activeItem &&
        createPortal(
          <div
            ref={tooltipRef}
            className="donut-tooltip"
            role="tooltip"
            style={{
              left: `${tooltipPos?.left ?? 0}px`,
              top: `${tooltipPos?.top ?? 0}px`,
              visibility: tooltipPos ? 'visible' : 'hidden',
            }}
          >
            <span className="donut-tooltip-head">
              <span
                className="donut-tooltip-swatch"
                style={{ background: activeItem.segment.color }}
                aria-hidden="true"
              />
              <span className="donut-tooltip-label">{activeItem.segment.label}</span>
            </span>
            <span className="donut-tooltip-value fig">
              {formatInr(
                Number.isFinite(activeItem.segment.value) ? activeItem.segment.value : 0,
              )}
            </span>
            <span className="donut-tooltip-share">{activeItem.shareLabel} share</span>
            {onSegmentAction && (
              <span className="donut-tooltip-action">
                {resolveDonutActionLabel(activeItem.segment.actionLabel, actionLabel)} →
              </span>
            )}
          </div>,
          wrapRef.current?.closest('main') ?? document.body,
        )}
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
