import { useEffect, useRef, useState, type FormEvent, type RefObject } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  api,
  errorMessage,
  type Loan,
  type LoanCreateInput,
  type LoanPayment,
  type LoanType,
} from '../api';
import { FormErrorSummary, FormSheet } from '../components/FormSheet';
import { LoanPaymentForm } from '../components/LoanPaymentForm';
import { scrollToTop } from '../focus';
import {
  ActionMenu,
  EmptyState,
  ErrorBlock,
  Field,
  Loading,
  Meter,
  Money,
  Notice,
  PageHead,
  Sheet,
  StatCard,
  Tabs,
  type TabOption,
} from '../components/ui';
import {
  IconChevronRight,
  IconCreditCard,
  IconList,
  IconLoans,
  IconPlus,
  IconTrendingUp,
} from '../components/icons';
import {
  addMonthsIso,
  currentMonthKolkata,
  formatInr,
  formatInrSummary,
  formatShortDate,
  rupeesToPaise,
  todayISO,
} from '../format';
import { formatMomComparison, previousMonthBaseline } from '../comparisons';
import { LOAN_TYPES, loanTypeLabel, statusLabel } from '../labels';
import {
  DEFAULT_LOAN_SORT,
  LOAN_SORT_OPTIONS,
  defaultLoanSortDirection,
  loanDueUrgency,
  loanRepaidPercent,
  sortLoans,
  toggleLoanSort,
  weightedInterestRate,
  type LoanSortKey,
  type LoanSortState,
} from '../loans';
import { useOwnerFilter } from '../ownerFilter';
import { tableColumnClass } from '../tableLayout';
import { useApi } from '../useApi';
import {
  focusInvalidField,
  invalidFieldProps,
  type FieldErrors,
} from '../formErrors';

type LoanTab = 'active' | 'closed' | 'all';
type PaymentDialogView = 'record' | 'history';

const EMPTY_COPY: Record<LoanTab, { title: string; body: string }> = {
  active: {
    title: 'No active loans yet',
    body: 'Add a loan to track its EMI, balance and payment schedule.',
  },
  closed: {
    title: 'No closed loans yet',
    body: 'Loans you close are kept here for your records.',
  },
  all: {
    title: 'No loans yet',
    body: 'Use Add loan to record a personal, shop or gold loan.',
  },
};

function repaidPercent(loan: Loan): number {
  return loanRepaidPercent(loan);
}

function LoanSortHeader({
  label,
  column,
  sort,
  align = 'text',
  onSort,
}: {
  label: string;
  column: LoanSortKey;
  sort: LoanSortState;
  align?: 'text' | 'num';
  onSort: (key: LoanSortKey) => void;
}) {
  const active = sort.key === column;
  const ariaSort = active
    ? sort.direction === 'asc'
      ? 'ascending'
      : 'descending'
    : 'none';
  return (
    <th scope="col" className={tableColumnClass(align)} aria-sort={ariaSort}>
      <button
        type="button"
        className={`sort-header-btn${active ? ' is-active' : ''}`}
        onClick={() => onSort(column)}
      >
        <span>{label}</span>
        <span className="sort-indicator" aria-hidden="true">
          {active ? (sort.direction === 'asc' ? '▲' : '▼') : '↕'}
        </span>
      </button>
    </th>
  );
}

function LoanDueDateCell({ loan }: { loan: Loan }) {
  if (loan.status !== 'active' || !loan.next_due_on) {
    return <span className="muted">—</span>;
  }
  const urgency = loanDueUrgency(loan);
  const dateClass = urgency.overdue
    ? 'due-overdue'
    : urgency.urgent
      ? 'due-soon'
      : '';
  return (
    <>
      <div className={`fig${dateClass ? ` ${dateClass}` : ''}`}>
        {formatShortDate(loan.next_due_on)}
      </div>
      {urgency.label && (
        <div className={`table-secondary-text loan-due-hint ${dateClass}`}>
          {urgency.label}
        </div>
      )}
    </>
  );
}

