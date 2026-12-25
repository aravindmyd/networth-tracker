import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  api,
  type Activity,
  type CustomView,
  type Loan,
  type NetWorth,
  type Snapshot,
} from '../api';
import { DonutChart, type DonutSegment } from '../components/charts';
import { NetWorthChart } from '../components/Chart';
import {
  IconAssets,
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
  formatCompact,
  formatInr,
  formatMonth,
  formatMonthShort,
  formatShortDate,
  todayKolkata,
} from '../format';
import { assetGroup, categoryLabel } from '../labels';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';

interface DashboardData {
  networth: NetWorth;
  activeLoans: Loan[];
  activity: Activity[];
  history: Snapshot[];
}

const DONUT_COLORS = [
  '#387ED1',
  '#6BA6E8',
  '#9BC2F0',
  '#BFD9F6',
  '#D8E8FB',
  '#7FB2EC',
  '#ABCDF2',
];

function changeSummary(history: Snapshot[]): {
  hint: ReactNode;
  hintTone: 'positive' | 'negative' | 'muted';
  title?: string;
} {
  if (history.length < 2) return { hint: 'No prior month to compare', hintTone: 'muted' };
  const latest = history[history.length - 1];
  const previous = history[history.length - 2];
  const diff = latest.net_worth_paise - previous.net_worth_paise;
  if (diff === 0) {
    return { hint: `No change since ${formatMonth(previous.month)}`, hintTone: 'muted' };
  }
  const pct =
    previous.net_worth_paise !== 0 ? (diff / previous.net_worth_paise) * 100 : null;
  const arrow = diff > 0 ? '↑' : '↓';
  const pctText = pct !== null ? ` ${Math.abs(pct).toFixed(1)}%` : '';
  return {
    hint: `${arrow} ${diff > 0 ? '+' : '−'}${pct !== null ? pctText.trim() : formatCompact(Math.abs(diff))}`,
    hintTone: diff > 0 ? 'positive' : 'negative',
    title: `${diff > 0 ? 'Up' : 'Down'} ${formatInr(Math.abs(diff))} since ${formatMonth(previous.month)}`,
  };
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
    const [networth, activeLoans, activity, history] = await Promise.all([
      api.netWorth(ownerParam, viewParam),
      api.listLoans('active', ownerParam, undefined, viewParam),
      api.listActivity(7),
      api.listHistory(),
    ]);
    return {
      networth,
      activeLoans,
      activity,
      // Snapshots are household-level; hide the trend when a member/view filter is active.
      history: ownerParam || viewParam ? [] : history,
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
  const { networth: nw, activeLoans, activity, history } = data;
  const sortedHistory = [...history].sort((a, b) => a.month.localeCompare(b.month));
  const change = changeSummary(sortedHistory);

  const sortedLines = [...nw.asset_lines].sort((a, b) => b.value_paise - a.value_paise);
  const topLines = sortedLines.slice(0, 6);
  const restLines = sortedLines.slice(6);
  const allocationLines = [...topLines];
  if (restLines.length > 0) {
    const restValue = restLines.reduce((sum, line) => sum + line.value_paise, 0);
    const restShare =
      nw.assets_paise > 0 ? (restValue / nw.assets_paise) * 100 : 0;
    allocationLines.push({
      category: 'other_assets',
      value_paise: restValue,
      invested_paise: 0,
      share_pct: `${restShare.toFixed(1)}%`,
    });
  }

  const segments: DonutSegment[] = allocationLines.map((line, index) => ({
    label: categoryLabel(line.category),
    value: line.value_paise,
    share: Number.parseFloat(line.share_pct) || 0,
    color: DONUT_COLORS[index % DONUT_COLORS.length],
  }));

  const chartHistory = sortedHistory.slice(-12);
  const chartPoints = chartHistory.map((snapshot) => ({
    label: formatMonthShort(snapshot.month),
    value: snapshot.net_worth_paise,
  }));
  const firstSnapshot = chartHistory[0];
  const lastSnapshot = chartHistory[chartHistory.length - 1];
  const chartAriaLabel =
    chartHistory.length === 0
      ? ''
      : chartHistory.length === 1
        ? `Net worth of ${formatInr(lastSnapshot.net_worth_paise)} recorded for ${formatMonth(lastSnapshot.month)}`
        : `Line chart of net worth from ${formatMonth(firstSnapshot.month)} to ${formatMonth(
            lastSnapshot.month,
          )}, ending at ${formatInr(lastSnapshot.net_worth_paise)}`;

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
          label="Net Worth"
          value={formatInr(nw.net_worth_paise)}
          hint={<span title={change.title}>{change.hint}</span>}
          hintTone={change.hintTone}
          icon={<IconWallet size={20} />}
          tone="blue"
        />
        <StatCard
          label="Total Assets"
          value={formatInr(nw.assets_paise)}
          icon={<IconAssets size={20} />}
          tone="blue"
        />
        <StatCard
          label="Total Liabilities"
          value={formatInr(nw.liabilities_paise)}
          icon={<IconCreditCard size={20} />}
          tone={nw.liabilities_paise > 0 ? 'red' : 'neutral'}
        />
        <StatCard
          label="Total Invested"
          value={formatInr(nw.invested_paise)}
          icon={<IconTrendingUp size={20} />}
          tone="blue"
        />
        <StatCard
          className="stat-card-emi"
          label="Monthly EMI"
          value={formatInr(nw.monthly_emi_paise)}
          icon={<IconLoans size={20} />}
          tone="blue"
        />
      </div>

      <div className="dash-grid">
        <section className="card allocation-card" aria-label="Asset allocation">
          <div className="card-head">
            <div>
              <h2>Asset Allocation</h2>
              <p className="card-sub">{scopeNote} · by current value</p>
            </div>
            <Link to="/assets" className="card-link">
              View assets
            </Link>
          </div>
          {nw.asset_lines.length === 0 ? (
            <EmptyState title="No active assets yet">
              Add what the household owns, such as a home, gold or mutual funds, to see the
              allocation.
            </EmptyState>
          ) : (
            <div className="allocation-body">
              <DonutChart
                segments={segments}
                centerValue={formatCompact(nw.assets_paise)}
                centerLabel="Assets"
                ariaLabel={`Asset allocation across ${allocationLines.length} categories, total ${formatInr(nw.assets_paise)}`}
              />
              <div className="allocation-legend">
                {allocationLines.map((line, index) => (
                  <Link
                    key={line.category}
                    to={`/assets?category=${
                      line.category === 'other_assets' ? 'other' : assetGroup(line.category)
                    }`}
                    className="legend-row"
                    title={`${categoryLabel(line.category)}: ${formatInr(line.value_paise)}`}
                  >
                    <span
                      className="legend-dot"
                      style={{ background: DONUT_COLORS[index % DONUT_COLORS.length] }}
                    />
                    <span className="legend-label">{categoryLabel(line.category)}</span>
                    <span className="legend-share fig">{line.share_pct}</span>
                    <span className="legend-value fig">{formatInr(line.value_paise)}</span>
                  </Link>
                ))}
              </div>
            </div>
          )}
        </section>

        <section className="card loan-summary-card" aria-label="Loan summary">
          <div className="card-head">
            <div>
              <h2>Loan Summary</h2>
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

      <div className="dash-grid dash-grid-lower">
        {chartHistory.length > 0 && (
          <section className="card trend-card" aria-label="Net worth over time">
            <div className="card-head">
              <div>
                <h2>Net Worth Trend</h2>
                <p className="card-sub">
                  {chartHistory.length === 1
                    ? 'One snapshot so far'
                    : `Last ${chartHistory.length} monthly snapshots`}
                </p>
              </div>
              <Link to="/history" className="card-link">
                View history
              </Link>
            </div>
            <div className="chart-wrap">
              <NetWorthChart points={chartPoints} ariaLabel={chartAriaLabel} />
            </div>
          </section>
        )}

        <section className="card activity-card" aria-label="Recent activity">
          <div className="card-head">
            <div>
              <h2>Recent Activity</h2>
              <p className="card-sub">Latest changes across your household</p>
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
