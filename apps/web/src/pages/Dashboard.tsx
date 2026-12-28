import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  api,
  type Asset,
  type CustomView,
  type Loan,
  type NetWorth,
  type Snapshot,
  type UpcomingItem,
} from '../api';
import { DonutChart, type DonutSegment } from '../components/charts';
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

interface DashboardData {
  networth: NetWorth;
  activeLoans: Loan[];
  assets: Asset[];
  history: Snapshot[];
}

const CLASS_COLORS: Record<AssetClass, string> = {
  business: '#2F6FBD',
  equity: '#5B9BE3',
  real_estate: '#8AB9ED',
  debt: '#A8CEF4',
  gold: '#C9A75C',
  jewellery: '#B56576',
  cash: '#D6E5F7',
  other: '#B7C3D3',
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

function NeedsAttentionCard({ activeFilter }: { activeFilter: string | null }) {
  const { data: items, loading, error, reload } = useApi<UpcomingItem[]>(
    () => api.listUpcoming(UPCOMING_DAYS),
    [],
  );
  const uniqueItems = items ? uniqueUpcomingItems(items) : null;
  const counts = uniqueItems ? countUpcomingAttention(uniqueItems) : null;
  const visibleCount = counts ? counts.total : null;

  return (
    <section className="card attention-card" aria-labelledby="needs-attention-title">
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

function NetWorthSparkline({ history, label }: { history: Snapshot[]; label: string }) {
  if (history.length < 2) return null;
  const width = 240;
  const height = 64;
  const pad = 4;
  const values = history.map((snapshot) => snapshot.net_worth_paise);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min;
  const coords = values.map((value, index) => {
    const x = pad + (index * (width - 2 * pad)) / (values.length - 1);
    const y = range === 0 ? height / 2 : pad + ((max - value) / range) * (height - 2 * pad);
    return [x, y] as const;
  });
  const line = coords.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
  const area = `M ${pad},${height - pad} L ${coords
    .map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`)
    .join(' L ')} L ${width - pad},${height - pad} Z`;

  return (
    <div className="hero-spark">
      <svg
        className="hero-sparkline"
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="none"
        role="img"
        aria-label={label}
      >
        <path d={area} className="hero-spark-area" />
        <polyline
          points={line}
          className="hero-spark-line"
          vectorEffect="non-scaling-stroke"
        />
      </svg>
    </div>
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
      api.listHistory(),
    ]);
    return {
      networth,
      activeLoans,
      assets,
      // Snapshots are household-level; comparisons/trends use them only in household view.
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
      {data && <DashboardContent data={data} viewingOwner={owner} viewingView={view} />}
    </div>
  );
}

function DashboardContent({
  data,
  viewingOwner,
  viewingView,
}: {
  data: DashboardData;
  viewingOwner: string | null;
  viewingView: CustomView | null;
}) {
  const navigate = useNavigate();
  const [legendHoverId, setLegendHoverId] = useState<string | null>(null);
  const [legendFocusId, setLegendFocusId] = useState<string | null>(null);
  const externalActiveId = legendHoverId ?? legendFocusId;
  const { networth: nw, activeLoans, assets, history } = data;
  const sortedHistory = [...history].sort((a, b) => a.month.localeCompare(b.month));
  const filteredView = Boolean(viewingOwner || viewingView);
  const currentMonth = currentMonthKolkata();
  // Compare today's live figures with the latest snapshot from a completed month. The
  // month-end job saves the current month's snapshot; the previous month remains the baseline.
  const baseline = filteredView
    ? null
    : ([...sortedHistory].reverse().find((snapshot) => snapshot.month < currentMonth) ?? null);

  const netWorthChange = comparisonFor(
    nw.net_worth_paise,
    baseline?.net_worth_paise,
    baseline?.month,
  );
  const netWorthDiff =
    baseline !== null ? nw.net_worth_paise - baseline.net_worth_paise : null;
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

  const chartHistory = filteredView ? [] : sortedHistory.slice(-12);
  const trendState = snapshotChartState(chartHistory.length);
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

  return (
    <div className="dash-grid">
      <section className="card hero-card" aria-labelledby="net-worth-hero-title">
        <div className="hero-top">
          <div className="hero-heading">
            <span className="hero-icon" aria-hidden="true">
              <IconWallet size={20} />
            </span>
            <div>
              <h2 id="net-worth-hero-title" className="hero-label">
                Net worth
              </h2>
              <p className="hero-scope">{scopeNote}</p>
            </div>
          </div>
          <Link to="/history" className="card-link">
            View history
          </Link>
        </div>
        <div className="hero-figure fig">
          <Money value={formatInrSummary(nw.net_worth_paise)} />
        </div>
        {baseline && netWorthChange.hint && (
          <div
            className={`hero-delta is-${netWorthChange.hintTone}`}
            title={netWorthChange.title}
          >
            <span className="hero-delta-main">{netWorthChange.hint}</span>
            {netWorthDiff !== null && netWorthDiff !== 0 && (
              <span className="hero-delta-amount fig">
                {netWorthDiff > 0 ? '+' : '−'}
                {formatInrSummary(Math.abs(netWorthDiff))}
              </span>
            )}
          </div>
        )}
        <p className="hero-note">
          {filteredView ? (
            <>Month-end comparisons are household-level. Switch to Household to compare.</>
          ) : baseline ? (
            <>Compared with the {formatMonth(baseline.month)} month-end snapshot.</>
          ) : (
            <>
              No previous month snapshot yet. Snapshots save automatically on the last day
              of each month (23:55 IST), or record one in{' '}
              <Link to="/history" className="lnk">
                History
              </Link>
              .
            </>
          )}
        </p>
        {trendState === 'trend' ? (
          <NetWorthSparkline history={chartHistory} label={chartAriaLabel} />
        ) : trendState === 'single' ? (
          <p className="hero-snapshot-note">
            First snapshot recorded in {formatMonth(lastSnapshot.month)}.
          </p>
        ) : null}
      </section>

      <NeedsAttentionCard activeFilter={viewingOwner ?? viewingView?.name ?? null} />

      <StatCard
        label="Total assets"
        value={formatInrSummary(nw.assets_paise)}
        hint={
          assetsChange.hint ? (
            <span title={assetsChange.title}>{assetsChange.hint}</span>
          ) : undefined
        }
        hintTone={assetsChange.hintTone}
        icon={<IconAssets size={20} />}
        tone="blue"
      />
      <StatCard
        label="Total liabilities"
        value={formatInrSummary(nw.liabilities_paise)}
        hint={
          liabilitiesChange.hint ? (
            <span title={liabilitiesChange.title}>{liabilitiesChange.hint}</span>
          ) : undefined
        }
        hintTone={liabilitiesChange.hintTone}
        icon={<IconCreditCard size={20} />}
        tone="neutral"
      />
      <StatCard
        label="Total invested"
        value={formatInrSummary(nw.invested_paise)}
        hint={
          investedChange.hint ? (
            <span title={investedChange.title}>{investedChange.hint}</span>
          ) : undefined
        }
        hintTone={investedChange.hintTone}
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
            <span className="summary-icon summary-icon-blue">
              <IconCreditCard size={18} />
            </span>
            <span className="summary-label">Outstanding</span>
            <span className="summary-value fig">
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
            <span className="summary-icon summary-icon-green">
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
  );
}
