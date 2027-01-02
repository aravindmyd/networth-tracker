import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api, type Asset, type Loan, type MoneyFlowSummary, type Snapshot } from '../api';
import {
  buildCashflowTrend,
  buildLoanAmortizationSeries,
  cashflowBasisShortLabel,
  cashflowSavingsLabels,
  computeEmergencyRunway,
  computeOutflowPaise,
  filterCashflowMonths,
  liquidAssetsTotalPaise,
  recentMonthKeys,
  summaryToBreakdown,
  type CashflowMonthBreakdown,
  type CashflowRange,
} from '../analytics';
import { CashflowBarChart } from '../components/CashflowBarChart';
import { NetWorthChart } from '../components/Chart';
import { DonutChart, type DonutSegment } from '../components/charts';
import { PrepaymentCurveChart, type PrepaymentLoanOption } from '../components/PrepaymentCurveChart';
import { RunwayInteractiveCard } from '../components/RunwayInteractiveCard';
import { EmptyState, ErrorBlock, Loading } from '../components/ui';
import { useApi } from '../useApi';
import { useCashflowBasis } from '../useCashflowBasis';
import { currentMonthKolkata, formatCompact, formatInrSummary, formatMonth, formatMonthShort } from '../format';
import { unitemizedIncomeRows } from '../income';
import { assetClassLabel, type AssetClass } from '../labels';
import { useOwnerFilter } from '../ownerFilter';
import '../components/AnalyticsCharts.css';

type AnalyticsTab = 'overview' | 'cashflow' | 'runway' | 'debt' | 'wealth';

const TAB_ITEMS: ReadonlyArray<{ id: AnalyticsTab; label: string }> = [
  { id: 'overview', label: 'Overview' },
  { id: 'cashflow', label: 'Cashflow' },
  { id: 'runway', label: 'Runway & Safety' },
  { id: 'debt', label: 'Debt & Prepayment' },
  { id: 'wealth', label: 'Wealth & Allocation' },
];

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

function parseTab(raw: string | null): AnalyticsTab {
  if (raw === 'cashflow' || raw === 'runway' || raw === 'debt' || raw === 'wealth') {
    return raw;
  }
  return 'overview';
}