export default function LoansPage() {
  const { owner, view, viewId, defaultOwnerName } = useOwnerFilter();
  const ownerParam = owner ?? undefined;
  const viewParam = viewId ?? undefined;
  const viewKey = view ? `${view.id}:${view.members.join('|')}` : '';
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState<LoanTab>('active');
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState<LoanSortState>(DEFAULT_LOAN_SORT);
  const [showForm, setShowForm] = useState(params.get('new') === '1');
  const [notice, setNotice] = useState<string | null>(null);
  const [paymentDialog, setPaymentDialog] = useState<{
    loan: Loan;
    view: PaymentDialogView;
  } | null>(null);
  const addButtonRef = useRef<HTMLButtonElement>(null);
  const typeParam = params.get('type');
  const typeFilter: LoanType | 'all' = LOAN_TYPES.some((option) => option.value === typeParam)
    ? (typeParam as LoanType)
    : 'all';

  const { data: loans, loading, error, reload } = useApi(
    () => api.listLoans('all', ownerParam, undefined, viewParam),
    [ownerParam, viewParam, viewKey],
  );
  const loanTypeParam = typeFilter !== 'all' ? typeFilter : undefined;
  const { data: history } = useApi(
    () =>
      api.listHistory(
        ownerParam,
        viewParam,
        loanTypeParam ? { loanType: loanTypeParam } : undefined,
      ),
    [ownerParam, viewParam, viewKey, loanTypeParam],
  );

  // Open the form when the mobile "Add new" sheet sends us here with ?new=1.
  useEffect(() => {
    if (params.get('new') === '1') {
      setShowForm(true);
      setNotice(null);
    }
  }, [params]);

  const loansInType = (loans ?? []).filter(
    (loan) => typeFilter === 'all' || loan.type === typeFilter,
  );
  const activeLoans = loansInType.filter((loan) => loan.status === 'active');
  const closedLoans = loansInType.filter((loan) => loan.status === 'closed');
  const tabLoans = tab === 'active' ? activeLoans : tab === 'closed' ? closedLoans : loansInType;

  const q = search.trim().toLowerCase();
  const filtered = tabLoans.filter((loan) => {
    if (!q) return true;
    return [loan.name, loan.lender, loanTypeLabel(loan.type), loan.owner]
      .join(' ')
      .toLowerCase()
      .includes(q);
  });
  const visible = sortLoans(filtered, sort);

  function handleSort(key: LoanSortKey) {
    setSort((current) => toggleLoanSort(current, key));
  }

  const remainingTotal = activeLoans.reduce((sum, loan) => sum + loan.remaining_total_paise, 0);
  const principalOutstanding = activeLoans.reduce(
    (sum, loan) => sum + loan.outstanding_principal_paise,
    0,
  );
  const totalEmi = activeLoans.reduce((sum, loan) => sum + loan.emi_paise, 0);
  const avgInterestRate = weightedInterestRate(activeLoans);
  const loansBaseline = previousMonthBaseline(history ?? [], currentMonthKolkata());
  const debtMom = formatMomComparison(
    remainingTotal,
    loansBaseline?.liabilities_paise,
    loansBaseline?.month,
    false,
  );

  const tabOptions: TabOption<LoanTab>[] = [
    { value: 'active', label: loans ? `Active (${activeLoans.length})` : 'Active' },
    { value: 'closed', label: loans ? `Closed (${closedLoans.length})` : 'Closed' },
    { value: 'all', label: loans ? `All (${loansInType.length})` : 'All' },
  ];

  function clearNewParam() {
    if (!params.has('new')) return;
    const next = new URLSearchParams(params);
    next.delete('new');
    setParams(next, { replace: true });
  }

  function openForm() {
    setNotice(null);
    setShowForm(true);
    scrollToTop();
  }

  function closeForm() {
    setShowForm(false);
    clearNewParam();
  }

  function handleCreated(loan: Loan) {
    setShowForm(false);
    const next = new URLSearchParams(params);
    next.delete('new');
    if (typeFilter !== 'all' && loan.type !== typeFilter) next.delete('type');
    setParams(next, { replace: true });
    setNotice(`${loan.name} added.`);
    if (tab !== 'active') setTab('active');
    reload();
  }

  function changeType(value: string) {
    const next = new URLSearchParams(params);
    if (value === 'all') next.delete('type');
    else next.set('type', value);
    next.delete('new');
    setParams(next, { replace: true });
    setNotice(null);
  }

  function clearLoanFilters() {
    setSearch('');
    const hasActive = (loans ?? []).some((loan) => loan.status === 'active');
    setTab(hasActive ? 'active' : 'all');
    changeType('all');
    setNotice(null);
  }

  function showAllLoans() {
    setSearch('');
    setTab('all');
    changeType('all');
    setNotice(null);
  }

  function openPayment(loan: Loan, view: PaymentDialogView) {
    setNotice(null);
    setShowForm(false);
    setPaymentDialog({ loan, view });
  }

  const hasAnyLoans = (loans ?? []).length > 0;
  const hasLoanFilters = q !== '' || typeFilter !== 'all';
  const empty = EMPTY_COPY[tab];
  const emptyTitle =
    q && visible.length === 0 && tabLoans.length > 0
      ? 'No loans match your search'
      : tabLoans.length === 0 && typeFilter !== 'all'
        ? `No ${tab === 'all' ? '' : `${tab} `}${loanTypeLabel(typeFilter).toLowerCase()} loans`
        : empty.title;
  const emptyBody =
    q && visible.length === 0 && tabLoans.length > 0
      ? 'Try a different name, lender or loan type.'
      : tabLoans.length === 0 && typeFilter !== 'all'
        ? `No ${loanTypeLabel(typeFilter).toLowerCase()} loans match this filter. Choose All types to see everything.`
        : empty.body;
  const subtitleParts = loans
    ? [
        `${activeLoans.length} active ${activeLoans.length === 1 ? 'loan' : 'loans'}`,
        `${closedLoans.length} closed`,
        typeFilter === 'all' ? null : `${loanTypeLabel(typeFilter)} loans`,
        view ? `${view.name} (${view.members.join(' + ')})` : owner ? `${owner}'s loans` : null,
      ].filter(Boolean)
    : [];

  return (
    <div className="page loans-page">
      <PageHead
        title="Loans"
        sub={subtitleParts.join(' · ')}
        actions={
          <button ref={addButtonRef} type="button" className="btn" onClick={openForm}>
            <IconPlus size={16} /> Add loan
          </button>
        }
      />

      {notice && <Notice>{notice}</Notice>}

      {showForm && (
        <AddLoanForm
          defaultOwner={defaultOwnerName}
          defaultType={typeFilter === 'all' ? 'personal' : typeFilter}
          returnFocusRef={addButtonRef}
          onCreated={handleCreated}
          onCancel={closeForm}
        />
      )}

      {loading && !loans ? (
        <Loading label="Loading loans…" />
      ) : error ? (
        <ErrorBlock message={error} onRetry={reload} />
      ) : loans ? (
        <>
          <div className="summary-cards summary-cards-4">
            <StatCard
              label="Remaining total"
              value={formatInrSummary(remainingTotal)}
              hint={
                debtMom.hint ? (
                  <span title={debtMom.title}>{debtMom.hint}</span>
                ) : (
                  `Outstanding Principal ${formatInrSummary(principalOutstanding)}`
                )
              }
              hintTone={debtMom.hint ? debtMom.hintTone : 'muted'}
              icon={<IconCreditCard size={20} />}
              tone="red"
            />
            <StatCard
              label="Monthly EMI"
              value={formatInrSummary(totalEmi)}
              icon={<IconLoans size={20} />}
              tone="blue"
            />
            <StatCard
              label="Weighted rate"
              value={avgInterestRate !== null ? `${avgInterestRate.toFixed(2)}%` : '—'}
              hint="Weighted by outstanding p.a."
              icon={<IconTrendingUp size={20} />}
              tone="blue"
            />
            <StatCard
              label="Active loans"
              value={activeLoans.length}
              icon={<IconLoans size={20} />}
              tone="blue"
            />
          </div>

          <div className="filter-bar">
            <Tabs
              label="Loan status"
              value={tab}
              options={tabOptions}
              onChange={(value) => {
                setTab(value);
                setNotice(null);
              }}
              className="filter-tabs"
            />
            <div className="filter-controls">
              <label className="search-field">
                <span className="sr-only">Search loans</span>
                <input
                  type="search"
                  className="input"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="Search loans…"
                  aria-label="Search loans"
                />
              </label>
              <label className="status-select-wrap">
                <span className="sr-only">Loan type</span>
                <select
                  className="input"
                  value={typeFilter}
                  onChange={(event) => changeType(event.target.value)}
                  aria-label="Filter loans by type"
                >
                  <option value="all">All types</option>
                  {LOAN_TYPES.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              <div className="loans-mobile-sort">
                <label className="status-select-wrap">
                  <span className="sr-only">Sort by</span>
                  <select
                    className="input"
                    value={sort.key}
                    onChange={(event) => {
                      const nextKey = event.target.value as LoanSortKey;
                      setSort({ key: nextKey, direction: defaultLoanSortDirection(nextKey) });
                    }}
                    aria-label="Sort loans by"
                  >
                    {LOAN_SORT_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        Sort: {option.label}
                      </option>
                    ))}
                  </select>
                </label>
                <button
                  type="button"
                  className="btn-outline btn-sm loans-sort-dir-btn"
                  aria-label={`Sort direction: ${sort.direction === 'asc' ? 'ascending' : 'descending'}. Toggle direction.`}
                  onClick={() =>
                    setSort((current) => ({
                      ...current,
                      direction: current.direction === 'asc' ? 'desc' : 'asc',
                    }))
                  }
                >
                  {sort.direction === 'asc' ? '▲' : '▼'}
                </button>
              </div>
            </div>
          </div>

          {visible.length === 0 ? (
            <div className="card empty-card">
              <EmptyState
                title={emptyTitle}
                action={hasAnyLoans ? undefined : { label: 'Add loan', onClick: openForm }}
                secondaryAction={
                  hasAnyLoans && hasLoanFilters
                    ? { label: 'Clear filters', onClick: clearLoanFilters }
                    : hasAnyLoans && tab !== 'all'
                      ? { label: 'Show all loans', onClick: showAllLoans }
                      : undefined
                }
              >
                {emptyBody}
              </EmptyState>
            </div>
          ) : (
            <>
              <div
                className="table-card desktop-only"
                role="region"
                aria-label="Loans table"
                tabIndex={0}
              >
                <table className="data-table loans-table">
                  <thead>
                    <tr>
                      <LoanSortHeader
                        label="Loan"
                        column="name"
                        sort={sort}
                        onSort={handleSort}
                      />
                      <LoanSortHeader
                        label="Lender / type"
                        column="lender"
                        sort={sort}
                        onSort={handleSort}
                      />
                      <LoanSortHeader
                        label="Outstanding"
                        column="outstanding"
                        align="num"
                        sort={sort}
                        onSort={handleSort}
                      />
                      <LoanSortHeader
                        label="EMI"
                        column="emi"
                        align="num"
                        sort={sort}
                        onSort={handleSort}
                      />
                      <LoanSortHeader
                        label="Due date"
                        column="due"
                        align="num"
                        sort={sort}
                        onSort={handleSort}
                      />
                      <LoanSortHeader
                        label="Progress"
                        column="progress"
                        sort={sort}
                        onSort={handleSort}
                      />
                      <LoanSortHeader
                        label="Last payment / closed"
                        column="last_payment"
                        align="num"
                        sort={sort}
                        onSort={handleSort}
                      />
                      <th scope="col" className={tableColumnClass('actions')}>
                        <span className="sr-only">Actions</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {visible.map((loan) => (
                      <tr key={loan.id}>
                        <td>
                          <Link to={`/loans/${loan.id}`} className="table-primary-link">
                            {loan.name}
                          </Link>
                          {loan.status !== 'active' && (
                            <span className="tag tag-gap">{statusLabel(loan.status)}</span>
                          )}
                        </td>
                        <td className="muted">
                          {loan.lender ? `${loan.lender} · ` : ''}
                          {loanTypeLabel(loan.type)}
                        </td>
                        <td className="num fig strong">
                          {loan.status === 'active' ? (
                            formatInrSummary(loan.remaining_total_paise)
                          ) : (
                            <span className="muted">Closed</span>
                          )}
                        </td>
                        <td className="num fig">
                          {loan.status === 'active' && loan.emi_paise > 0 ? (
                            formatInrSummary(loan.emi_paise)
                          ) : (
                            <span className="muted">—</span>
                          )}
                        </td>
                        <td className={tableColumnClass('num')}>
                          <LoanDueDateCell loan={loan} />
                        </td>
                        <td>
                          <LoanProgress loan={loan} />
                        </td>
                        <td className={tableColumnClass('num')}>
                          {loan.status === 'closed' ? (
                            <>
                              <div className="fig">
                                {loan.closed_on || loan.last_payment_on ? (
                                  formatShortDate(loan.closed_on ?? loan.last_payment_on)
                                ) : (
                                  <span className="muted">—</span>
                                )}
                              </div>
                              <div className="table-secondary-text">Closed</div>
                            </>
                          ) : loan.last_payment_on ? (
                            <span className="fig">{formatShortDate(loan.last_payment_on)}</span>
                          ) : (
                            <span className="muted">No payments</span>
                          )}
                        </td>
                        <td className="cell-actions">
                          {loan.status === 'active' && (
                            <button
                              type="button"
                              className="btn-outline btn-sm record-payment-btn"
                              aria-label={`Record payment for ${loan.name}`}
                              onClick={() => openPayment(loan, 'record')}
                            >
                              Record payment
                            </button>
                          )}
                          <ActionMenu
                            label={`Actions for ${loan.name}`}
                            actions={[
                              {
                                label: 'View details',
                                icon: <IconChevronRight size={15} />,
                                to: `/loans/${loan.id}`,
                              },
                              {
                                label: 'View payment history',
                                icon: <IconList size={15} />,
                                onSelect: () => openPayment(loan, 'history'),
                              },
                            ]}
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="mobile-card-list loans-mobile-list">
                {visible.map((loan) => (
                  <LoanMobileCard
                    key={loan.id}
                    loan={loan}
                    onOpenPayment={openPayment}
                  />
                ))}
              </div>
            </>
          )}

          <button type="button" className="fab" onClick={openForm} aria-label="Add loan">
            <IconPlus size={24} />
          </button>
        </>
      ) : null}

      {paymentDialog && (
        <PaymentDialog
          key={`${paymentDialog.loan.id}:${paymentDialog.view}:${paymentDialog.loan.remaining_total_paise}`}
          loan={paymentDialog.loan}
          view={paymentDialog.view}
          onClose={() => setPaymentDialog(null)}
          onDone={(message) => {
            setPaymentDialog(null);
            setNotice(message);
            setTab(paymentDialog.loan.status === 'active' ? 'active' : 'all');
            reload();
          }}
        />
      )}
    </div>
  );
}

function LoanProgress({ loan }: { loan: Loan }) {
  const pct = repaidPercent(loan);
  const label = `${Math.round(pct)}%`;
  return (
    <div className="loan-progress" title={`${label} repaid`}>
      <Meter value={pct} label={`${label} repaid`} />
      <span className="fig loan-progress-pct">{label}</span>
    </div>
  );
}

function LoanMobileCard({
  loan,
  onOpenPayment,
}: {
  loan: Loan;
  onOpenPayment: (loan: Loan, view: PaymentDialogView) => void;
}) {
  const isActive = loan.status === 'active';
  const pct = repaidPercent(loan);
  const urgency = loanDueUrgency(loan);
  const dueClass = urgency.overdue ? 'due-overdue' : urgency.urgent ? 'due-soon' : '';
  return (
    <div className="mobile-card loan-mobile-card">
      <Link to={`/loans/${loan.id}`} className="mobile-card-row">
        <div className="mobile-card-main">
          <div className="mobile-card-title">{loan.name}</div>
          {isActive && loan.emi_paise > 0 && (
            <div className="mobile-card-meta">
              EMI {formatInrSummary(loan.emi_paise)} · {Math.round(pct)}%
            </div>
          )}
          {isActive && loan.next_due_on && (
            <div className={`mobile-card-meta${dueClass ? ` ${dueClass}` : ''}`}>
              Due {formatShortDate(loan.next_due_on)}
              {urgency.label ? ` · ${urgency.label}` : ''}
            </div>
          )}
          {!isActive && (
            <div className="mobile-card-meta">
              Closed{loan.closed_on ? ` ${formatShortDate(loan.closed_on)}` : ' loan'}
            </div>
          )}
          {isActive && (
            <div className="mobile-card-meta">
              Last payment{' '}
              {loan.last_payment_on ? formatShortDate(loan.last_payment_on) : 'not recorded'}
            </div>
          )}
        </div>
        <div className="mobile-card-side">
          <div className="mobile-card-value fig">
            {isActive ? (
              <Money value={formatInrSummary(loan.remaining_total_paise)} />
            ) : (
              'Closed'
            )}
          </div>
        </div>
        <IconChevronRight size={18} className="mobile-card-chevron" />
      </Link>
      <div className="loan-mobile-progress">
        <Meter value={pct} label={`${Math.round(pct)}% repaid`} />
      </div>
      <div className="mobile-card-actions">
        {isActive ? (
          <button
            type="button"
            className="btn-outline btn-sm record-payment-btn"
            aria-label={`Record payment for ${loan.name}`}
            onClick={() => onOpenPayment(loan, 'record')}
          >
            Record payment
          </button>
        ) : (
          <span className="muted small">No further payments</span>
        )}
        <ActionMenu
          label={`Actions for ${loan.name}`}
          actions={[
            {
              label: 'View details',
              icon: <IconChevronRight size={15} />,
              to: `/loans/${loan.id}`,
            },
            {
              label: 'View payment history',
              icon: <IconList size={15} />,
              onSelect: () => onOpenPayment(loan, 'history'),
            },
          ]}
        />
      </div>
    </div>
  );
}

function PaymentDialog({
  loan,
  view,
  onClose,
  onDone,
}: {
  loan: Loan;
  view: PaymentDialogView;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const canMarkEmi = loan.status === 'active' && loan.tenure_months > 0 && loan.emi_paise > 0;
  const { data: payments, loading, error, reload } = useApi<LoanPayment[]>(
    () => (view === 'history' ? api.listLoanPayments(loan.id) : Promise.resolve([])),
    [loan.id, view],
  );

  if (view === 'history') {
    const ordered = [...(payments ?? [])].sort((a, b) => {
      const byDate = b.on.localeCompare(a.on);
      return byDate !== 0 ? byDate : b.id - a.id;
    });
    return (
      <Sheet open title={`Payment history · ${loan.name}`} onClose={onClose} size="wide">
        {loading && !payments && <Loading label="Loading payments…" />}
        {error && <ErrorBlock message={error} onRetry={reload} />}
        {payments && payments.length === 0 && (
          <EmptyState title="No payments recorded yet">
            Payments and prepayments recorded for this loan will appear here.
          </EmptyState>
        )}
        {payments && payments.length > 0 && (
          <>
            <p className="sheet-lede">
              {ordered.length} {ordered.length === 1 ? 'payment' : 'payments'} recorded for{' '}
              {loan.name}.
            </p>
            <div
              className="table-scroll history-table-wrap"
              role="region"
              aria-label="Loan payment history"
              tabIndex={0}
            >
              <table className="data-table payment-history-table">
                <thead>
                  <tr>
                    <th scope="col">Date</th>
                    <th scope="col" className="num">Amount</th>
                    <th scope="col" className="num">Principal</th>
                    <th scope="col" className="num">Interest</th>
                    <th scope="col">Type</th>
                  </tr>
                </thead>
                <tbody>
                  {ordered.map((payment) => (
                    <tr key={payment.id}>
                      <td>{formatShortDate(payment.on)}</td>
                      <td className="num fig strong">{formatInr(payment.amount_paise)}</td>
                      <td className="num fig">{formatInr(payment.principal_paise)}</td>
                      <td className="num fig">{formatInr(payment.interest_paise)}</td>
                      <td>
                        {payment.is_prepayment ? 'Prepayment' : 'Payment'}
                        {payment.note && (
                          <div className="muted small payment-note">{payment.note}</div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </Sheet>
    );
  }

  return (
    <Sheet
      open
      title="Record payment"
      subtitle={`${loan.name} · Outstanding ${formatInr(loan.remaining_total_paise)}`}
      onClose={onClose}
    >
      <LoanPaymentForm
        loan={loan}
        canMarkEmi={canMarkEmi}
        idPrefix="dialog-payment"
        variant="sheet"
        autoFocusAmount={!canMarkEmi}
        onCancel={onClose}
        onEmiPaid={onDone}
        onCustomPaid={onDone}
      />
    </Sheet>
  );
}

type LoanErrors = {
  name: string;
  principal: string;
  rate: string;
  tenure: string;
  emi: string;
  openingPaid: string;
  goldStart: string;
  goldClosing: string;
  grossWeight: string;
};

const LOAN_ERROR_ORDER: readonly (keyof LoanErrors)[] = [
  'name',
  'principal',
  'goldStart',
  'goldClosing',
  'rate',
  'tenure',
  'emi',
  'openingPaid',
  'grossWeight',
];

function AddLoanForm({
  defaultOwner,
  defaultType,
  returnFocusRef,
  onCreated,
  onCancel,
}: {
  defaultOwner: string;
  defaultType: LoanType;
  returnFocusRef?: RefObject<HTMLElement | null>;
  onCreated: (loan: Loan) => void;
  onCancel: () => void;
}) {
  const [type, setType] = useState<LoanType>(defaultType);
  const [name, setName] = useState('');
  const [lender, setLender] = useState('');
  const [owner, setOwner] = useState(defaultOwner);
  const [principal, setPrincipal] = useState('');
  const [rate, setRate] = useState('');
  const [tenure, setTenure] = useState('');
  const [emi, setEmi] = useState('');
  const [firstDue, setFirstDue] = useState('');
  const [openingPaid, setOpeningPaid] = useState('');
  const defaultStart = todayISO();
  const [goldStart, setGoldStart] = useState(defaultStart);
  const [goldClosing, setGoldClosing] = useState(() => addMonthsIso(defaultStart, 11));
  const [loanAccountId, setLoanAccountId] = useState('');
  const [grossWeight, setGrossWeight] = useState('');
  const [errors, setErrors] = useState<FieldErrors<keyof LoanErrors>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const isGold = type === 'gold';
  const { data: owners } = useApi(() => api.listOwners(), []);
  const fieldIds: Record<keyof LoanErrors, string> = {
    name: 'loan-name',
    principal: 'loan-principal',
    rate: isGold ? 'loan-gold-rate' : 'loan-rate',
    tenure: 'loan-tenure',
    emi: 'loan-emi',
    openingPaid: 'loan-opening-paid',
    goldStart: 'loan-gold-start',
    goldClosing: 'loan-gold-closing',
    grossWeight: 'loan-gross-weight',
  };

  function changeGoldStart(value: string) {
    setGoldStart(value);
    // Typical gold loan closes 11 months after pledging; closing date stays editable.
    if (value) setGoldClosing(addMonthsIso(value, 11));
  }

  function clearFieldError(field: keyof LoanErrors) {
    setErrors((current) => (current[field] ? { ...current, [field]: undefined } : current));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const trimmedName = name.trim();
    const principalPaise = rupeesToPaise(principal);
    const rateText = rate.trim();
    const nextErrors: FieldErrors<keyof LoanErrors> = {};
    if (!trimmedName) nextErrors.name = 'Enter a name for the loan.';
    if (principalPaise === null || principalPaise <= 0) {
      nextErrors.principal = 'Enter the loan principal in rupees, for example 500000.';
    }
    if (!/^\d+(\.\d+)?$/.test(rateText)) {
      nextErrors.rate = 'Enter the annual interest rate as a number, for example 9.5.';
    }

    let tenureMonths = 0;
    let emiPaise: number | undefined;
    let openingPaidCount: number | undefined;
    let grossWeightValue: number | undefined;
    if (isGold) {
      if (!goldStart) nextErrors.goldStart = 'Enter the start (pledging) date.';
      if (!goldClosing) nextErrors.goldClosing = 'Enter the closing date.';
      if (goldStart && goldClosing && goldClosing <= goldStart) {
        nextErrors.goldClosing = 'Closing date must be after the start date.';
      }
      if (grossWeight.trim() !== '') {
        if (!/^\d+(\.\d+)?$/.test(grossWeight.trim()) || Number(grossWeight.trim()) <= 0) {
          nextErrors.grossWeight =
            'Enter the gross weight in grams as a positive number, or leave it blank.';
        } else {
          grossWeightValue = Number(grossWeight.trim());
        }
      }
    } else {
      const tenureText = tenure.trim();
      if (!/^\d+$/.test(tenureText) || Number(tenureText) < 1) {
        nextErrors.tenure = 'Enter the tenure in months as a whole number, for example 24.';
      } else {
        tenureMonths = Number(tenureText);
      }
      if (emi.trim() !== '') {
        const parsedEmi = rupeesToPaise(emi);
        if (parsedEmi === null || parsedEmi <= 0) {
          nextErrors.emi = 'Enter the EMI in rupees, or leave it blank to calculate it.';
        } else {
          emiPaise = parsedEmi;
        }
      }
      if (openingPaid.trim() !== '') {
        if (!/^\d+$/.test(openingPaid.trim())) {
          nextErrors.openingPaid =
            'Enter the number of EMIs already paid as a whole number, or leave it blank.';
        } else {
          openingPaidCount = Number(openingPaid.trim());
          if (tenureMonths > 0 && openingPaidCount >= tenureMonths) {
            nextErrors.openingPaid =
              'EMIs already paid must be less than the tenure. A fully paid loan is closed.';
          }
        }
      }
    }

    if (Object.values(nextErrors).some(Boolean)) {
      setErrors(nextErrors);
      setError(null);
      window.requestAnimationFrame(() =>
        focusInvalidField(nextErrors, LOAN_ERROR_ORDER, fieldIds),
      );
      return;
    }
    setErrors({});

    const body: LoanCreateInput = {
      type,
      name: trimmedName,
      principal_paise: principalPaise ?? 0,
      annual_rate_pct: rateText,
      tenure_months: 0,
    };
    if (lender.trim()) body.lender = lender.trim();
    if (owner) body.owner = owner;

    if (isGold) {
      body.start_on = goldStart;
      body.maturity_on = goldClosing;
      const collateral: Record<string, unknown> = {};
      if (loanAccountId.trim()) collateral.loan_id = loanAccountId.trim();
      if (grossWeightValue !== undefined) collateral.gross_weight_g = grossWeightValue;
      if (Object.keys(collateral).length > 0) body.collateral = collateral;
    } else {
      body.tenure_months = tenureMonths;
      if (emiPaise !== undefined) body.emi_paise = emiPaise;
      if (firstDue) body.first_due_on = firstDue;
      if (openingPaidCount !== undefined) body.opening_paid_instalments = openingPaidCount;
    }

    setBusy(true);
    setError(null);
    try {
      const created = await api.createLoan(body);
      onCreated(created);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <FormSheet
      open
      title="Add loan"
      intro="Record a personal, shop, gold or other loan. EMIs are calculated from principal, rate and tenure; for a loan already running, enter the EMIs already paid (or leave it blank to count past due dates). Gold loans are bullet loans with a pledging date and a closing date."
      onClose={onCancel}
      onSubmit={handleSubmit}
      busy={busy}
      submitLabel="Add loan"
      busyLabel="Adding loan…"
      errorSummary={<FormErrorSummary errors={errors} serverError={error} />}
      returnFocusRef={returnFocusRef}
    >
      <section className="edit-form-section">
        <div className="form-grid">
          <Field
            label="Type"
            htmlFor="loan-type"
            hint={
              isGold
                ? 'Gold loans are bullet loans: no EMI schedule. Closing date defaults to 11 months after pledging.'
                : undefined
            }
          >
            <select
              id="loan-type"
              className="input"
              value={type}
              onChange={(event) => {
                setType(event.target.value as LoanType);
                setErrors({});
              }}
            >
              {LOAN_TYPES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Loan name" htmlFor="loan-name" error={errors.name}>
            <input
              id="loan-name"
              className="input"
              type="text"
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                clearFieldError('name');
              }}
              placeholder="e.g. Shop loan"
              autoComplete="off"
              {...invalidFieldProps('loan-name', errors.name)}
            />
          </Field>
          <Field label="Lender" htmlFor="loan-lender" hint="Optional.">
            <input
              id="loan-lender"
              className="input"
              type="text"
              value={lender}
              onChange={(event) => setLender(event.target.value)}
              placeholder="e.g. HDFC Bank"
              autoComplete="off"
            />
          </Field>
          <Field label="Family member" htmlFor="loan-owner" hint="Whose loan this is. Add family members in Settings.">
            <select
              id="loan-owner"
              className="input"
              value={owner}
              onChange={(event) => setOwner(event.target.value)}
            >
              <option value="">Unassigned</option>
              {(owners ?? [])
                .filter((option) => option.active)
                .map((option) => (
                  <option key={option.id} value={option.name}>
                    {option.name}
                  </option>
                ))}
            </select>
          </Field>
          <Field label="Principal (₹)" htmlFor="loan-principal" error={errors.principal}>
            <input
              id="loan-principal"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={principal}
              onChange={(event) => {
                setPrincipal(event.target.value);
                clearFieldError('principal');
              }}
              placeholder="e.g. 500000"
              autoComplete="off"
              {...invalidFieldProps('loan-principal', errors.principal)}
            />
          </Field>

          {!isGold && (
            <>
              <Field label="Annual interest rate (% p.a.)" htmlFor="loan-rate" error={errors.rate}>
                <input
                  id="loan-rate"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={rate}
                  onChange={(event) => {
                    setRate(event.target.value);
                    clearFieldError('rate');
                  }}
                  placeholder="e.g. 9.5"
                  autoComplete="off"
                  {...invalidFieldProps('loan-rate', errors.rate)}
                />
              </Field>
              <Field label="Tenure (months)" htmlFor="loan-tenure" error={errors.tenure}>
                <input
                  id="loan-tenure"
                  className="input fig"
                  type="text"
                  inputMode="numeric"
                  value={tenure}
                  onChange={(event) => {
                    setTenure(event.target.value);
                    clearFieldError('tenure');
                  }}
                  placeholder="e.g. 24"
                  autoComplete="off"
                  {...invalidFieldProps('loan-tenure', errors.tenure)}
                />
              </Field>
              <Field
                label="EMI (₹)"
                htmlFor="loan-emi"
                hint="Optional. Leave blank to let the ledger calculate it."
                error={errors.emi}
              >
                <input
                  id="loan-emi"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={emi}
                  onChange={(event) => {
                    setEmi(event.target.value);
                    clearFieldError('emi');
                  }}
                  placeholder="Calculated automatically"
                  autoComplete="off"
                  {...invalidFieldProps('loan-emi', errors.emi)}
                />
              </Field>
              <Field label="First EMI due on" htmlFor="loan-first-due" hint="Optional.">
                <input
                  id="loan-first-due"
                  className="input"
                  type="date"
                  value={firstDue}
                  onChange={(event) => setFirstDue(event.target.value)}
                />
              </Field>
              <Field
                label="EMIs already paid"
                htmlFor="loan-opening-paid"
                hint="For loans already running. Leave blank to count EMIs whose due date has passed."
                error={errors.openingPaid}
              >
                <input
                  id="loan-opening-paid"
                  className="input fig"
                  type="text"
                  inputMode="numeric"
                  value={openingPaid}
                  onChange={(event) => {
                    setOpeningPaid(event.target.value);
                    clearFieldError('openingPaid');
                  }}
                  placeholder="e.g. 12"
                  autoComplete="off"
                  {...invalidFieldProps('loan-opening-paid', errors.openingPaid)}
                />
              </Field>
            </>
          )}

          {isGold && (
            <>
              <Field label="Start date (pledging)" htmlFor="loan-gold-start" error={errors.goldStart}>
                <input
                  id="loan-gold-start"
                  className="input"
                  type="date"
                  value={goldStart}
                  onChange={(event) => {
                    changeGoldStart(event.target.value);
                    clearFieldError('goldStart');
                    clearFieldError('goldClosing');
                  }}
                  {...invalidFieldProps('loan-gold-start', errors.goldStart)}
                />
              </Field>
              <Field
                label="Closing date"
                htmlFor="loan-gold-closing"
                hint="Usually 11 months from the start date. You can change it."
                error={errors.goldClosing}
              >
                <input
                  id="loan-gold-closing"
                  className="input"
                  type="date"
                  value={goldClosing}
                  onChange={(event) => {
                    setGoldClosing(event.target.value);
                    clearFieldError('goldClosing');
                  }}
                  {...invalidFieldProps('loan-gold-closing', errors.goldClosing)}
                />
              </Field>
              <Field
                label="Annual interest rate (% p.a.)"
                htmlFor="loan-gold-rate"
                hint="Interest rate charged on the gold loan."
                error={errors.rate}
              >
                <input
                  id="loan-gold-rate"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={rate}
                  onChange={(event) => {
                    setRate(event.target.value);
                    clearFieldError('rate');
                  }}
                  placeholder="e.g. 11.5"
                  autoComplete="off"
                  {...invalidFieldProps('loan-gold-rate', errors.rate)}
                />
              </Field>
              <Field
                label="Loan / account ID"
                htmlFor="loan-account-id"
                hint="As printed on the bank receipt."
              >
                <input
                  id="loan-account-id"
                  className="input"
                  type="text"
                  value={loanAccountId}
                  onChange={(event) => setLoanAccountId(event.target.value)}
                  placeholder="e.g. 1234567890"
                  autoComplete="off"
                />
              </Field>
              <Field
                label="Gross weight (g)"
                htmlFor="loan-gross-weight"
                hint="Weight of the gold pledged."
                error={errors.grossWeight}
              >
                <input
                  id="loan-gross-weight"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={grossWeight}
                  onChange={(event) => {
                    setGrossWeight(event.target.value);
                    clearFieldError('grossWeight');
                  }}
                  placeholder="e.g. 50"
                  autoComplete="off"
                  {...invalidFieldProps('loan-gross-weight', errors.grossWeight)}
                />
              </Field>
            </>
          )}
        </div>
      </section>
    </FormSheet>
  );
}
