import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  api,
  errorMessage,
  type Asset,
  type CustomView,
  type Loan,
  type NetWorth,
  type Snapshot,
  type UpcomingItem,
} from '../api';
import { DonutChart, type DonutSegment } from '../components/charts';
import { NetWorthChart } from '../components/Chart';
import { FirstSnapshotState } from '../components/FirstSnapshotState';
import { XirrHint } from '../components/InfoHint';
import { formatDonutShare } from '../donutChart';
import {
  IconAssets,
  IconCheck,
  IconCreditCard,
  IconLoans,
  IconTrendingUp,
  IconWallet,
} from '../components/icons';
import { UpcomingAttentionList } from '../components/UpcomingList';
import {
  EmptyState,
  ErrorBlock,
  Loading,
  Money,
  PageHead,
  StatCard,
} from '../components/ui';
import {
  currentMonthKolkata,
  formatCompact,
  formatInr,
  formatInrSummary,
  formatMonth,
  formatMonthShort,
  formatShortDate,
  todayKolkata,
} from '../format';
import {
  type AssetClass,
  assetClass,
  assetClassLabel,
  assetGroupForClass,
  assetGroupLabelForClass,
} from '../labels';
import {
  countUpcomingAttention,
  uniqueUpcomingItems,
  UPCOMING_DAYS,
} from '../upcoming';
import { useOwnerFilter } from '../ownerFilter';
import { snapshotChartState } from '../snapshotState';
import { useApi } from '../useApi';
import './DashboardElevation.css';

interface DashboardData {
  networth: NetWorth;
  activeLoans: Loan[];
  assets: Asset[];
  history: Snapshot[];
}

const CLASS_COLORS: Record<AssetClass, string> = {
  business: '#6b46c1',
  equity: '#2b6cb0',
  real_estate: '#0d9488',
  debt: '#2f855a',
  gold: '#c9a75c',
  jewellery: '#b83280',
  cash: '#c05621',
  other: '#64748b',
};

interface Comparison {
  hint?: string;
  hintTone: 'positive' | 'negative' | 'muted';
  title?: string;
}

function comparisonFor(
  current: number,
  previous: number | undefined,
  month: string | undefined,
  higherIsBetter = true,
): Comparison {
  if (previous === undefined || month === undefined) {
    return { hintTone: 'muted' };
  }
  const diff = current - previous;
  const monthLabel = formatMonthShort(month);
  if (diff === 0) {
    return { hint: `No change vs ${monthLabel}`, hintTone: 'muted' };
  }
  const pct = previous !== 0 ? (diff / previous) * 100 : null;
  const sign = diff > 0 ? '+' : '−';
  const magnitude =
    pct !== null ? `${sign}${Math.abs(pct).toFixed(1)}%` : `${sign}${formatCompact(Math.abs(diff))}`;
  return {
    hint: `${diff > 0 ? '↑' : '↓'} ${magnitude} vs ${monthLabel}`,
    hintTone: (diff > 0) === higherIsBetter ? 'positive' : 'negative',
    title: `${formatInr(Math.abs(diff))} ${diff > 0 ? 'higher' : 'lower'} than ${formatMonth(month)}`,
  };
}

function NeedsAttentionCard({
  activeFilter,
  fullWidth,
}: {
  activeFilter: string | null;
  fullWidth?: boolean;
}) {
  const { data: items, loading, error, reload } = useApi<UpcomingItem[]>(
    () => api.listUpcoming(UPCOMING_DAYS),
    [],
  );
  const uniqueItems = items ? uniqueUpcomingItems(items) : null;
  const counts = uniqueItems ? countUpcomingAttention(uniqueItems) : null;
  const visibleCount = counts ? counts.total : null;

  return (
    <section
      className={`card attention-card${fullWidth ? ' is-full' : ''}`}
      aria-labelledby="needs-attention-title"
    >
      <div className="card-head">
        <div>
          <h2 id="needs-attention-title">Needs attention</h2>
          <p className="card-sub">
            Due in the next {UPCOMING_DAYS} days and overdue ·{' '}
            {activeFilter
              ? `Whole household (${activeFilter} filter not applied)`
              : 'Whole household'}
            {visibleCount !== null && visibleCount > 0
              ? ` · ${visibleCount} ${visibleCount === 1 ? 'item' : 'items'}`
              : ''}
          </p>
        </div>
        <Link to="/notifications" className="card-link">
          View all
        </Link>
      </div>
      {loading && !items && (
        <p className="loading muted" role="status">
          Loading due items…
        </p>
      )}
      {error && <ErrorBlock message={error} onRetry={reload} />}
      {visibleCount === 0 && (
        <div className="attention-empty">
          <span className="attention-empty-icon" aria-hidden="true">
            <IconCheck size={18} />
          </span>
          <div>
            <p className="attention-empty-title">
              Nothing due in the next {UPCOMING_DAYS} days
            </p>
            <p className="attention-empty-sub">
              No unpaid EMIs, insurance premiums or loan maturities need action.
            </p>
          </div>
        </div>
      )}
      {uniqueItems && visibleCount !== null && visibleCount > 0 && (
        <UpcomingAttentionList items={uniqueItems} />
      )}
    </section>
  );
}

