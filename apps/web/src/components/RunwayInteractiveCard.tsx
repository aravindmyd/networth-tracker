import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  computeEmergencyRunway,
  liquidAssetsBreakdown,
  type LiquidAssetInput,
  type RunwayBasis,
  type RunwayTargetMonths,
} from '../analytics';
import { formatInrSummary } from '../format';
import { categoryLabel } from '../labels';
import './AnalyticsCharts.css';

const TARGET_OPTIONS: readonly RunwayTargetMonths[] = [3, 6, 9, 12];

export interface RunwayInteractiveCardProps {
  assets: ReadonlyArray<LiquidAssetInput>;
  avgTotalExpensePaise: number;
  avgEssentialExpensePaise: number;
  avgFixedObligationsPaise?: number;
  windowMonths?: 3 | 6 | 12;
  onChangeWindowMonths?: (months: 3 | 6 | 12) => void;
  title?: string;
  variant?: 'full' | 'compact';
  className?: string;
  footerLinkTo?: string;
  footerLinkLabel?: string;
}

export function RunwayInteractiveCard({
  assets,
  avgTotalExpensePaise,
  avgEssentialExpensePaise,
  avgFixedObligationsPaise = 0,
  windowMonths = 6,
  onChangeWindowMonths,
  title = 'Emergency fund runway',
  variant = 'full',
  className,
  footerLinkTo,
  footerLinkLabel,
}: RunwayInteractiveCardProps) {
  const hasEssentialData = avgEssentialExpensePaise > 0;
  const hasObligations = avgFixedObligationsPaise > 0;
  const [basis, setBasis] = useState<RunwayBasis>(hasEssentialData ? 'essential' : 'total');
  const [includeObligations, setIncludeObligations] = useState(true);
  const [targetMonths, setTargetMonths] = useState<RunwayTargetMonths>(6);
  const [excludeFds, setExcludeFds] = useState(false);
  const [expanded, setExpanded] = useState(false);

  const effectiveBasis: RunwayBasis =
    basis === 'essential' && !hasEssentialData ? 'total' : basis;
  const baseAvgExpensePaise =
    effectiveBasis === 'essential' ? avgEssentialExpensePaise : avgTotalExpensePaise;
  const appliedObligationsPaise =
    includeObligations && hasObligations ? avgFixedObligationsPaise : 0;
  const activeAvgExpensePaise = baseAvgExpensePaise + appliedObligationsPaise;

  const breakdown = useMemo(
    () => liquidAssetsBreakdown(assets, { excludeFixedDeposits: excludeFds }),
    [assets, excludeFds],
  );

  const runway = useMemo(
    () =>
      computeEmergencyRunway(breakdown.totalPaise, activeAvgExpensePaise, {
        targetMonths,
        basis: effectiveBasis,
      }),
    [breakdown.totalPaise, activeAvgExpensePaise, targetMonths, effectiveBasis],
  );

  const statusMeta =
    runway.status === 'strong'
      ? { label: 'Strong', cls: 'status-active' }
      : runway.status === 'moderate'
        ? { label: 'On track', cls: 'status-paused' }
        : runway.status === 'low'
          ? { label: 'Low', cls: 'status-muted' }
          : { label: 'No spend data', cls: 'status-muted' };

  const gaugeMaxMonths = Math.max(12, targetMonths + 3, (runway.months ?? 0) + 1);
  const fillPct =
    runway.months !== null
      ? Math.min(100, Math.max(0, (runway.months / gaugeMaxMonths) * 100))
      : 0;
  const tickPct = Math.min(96, Math.max(4, (targetMonths / gaugeMaxMonths) * 100));

  return (
    <section
      className={`anl-card${variant === 'compact' ? ' anl-card-compact' : ''}${className ? ` ${className}` : ''}`}
      aria-label={title}
    >
      <div className="anl-card-head">
        <div className="anl-card-title-group">
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
            <h2 className="anl-card-title serif">{title}</h2>
            <span className={`status-pill ${statusMeta.cls}`}>{statusMeta.label}</span>
          </div>
          <p className="anl-card-sub">
            {runway.months !== null
              ? `${formatInrSummary(breakdown.totalPaise)} liquid divided by ${formatInrSummary(activeAvgExpensePaise)}/mo (${effectiveBasis === 'essential' ? 'Needs' : 'Living'}${appliedObligationsPaise > 0 ? ` + EMIs & Insurance ${formatInrSummary(appliedObligationsPaise)}` : ''}, ${windowMonths}M avg).`
              : `Active liquid assets total ${formatInrSummary(breakdown.totalPaise)}.`}
          </p>
        </div>

        <p className="anl-runway-big">
          {runway.months !== null ? (
            <>
              {runway.months.toFixed(1)}{' '}
              <span>{runway.months === 1 ? 'month' : 'months'}</span>
            </>
          ) : (
            <span>Add expenses</span>
          )}
        </p>
      </div>

      <div className="anl-controls">
        <div className="anl-seg" role="group" aria-label="Expense basis for runway">
          <button
            type="button"
            className="anl-seg-btn"
            aria-pressed={basis === 'essential'}
            onClick={() => setBasis('essential')}
          >
            Essential (Needs)
          </button>
          <button
            type="button"
            className="anl-seg-btn"
            aria-pressed={basis === 'total'}
            onClick={() => setBasis('total')}
          >
            Total spend
          </button>
        </div>

        <div className="anl-seg" role="group" aria-label="Target runway horizon">
          {TARGET_OPTIONS.map((t) => (
            <button
              key={t}
              type="button"
              className="anl-seg-btn"
              aria-pressed={targetMonths === t}
              onClick={() => setTargetMonths(t)}
            >
              {t}M
            </button>
          ))}
        </div>

        {hasObligations && (
          <button
            type="button"
            className="anl-toggle-btn"
            aria-pressed={includeObligations}
            onClick={() => setIncludeObligations((v) => !v)}
          >
            {includeObligations ? '✓ ' : '+ '}Fixed obligations (EMIs + Insurance)
          </button>
        )}

        {variant === 'full' && onChangeWindowMonths && (
          <div className="anl-seg" role="group" aria-label="Trailing spend average window">
            {([3, 6, 12] as const).map((w) => (
              <button
                key={w}
                type="button"
                className="anl-seg-btn"
                aria-pressed={windowMonths === w}
                onClick={() => onChangeWindowMonths(w)}
              >
                {w}M avg
              </button>
            ))}
          </div>
        )}
      </div>

      {basis === 'essential' && !hasEssentialData && avgTotalExpensePaise > 0 && (
        <p className="muted small" style={{ margin: 0 }}>
          Showing total spend until expense categories are tagged as Needs vs. Wants.
        </p>
      )}

      {runway.months === null ? (
        <div className="anl-empty">
          <p className="strong">Add monthly expenses to calculate runway.</p>
          <Link to="/expenses?new=1" className="btn btn-sm">
            Add expense
          </Link>
        </div>
      ) : (
        <>
          <div className="anl-runway-track-wrap" aria-label={`Runway ${runway.months.toFixed(1)} months against ${targetMonths}-month target`}>
            <span className="anl-runway-tick-label" style={{ left: `${tickPct}%` }}>
              Target: {targetMonths} mo
            </span>
            <div className="anl-runway-track">
              <div
                className={`anl-runway-fill is-${runway.status}`}
                style={{ width: `${fillPct}%` }}
              />
              <span className="anl-runway-tick" style={{ left: `${tickPct}%` }} aria-hidden="true" />
            </div>
          </div>

          <p
            className={`anl-runway-callout fig ${
              runway.surplusPaise > 0
                ? 'is-pos'
                : runway.status === 'moderate'
                  ? 'is-warn'
                  : runway.gapPaise > 0
                    ? 'is-neg'
                    : 'is-pos'
            }`}
          >
            {runway.surplusPaise > 0
              ? `+${formatInrSummary(runway.surplusPaise)} surplus above ${targetMonths}-month target`
              : runway.gapPaise > 0
                ? `${formatInrSummary(runway.gapPaise)} shortfall to reach ${targetMonths} months`
                : `Right on your ${targetMonths}-month target`}
          </p>
        </>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-2)' }}>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', alignItems: 'center', justifyContent: 'space-between' }}>
          <button
            type="button"
            className="anl-disclosure-btn"
            aria-expanded={expanded}
            onClick={() => setExpanded((v) => !v)}
            style={{ width: 'auto', flex: '1 1 200px' }}
          >
            <span>Liquid assets included ({breakdown.items.length})</span>
            <span aria-hidden="true">{expanded ? '▴' : '▾'}</span>
          </button>

          {breakdown.fixedDepositTotalPaise > 0 && (
            <button
              type="button"
              className="anl-toggle-btn"
              aria-pressed={excludeFds}
              onClick={() => setExcludeFds((v) => !v)}
            >
              {excludeFds ? 'FDs / RDs excluded' : 'Exclude FDs / RDs'}
            </button>
          )}
        </div>

        {expanded && (
          breakdown.items.length === 0 ? (
            <p className="muted small" style={{ margin: 0 }}>
              No active liquid assets match this filter.{' '}
              <Link to="/assets?new=1" className="lnk">
                Add cash or bank asset
              </Link>
            </p>
          ) : (
            <ul className="anl-liquid-list">
              {breakdown.items.map((item, idx) => (
                <li key={item.id ?? `${item.category}-${idx}`} className="anl-liquid-row">
                  <div className="anl-liquid-meta">
                    <span className="tag">{categoryLabel(item.category)}</span>
                    {item.id ? (
                      <Link to={`/assets/${item.id}`} className="lnk anl-liquid-name">
                        {item.name ?? categoryLabel(item.category)}
                      </Link>
                    ) : (
                      <span className="anl-liquid-name">
                        {item.name ?? categoryLabel(item.category)}
                      </span>
                    )}
                  </div>
                  <span className="fig strong">
                    {formatInrSummary(item.current_value_paise)}
                  </span>
                </li>
              ))}
            </ul>
          )
        )}
      </div>

      {footerLinkTo && footerLinkLabel && (
        <div className="anl-card-foot">
          <span className="muted small">Cash, bank, FD, and RD assets counted by default.</span>
          <Link to={footerLinkTo} className="lnk">
            {footerLinkLabel}
          </Link>
        </div>
      )}
    </section>
  );
}
