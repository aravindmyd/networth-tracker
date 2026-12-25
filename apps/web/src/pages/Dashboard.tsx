import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  api,
  type Activity,
  type Asset,
  type CustomView,
  type Loan,
  type NetWorth,
  type Snapshot,
} from '../api';
import { ActivityFeed } from '../components/ActivityFeed';
import { NetWorthChart } from '../components/Chart';
import { EmptyState, ErrorBlock, Loading, Meter, PageHead } from '../components/ui';
import {
  formatCompact,
  formatInr,
  formatMonth,
  formatMonthShort,
  formatPercent,
} from '../format';
import { LOAN_TYPES, categoryLabel } from '../labels';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';

interface DashboardData {
  networth: NetWorth;
  activeLoans: Loan[];
  closedLoans: Loan[];
  soldAssets: Asset[];
  businesses: Asset[];
  activity: Activity[];
  history: Snapshot[];
}

export default function DashboardPage() {
  const { owner, view, viewId } = useOwnerFilter();
  const ownerParam = owner ?? undefined;
  const viewParam = viewId ?? undefined;
  const viewKey = view ? `${view.id}:${view.members.join('|')}` : '';
  const { data, loading, error, reload } = useApi<DashboardData>(async () => {
    const [networth, activeLoans, closedLoans, soldAssets, activeAssets, activity, history] =
      await Promise.all([
        api.netWorth(ownerParam, viewParam),
        api.listLoans('active', ownerParam, undefined, viewParam),
        api.listLoans('closed', ownerParam, undefined, viewParam),
        api.listAssets('sold', ownerParam, undefined, viewParam),
        api.listAssets('active', ownerParam, undefined, viewParam),
        api.listActivity(8),
        api.listHistory(),
      ]);
    return {
      networth,
      activeLoans,
      closedLoans,
      soldAssets,
      businesses: activeAssets.filter((asset) => asset.category === 'business'),
      activity,
      // Snapshots are household-level; hide the trend when a member/view filter is active.
      history: ownerParam || viewParam ? [] : history,
    };
  }, [ownerParam, viewParam, viewKey]);

  return (
    <div className="page">
      <PageHead
        title="Dashboard"
        sub={
          owner
            ? `Showing ${owner}'s share of assets and loans`
            : view
              ? `Showing ${view.name}: ${view.members.join(' + ')} combined`
              : undefined
        }
        actions={
          <Link to="/loans" className="btn">
            Record payment
          </Link>
        }
      />

      {loading && !data && <Loading label="Loading your ledger…" />}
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
  const { networth: nw, activeLoans, closedLoans, soldAssets, businesses, activity, history } =
    data;
  const loanTypeBreakdown = LOAN_TYPES.map((option) => {
    const items = activeLoans.filter((loan) => loan.type === option.value);
    return {
      ...option,
      count: items.length,
      total: items.reduce((sum, loan) => sum + loan.remaining_total_paise, 0),
    };
  }).filter((group) => group.count > 0);

  const sortedHistory = [...history].sort((a, b) => a.month.localeCompare(b.month));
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

  let changeLine: ReactNode = null;
  if (sortedHistory.length >= 2) {
    const latest = sortedHistory[sortedHistory.length - 1];
    const previous = sortedHistory[sortedHistory.length - 2];
    const diff = latest.net_worth_paise - previous.net_worth_paise;
    const pct =
      previous.net_worth_paise !== 0 ? (diff / previous.net_worth_paise) * 100 : null;
    if (diff === 0) {
      changeLine = (
        <p className="hero-change muted">No change since {formatMonth(previous.month)}</p>
      );
    } else {
      const direction = diff > 0 ? 'Up' : 'Down';
      const pctText = pct !== null ? `, or ${Math.abs(pct).toFixed(1)}%` : '';
      changeLine = (
        <p className={`hero-change ${diff > 0 ? 'credit' : 'debit'}`}>
          {direction} {formatInr(Math.abs(diff))}
          {pctText}, since {formatMonth(previous.month)}
        </p>
      );
    }
  }

  const income = nw.monthly_income_paise;
  const surplus = income - nw.monthly_emi_paise;
  const ratioValue = nw.emi_ratio_pct !== null ? Number.parseFloat(nw.emi_ratio_pct) : null;

  return (
    <>
      <section className="dash-hero">
        <div className="dash-hero-main">
          <p className="label muted">Net worth</p>
          <p className="hero-figure serif fig">{formatInr(nw.net_worth_paise)}</p>
          {changeLine}
        </div>
        <div className="dash-hero-side">
          <div className="hero-row">
            <span className="label muted">Assets</span>
            <span className="serif fig hero-side-fig">{formatInr(nw.assets_paise)}</span>
          </div>
          <div className="hero-row">
            <span className="label muted">Liabilities</span>
            <span className="serif fig hero-side-fig debit">{formatInr(nw.liabilities_paise)}</span>
          </div>
          <div className="hero-row">
            <span className="label muted">Invested in total</span>
            <span className="serif fig hero-side-fig">{formatInr(nw.invested_paise)}</span>
          </div>
        </div>
      </section>

      <section className="section dash-ledger-section">
        <div className="dash-bs">
          <h2 className="serif">Balance sheet</h2>
          {nw.asset_lines.length === 0 ? (
            <EmptyState title="No active assets yet">
              Add what the household owns, such as a home, gold or mutual funds, to build the
              balance sheet. <Link to="/assets?new=1" className="lnk">Add an asset</Link>
            </EmptyState>
          ) : (
            <div className="ledger bs-ledger">
              <div className="row bs-row bs-head" aria-hidden="true">
                <span>Assets</span>
                <span className="bs-meter-cell" />
                <span className="num">Value</span>
                <span className="num">Share</span>
              </div>
              {nw.asset_lines.map((line) => {
                const share = Number.parseFloat(line.share_pct) || 0;
                return (
                  <Link
                    to={`/assets?category=${encodeURIComponent(line.category)}`}
                    className="row row-link bs-row"
                    key={line.category}
                  >
                    <div className="bs-name">
                      <span>{categoryLabel(line.category)}</span>
                      <Meter value={share} className="bs-meter-m" />
                    </div>
                    <Meter value={share} className="bs-meter-d" />
                    <span className="num d-only">{formatInr(line.value_paise)}</span>
                    <span className="num m-only">{formatCompact(line.value_paise)}</span>
                    <span className="num muted">{line.share_pct}</span>
                  </Link>
                );
              })}
              <div className="row bs-row total">
                <span className="bs-total-label">Total assets</span>
                <span className="bs-meter-cell" />
                <span className="num strong d-only">{formatInr(nw.assets_paise)}</span>
                <span className="num strong m-only">{formatCompact(nw.assets_paise)}</span>
                <span className="num muted">100%</span>
              </div>
            </div>
          )}
        </div>

        <div className="dash-liab">
          <div className="liab-head muted">Liabilities</div>
          <div className="row liab-row">
            <span>{activeLoans.length > 0 ? `Loans, ${activeLoans.length} active` : 'No active loans'}</span>
            <span className="num debit d-only">{formatInr(nw.liabilities_paise)}</span>
            <span className="num debit m-only">{formatCompact(nw.liabilities_paise)}</span>
          </div>
          {loanTypeBreakdown.length > 0 && (
            <div className="dash-loan-types">
              {loanTypeBreakdown.map((group) => (
                <Link
                  key={group.value}
                  to={`/loans?type=${group.value}`}
                  className="row row-link liab-row liab-type-row"
                >
                  <span>
                    {group.label} loans <span className="muted small">({group.count})</span>
                  </span>
                  <span className="num debit d-only">{formatInr(group.total)}</span>
                  <span className="num debit m-only">{formatCompact(group.total)}</span>
                </Link>
              ))}
            </div>
          )}
          <p className="muted liab-note">
            {activeLoans.length > 0 ? (
              <>
                Monthly EMI of <span className="fig">{formatInr(nw.monthly_emi_paise)}</span>.{' '}
                <Link to="/loans" className="lnk">
                  See loans
                </Link>
              </>
            ) : (
              <>
                Nothing owed on loans.{' '}
                <Link to="/loans" className="lnk">
                  See loans
                </Link>
              </>
            )}
          </p>
          <div className="row liab-row total">
            <span className="strong">Net worth</span>
            <span className="serif fig liab-net d-only">{formatInr(nw.net_worth_paise)}</span>
            <span className="serif fig liab-net m-only">{formatCompact(nw.net_worth_paise)}</span>
          </div>
          <p className="muted liab-note">Total assets less total liabilities.</p>
        </div>
      </section>

      {businesses.length > 0 && (
        <section className="section">
          <div className="section-head">
            <h2 className="serif">Businesses</h2>
            <Link to="/assets" className="lnk">
              See all assets
            </Link>
          </div>
          <p className="hint section-sub">
            Open a business to see its shared capital account with every member&apos;s
            investments.
          </p>
          <div className="ledger dash-business-ledger">
            {businesses.map((business) => (
              <Link
                key={business.id}
                to={`/assets/${business.id}`}
                className="row row-link dash-business-cols"
              >
                <div className="row-main">
                  <div className="row-title">{business.name}</div>
                  <div className="row-meta muted">
                    {viewingOwner
                      ? `${viewingOwner}'s capital balance · open shared business page`
                      : viewingView
                        ? `${viewingView.name} combined capital · open shared business page`
                        : 'Shared capital account · all members'}
                  </div>
                </div>
                <span className="num fig">{formatInr(business.current_value_paise)}</span>
              </Link>
            ))}
          </div>
        </section>
      )}

      {chartHistory.length > 0 && (
        <section className="section">
          <div className="section-head">
            <h2 className="serif">Net worth over time</h2>
            <Link to="/history" className="lnk">
              See history
            </Link>
          </div>
          <div className="chart-wrap">
            <NetWorthChart points={chartPoints} ariaLabel={chartAriaLabel} />
            {sortedHistory.length === 1 && (
              <p className="muted small chart-note">
                One snapshot so far. Record another month in History to see a trend.
              </p>
            )}
            {sortedHistory.length > 12 && (
              <p className="muted small chart-note">
                Showing the last 12 of {sortedHistory.length} snapshots. The full series is in
                History.
              </p>
            )}
          </div>
        </section>
      )}

      <section className="section">
        <div className="stat-strip">
          <div className="stat">
            {nw.emi_ratio_pct !== null && ratioValue !== null ? (
              <>
                <div className="stat-fig serif fig">{formatPercent(nw.emi_ratio_pct)}</div>
                <p className="stat-caption muted">
                  of take-home pay goes to EMI,{' '}
                  <span className="fig">{formatInr(nw.monthly_emi_paise)}</span> of{' '}
                  <span className="fig">{formatInr(nw.monthly_income_paise)}</span>
                </p>
                <Meter value={ratioValue} className="stat-meter" />
              </>
            ) : (
              <>
                <div className="stat-fig serif fig muted">—</div>
                <p className="stat-caption muted">
                  The EMI ratio appears once you add take-home income.{' '}
                  <Link to="/settings" className="lnk">
                    Set income in Settings
                  </Link>
                </p>
              </>
            )}
          </div>

          <div className="stat">
            <div className={`stat-fig serif fig${income > 0 && surplus < 0 ? ' debit' : ''}`}>
              {income > 0 ? formatInr(surplus) : '—'}
            </div>
            <p className="stat-caption muted">
              {income > 0
                ? surplus < 0
                  ? 'short each month after EMI'
                  : 'left each month after EMI'
                : 'Add take-home income in Settings to see what is left after EMI.'}
            </p>
          </div>

          <div className="stat">
            <div className="stat-fig serif fig">{closedLoans.length}</div>
            <p className="stat-caption muted">
              {closedLoans.length === 0
                ? 'No loans closed yet'
                : closedLoans.length === 1
                  ? 'loan closed so far'
                  : 'loans closed so far'}
            </p>
          </div>

          <div className="stat">
            <div className="stat-fig serif fig">{soldAssets.length}</div>
            <p className="stat-caption muted">
              {soldAssets.length === 0
                ? 'No assets sold yet'
                : soldAssets.length === 1
                  ? 'asset sold so far'
                  : 'assets sold so far'}
            </p>
          </div>
        </div>
      </section>

      <section className="section">
        <h2 className="serif">Recent activity</h2>
        <div className="activity-wrap">
          <ActivityFeed items={activity} />
        </div>
      </section>
    </>
  );
}