export default function DashboardPage() {
  const { owner, view, viewId } = useOwnerFilter();
  const ownerParam = owner ?? undefined;
  const viewParam = viewId ?? undefined;
  const viewKey = view ? `${view.id}:${view.members.join('|')}` : '';
  const { data, loading, error, reload } = useApi<DashboardData>(async () => {
    const [networth, activeLoans, assets, history] = await Promise.all([
      api.netWorth(ownerParam, viewParam),
      api.listLoans('active', ownerParam, undefined, viewParam),
      api.listAssets('active', ownerParam, undefined, viewParam),
      api.listHistory(ownerParam, viewParam),
    ]);
    return {
      networth,
      activeLoans,
      assets,
      history,
    };
  }, [ownerParam, viewParam, viewKey]);

  const subtitleParts = [
    'Overview of your wealth',
    `As of ${formatShortDate(todayKolkata())}`,
    owner ? `${owner}'s share` : view ? `${view.name} combined` : null,
  ].filter(Boolean);

  return (
    <div className="page dashboard-page">
      <PageHead
        title="Dashboard"
        sub={subtitleParts.join(' · ')}
        actions={
          <Link to="/history?tab=activity" className="btn-outline btn-sm">
            View activity
          </Link>
        }
      />

      {loading && !data && <Loading label="Loading your wealth…" />}
      {error && <ErrorBlock message={error} onRetry={reload} />}
      {data && (
        <DashboardContent
          data={data}
          viewingOwner={owner}
          viewingView={view}
          onReload={reload}
        />
      )}
    </div>
  );
}

