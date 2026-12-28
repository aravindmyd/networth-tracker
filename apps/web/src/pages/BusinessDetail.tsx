import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent as ReactKeyboardEvent,
} from 'react';
import { Link, Navigate, useLocation, useNavigate, useParams } from 'react-router-dom';
import {
  api,
  ApiError,
  errorMessage,
  type Asset,
  type BusinessSummary,
  type BusinessTransaction,
  type BusinessTransactionKind,
  type Owner,
} from '../api';
import { ConfirmPanel } from '../components/ConfirmPanel';
import { ProfitBarChart } from '../components/charts';
import { removeActionLabel, removeThisTitle } from '../copy';
import {
  ActionMenu,
  EmptyState,
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Notice,
  PageHead,
  Sheet,
  StatCard,
  type MenuAction,
} from '../components/ui';
import {
  IconBusiness,
  IconChevronRight,
  IconEdit,
  IconHistory,
  IconPlus,
  IconTrash,
  IconTrendingUp,
  IconUsers,
  IconWallet,
} from '../components/icons';
import {
  BUSINESS_PANEL_META,
  availableBusinessPanels,
  businessOverviewGroups,
  type BusinessPanelId,
} from '../detailSections';
import {
  formatInr,
  formatInrSummary,
  formatShortDate,
  paiseToRupeesInput,
  rupeesToPaise,
  todayISO,
} from '../format';
import { statusLabel } from '../labels';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';
import { EditAssetForm } from './AssetDetail';

const ALL_MEMBERS = '__all__';
const UNASSIGNED_MEMBER = '__unassigned__';

const BUSINESS_CARD_ICONS: Record<BusinessPanelId, typeof IconBusiness> = {
  transactions: IconHistory,
  profit: IconTrendingUp,
  members: IconUsers,
  edit: IconEdit,
};

function kindLabel(kind: BusinessTransactionKind): string {
  if (kind === 'investment') return 'Investment';
  if (kind === 'profit') return 'Profit earned';
  return 'Capital withdrawal';
}

function capitalEffect(item: BusinessTransaction): number {
  if (item.kind === 'investment') return item.amount_paise;
  if (item.kind === 'profit') return item.reinvested_paise;
  return -item.amount_paise;
}

function profitTaken(item: BusinessTransaction): number {
  return item.kind === 'profit' ? item.amount_paise - item.reinvested_paise : 0;
}

function monthLabel(month: string): string {
  const [year, monthNumber] = month.split('-').map(Number);
  if (!year || !monthNumber) return month;
  return new Date(year, monthNumber - 1, 1).toLocaleDateString('en-IN', {
    month: 'short',
    year: 'numeric',
  });
}

function parseEntry(
  kind: BusinessTransactionKind,
  amountInput: string,
  reinvestedInput: string,
): { amountPaise: number; reinvestedPaise: number } | { error: string } {
  const amountPaise = rupeesToPaise(amountInput);
  if (amountPaise === null || amountPaise <= 0) {
    return {
      error:
        kind === 'profit'
          ? 'Enter the total profit in rupees, for example 200000.'
          : kind === 'capital_withdrawal'
            ? 'Enter the withdrawal amount in rupees, for example 50000.'
            : 'Enter the investment amount in rupees, for example 1000000.',
    };
  }
  let reinvestedPaise = 0;
  if (kind === 'profit' && reinvestedInput.trim() !== '') {
    const parsed = rupeesToPaise(reinvestedInput);
    if (parsed === null || parsed < 0) {
      return { error: 'Enter the reinvested amount in rupees, or leave it blank for 0.' };
    }
    reinvestedPaise = parsed;
  }
  if (reinvestedPaise > amountPaise) {
    return { error: 'Reinvested amount cannot be more than the total profit.' };
  }
  return { amountPaise, reinvestedPaise };
}