export default function AnalyticsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const activeTab = parseTab(searchParams.get('tab'));
  const { owner: ownerParam, viewId: viewParam, label: scopeLabel } = useOwnerFilter();
  const currentMonth = useMemo(() => currentMonthKolkata(), []);
  const cashflowMonths = useMemo(() => recentMonthKeys(currentMonth, 18), [currentMonth]);

  const [runwayWindow, setRunwayWindow] = useState<3 | 6 | 12>(6);
  const [selectedLoanId, setSelectedLoanId] = useState<number | null>(null);
  const [nwRange, setNwRange] = useState<CashflowRange>('12M');
  const { basis: cashflowBasis, setBasis: setCashflowBasis } = useCashflowBasis();
  const cashflowLabels = useMemo(() => cashflowSavingsLabels(cashflowBasis), [cashflowBasis]);
  const cashflowBasisLabel = useMemo(
    () => cashflowBasisShortLabel(cashflowBasis),
    [cashflowBasis],
  );

  const {
    data: coreData,
    loading: coreLoading,
    error: coreError,
    reload: reloadCore,
  } = useApi(
    async () => {
      const [assets, loans, history, incomeEntries, incomeRows, summaries] = await Promise.all([
        api.listAssets('active', ownerParam ?? undefined, undefined, viewParam ?? undefined),
        api.listLoans('active', ownerParam ?? undefined, undefined, viewParam ?? undefined),
        api.listHistory(ownerParam ?? undefined, viewParam ?? undefined),
        api.listIncomeEntries({ owner: ownerParam ?? undefined }).catch(() => []),
        api.listIncome().catch(() => []),
        Promise.all(
          cashflowMonths.map((month) =>
            api
              .moneyFlowSummary({ month, owner: ownerParam, viewId: viewParam })
              .then((summary) => ({ month, summary }))
              .catch(() => null),
          ),
        ),
      ]);
      return { assets, loans, history, incomeEntries, incomeRows, summaries };
    },
    [ownerParam, viewParam, cashflowMonths],
  );

  function setTab(next: AnalyticsTab) {
    const params = new URLSearchParams(searchParams);
    if (next === 'overview') params.delete('tab');
    else params.set('tab', next);
    setSearchParams(params, { replace: true });
  }

  const assets: Asset[] = coreData?.assets ?? [];
  const loans: Loan[] = coreData?.loans ?? [];
  const history: Snapshot[] = coreData?.history ?? [];

  const summaryByMonth = useMemo(() => {
    const map: Record<string, MoneyFlowSummary> = {};
    for (const row of coreData?.summaries ?? []) {
      if (row) map[row.month] = row.summary;
    }
    return map;
  }, [coreData?.summaries]);

  const {
    incomeByMonth,
    expenseByMonth,
    livingByMonth,
    needsByMonth,
    obligationsByMonth,
    breakdownByMonth,
  } = useMemo(() => {
    const inc: Record<string, number> = {};
    const exp: Record<string, number> = {};
    const living: Record<string, number> = {};
    const needs: Record<string, number> = {};
    const obligations: Record<string, number> = {};
    const breakdowns: Record<string, CashflowMonthBreakdown> = {};
    const allEntries = coreData?.incomeEntries ?? [];
    const allRows = coreData?.incomeRows ?? [];
    const scopedEntries = ownerParam
      ? allEntries.filter((e) => e.owner === ownerParam)
      : allEntries;
    const scopedRows = ownerParam
      ? allRows.filter((r) => r.owner === ownerParam)
      : allRows;

    for (const month of cashflowMonths) {
      const summary = summaryByMonth[month];
      if (summary) {
        exp[month] = computeOutflowPaise(summary, cashflowBasis);
        living[month] = summary.spent_paise;
        needs[month] = summary.needs_paise;
        obligations[month] =
          (summary.loan_repayment_paise ?? 0) + (summary.insurance_paise ?? 0);
        breakdowns[month] = summaryToBreakdown(summary);
      } else {
        exp[month] = 0;
        living[month] = 0;
        needs[month] = 0;
        obligations[month] = 0;
      }

      const mEntries = scopedEntries.filter((e) => e.month === month);
      const mRows = scopedRows.filter((r) => r.month === month);
      const legacy = unitemizedIncomeRows(mRows, mEntries);
      inc[month] =
        mEntries.reduce((s, e) => s + e.amount_paise, 0) +
        legacy.reduce((s, r) => s + r.take_home_paise, 0);
    }
    return {
      incomeByMonth: inc,
      expenseByMonth: exp,
      livingByMonth: living,
      needsByMonth: needs,
      obligationsByMonth: obligations,
      breakdownByMonth: breakdowns,
    };
  }, [
    coreData?.incomeEntries,
    coreData?.incomeRows,
    cashflowMonths,
    summaryByMonth,
    ownerParam,
    cashflowBasis,
  ]);

  const trend12M = useMemo(
    () =>
      buildCashflowTrend(cashflowMonths, incomeByMonth, expenseByMonth, {
        range: '12M',
        breakdownByMonth,
      }),
    [cashflowMonths, incomeByMonth, expenseByMonth, breakdownByMonth],
  );

  const latestCashflow = trend12M.points[trend12M.points.length - 1] ?? null;
  const previousCashflow =
    trend12M.points.length >= 2 ? trend12M.points[trend12M.points.length - 2] : null;
  const savingsDelta =
    latestCashflow && previousCashflow
      ? latestCashflow.savingsPaise - previousCashflow.savingsPaise
      : null;

  const {
    avgTotalRunwaySpendPaise,
    avgEssentialRunwaySpendPaise,
    avgFixedObligationsPaise,
  } = useMemo(() => {
    const windowKeys = recentMonthKeys(currentMonth, runwayWindow);
    const totalTrend = buildCashflowTrend(windowKeys, {}, livingByMonth);
    const essentialTrend = buildCashflowTrend(windowKeys, {}, needsByMonth);
    const obligationsTrend = buildCashflowTrend(windowKeys, {}, obligationsByMonth);
    return {
      avgTotalRunwaySpendPaise: totalTrend.avgMonthlyExpensePaise,
      avgEssentialRunwaySpendPaise: essentialTrend.avgMonthlyExpensePaise,
      avgFixedObligationsPaise: obligationsTrend.avgMonthlyExpensePaise,
    };
  }, [currentMonth, runwayWindow, livingByMonth, needsByMonth, obligationsByMonth]);

  const liquidTotalPaise = useMemo(() => liquidAssetsTotalPaise(assets), [assets]);
  const runwaySummary = useMemo(
    () =>
      computeEmergencyRunway(
        liquidTotalPaise,
        (avgEssentialRunwaySpendPaise > 0
          ? avgEssentialRunwaySpendPaise
          : avgTotalRunwaySpendPaise) + avgFixedObligationsPaise,
        {
          targetMonths: 6,
          basis: avgEssentialRunwaySpendPaise > 0 ? 'essential' : 'total',
        },
      ),
    [
      liquidTotalPaise,
      avgEssentialRunwaySpendPaise,
      avgTotalRunwaySpendPaise,
      avgFixedObligationsPaise,
    ],
  );

  const simulatableLoans: PrepaymentLoanOption[] = useMemo(
    () =>
      loans
        .filter((loan) => loan.outstanding_principal_paise > 0 && loan.emi_paise > 0)
        .map((loan) => ({
          id: loan.id,
          name: loan.name,
          lender: loan.lender,
          outstanding_principal_paise: loan.outstanding_principal_paise,
          annual_rate_pct: loan.annual_rate_pct,
          emi_paise: loan.emi_paise,
        })),
    [loans],
  );

  const activeLoan = useMemo(() => {
    if (simulatableLoans.length === 0) return null;
    return (
      simulatableLoans.find((l) => l.id === selectedLoanId) ?? simulatableLoans[0]
    );
  }, [simulatableLoans, selectedLoanId]);

  const totalRemainingInterestPaise = useMemo(() => {
    let total = 0;
    for (const loan of simulatableLoans) {
      const res = buildLoanAmortizationSeries({
        outstandingPaise: loan.outstanding_principal_paise,
        annualRatePct: loan.annual_rate_pct,
        emiPaise: loan.emi_paise,
        lumpSumPaise: 0,
        extraMonthlyPaise: 0,
      });
      if (!res.nonAmortizing && res.baselineInterestPaise !== null) {
        total += res.baselineInterestPaise;
      }
    }
    return total;
  }, [simulatableLoans]);

  const latestSummary = summaryByMonth[currentMonth] ?? null;
  const spendingDonutSegments: DonutSegment[] = useMemo(() => {
    const categories = latestSummary?.by_category ?? [];
    const total = categories.reduce((sum, c) => sum + c.amount_paise, 0);
    if (total <= 0) return [];
    const palette = ['#2564b8', '#0d7a4d', '#c9a75c', '#b93138', '#6b46c1', '#0d9488', '#64748b'];
    return categories.slice(0, 7).map((cat, idx) => ({
      id: String(cat.category_id ?? cat.name),
      label: cat.name,
      value: cat.amount_paise,
      share: (cat.amount_paise / total) * 100,
      color: cat.color || palette[idx % palette.length],
    }));
  }, [latestSummary]);

  const allocationSegments: DonutSegment[] = useMemo(() => {
    const totals = new Map<AssetClass, number>();
    let grand = 0;
    for (const asset of assets) {
      if (asset.current_value_available === false) continue;
      const cls = (
        typeof asset.details?.asset_class === 'string'
          ? asset.details.asset_class
          : 'other'
      ) as AssetClass;
      const next = (totals.get(cls) ?? 0) + Math.max(0, asset.current_value_paise);
      totals.set(cls, next);
      grand += Math.max(0, asset.current_value_paise);
    }
    if (grand <= 0) return [];
    return [...totals.entries()]
      .filter(([, value]) => value > 0)
      .sort((a, b) => b[1] - a[1])
      .map(([cls, value]) => ({
        id: cls,
        label: assetClassLabel(cls),
        value,
        share: (value / grand) * 100,
        color: CLASS_COLORS[cls] ?? '#64748b',
      }));
  }, [assets]);

  const netWorthPoints = useMemo(() => {
    const sorted = [...history].sort((a, b) => a.month.localeCompare(b.month));
    const allowed = new Set(
      filterCashflowMonths(
        sorted.map((s) => s.month),
        nwRange,
        currentMonth,
      ),
    );
    return sorted
      .filter((s) => allowed.has(s.month))
      .map((s) => ({
        label: formatMonthShort(s.month),
        fullLabel: formatMonth(s.month),
        value: s.net_worth_paise,
      }));
  }, [history, nwRange, currentMonth]);

  const runwayStatusBadge =
    runwaySummary.status === 'strong'
      ? { label: 'Strong', cls: 'status-active' }
      : runwaySummary.status === 'moderate'
        ? { label: 'On track', cls: 'status-paused' }
        : runwaySummary.status === 'low'
          ? { label: 'Low', cls: 'status-muted' }
          : { label: 'No spend data', cls: 'status-muted' };

  return (
    <div className="anl-page">
      <div className="anl-page-head">
        <div className="anl-page-title-wrap">
          <h1 className="serif">Analytics</h1>
          <span className="status-pill status-achieved">{scopeLabel}</span>
        </div>
        <span className="muted small">FY {currentMonth.slice(0, 4)} view · Live calculations</span>
      </div>

      <div className="anl-tabs-scroll">
        <nav className="tabs" aria-label="Analytics sections">
          {TAB_ITEMS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              className={`tab${activeTab === tab.id ? ' current' : ''}`}
              aria-current={activeTab === tab.id ? 'true' : undefined}
              onClick={() => setTab(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </nav>
      </div>

      {coreError && <ErrorBlock message={coreError} onRetry={reloadCore} />}
      {coreLoading && !coreData && <Loading label="Loading analytics" />}

      {coreData && (
        <>
          {activeTab === 'overview' && (
            <>
              <div className="anl-kpi-strip">
                <div className="anl-kpi-tile">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px' }}>
                    <span className="anl-kpi-label">{cashflowLabels.netLabel} (this month)</span>
                    {cashflowBasis.includeInvestments && (
                      <span className="anl-basis-badge is-warning">Incl. investments</span>
                    )}
                  </div>
                  <span
                    className={`anl-kpi-value fig${
                      (latestCashflow?.savingsPaise ?? 0) < 0 ? ' is-neg' : ' is-pos'
                    }`}
                  >
                    {latestCashflow ? formatInrSummary(latestCashflow.savingsPaise) : '₹0'}
                  </span>
                  <span className="anl-kpi-sub">
                    {savingsDelta !== null
                      ? `${savingsDelta >= 0 ? '+' : ''}${formatCompact(savingsDelta)} vs prior month · ${cashflowBasisLabel}`
                      : `${formatMonth(currentMonth)} · ${cashflowBasisLabel}`}
                  </span>
                </div>

                <div className="anl-kpi-tile">
                  <span className="anl-kpi-label">{cashflowLabels.rateLabel} (latest)</span>
                  <span className="anl-kpi-value fig">
                    {latestCashflow?.savingsRatePct !== null &&
                    latestCashflow?.savingsRatePct !== undefined
                      ? `${latestCashflow.savingsRatePct.toFixed(1)}%`
                      : 'N/A'}
                  </span>
                  <span className="anl-kpi-sub">
                    {trend12M.avgSavingsRatePct !== null
                      ? `12M avg ${trend12M.avgSavingsRatePct.toFixed(1)}%`
                      : 'Add income to track rate'}
                  </span>
                </div>

                <div className="anl-kpi-tile">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px' }}>
                    <span className="anl-kpi-label">Emergency runway</span>
                    <span className={`status-pill ${runwayStatusBadge.cls}`}>
                      {runwayStatusBadge.label}
                    </span>
                  </div>
                  <span className="anl-kpi-value fig">
                    {runwaySummary.months !== null ? `${runwaySummary.months.toFixed(1)} mo` : 'N/A'}
                  </span>
                  <span className="anl-kpi-sub">
                    {runwaySummary.basis === 'essential' ? 'Essential (Needs) basis' : 'Total spend basis'}
                  </span>
                </div>

                <div className="anl-kpi-tile">
                  <span className="anl-kpi-label">Interest remaining</span>
                  <span className="anl-kpi-value fig">
                    {formatInrSummary(totalRemainingInterestPaise)}
                  </span>
                  <span className="anl-kpi-sub">
                    {simulatableLoans.length}{' '}
                    {simulatableLoans.length === 1 ? 'active loan' : 'active loans'}
                  </span>
                </div>
              </div>

              <CashflowBarChart
                months={cashflowMonths}
                incomeByMonth={incomeByMonth}
                expenseByMonth={expenseByMonth}
                breakdownByMonth={breakdownByMonth}
                basis={cashflowBasis}
                onChangeBasis={setCashflowBasis}
                title="Cashflow & savings"
                defaultRange="12M"
                referenceMonth={currentMonth}
                footerLinkTo="/analytics?tab=cashflow"
                footerLinkLabel="Open Cashflow breakdown"
              />

              <div className="anl-split">
                <RunwayInteractiveCard
                  assets={assets}
                  avgTotalExpensePaise={avgTotalRunwaySpendPaise}
                  avgEssentialExpensePaise={avgEssentialRunwaySpendPaise}
                  avgFixedObligationsPaise={avgFixedObligationsPaise}
                  windowMonths={runwayWindow}
                  variant="compact"
                  footerLinkTo="/analytics?tab=runway"
                  footerLinkLabel="Open Runway & Safety"
                />

                {activeLoan ? (
                  <PrepaymentCurveChart
                    loan={activeLoan}
                    loans={simulatableLoans}
                    onSelectLoan={setSelectedLoanId}
                    title="Loan prepayment preview"
                    variant="compact"
                    initialExtraMonthlyPaise={500_000}
                    footerLinkTo="/analytics?tab=debt"
                    footerLinkLabel="Open full simulator"
                  />
                ) : (
                  <section className="anl-card anl-card-compact" aria-label="Debt and prepayment">
                    <h2 className="anl-card-title serif">Debt & prepayment</h2>
                    <EmptyState title="No active amortizing loans">
                      <p className="muted small">
                        Add an active loan with an EMI to model prepayment savings and payoff dates.
                      </p>
                      <Link to="/loans?new=1" className="btn-outline btn-sm">
                        Add loan
                      </Link>
                    </EmptyState>
                  </section>
                )}
              </div>
            </>
          )}

          {activeTab === 'cashflow' && (
            <>
              <CashflowBarChart
                months={cashflowMonths}
                incomeByMonth={incomeByMonth}
                expenseByMonth={expenseByMonth}
                breakdownByMonth={breakdownByMonth}
                basis={cashflowBasis}
                onChangeBasis={setCashflowBasis}
                title="Cashflow & savings"
                defaultRange="12M"
                referenceMonth={currentMonth}
              />

              <div className="anl-split-equal">
                <section className="anl-card" aria-label="Spending mix this month">
                  <div className="anl-card-head">
                    <div className="anl-card-title-group">
                      <h2 className="anl-card-title serif">Spending mix ({formatMonth(currentMonth)})</h2>
                      <p className="anl-card-sub">Category breakdown for the active scope.</p>
                    </div>
                    <Link to={`/expenses?month=${currentMonth}`} className="lnk small">
                      Open Expenses
                    </Link>
                  </div>
                  {spendingDonutSegments.length > 0 ? (
                    <DonutChart
                      segments={spendingDonutSegments}
                      centerValue={formatCompact(latestSummary?.spent_paise ?? 0)}
                      centerLabel="Total spend"
                      ariaLabel={`Spending mix for ${formatMonth(currentMonth)}`}
                    />
                  ) : (
                    <div className="anl-empty">
                      <p className="strong">No spending recorded for {formatMonth(currentMonth)}.</p>
                      <Link to="/expenses?new=1" className="btn-outline btn-sm">
                        Add expense
                      </Link>
                    </div>
                  )}
                </section>

                <section className="anl-card" aria-label="Recent monthly summary">
                  <div className="anl-card-head">
                    <div className="anl-card-title-group">
                      <h2 className="anl-card-title serif">Monthly ledger</h2>
                      <p className="anl-card-sub">Last 6 months ({cashflowBasisLabel}).</p>
                    </div>
                  </div>
                  <div className="anl-table-wrap">
                    <table className="anl-compare-table">
                      <thead>
                        <tr>
                          <th>Month</th>
                          <th className="num">Income</th>
                          <th className="num">Outflow</th>
                          <th className="num">{cashflowLabels.netLabel}</th>
                          <th className="num">Rate</th>
                        </tr>
                      </thead>
                      <tbody>
                        {[...trend12M.points].slice(-6).reverse().map((pt) => (
                          <tr key={pt.month}>
                            <td>
                              <Link to={`/expenses?month=${pt.month}`} className="lnk">
                                {formatMonthShort(pt.month)}
                              </Link>
                            </td>
                            <td className="num">{formatInrSummary(pt.incomePaise)}</td>
                            <td className="num">{formatInrSummary(pt.expensePaise)}</td>
                            <td className={`num${pt.savingsPaise < 0 ? ' loss' : ' gain'}`}>
                              {pt.savingsPaise >= 0 ? '+' : ''}
                              {formatInrSummary(pt.savingsPaise)}
                            </td>
                            <td className="num">
                              {pt.savingsRatePct !== null ? `${pt.savingsRatePct.toFixed(1)}%` : 'N/A'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              </div>
            </>
          )}

          {activeTab === 'runway' && (
            <RunwayInteractiveCard
              assets={assets}
              avgTotalExpensePaise={avgTotalRunwaySpendPaise}
              avgEssentialExpensePaise={avgEssentialRunwaySpendPaise}
              avgFixedObligationsPaise={avgFixedObligationsPaise}
              windowMonths={runwayWindow}
              onChangeWindowMonths={setRunwayWindow}
              title="Emergency fund runway"
              variant="full"
              footerLinkTo="/goals"
              footerLinkLabel="Manage emergency goals"
            />
          )}

          {activeTab === 'debt' && (
            activeLoan ? (
              <PrepaymentCurveChart
                loan={activeLoan}
                loans={simulatableLoans}
                onSelectLoan={setSelectedLoanId}
                title="Loan prepayment simulator"
                variant="full"
                footerLinkTo={`/loans/${activeLoan.id}`}
                footerLinkLabel="Open loan details"
              />
            ) : (
              <section className="anl-card" aria-label="Debt and prepayment">
                <EmptyState title="No active amortizing loans">
                  <p className="muted small">
                    Add an active loan with an EMI and outstanding balance to simulate early payoff scenarios.
                  </p>
                  <Link to="/loans?new=1" className="btn">
                    Add loan
                  </Link>
                </EmptyState>
              </section>
            )
          )}

          {activeTab === 'wealth' && (
            <div className="anl-split-equal">
              <section className="anl-card" aria-label="Net worth trend">
                <div className="anl-card-head">
                  <div className="anl-card-title-group">
                    <h2 className="anl-card-title serif">Net worth trend</h2>
                    <p className="anl-card-sub">
                      {netWorthPoints.length} monthly snapshot{netWorthPoints.length === 1 ? '' : 's'} shown.
                    </p>
                  </div>
                  <div className="anl-seg" role="group" aria-label="Net worth range">
                    {(['6M', '12M', 'FY', 'All'] as const).map((r) => (
                      <button
                        key={r}
                        type="button"
                        className="anl-seg-btn"
                        aria-pressed={nwRange === r}
                        onClick={() => setNwRange(r)}
                      >
                        {r}
                      </button>
                    ))}
                  </div>
                </div>
                {netWorthPoints.length >= 2 ? (
                  <NetWorthChart
                    points={netWorthPoints}
                    ariaLabel={`Net worth over time for ${scopeLabel}`}
                  />
                ) : (
                  <div className="anl-empty">
                    <p className="strong">Record at least two monthly snapshots to plot net worth.</p>
                    <Link to="/history" className="btn-outline btn-sm">
                      Open History
                    </Link>
                  </div>
                )}
              </section>

              <section className="anl-card" aria-label="Asset allocation">
                <div className="anl-card-head">
                  <div className="anl-card-title-group">
                    <h2 className="anl-card-title serif">Asset allocation</h2>
                    <p className="anl-card-sub">Grouped by asset class for {scopeLabel}.</p>
                  </div>
                  <Link to="/assets" className="lnk small">
                    View assets
                  </Link>
                </div>
                {allocationSegments.length > 0 ? (
                  <DonutChart
                    segments={allocationSegments}
                    centerValue={formatCompact(
                      allocationSegments.reduce((s, seg) => s + seg.value, 0),
                    )}
                    centerLabel="Total assets"
                    ariaLabel={`Asset allocation for ${scopeLabel}`}
                  />
                ) : (
                  <div className="anl-empty">
                    <p className="strong">No active assets found for this scope.</p>
                    <Link to="/assets?new=1" className="btn-outline btn-sm">
                      Add asset
                    </Link>
                  </div>
                )}
              </section>
            </div>
          )}
        </>
      )}
    </div>
  );
}