function DashboardContent({
  data,
  viewingOwner,
  viewingView,
  onReload,
}: {
  data: DashboardData;
  viewingOwner: string | null;
  viewingView: CustomView | null;
  onReload: () => void;
}) {
  const navigate = useNavigate();
  const [legendHoverId, setLegendHoverId] = useState<string | null>(null);
  const [legendFocusId, setLegendFocusId] = useState<string | null>(null);
  const [recordingSnapshot, setRecordingSnapshot] = useState(false);
  const [snapshotNotice, setSnapshotNotice] = useState<string | null>(null);
  const [snapshotError, setSnapshotError] = useState<string | null>(null);
  const externalActiveId = legendHoverId ?? legendFocusId;
  const { networth: nw, activeLoans, assets, history } = data;
  const sortedHistory = [...history].sort((a, b) => a.month.localeCompare(b.month));
  const currentMonth = currentMonthKolkata();

  useEffect(() => {
    setSnapshotNotice(null);
    setSnapshotError(null);
  }, [viewingOwner, viewingView?.id]);

  async function handleRecordSnapshot() {
    if (recordingSnapshot) return;
    setRecordingSnapshot(true);
    setSnapshotNotice(null);
    setSnapshotError(null);
    try {
      await api.createSnapshot({ month: currentMonth });
      setSnapshotNotice(`Snapshot recorded for ${formatMonth(currentMonth)}.`);
      onReload();
    } catch (err) {
      setSnapshotError(errorMessage(err));
    } finally {
      setRecordingSnapshot(false);
    }
  }
  // Compare today's live figures with the latest snapshot from a completed month. The
  // month-end job saves the current month's snapshot; the previous month remains the baseline.
  const baseline =
    [...sortedHistory].reverse().find((snapshot) => snapshot.month < currentMonth) ?? null;

  const netWorthChange = comparisonFor(
    nw.net_worth_paise,
    baseline?.net_worth_paise,
    baseline?.month,
  );
  const assetsChange = comparisonFor(
    nw.assets_paise,
    baseline?.assets_paise,
    baseline?.month,
  );
  const liabilitiesChange = comparisonFor(
    nw.liabilities_paise,
    baseline?.liabilities_paise,
    baseline?.month,
    false,
  );
  const investedChange = comparisonFor(
    nw.invested_paise,
    baseline?.invested_paise,
    baseline?.month,
  );

  // High-level allocation: Business, Equity, Real Estate, Debt, Silver / Gold Coins,
  // Jewellery, Cash, Other. Each asset can override its class through details.asset_class.
  const classTotals = new Map<AssetClass, number>();
  for (const asset of assets) {
    const key = assetClass(asset);
    classTotals.set(key, (classTotals.get(key) ?? 0) + asset.current_value_paise);
  }
  const allocationTotal =
    nw.assets_paise > 0
      ? nw.assets_paise
      : [...classTotals.values()].reduce((sum, value) => sum + value, 0);
  const rawAllocationLines = [...classTotals.entries()]
    .filter(([, value]) => value > 0)
    .map(([key, value]) => ({ key, value }))
    .sort((a, b) => b.value - a.value);
  // Canonical share total for visible slices: legend labels and donut tooltip use the same text.
  const allocationShareTotal = rawAllocationLines.reduce((sum, line) => sum + line.value, 0);
  const allocationLines = rawAllocationLines.map((line) => {
    const share = allocationShareTotal > 0 ? (line.value / allocationShareTotal) * 100 : 0;
    const group = assetGroupForClass(line.key);
    return {
      ...line,
      share,
      shareLabel: formatDonutShare(share / 100),
      group,
      actionLabel: `View assets in ${assetGroupLabelForClass(line.key)}`,
      href: `/assets?category=${group}`,
    };
  });

  const segments: DonutSegment[] = allocationLines.map((line) => ({
    id: line.key,
    label: assetClassLabel(line.key),
    value: line.value,
    share: line.share,
    shareLabel: line.shareLabel,
    color: CLASS_COLORS[line.key],
    href: line.href,
    actionLabel: line.actionLabel,
  }));

  const chartHistory = sortedHistory.slice(-12);
  const trendState = snapshotChartState(chartHistory.length);
  const chartPoints = chartHistory.map((snapshot) => ({
    month: snapshot.month,
    label: formatMonthShort(snapshot.month),
    value: snapshot.net_worth_paise,
  }));
  const lastSnapshot = chartHistory[chartHistory.length - 1];
  const firstSnapshot = chartHistory[0];
  const chartAriaLabel =
    trendState === 'trend'
      ? `Line chart of net worth from ${formatMonth(firstSnapshot.month)} to ${formatMonth(
          lastSnapshot.month,
        )}, ending at ${formatInr(lastSnapshot.net_worth_paise)}`
      : '';

  const scopeNote = viewingOwner
    ? `${viewingOwner}'s share`
    : viewingView
      ? `${viewingView.name} combined`
      : 'Household';
  const viewLabel = viewingOwner ?? viewingView?.name ?? null;

  const hasLiabilities = nw.liabilities_paise > 0;

  return (
    <>
      <div className="dash-stats">
        <StatCard
          className="stat-card-networth"
          label="Net worth"
          value={formatInrSummary(nw.net_worth_paise)}
          hint={
            netWorthChange.hint ? (
              <span title={netWorthChange.title}>{netWorthChange.hint}</span>
            ) : (
              scopeNote
            )
          }
          hintTone={netWorthChange.hint ? netWorthChange.hintTone : 'muted'}
          icon={<IconWallet size={20} />}
          tone="blue"
        />
        <StatCard
          label="Total assets"
          value={formatInrSummary(nw.assets_paise)}
          hint={
            assetsChange.hint ? (
              <span title={assetsChange.title}>{assetsChange.hint}</span>
            ) : (
              `${nw.asset_count} active ${nw.asset_count === 1 ? 'asset' : 'assets'}`
            )
          }
          hintTone={assetsChange.hint ? assetsChange.hintTone : 'muted'}
          icon={<IconAssets size={20} />}
          tone="blue"
        />
        <StatCard
          className="stat-card-liabilities"
          label="Total liabilities"
          value={
            <span className={hasLiabilities ? 'loss' : undefined}>
              <Money value={formatInrSummary(nw.liabilities_paise)} />
            </span>
          }
          hint={
            liabilitiesChange.hint ? (
              <span title={liabilitiesChange.title}>{liabilitiesChange.hint}</span>
            ) : activeLoans.length > 0 ? (
              `${activeLoans.length} active ${activeLoans.length === 1 ? 'loan' : 'loans'}`
            ) : (
              'No active loans'
            )
          }
          hintTone={liabilitiesChange.hint ? liabilitiesChange.hintTone : 'muted'}
          icon={<IconCreditCard size={20} />}
          tone="red"
        />
        <StatCard
          label="Total invested"
          value={formatInrSummary(nw.invested_paise)}
          hint={
            investedChange.hint ? (
              <span title={investedChange.title}>{investedChange.hint}</span>
            ) : (
              'Total cost basis'
            )
          }
          hintTone={investedChange.hint ? investedChange.hintTone : 'muted'}
          icon={<IconTrendingUp size={20} />}
          tone="blue"
        />
        <StatCard
          className="stat-card-xirr"
          label="Annualised return (XIRR)"
          labelAction={<XirrHint align="end" />}
          value={
            <span
              className={
                nw.portfolio_xirr_pct === null
                  ? 'muted'
                  : nw.portfolio_xirr_pct.startsWith('-')
                    ? 'loss'
                    : 'gain'
              }
            >
              {nw.portfolio_xirr_pct ?? '\u2014'}
            </span>
          }
          hint={
            nw.xirr_asset_count > 0
              ? `Weighted across ${nw.xirr_asset_count} of ${nw.asset_count} assets`
              : 'Add purchase dates or contribution history'
          }
          hintTone="muted"
          icon={<IconTrendingUp size={20} />}
          tone={
            nw.portfolio_xirr_pct === null
              ? 'neutral'
              : nw.portfolio_xirr_pct.startsWith('-')
                ? 'red'
                : 'green'
          }
        />
      </div>

      <div className="dash-compare-note">
        <p className="dash-compare-text">
          {baseline ? (
            viewLabel ? (
              <>
                Compared with the {formatMonth(baseline.month)} month-end snapshot for {viewLabel}.
                Snapshots save automatically on the last day of each month (23:55 IST).{' '}
                <Link to="/history" className="lnk">
                  View history
                </Link>
              </>
            ) : (
              <>
                Compared with the {formatMonth(baseline.month)} month-end snapshot. Snapshots save
                automatically on the last day of each month (23:55 IST).{' '}
                <Link to="/history" className="lnk">
                  View history
                </Link>
              </>
            )
          ) : viewLabel ? (
            <>
              No previous month snapshot for {viewLabel} yet. Snapshots save automatically at
              month-end (23:55 IST).{' '}
              <button
                type="button"
                className="btn-link dash-compare-action"
                onClick={handleRecordSnapshot}
                disabled={recordingSnapshot}
              >
                {recordingSnapshot ? 'Recording…' : 'Record snapshot'}
              </button>{' '}
              or open{' '}
              <Link to="/history" className="lnk">
                History
              </Link>
              .
            </>
          ) : (
            <>
              No previous month snapshot yet. Snapshots save automatically on the last day of each
              month (23:55 IST).{' '}
              <button
                type="button"
                className="btn-link dash-compare-action"
                onClick={handleRecordSnapshot}
                disabled={recordingSnapshot}
              >
                {recordingSnapshot ? 'Recording…' : 'Record snapshot'}
              </button>{' '}
              or open{' '}
              <Link to="/history" className="lnk">
                History
              </Link>
              .
            </>
          )}
        </p>
        {snapshotNotice && (
          <p className="dash-compare-status is-success" role="status">
            {snapshotNotice}
          </p>
        )}
        {snapshotError && (
          <p className="dash-compare-status is-error" role="alert">
            Could not record snapshot: {snapshotError}{' '}
            <button
              type="button"
              className="btn-link dash-compare-action"
              onClick={handleRecordSnapshot}
              disabled={recordingSnapshot}
            >
              Retry
            </button>
          </p>
        )}
      </div>

      <div className="dash-grid">
        <section className="card allocation-card" aria-label="Asset allocation">
          <div className="card-head">
            <div>
              <h2>Asset allocation</h2>
              <p className="card-sub">{scopeNote} · by current value</p>
            </div>
            <Link to="/assets" className="card-link">
              View assets
            </Link>
          </div>
          {allocationLines.length === 0 ? (
            <EmptyState title="No active assets yet">
              Add what the household owns, such as a home, gold or mutual funds, to see the
              allocation.
            </EmptyState>
          ) : (
            <div className="allocation-body">
              <DonutChart
                segments={segments}
                centerValue={formatCompact(allocationTotal)}
                centerLabel="Assets"
                ariaLabel={`Asset allocation across ${allocationLines.length} asset ${
                  allocationLines.length === 1 ? 'class' : 'classes'
                }, total ${formatInr(allocationTotal)}`}
                onSegmentAction={(segment) => {
                  if (segment.href) navigate(segment.href);
                }}
                externalActiveId={externalActiveId}
              />
              <div className="allocation-legend">
                {allocationLines.map((line) => (
                  <Link
                    key={line.key}
                    to={line.href}
                    className="legend-row"
                    title={`${assetClassLabel(line.key)}: ${formatInr(line.value)} (${line.shareLabel})`}
                    onMouseEnter={() => setLegendHoverId(line.key)}
                    onMouseLeave={() =>
                      setLegendHoverId((current) => (current === line.key ? null : current))
                    }
                    onFocus={() => setLegendFocusId(line.key)}
                    onBlur={() =>
                      setLegendFocusId((current) => (current === line.key ? null : current))
                    }
                  >
                    <span
                      className="legend-dot"
                      style={{ background: CLASS_COLORS[line.key] }}
                    />
                    <span className="legend-label">{assetClassLabel(line.key)}</span>
                    <span className="legend-share fig">{line.shareLabel}</span>
                    <span className="legend-value fig">
                      <Money value={formatInrSummary(line.value)} />
                    </span>
                    <span className="sr-only">{line.actionLabel}</span>
                  </Link>
                ))}
              </div>
            </div>
          )}
        </section>

        <section className="card loan-summary-card" aria-label="Loan summary">
          <div className="card-head">
            <div>
              <h2>Loan summary</h2>
              <p className="card-sub">
                {activeLoans.length === 0
                  ? 'No active loans'
                  : `${activeLoans.length} active ${activeLoans.length === 1 ? 'loan' : 'loans'}`}
              </p>
            </div>
          </div>
          <div className="loan-summary-list">
            <Link to="/loans" className="loan-summary-row">
              <span className="summary-icon summary-icon-red">
                <IconCreditCard size={18} />
              </span>
              <span className="summary-label">Outstanding</span>
              <span className={`summary-value fig${hasLiabilities ? ' loss' : ''}`}>
                <Money value={formatInrSummary(nw.liabilities_paise)} />
              </span>
            </Link>
            <Link to="/loans" className="loan-summary-row">
              <span className="summary-icon summary-icon-blue">
                <IconLoans size={18} />
              </span>
              <span className="summary-label">Monthly EMI</span>
              <span className="summary-value fig">
                <Money value={formatInrSummary(nw.monthly_emi_paise)} />
              </span>
            </Link>
            <Link to="/loans" className="loan-summary-row">
              <span className="summary-icon summary-icon-blue">
                <IconAssets size={18} />
              </span>
              <span className="summary-label">Active loans</span>
              <span className="summary-value fig">{activeLoans.length}</span>
            </Link>
          </div>
          <div className="loan-summary-foot">
            {nw.emi_ratio_pct !== null ? (
              <span>EMI is {nw.emi_ratio_pct} of take-home pay</span>
            ) : (
              <span>Add take-home income in Settings to see your EMI ratio.</span>
            )}
            <Link to="/loans" className="card-link">
              View loans
            </Link>
          </div>
        </section>
      </div>

      <div className="dash-grid dash-grid-lower">
        {trendState !== 'empty' && (
          <section className="card trend-card" aria-label="Net worth over time">
            <div className="card-head">
              <div>
                <h2>Net worth trend</h2>
                <p className="card-sub">
                  {trendState === 'single'
                    ? 'First snapshot recorded'
                    : `Last ${chartHistory.length} monthly snapshots`}
                </p>
              </div>
              {trendState === 'trend' && (
                <Link to="/history" className="card-link">
                  View history
                </Link>
              )}
            </div>
            {trendState === 'single' ? (
              <FirstSnapshotState
                snapshot={lastSnapshot}
                action={
                  <Link to="/history" className="btn-outline btn-sm">
                    Open History
                  </Link>
                }
              />
            ) : (
              <div className="chart-wrap">
                <NetWorthChart points={chartPoints} ariaLabel={chartAriaLabel} />
              </div>
            )}
          </section>
        )}

        <NeedsAttentionCard
          activeFilter={viewingOwner ?? viewingView?.name ?? null}
          fullWidth={trendState === 'empty'}
        />
      </div>
    </>
  );
}