export default function BusinessDetailPage() {
  const { id } = useParams<{ id: string }>();
  const location = useLocation();
  const navigate = useNavigate();
  const businessId = Number(id);
  const validId = Number.isInteger(businessId) && businessId > 0;
  const { defaultOwnerName } = useOwnerFilter();
  const editButtonRef = useRef<HTMLAnchorElement>(null);
  const editPanelRef = useRef<HTMLDivElement>(null);
  const detailPanelRef = useRef<HTMLDivElement>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [txnSheet, setTxnSheet] = useState<
    { mode: 'add' } | { mode: 'edit'; txn: BusinessTransaction } | null
  >(null);
  const [confirmTxn, setConfirmTxn] = useState<BusinessTransaction | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [memberFilter, setMemberFilter] = useState(ALL_MEMBERS);
  const [typeFilter, setTypeFilter] = useState<'all' | BusinessTransactionKind>('all');
  const [monthFilter, setMonthFilter] = useState('all');

  const { data, loading, error, reload } = useApi<{
    asset: Asset;
    summary: BusinessSummary;
    owners: Owner[];
  }>(() => {
    if (!validId) return Promise.reject(new ApiError(404, 'That business could not be found.'));
    return Promise.all([
      api.getAsset(businessId),
      api.getBusinessSummary(businessId),
      api.listOwners(),
    ]).then(([asset, summary, owners]) => ({ asset, summary, owners }));
  }, [businessId, validId]);

  // If a member filter refers to a member no longer present, fall back to all members.
  const asset = data?.asset;
  const summary = data?.summary;
  const owners = data?.owners ?? [];
  const activeOwnerOptions = owners.filter((owner) => owner.active);
  const statementOwners: string[] = [];
  if (summary) {
    for (const owner of activeOwnerOptions) {
      if (!statementOwners.includes(owner.name)) statementOwners.push(owner.name);
    }
    for (const row of summary.by_owner) {
      if (row.owner && !statementOwners.includes(row.owner)) statementOwners.push(row.owner);
    }
  }
  const hasUnassigned = (summary?.by_owner ?? []).some((row) => row.owner === null);
  const monthOptions = Array.from(
    new Set((summary?.transactions ?? []).map((item) => item.on.slice(0, 7))),
  )
    .sort()
    .reverse();

  useEffect(() => {
    if (!summary) return;
    if (
      memberFilter !== ALL_MEMBERS &&
      memberFilter !== UNASSIGNED_MEMBER &&
      !statementOwners.includes(memberFilter)
    ) {
      setMemberFilter(ALL_MEMBERS);
    }
  }, [memberFilter, statementOwners, summary]);

  const overviewGroups = businessOverviewGroups();
  const availablePanels = availableBusinessPanels();
  const hashId = location.hash.startsWith('#') ? location.hash.slice(1) : '';
  const activePanel: BusinessPanelId | null = availablePanels.includes(hashId as BusinessPanelId)
    ? (hashId as BusinessPanelId)
    : null;
  const panelKey = activePanel ?? 'overview';
  const previousPanelRef = useRef<string>(panelKey);

  useEffect(() => {
    if (previousPanelRef.current === panelKey) return;
    const previous = previousPanelRef.current;
    previousPanelRef.current = panelKey;
    window.scrollTo(0, 0);
    if (activePanel) {
      window.requestAnimationFrame(() => {
        const container = activePanel === 'edit' ? editPanelRef.current : detailPanelRef.current;
        container?.querySelector<HTMLElement>('h2')?.focus({ preventScroll: true });
      });
    } else if (previous === 'edit') {
      window.requestAnimationFrame(() => {
        (editButtonRef.current ?? document.getElementById('main-content'))?.focus({
          preventScroll: true,
        });
      });
    } else if (previous !== 'overview') {
      window.requestAnimationFrame(() => {
        document.getElementById('main-content')?.focus({ preventScroll: true });
      });
    }
  }, [panelKey, activePanel]);

  if (asset && asset.category !== 'business') {
    return <Navigate to={`/assets/${asset.id}`} replace />;
  }

  if (loading && !data) {
    return (
      <div className="page business-detail-page">
        <Loading label="Loading business…" />
      </div>
    );
  }

  if (error || !asset || !summary) {
    return (
      <div className="page business-detail-page">
        <PageHead title="Business" back={{ to: '/businesses', label: 'Businesses' }} />
        <ErrorBlock
          message={error ?? 'That business could not be found.'}
          onRetry={validId ? reload : undefined}
        />
      </div>
    );
  }

  const totalCapital = summary.capital_balance_paise;
  let runningBalance = 0;
  const scopedRows: Array<{ item: BusinessTransaction; balanceAfter: number }> = [];
  for (const item of summary.transactions) {
    if (memberFilter !== ALL_MEMBERS) {
      const key = item.owner ?? UNASSIGNED_MEMBER;
      if (key !== memberFilter) continue;
    }
    runningBalance += capitalEffect(item);
    scopedRows.push({ item, balanceAfter: runningBalance });
  }
  const statementRows = scopedRows
    .filter(
      ({ item }) =>
        (typeFilter === 'all' || item.kind === typeFilter) &&
        (monthFilter === 'all' || item.on.slice(0, 7) === monthFilter),
    )
    .slice()
    .reverse();
  const filtersActive =
    memberFilter !== ALL_MEMBERS || typeFilter !== 'all' || monthFilter !== 'all';
  const memberRow = summary.by_owner.find(
    (row) => (row.owner ?? UNASSIGNED_MEMBER) === memberFilter,
  );
  const chartMonths = summary.monthly.slice(-6);
  const chartPoints = chartMonths.map((row) => ({
    month: row.month,
    value: row.profit_paise,
  }));

  function resetFilters() {
    setMemberFilter(ALL_MEMBERS);
    setTypeFilter('all');
    setMonthFilter('all');
  }

  function openMemberTransactions(ownerName: string | null) {
    setMemberFilter(ownerName ?? UNASSIGNED_MEMBER);
    setTypeFilter('all');
    setMonthFilter('all');
    navigate(`/businesses/${businessId}#transactions`);
  }

  function closeEditBusiness() {
    navigate(`/businesses/${businessId}`);
  }

  function handleEditKeyDown(event: ReactKeyboardEvent<HTMLDivElement>) {
    if (event.key !== 'Escape' || event.defaultPrevented) return;
    const target = event.target;
    if (
      target instanceof HTMLElement &&
      target.closest('[role="dialog"], [role="menu"], [role="listbox"]')
    ) {
      return;
    }
    if (editPanelRef.current?.querySelector('button[type="submit"][disabled]')) return;
    event.preventDefault();
    closeEditBusiness();
  }

  function handleSavedBusiness(updated: Asset) {
    setNotice(`${updated.name} updated.`);
    reload();
    navigate(`/businesses/${businessId}`, { replace: true });
  }

  async function removeTxn() {
    if (!confirmTxn || deleteBusy) return;
    setDeleteBusy(true);
    setDeleteError(null);
    setNotice(null);
    try {
      await api.removeBusinessTransaction(businessId, confirmTxn.id);
      setConfirmTxn(null);
      setNotice('Transaction removed. Capital, profit and returns were recalculated.');
      reload();
    } catch (err) {
      setDeleteError(errorMessage(err));
    } finally {
      setDeleteBusy(false);
    }
  }

  const overviewSummaries: Partial<Record<BusinessPanelId, string>> = {
    transactions:
      summary.transactions.length > 0
        ? `${summary.transactions.length} recorded ${summary.transactions.length === 1 ? 'entry' : 'entries'} — add investments, profit or withdrawals.`
        : 'Record investments, profit earned and capital withdrawals.',
    profit:
      summary.monthly.length > 0
        ? `${summary.monthly.length} ${summary.monthly.length === 1 ? 'month' : 'months'} of profit, capital movement and returns.`
        : 'No profit history yet. Add transactions to build monthly reports.',
    members:
      summary.by_owner.length > 0
        ? `${summary.by_owner.length} ${summary.by_owner.length === 1 ? 'family member' : 'family members'} with capital accounts.`
        : 'Capital balance, ownership share and returns per family member.',
  };

  const rowActions = (item: BusinessTransaction): MenuAction[] => [
    {
      label: 'Edit transaction',
      icon: <IconEdit size={16} />,
      onSelect: () => {
        setNotice(null);
        setActionError(null);
        setConfirmTxn(null);
        setTxnSheet({ mode: 'edit', txn: item });
      },
    },
    {
      label: 'Remove transaction',
      icon: <IconTrash size={16} />,
      danger: true,
      onSelect: () => {
        setNotice(null);
        setActionError(null);
        setTxnSheet(null);
        setConfirmTxn(item);
      },
    },
  ];

  return (
    <div className="page detail-page business-detail-page">
      <PageHead
        title={activePanel ? BUSINESS_PANEL_META[activePanel].label : asset.name}
        sub={activePanel ? asset.name : `Business · ${statusLabel(asset.status)}`}
        back={
          activePanel
            ? { to: `/businesses/${asset.id}`, label: asset.name }
            : { to: '/businesses', label: 'Businesses' }
        }
        actions={
          !activePanel ? (
            <Link ref={editButtonRef} to={`/businesses/${asset.id}#edit`} className="btn-quiet">
              <IconEdit size={15} /> Edit business
            </Link>
          ) : undefined
        }
      />

      {notice && <Notice>{notice}</Notice>}
      {actionError && <ErrorNote message={actionError} />}

      {activePanel === 'edit' ? (
        <div ref={editPanelRef} className="detail-panel" onKeyDown={handleEditKeyDown}>
          <EditAssetForm
            asset={asset}
            onSaved={handleSavedBusiness}
            onCancel={closeEditBusiness}
          />
        </div>
      ) : activePanel ? (
        <div className="detail-panel" ref={detailPanelRef}>
          {activePanel === 'transactions' && (
            <section className="business-transactions-section">
              <h2 className="sr-only" tabIndex={-1}>
                Transactions
              </h2>
              <div className="transactions-toolbar">
                <div className="transactions-filters">
                  <label className="compact-filter">
                    <span>Family member</span>
                    <select
                      className="input"
                      value={memberFilter}
                      onChange={(event) => setMemberFilter(event.target.value)}
                      aria-label="Filter transactions by family member"
                    >
                      <option value={ALL_MEMBERS}>All members</option>
                      {statementOwners.map((name) => (
                        <option key={name} value={name}>
                          {name}
                        </option>
                      ))}
                      {hasUnassigned && <option value={UNASSIGNED_MEMBER}>Unassigned</option>}
                    </select>
                  </label>
                  <label className="compact-filter">
                    <span>Type</span>
                    <select
                      className="input"
                      value={typeFilter}
                      onChange={(event) =>
                        setTypeFilter(event.target.value as 'all' | BusinessTransactionKind)
                      }
                      aria-label="Filter transactions by type"
                    >
                      <option value="all">All types</option>
                      <option value="investment">Investment</option>
                      <option value="profit">Profit earned</option>
                      <option value="capital_withdrawal">Capital withdrawal</option>
                    </select>
                  </label>
                  <label className="compact-filter">
                    <span>Month</span>
                    <select
                      className="input"
                      value={monthFilter}
                      onChange={(event) => setMonthFilter(event.target.value)}
                      aria-label="Filter transactions by month"
                    >
                      <option value="all">All months</option>
                      {monthOptions.map((month) => (
                        <option key={month} value={month}>
                          {monthLabel(month)}
                        </option>
                      ))}
                    </select>
                  </label>
                  {filtersActive && (
                    <button type="button" className="lnk-btn filter-clear" onClick={resetFilters}>
                      Clear filters
                    </button>
                  )}
                </div>
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setNotice(null);
                    setActionError(null);
                    setTxnSheet({ mode: 'add' });
                  }}
                >
                  <IconPlus size={16} /> Add transaction
                </button>
              </div>

              {memberFilter !== ALL_MEMBERS && memberRow && (
                <p className="filter-summary">
                  <strong>{memberRow.owner ?? 'Unassigned'}</strong> — capital balance{' '}
                  {formatInr(memberRow.capital_balance_paise)} · profit earned{' '}
                  {formatInr(memberRow.profit_paise)} · XIRR {memberRow.xirr_pct ?? '—'}
                </p>
              )}

              {summary.transactions.length === 0 ? (
                <div className="card empty-card">
                  <EmptyState title="No transactions yet">
                    Start with an investment when capital goes into {asset.name}. Later add profit
                    earned and any capital withdrawals.
                  </EmptyState>
                </div>
              ) : statementRows.length === 0 ? (
                <div className="card empty-card">
                  <EmptyState title="No transactions match these filters">
                    <button type="button" className="lnk-btn" onClick={resetFilters}>
                      Clear filters
                    </button>
                  </EmptyState>
                </div>
              ) : (
                <>
                  <div
                    className="table-card desktop-only"
                    role="region"
                    aria-label="Business transactions table"
                    tabIndex={0}
                  >
                    <table className="data-table statement-table">
                      <thead>
                        <tr>
                          <th scope="col">Date</th>
                          <th scope="col">Transaction</th>
                          <th scope="col">Family member</th>
                          <th scope="col" className="num">Investment</th>
                          <th scope="col" className="num">Reinvested</th>
                          <th scope="col" className="num">Taken out</th>
                          <th scope="col" className="num">Withdrawn</th>
                          <th scope="col" className="num">Balance after</th>
                          <th scope="col" className="cell-action">
                            <span className="sr-only">Actions</span>
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {statementRows.map(({ item, balanceAfter }) => (
                          <tr key={item.id}>
                            <td className="fig">{formatShortDate(item.on)}</td>
                            <td>
                              <div className="strong">{kindLabel(item.kind)}</div>
                              {item.note && <div className="table-secondary-text">{item.note}</div>}
                            </td>
                            <td>{item.owner ?? 'Unassigned'}</td>
                            <td className="num fig">
                              {item.kind === 'investment' ? formatInr(item.amount_paise) : ''}
                            </td>
                            <td className="num fig">
                              {item.kind === 'profit' && item.reinvested_paise > 0
                                ? formatInr(item.reinvested_paise)
                                : ''}
                            </td>
                            <td className="num fig">
                              {profitTaken(item) > 0 ? formatInr(profitTaken(item)) : ''}
                            </td>
                            <td className="num fig">
                              {item.kind === 'capital_withdrawal' ? formatInr(item.amount_paise) : ''}
                            </td>
                            <td className="num fig strong">{formatInr(balanceAfter)}</td>
                            <td className="cell-action">
                              <ActionMenu
                                label={`Actions for ${kindLabel(item.kind)} on ${item.on}`}
                                actions={rowActions(item)}
                              />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  <div className="mobile-card-list transactions-mobile-list">
                    {statementRows.map(({ item, balanceAfter }) => (
                      <div className="mobile-card" key={item.id}>
                        <div className="mobile-card-row">
                          <div className="mobile-card-main">
                            <div className="mobile-card-title">{kindLabel(item.kind)}</div>
                            <div className="mobile-card-meta">
                              {formatShortDate(item.on)} · {item.owner ?? 'Unassigned'}
                            </div>
                            {item.note && <div className="mobile-card-meta">{item.note}</div>}
                          </div>
                          <div className="mobile-card-side">
                            <div className="mobile-card-value fig">
                              {formatInr(
                                item.kind === 'profit' && item.reinvested_paise > 0
                                  ? profitTaken(item)
                                  : item.amount_paise,
                              )}
                            </div>
                            <div className="mobile-card-meta fig">Balance {formatInr(balanceAfter)}</div>
                          </div>
                          <ActionMenu
                            label={`Actions for ${kindLabel(item.kind)} on ${item.on}`}
                            actions={rowActions(item)}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                  <p className="list-footnote">
                    Showing {statementRows.length} of {scopedRows.length} entries
                    {memberFilter === ALL_MEMBERS ? ' · whole business' : ' · selected member'}.
                  </p>
                </>
              )}
            </section>
          )}

          {activePanel === 'profit' && (
            <section className="card business-table-card">
              <div className="card-head">
                <div>
                  <h2 tabIndex={-1}>Profit history</h2>
                  <p className="card-sub">Monthly profit, capital movement and return</p>
                </div>
              </div>
              {summary.monthly.length === 0 ? (
                <EmptyState title="No monthly history yet">
                  Add transactions to build the month-by-month profit history.
                </EmptyState>
              ) : (
                <div
                  className="table-scroll in-card"
                  role="region"
                  aria-label="Monthly profit history"
                  tabIndex={0}
                >
                  <table className="data-table statement-table">
                    <thead>
                      <tr>
                        <th scope="col">Month</th>
                        <th scope="col" className="num">Opening capital</th>
                        <th scope="col" className="num">Invested</th>
                        <th scope="col" className="num">Profit earned</th>
                        <th scope="col" className="num">Reinvested</th>
                        <th scope="col" className="num">Taken out</th>
                        <th scope="col" className="num">Withdrawn</th>
                        <th scope="col" className="num">Closing capital</th>
                        <th scope="col" className="num">Return</th>
                      </tr>
                    </thead>
                    <tbody>
                      {summary.monthly
                        .slice()
                        .reverse()
                        .map((row) => (
                          <tr key={row.month}>
                            <td className="strong">{monthLabel(row.month)}</td>
                            <td className="num fig">{formatInr(row.opening_capital_paise)}</td>
                            <td className="num fig">
                              {row.invested_paise ? formatInr(row.invested_paise) : '—'}
                            </td>
                            <td
                              className={`num fig ${
                                row.profit_paise > 0 ? 'gain' : row.profit_paise < 0 ? 'loss' : 'muted'
                              }`}
                            >
                              {row.profit_paise ? formatInr(row.profit_paise) : '—'}
                            </td>
                            <td className="num fig">
                              {row.reinvested_paise ? formatInr(row.reinvested_paise) : '—'}
                            </td>
                            <td className="num fig">
                              {row.profit_taken_paise ? formatInr(row.profit_taken_paise) : '—'}
                            </td>
                            <td className="num fig">
                              {row.withdrawn_paise ? formatInr(row.withdrawn_paise) : '—'}
                            </td>
                            <td className="num fig strong">{formatInr(row.closing_capital_paise)}</td>
                            <td className="num fig">{row.return_pct ?? '—'}</td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}

          {activePanel === 'members' && (
            <section className="card business-table-card">
              <div className="card-head">
                <div>
                  <h2 tabIndex={-1}>Family members</h2>
                  <p className="card-sub">Each family member&apos;s capital account</p>
                </div>
              </div>
              {summary.by_owner.length === 0 ? (
                <EmptyState title="No family members yet">
                  Family members appear here once they have an investment, profit or withdrawal recorded.
                </EmptyState>
              ) : (
                <div
                  className="table-scroll in-card"
                  role="region"
                  aria-label="Family member capital accounts"
                  tabIndex={0}
                >
                  <table className="data-table statement-table members-table">
                    <thead>
                      <tr>
                        <th scope="col">Family member</th>
                        <th scope="col" className="num">Capital balance</th>
                        <th scope="col" className="num">Invested</th>
                        <th scope="col" className="num">Profit earned</th>
                        <th scope="col" className="num">Ownership</th>
                        <th scope="col" className="num">XIRR</th>
                        <th scope="col" className="num">Simple return</th>
                        <th scope="col" className="cell-action">
                          <span className="sr-only">Actions</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {summary.by_owner.map((row) => {
                        const share =
                          totalCapital > 0 ? (row.capital_balance_paise / totalCapital) * 100 : 0;
                        return (
                          <tr key={row.owner ?? UNASSIGNED_MEMBER}>
                            <td>
                              <div className="member-cell">
                                <span className="member-avatar" aria-hidden="true">
                                  {(row.owner ?? 'U').charAt(0).toUpperCase()}
                                </span>
                                <span className="strong">{row.owner ?? 'Unassigned'}</span>
                              </div>
                            </td>
                            <td className="num fig strong">{formatInr(row.capital_balance_paise)}</td>
                            <td className="num fig">{formatInr(row.invested_paise)}</td>
                            <td className={`num fig ${row.profit_paise > 0 ? 'gain' : row.profit_paise < 0 ? 'loss' : 'muted'}`}>
                              {formatInr(row.profit_paise)}
                            </td>
                            <td className="num fig">{share.toFixed(1)}%</td>
                            <td className="num fig">{row.xirr_pct ?? '—'}</td>
                            <td className="num fig">{row.simple_return_pct ?? '—'}</td>
                            <td className="cell-action">
                              <button
                                type="button"
                                className="btn-quiet btn-sm"
                                onClick={() => openMemberTransactions(row.owner)}
                              >
                                View transactions
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}
        </div>
      ) : (
        <>
          <div className="summary-cards summary-cards-4 business-summary">
            <StatCard
              label="Business capital"
              value={formatInrSummary(summary.capital_balance_paise)}
              icon={<IconBusiness size={20} />}
              tone="blue"
            />
            <StatCard
              label="Total invested"
              value={formatInrSummary(summary.total_invested_paise)}
              icon={<IconWallet size={20} />}
              tone="blue"
            />
            <StatCard
              label="Profit earned"
              value={formatInrSummary(summary.total_profit_paise)}
              icon={<IconTrendingUp size={20} />}
              tone={summary.total_profit_paise < 0 ? 'red' : 'green'}
            />
            <StatCard
              label="XIRR"
              value={summary.xirr_pct ?? '—'}
              hint={
                summary.simple_return_pct !== null
                  ? `Simple return ${summary.simple_return_pct}`
                  : undefined
              }
              icon={<IconTrendingUp size={20} />}
              tone="blue"
            />
          </div>

          <div className="detail-overview">
            {overviewGroups.map((group) => (
              <section
                key={group.id}
                className="settings-group detail-group"
                aria-labelledby={`business-group-${group.id}`}
              >
                <div className="settings-group-head">
                  <h2 id={`business-group-${group.id}`} className="settings-group-title">
                    {group.label}
                  </h2>
                  <p className="settings-group-desc">{group.description}</p>
                </div>
                <div className="settings-card-grid detail-card-grid">
                  {group.cards.map((card) => {
                    const Icon = BUSINESS_CARD_ICONS[card.id];
                    const meta = BUSINESS_PANEL_META[card.id];
                    return (
                      <Link
                        key={card.id}
                        to={`/businesses/${asset.id}#${card.id}`}
                        className="settings-card detail-card"
                      >
                        <span className="settings-card-top">
                          <span className="settings-card-icon" aria-hidden="true">
                            <Icon size={19} />
                          </span>
                          <span className="settings-card-title">{meta.label}</span>
                          <IconChevronRight size={18} className="settings-card-arrow" />
                        </span>
                        <span className="settings-card-summary">
                          {overviewSummaries[card.id] ?? meta.summary}
                        </span>
                        <span className="settings-card-action">{meta.action}</span>
                      </Link>
                    );
                  })}
                </div>
              </section>
            ))}
          </div>

          <div className="business-overview-grid">
            <section className="card contributions-card">
              <div className="card-head">
                <div>
                  <h2>Capital contributions</h2>
                  <p className="card-sub">Family member capital accounts</p>
                </div>
              </div>
              {summary.by_owner.length === 0 ? (
                <EmptyState title="No capital contributions yet">
                  Add an investment transaction to start family member capital accounts.
                </EmptyState>
              ) : (
                <div
                  className="table-scroll in-card"
                  role="region"
                  aria-label="Capital contributions"
                  tabIndex={0}
                >
                  <table className="data-table compact-table contributions-table">
                    <thead>
                      <tr>
                        <th scope="col">Family member</th>
                        <th scope="col" className="num">Invested</th>
                        <th scope="col" className="num">Ownership</th>
                      </tr>
                    </thead>
                    <tbody>
                      {summary.by_owner.map((row) => {
                        const share =
                          totalCapital > 0 ? (row.capital_balance_paise / totalCapital) * 100 : 0;
                        return (
                          <tr key={row.owner ?? UNASSIGNED_MEMBER}>
                            <td className="strong">{row.owner ?? 'Unassigned'}</td>
                            <td className="num fig">{formatInr(row.invested_paise)}</td>
                            <td className="num fig">{share.toFixed(1)}%</td>
                          </tr>
                        );
                      })}
                      <tr className="total-row">
                        <td className="strong">Total</td>
                        <td className="num fig strong">{formatInr(summary.total_invested_paise)}</td>
                        <td className="num fig strong">100.0%</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="card profit-chart-card">
              <div className="card-head">
                <div>
                  <h2>Monthly profit history</h2>
                  <p className="card-sub">
                    {chartMonths.length > 0
                      ? `Last ${chartMonths.length} ${chartMonths.length === 1 ? 'month' : 'months'}`
                      : 'No profit recorded yet'}
                  </p>
                </div>
                {summary.monthly.length > 0 && (
                  <Link to={`/businesses/${asset.id}#profit`} className="card-link">
                    View all
                  </Link>
                )}
              </div>
              {chartMonths.length === 0 ? (
                <EmptyState title="No profit history yet">
                  Record profit earned in Transactions to see monthly profit here.
                </EmptyState>
              ) : (
                <ProfitBarChart
                  points={chartPoints}
                  ariaLabel={`Monthly profit for ${asset.name}: ${chartMonths
                    .map((row) => `${monthLabel(row.month)} ${formatInr(row.profit_paise)}`)
                    .join(', ')}`}
                />
              )}
            </section>
          </div>
        </>
      )}

      {txnSheet && (
        <TransactionSheet
          key={txnSheet.mode === 'edit' ? `edit-${txnSheet.txn.id}` : 'add'}
          assetId={asset.id}
          assetName={asset.name}
          owners={owners}
          initial={txnSheet.mode === 'edit' ? txnSheet.txn : null}
          defaultOwner={defaultOwnerName}
          onClose={() => setTxnSheet(null)}
          onDone={(message) => {
            setTxnSheet(null);
            setNotice(message);
            reload();
          }}
        />
      )}

      {confirmTxn && (
        <ConfirmPanel
          title={removeThisTitle('transaction')}
          headingId="remove-transaction-heading"
          onCancel={() => {
            if (deleteBusy) return;
            setConfirmTxn(null);
            setDeleteError(null);
          }}
          busy={deleteBusy}
        >
          <p className="panel-intro">
            Removing this {kindLabel(confirmTxn.kind).toLowerCase()} of{' '}
            <strong className="fig">{formatInr(confirmTxn.amount_paise)}</strong> reverses its
            effect on capital, profit and returns. This cannot be undone.
          </p>
          {deleteError && <ErrorNote message={deleteError} />}
          <div className="form-actions">
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void removeTxn()}
              disabled={deleteBusy}
            >
              {deleteBusy ? 'Removing…' : removeActionLabel('transaction')}
            </button>
            <button
              type="button"
              className="btn-quiet"
              onClick={() => {
                setConfirmTxn(null);
                setDeleteError(null);
              }}
              disabled={deleteBusy}
            >
              Cancel
            </button>
          </div>
        </ConfirmPanel>
      )}
    </div>
  );
}

function TransactionSheet({
  assetId,
  assetName,
  owners,
  initial,
  defaultOwner,
  onClose,
  onDone,
}: {
  assetId: number;
  assetName: string;
  owners: Owner[];
  initial: BusinessTransaction | null;
  defaultOwner: string;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const [kind, setKind] = useState<BusinessTransactionKind>(initial?.kind ?? 'investment');
  const [owner, setOwner] = useState(initial ? (initial.owner ?? '') : defaultOwner);
  const [amount, setAmount] = useState(initial ? paiseToRupeesInput(initial.amount_paise) : '');
  const [reinvested, setReinvested] = useState(
    initial && initial.kind === 'profit' && initial.reinvested_paise > 0
      ? paiseToRupeesInput(initial.reinvested_paise)
      : '',
  );
  const [onDate, setOnDate] = useState(initial?.on ?? todayISO());
  const [note, setNote] = useState(initial?.note ?? '');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const ownerOptions = owners.filter(
    (option) => option.active || (initial?.owner && option.name === initial.owner),
  );
  if (initial?.owner && !ownerOptions.some((option) => option.name === initial.owner)) {
    ownerOptions.push({ id: -1, name: initial.owner, active: false });
  }

  const amountPaise = rupeesToPaise(amount);
  const reinvestedPaise = reinvested.trim() === '' ? 0 : rupeesToPaise(reinvested);
  const takenPaise =
    kind === 'profit' &&
    amountPaise !== null &&
    reinvestedPaise !== null &&
    reinvestedPaise <= amountPaise
      ? amountPaise - reinvestedPaise
      : null;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const parsed = parseEntry(kind, amount, reinvested);
    if ('error' in parsed) {
      setError(parsed.error);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const body = {
        kind,
        amount_paise: parsed.amountPaise,
        reinvested_paise: kind === 'profit' ? parsed.reinvestedPaise : 0,
        owner: owner || null,
        ...(onDate ? { on: onDate } : {}),
        ...(note.trim() ? { note: note.trim() } : {}),
      };
      if (initial) {
        await api.updateBusinessTransaction(assetId, initial.id, body);
        onDone('Transaction updated.');
      } else {
        await api.addBusinessTransaction(assetId, body);
        const ownerLabel = owner || 'Unassigned';
        if (kind === 'investment') {
          onDone(
            `Investment of ${formatInr(parsed.amountPaise)} recorded for ${ownerLabel} in ${assetName}.`,
          );
        } else if (kind === 'profit') {
          onDone(
            `Profit of ${formatInr(parsed.amountPaise)} recorded for ${ownerLabel} — ${formatInr(parsed.reinvestedPaise)} reinvested, ${formatInr(parsed.amountPaise - parsed.reinvestedPaise)} taken out.`,
          );
        } else {
          onDone(
            `Capital withdrawal of ${formatInr(parsed.amountPaise)} recorded for ${ownerLabel} from ${assetName}.`,
          );
        }
      }
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Sheet
      open
      title={initial ? 'Edit transaction' : 'Add transaction'}
      onClose={onClose}
    >
      <p className="sheet-lede">
        {initial
          ? 'Update this entry. Capital, profit and returns recalculate immediately.'
          : `Record a capital movement for ${assetName}.`}
      </p>
      <form className="form" onSubmit={handleSubmit} noValidate>
        <div className="form-grid form-grid-2">
          <Field label="Transaction type" htmlFor="txn-kind">
            <select
              id="txn-kind"
              className="input"
              value={kind}
              onChange={(event) => {
                const next = event.target.value as BusinessTransactionKind;
                setKind(next);
                if (next !== 'profit') setReinvested('');
                setError(null);
              }}
            >
              <option value="investment">Investment</option>
              <option value="profit">Profit earned</option>
              <option value="capital_withdrawal">Capital withdrawal</option>
            </select>
          </Field>
          <Field label="Member" htmlFor="txn-owner">
            <select
              id="txn-owner"
              className="input"
              value={owner}
              onChange={(event) => setOwner(event.target.value)}
            >
              <option value="">Unassigned</option>
              {ownerOptions.map((option) => (
                <option key={option.id} value={option.name}>
                  {option.name}
                </option>
              ))}
            </select>
          </Field>
          <Field
            label={
              kind === 'profit'
                ? 'Total profit (₹)'
                : kind === 'capital_withdrawal'
                  ? 'Withdrawal amount (₹)'
                  : 'Investment amount (₹)'
            }
            htmlFor="txn-amount"
          >
            <input
              id="txn-amount"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              placeholder={kind === 'profit' ? 'e.g. 200000' : kind === 'capital_withdrawal' ? 'e.g. 50000' : 'e.g. 1000000'}
              autoComplete="off"
              data-autofocus
            />
          </Field>
          <Field label="Date" htmlFor="txn-date">
            <input
              id="txn-date"
              className="input"
              type="date"
              value={onDate}
              onChange={(event) => setOnDate(event.target.value)}
            />
          </Field>
          {kind === 'profit' && (
            <Field
              label="Reinvested in business (₹)"
              htmlFor="txn-reinvested"
              hint="Left in the business. Leave blank if all of it was taken out."
            >
              <input
                id="txn-reinvested"
                className="input fig"
                type="text"
                inputMode="decimal"
                value={reinvested}
                onChange={(event) => setReinvested(event.target.value)}
                placeholder="e.g. 150000"
                autoComplete="off"
              />
            </Field>
          )}
          <Field label="Note" htmlFor="txn-note" hint="Optional." className={kind === 'profit' ? '' : 'span-2'}>
            <input
              id="txn-note"
              className="input"
              type="text"
              value={note}
              onChange={(event) => setNote(event.target.value)}
              placeholder="e.g. Q3 profit share"
              autoComplete="off"
            />
          </Field>
        </div>
        {kind === 'profit' && takenPaise !== null && (
          <p className="hint sheet-calc">
            Taken out by member: <strong className="fig">{formatInr(takenPaise)}</strong>
          </p>
        )}
        {error && <ErrorNote message={error} />}
        <div className="form-actions sheet-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Saving…' : initial ? 'Save changes' : 'Add transaction'}
          </button>
          <button type="button" className="btn-quiet" onClick={onClose} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
    </Sheet>
  );
}
