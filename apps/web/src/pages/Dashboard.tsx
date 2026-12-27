import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  api,
  type Activity,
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
import { formatDonutShare } from '../donutChart';
import {
  IconAssets,
  IconCalendar,
  IconCreditCard,
  IconHistory,
  IconInsurance,
  IconLoans,
  IconTrendingUp,
  IconWallet,
} from '../components/icons';
import {
  EmptyState,
  ErrorBlock,
  Loading,
  PageHead,
  StatCard,
} from '../components/ui';
import {
  currentMonthKolkata,
  formatCompact,
  formatInr,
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
import { useOwnerFilter } from '../ownerFilter';
import { snapshotChartState } from '../snapshotState';
import { useApi } from '../useApi';

interface DashboardData {
  networth: NetWorth;
  activeLoans: Loan[];
  assets: Asset[];
  activity: Activity[];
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

const UPCOMING_DAYS = 30;

const UPCOMING_GROUPS = ['Overdue', 'Next 7 days', 'Next 30 days'] as const;
type UpcomingGroup = (typeof UPCOMING_GROUPS)[number];

const UPCOMING_KIND_LABELS: Record<UpcomingItem['kind'], string> = {
  emi: 'EMI',
  insurance_premium: 'Insurance premium',
  loan_maturity: 'Loan maturity',
  gold_loan_maturity: 'Gold loan closing',
};

function upcomingGroup(item: UpcomingItem): UpcomingGroup | null {
  if (item.overdue) return 'Overdue';
  if (item.days_until <= 7) return 'Next 7 days';
  if (item.days_until <= 30) return 'Next 30 days';
  return null;
}

function upcomingDueLabel(item: UpcomingItem): string {
  if (item.days_until < 0) {
    const days = Math.abs(item.days_until);
    return `Overdue by ${days} ${days === 1 ? 'day' : 'days'}`;
  }
  if (item.days_until === 0) return 'Due today';
  if (item.days_until === 1) return 'Due tomorrow';
  return `Due in ${item.days_until} days`;
}

function upcomingIcon(kind: UpcomingItem['kind']) {
  if (kind === 'insurance_premium') return <IconInsurance size={16} />;
  if (kind === 'emi') return <IconCreditCard size={16} />;
  return <IconCalendar size={16} />;
}

function upcomingHref(item: UpcomingItem): string | null {
  if (item.loan_id !== null) return `/loans/${item.loan_id}`;
  if (item.policy_id !== null) return '/insurance';
  return null;
}

function ComingUpCard({
  viewingOwner,
  viewingView,
}: {
  viewingOwner: string | null;
  viewingView: CustomView | null;
}) {
  const { data: items, loading, error, reload } = useApi<UpcomingItem[]>(
    () => api.listUpcoming(UPCOMING_DAYS),
    [],
  );
  const activeFilter = viewingOwner ?? viewingView?.name ?? null;
  const visibleItems = items ? items.filter((item) => upcomingGroup(item) !== null) : null;
  const groups = visibleItems
    ? UPCOMING_GROUPS.map((label) => ({
        label,
        items: visibleItems.filter((item) => upcomingGroup(item) === label),
      })).filter((group) => group.items.length > 0)
    : [];

  return (
    <section className="card coming-up-card" aria-labelledby="coming-up-title">
      <div className="card-head">
        <div>
          <h2 id="coming-up-title">Coming up</h2>
          <p className="card-sub">
            Due in the next {UPCOMING_DAYS} days and overdue ·{' '}
            {activeFilter
              ? `Whole household (${activeFilter} filter not applied)`
              : 'Whole household'}
            {visibleItems && visibleItems.length > 0
              ? ` · ${visibleItems.length} ${visibleItems.length === 1 ? 'item' : 'items'}`
              : ''}
          </p>
        </div>
      </div>
      {loading && !items && (
        <p className="loading muted" role="status">
          Loading coming up…
        </p>
      )}
      {error && <ErrorBlock message={error} onRetry={reload} />}
      {visibleItems && visibleItems.length === 0 && (
        <EmptyState title="Nothing due soon">
          No unpaid EMIs, insurance premiums or loan maturities are due in the next{' '}
          {UPCOMING_DAYS} days or overdue.
        </EmptyState>
      )}
      {visibleItems && visibleItems.length > 0 && (
        <div className="upcoming-groups">
          {groups.map((group) => (
            <div className="upcoming-group" key={group.label}>
              <h3 className="upcoming-group-title">{group.label}</h3>
              <ul className="upcoming-list">
                {group.items.map((item, index) => {
                  const href = upcomingHref(item);
                  const content = (
                    <>
                      <span
                        className={`upcoming-icon${item.overdue ? ' upcoming-icon-overdue' : ''}`}
                        aria-hidden="true"
                      >
                        {upcomingIcon(item.kind)}
                      </span>
                      <span className="upcoming-main">
                        <span className="upcoming-title">{item.title}</span>
                        <span className="upcoming-meta">
                          <span>{UPCOMING_KIND_LABELS[item.kind]}</span>
                          {' · '}
                          <span>{formatShortDate(item.due_date)}</span>
                          {' · '}
                          <span className={item.overdue ? 'upcoming-overdue-text' : undefined}>
                            {upcomingDueLabel(item)}
                          </span>
                        </span>
                      </span>
                      {item.amount_paise !== null && (
                        <span className="upcoming-amount fig">
                          {formatInr(item.amount_paise)}
                        </span>
                      )}
                    </>
                  );
                  return (
                    <li
                      key={`${item.kind}-${item.source_id}-${item.due_date}-${index}`}
                      className="upcoming-item"
                    >
                      {href ? (
                        <Link to={href} className="upcoming-row">
                          {content}
                        </Link>
                      ) : (
                        <div className="upcoming-row">{content}</div>
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function activityIcon(action: string) {
  if (action.startsWith('loan')) return <IconLoans size={16} />;
  if (action.startsWith('insurance') || action.startsWith('policy')) {
    return <IconInsurance size={16} />;
  }
  if (action.startsWith('asset') || action.startsWith('business') || action.startsWith('investment')) {
    return <IconAssets size={16} />;
  }
  return <IconHistory size={16} />;
}

export default function DashboardPage() {
  const { owner, view, viewId } = useOwnerFilter();
  const ownerParam = owner ?? undefined;
  const viewParam = viewId ?? undefined;
  const viewKey = view ? `${view.id}:${view.members.join('|')}` : '';
  const { data, loading, error, reload } = useApi<DashboardData>(async () => {
    const [networth, activeLoans, assets, activity, history] = await Promise.all([
      api.netWorth(ownerParam, viewParam),
      api.listLoans('active', ownerParam, undefined, viewParam),
      api.listAssets('active', ownerParam, undefined, viewParam),
      api.listActivity(7),
      api.listHistory(),
    ]);
    return {
      networth,
      activeLoans,
      assets,
      activity,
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
      <PageHead title="Dashboard" sub={subtitleParts.join(' · ')} />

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
  const { networth: nw, activeLoans, assets, activity, history } = data;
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
  const chartPoints = chartHistory.map((snapshot) => ({
    label: formatMonthShort(snapshot.month),
    fullLabel: formatMonth(snapshot.month),
    value: snapshot.net_worth_paise,
  }));
  const firstSnapshot = chartHistory[0];
  const lastSnapshot = chartHistory[chartHistory.length - 1];
  const trendState = snapshotChartState(chartHistory.length);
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
    <>
      <div className="dash-stats">
        <StatCard
          className="stat-card-networth"
          label="Net worth"
          value={formatInr(nw.net_worth_paise)}
          hint={
            netWorthChange.hint ? (
              <span title={netWorthChange.title}>{netWorthChange.hint}</span>
            ) : undefined
          }
          hintTone={netWorthChange.hintTone}
          icon={<IconWallet size={20} />}
          tone="blue"
        />
        <StatCard
          label="Total assets"
          value={formatInr(nw.assets_paise)}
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
          value={formatInr(nw.liabilities_paise)}
          hint={
            liabilitiesChange.hint ? (
              <span title={liabilitiesChange.title}>{liabilitiesChange.hint}</span>
            ) : undefined
          }
          hintTone={liabilitiesChange.hintTone}
          icon={<IconCreditCard size={20} />}
          tone={nw.liabilities_paise > 0 ? 'red' : 'neutral'}
        />
        <StatCard
          label="Total invested"
          value={formatInr(nw.invested_paise)}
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
          label="Portfolio XIRR"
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
              {nw.portfolio_xirr_pct ?? '—'}
            </span>
          }
          hint={
            <span title="Money-weighted XIRR from combined dated cash flows — not a simple average of each asset’s XIRR — across assets with purchase/opening dates or contribution history.">
              {nw.xirr_asset_count > 0
                ? `Weighted across ${nw.xirr_asset_count} of ${nw.asset_count} assets`
                : 'Add purchase dates or contribution history'}
            </span>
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

      <p className="dash-compare-note">
        {filteredView ? (
          <>Month-end comparisons are household-level. Switch to Household to compare.</>
        ) : baseline ? (
          <>
            Compared with the {formatMonth(baseline.month)} month-end snapshot. Snapshots save
            automatically on the last day of each month (23:55 IST).{' '}
            <Link to="/history" className="lnk">
              View history
            </Link>
          </>
        ) : (
          <>
            No previous month snapshot yet. Snapshots save automatically on the last day of each
            month (23:55 IST), or record one in{' '}
            <Link to="/history" className="lnk">
              History
            </Link>
            .
          </>
        )}
      </p>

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
                    <span className="legend-value fig">{formatInr(line.value)}</span>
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
              <span className="summary-value fig debit">{formatInr(nw.liabilities_paise)}</span>
            </Link>
            <Link to="/loans" className="loan-summary-row">
              <span className="summary-icon summary-icon-blue">
                <IconLoans size={18} />
              </span>
              <span className="summary-label">Monthly EMI</span>
              <span className="summary-value fig">{formatInr(nw.monthly_emi_paise)}</span>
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
              <span>
                EMI is {nw.emi_ratio_pct} of take-home pay
              </span>
            ) : (
              <span>Add take-home income in Settings to see your EMI ratio.</span>
            )}
            <Link to="/loans" className="card-link">
              View loans
            </Link>
          </div>
        </section>
      </div>

      <ComingUpCard viewingOwner={viewingOwner} viewingView={viewingView} />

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

        <section className="card activity-card" aria-label="Recent activity">
          <div className="card-head">
            <div>
              <h2>Recent activity</h2>
              <p className="card-sub">
                {filteredView
                  ? `Latest changes across your household (${viewingOwner ?? viewingView?.name} filter not applied)`
                  : 'Latest changes across your household'}
              </p>
            </div>
            <Link to="/history" className="card-link">
              View all
            </Link>
          </div>
          {activity.length === 0 ? (
            <EmptyState title="No activity yet">
              Changes to assets, loans and insurance will appear here.
            </EmptyState>
          ) : (
            <div className="activity-feed">
              {activity.map((item) => (
                <div className="activity-item" key={item.id}>
                  <span className="activity-icon" aria-hidden="true">
                    {activityIcon(item.action)}
                  </span>
                  <div className="activity-body">
                    <div className="activity-summary">{item.summary}</div>
                    <div className="activity-meta">
                      {formatShortDate(item.occurred_at)}
                      {item.source === 'agent' ? ` · ${item.actor || 'Agent'}` : ''}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </>
  );
}
