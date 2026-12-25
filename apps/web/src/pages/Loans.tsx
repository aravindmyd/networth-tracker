import { useEffect, useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  api,
  errorMessage,
  type Loan,
  type LoanCreateInput,
  type LoanType,
} from '../api';
import {
  EmptyState,
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Meter,
  Notice,
  PageHead,
  Tabs,
  type TabOption,
} from '../components/ui';
import { addMonthsIso, formatDate, formatInr, formatRateNumber, rupeesToPaise, todayISO } from '../format';
import { LOAN_TYPES, loanTypeLabel } from '../labels';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';

type LoanTab = 'active' | 'closed' | 'all';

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

export default function LoansPage() {
  const { owner, view, viewId, defaultOwnerName } = useOwnerFilter();
  const ownerParam = owner ?? undefined;
  const viewParam = viewId ?? undefined;
  const viewKey = view ? `${view.id}:${view.members.join('|')}` : '';
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState<LoanTab>('active');
  const [showForm, setShowForm] = useState(params.get('new') === '1');
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmEmiLoan, setConfirmEmiLoan] = useState<Loan | null>(null);
  const [emiBusy, setEmiBusy] = useState(false);
  const [emiError, setEmiError] = useState<string | null>(null);
  const typeParam = params.get('type');
  const typeFilter: LoanType | 'all' = LOAN_TYPES.some((option) => option.value === typeParam)
    ? (typeParam as LoanType)
    : 'all';
  const { data: loans, loading, error, reload } = useApi(
    () =>
      api.listLoans(
        'all',
        ownerParam,
        typeFilter === 'all' ? undefined : typeFilter,
        viewParam,
      ),
    [ownerParam, typeFilter, viewParam, viewKey],
  );

  // Open the form when the mobile "Add new" sheet sends us here with ?new=1.
  useEffect(() => {
    if (params.get('new') === '1') {
      setShowForm(true);
      setNotice(null);
    }
  }, [params]);

  const activeLoans = loans?.filter((loan) => loan.status === 'active') ?? [];
  const closedLoans = loans?.filter((loan) => loan.status === 'closed') ?? [];
  const visible = tab === 'active' ? activeLoans : tab === 'closed' ? closedLoans : (loans ?? []);

  const remainingTotal = activeLoans.reduce((sum, loan) => sum + loan.remaining_total_paise, 0);
  const principalOutstanding = activeLoans.reduce(
    (sum, loan) => sum + loan.outstanding_principal_paise,
    0,
  );
  const totalEmi = activeLoans.reduce((sum, loan) => sum + loan.emi_paise, 0);

  const tabOptions: TabOption<LoanTab>[] = [
    { value: 'active', label: loans ? `Active (${activeLoans.length})` : 'Active' },
    { value: 'closed', label: loans ? `Closed (${closedLoans.length})` : 'Closed' },
    { value: 'all', label: loans ? `All (${loans.length})` : 'All' },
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
  }

  function closeForm() {
    setShowForm(false);
    clearNewParam();
  }

  function handleCreated(loan: Loan) {
    setShowForm(false);
    const next = new URLSearchParams(params);
    next.delete('new');
    if (typeFilter !== 'all' && loan.type !== typeFilter) {
      // The new loan is outside the current type filter; show it by clearing the filter.
      next.delete('type');
    }
    setParams(next, { replace: true });
    setNotice(`${loan.name} added.`);
    if (tab !== 'active') setTab('active');
    reload();
  }

  function changeType(value: string) {
    const next = new URLSearchParams(params);
    if (value === 'all') next.delete('type');
    else next.set('type', value);
    setParams(next, { replace: true });
    setNotice(null);
  }

  function startMarkEmiPaid(loanToPay: Loan) {
    setNotice(null);
    setEmiError(null);
    setShowForm(false);
    setConfirmEmiLoan(loanToPay);
    window.scrollTo(0, 0);
  }

  async function markEmiPaid(loanToPay: Loan) {
    if (emiBusy) return;
    setEmiBusy(true);
    setEmiError(null);
    setNotice(null);
    try {
      const payment = await api.markEmiPaid(loanToPay.id);
      setConfirmEmiLoan(null);
      setNotice(`EMI of ${formatInr(payment.amount_paise)} marked paid for ${loanToPay.name}.`);
      reload();
    } catch (err) {
      setEmiError(errorMessage(err));
    } finally {
      setEmiBusy(false);
    }
  }

  const empty = EMPTY_COPY[tab];
  const emptyTitle =
    typeFilter === 'all'
      ? empty.title
      : `No ${tab === 'all' ? '' : `${tab} `}${loanTypeLabel(typeFilter).toLowerCase()} loans`;
  const emptyBody =
    typeFilter === 'all'
      ? empty.body
      : `No ${loanTypeLabel(typeFilter).toLowerCase()} loans match this filter. Choose All types to see everything.`;
  const subtitleParts = loans
    ? [
        `${activeLoans.length} active, ${closedLoans.length} closed`,
        typeFilter === 'all' ? null : `${loanTypeLabel(typeFilter)} loans`,
        view
          ? `${view.name} (${view.members.join(' + ')})`
          : owner
            ? `${owner}'s loans`
            : null,
      ].filter(Boolean)
    : [];

  return (
    <div className="page">
      <PageHead
        title="Loans"
        sub={loans ? subtitleParts.join(' · ') : undefined}
        actions={
          showForm ? (
            <button type="button" className="btn-quiet" onClick={closeForm}>
              Close form
            </button>
          ) : (
            <button type="button" className="btn" onClick={openForm}>
              Add loan
            </button>
          )
        }
      />

      {notice && <Notice>{notice}</Notice>}

      {confirmEmiLoan && (
        <section className="panel">
          <h2 className="serif">Mark EMI paid?</h2>
          <p className="panel-intro">
            Record the next EMI of{' '}
            <span className="fig">{formatInr(confirmEmiLoan.emi_paise)}</span> for{' '}
            {confirmEmiLoan.name} as paid today, using the scheduled principal and interest split.
          </p>
          {emiError && <ErrorNote message={emiError} />}
          <div className="form-actions">
            <button
              type="button"
              className="btn"
              onClick={() => void markEmiPaid(confirmEmiLoan)}
              disabled={emiBusy}
            >
              {emiBusy ? 'Recording…' : 'Confirm EMI paid'}
            </button>
            <button
              type="button"
              className="btn-quiet"
              onClick={() => {
                setConfirmEmiLoan(null);
                setEmiError(null);
              }}
              disabled={emiBusy}
            >
              Cancel
            </button>
          </div>
        </section>
      )}

      {loans && (
        <section className="section section-flush">
          <div className="stat-strip stat-strip-3">
            <div className="stat">
              <div className="label muted">Remaining total</div>
              <div className="stat-fig serif fig debit">{formatInr(remainingTotal)}</div>
              <p className="stat-caption muted">
                Principal outstanding <span className="fig">{formatInr(principalOutstanding)}</span>
              </p>
            </div>
            <div className="stat">
              <div className="label muted">Monthly EMI</div>
              <div className="stat-fig serif fig">{formatInr(totalEmi)}</div>
              <p className="stat-caption muted">
                {activeLoans.length === 0
                  ? 'No active EMIs'
                  : `Across ${activeLoans.length} active ${activeLoans.length === 1 ? 'loan' : 'loans'}`}
              </p>
            </div>
            <div className="stat">
              <div className="label muted">Closed</div>
              <div className="stat-fig serif fig">{closedLoans.length}</div>
              <p className="stat-caption muted">
                {closedLoans.length === 0
                  ? 'No closed loans yet'
                  : closedLoans.length === 1
                    ? 'Loan closed so far'
                    : 'Loans closed so far'}
              </p>
            </div>
          </div>
        </section>
      )}

      {showForm && (
        <AddLoanForm
          defaultOwner={defaultOwnerName}
          defaultType={typeFilter === 'all' ? 'personal' : typeFilter}
          onCreated={handleCreated}
          onCancel={closeForm}
        />
      )}

      <section className="section section-list">
        <div className="filter-row">
          <Tabs
            label="Loan status"
            value={tab}
            options={tabOptions}
            onChange={(value) => {
              setTab(value);
              setNotice(null);
            }}
          />
          <label className="type-filter">
            <span className="field-label">Loan type</span>
            <select
              id="loan-type-filter"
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
        </div>

        {loading ? (
          <Loading label="Loading loans…" />
        ) : error ? (
          <ErrorBlock message={error} onRetry={reload} />
        ) : visible.length === 0 ? (
          <EmptyState title={emptyTitle}>{emptyBody}</EmptyState>
        ) : (
          <div className="ledger loan-ledger">
            <div className="ledger-head loan-cols">
              <span>Loan</span>
              <span className="col-progress">Progress</span>
              <span className="num col-emi">EMI</span>
              <span className="num">Remaining</span>
              <span className="col-action" />
            </div>
            {visible.map((loan) => (
              <LoanRow key={loan.id} loan={loan} onMarkPaid={startMarkEmiPaid} />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

function LoanRow({
  loan,
  onMarkPaid,
}: {
  loan: Loan;
  onMarkPaid: (loan: Loan) => void;
}) {
  const isActive = loan.status === 'active';
  const isBullet = loan.tenure_months === 0;
  const canMarkEmi = isActive && loan.tenure_months > 0 && loan.remaining_total_paise > 0;
  const repaidPct =
    isActive && loan.principal_paise > 0
      ? Math.max(
          0,
          Math.min(100, (1 - loan.outstanding_principal_paise / loan.principal_paise) * 100),
        )
      : 0;
  const repaidLabel = `${Math.round(repaidPct)}%`;
  const metaParts: string[] = [loanTypeLabel(loan.type)];
  if (loan.lender) metaParts.push(loan.lender);
  if (loan.type === 'gold') {
    const collateral = loan.collateral ?? {};
    if (typeof collateral.loan_id === 'string' && collateral.loan_id.trim()) {
      metaParts.push(`loan ID ${collateral.loan_id.trim()}`);
    }
    if (
      typeof collateral.gross_weight_g === 'number' ||
      (typeof collateral.gross_weight_g === 'string' && collateral.gross_weight_g.trim())
    ) {
      metaParts.push(`${collateral.gross_weight_g} g gold`);
    }
  }
  if (isActive) {
    if (loan.type === 'gold') {
      if (loan.start_on) metaParts.push(`from ${formatDate(loan.start_on)}`);
      if (loan.maturity_on) metaParts.push(`closes ${formatDate(loan.maturity_on)}`);
      metaParts.push(`${formatRateNumber(loan.annual_rate_pct)}% p.a.`);
    } else if (isBullet) {
      metaParts.push('bullet repayment');
    } else {
      metaParts.push(`${formatRateNumber(loan.annual_rate_pct)}% p.a.`);
    }
    metaParts.push(`${repaidLabel} repaid`);
  }

  return (
    <div className="row loan-cols loan-row">
      <Link to={`/loans/${loan.id}`} className="row-link loan-main-link">
        <div className="row-title">
          {loan.name}
          {!isActive && <span className="tag tag-gap">Closed</span>}
        </div>
        <div className="row-meta muted">{metaParts.join(', ')}</div>
      </Link>
      <div className="col-progress">
        {isActive ? (
          <div className="loan-progress" title={`${repaidLabel} repaid`}>
            <Meter value={repaidPct} label={`${repaidLabel} repaid`} />
            <span className="fig loan-progress-pct">{repaidLabel}</span>
          </div>
        ) : null}
      </div>
      <span className="num col-emi">
        {isActive && loan.emi_paise > 0 ? formatInr(loan.emi_paise) : <span className="muted">—</span>}
      </span>
      <span className="num">
        {isActive ? (
          <span className="debit">{formatInr(loan.remaining_total_paise)}</span>
        ) : (
          <span className="muted">Closed</span>
        )}
      </span>
      <span className="col-action">
        {canMarkEmi ? (
          <button type="button" className="lnk-btn" onClick={() => onMarkPaid(loan)}>
            Mark EMI paid
          </button>
        ) : null}
      </span>
    </div>
  );
}

function AddLoanForm({
  defaultOwner,
  defaultType,
  onCreated,
  onCancel,
}: {
  defaultOwner: string;
  defaultType: LoanType;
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
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const isGold = type === 'gold';
  const { data: owners } = useApi(() => api.listOwners(), []);

  function changeGoldStart(value: string) {
    setGoldStart(value);
    // Typical gold loan closes 11 months after pledging; closing date stays editable.
    if (value) setGoldClosing(addMonthsIso(value, 11));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const trimmedName = name.trim();
    if (!trimmedName) {
      setError('Enter a name for the loan.');
      return;
    }
    const principalPaise = rupeesToPaise(principal);
    if (principalPaise === null || principalPaise <= 0) {
      setError('Enter the loan principal in rupees, for example 500000.');
      return;
    }

    const body: LoanCreateInput = {
      type,
      name: trimmedName,
      principal_paise: principalPaise,
      annual_rate_pct: '0',
      tenure_months: 0,
    };
    if (lender.trim()) body.lender = lender.trim();
    if (owner) body.owner = owner;

    const rateText = rate.trim();
    if (!/^\d+(\.\d+)?$/.test(rateText)) {
      setError('Enter the annual interest rate as a number, for example 9.5.');
      return;
    }
    body.annual_rate_pct = rateText;

    if (isGold) {
      if (!goldStart) {
        setError('Enter the start (pledging) date.');
        return;
      }
      if (!goldClosing) {
        setError('Enter the closing date.');
        return;
      }
      if (goldClosing <= goldStart) {
        setError('Closing date must be after the start date.');
        return;
      }
      body.tenure_months = 0;
      body.start_on = goldStart;
      body.maturity_on = goldClosing;
      const collateral: Record<string, unknown> = {};
      if (loanAccountId.trim()) collateral.loan_id = loanAccountId.trim();
      if (grossWeight.trim() !== '') {
        if (!/^\d+(\.\d+)?$/.test(grossWeight.trim()) || Number(grossWeight.trim()) <= 0) {
          setError('Enter the gross weight in grams as a positive number, or leave it blank.');
          return;
        }
        collateral.gross_weight_g = Number(grossWeight.trim());
      }
      if (Object.keys(collateral).length > 0) body.collateral = collateral;
    } else {
      const tenureText = tenure.trim();
      if (!/^\d+$/.test(tenureText) || Number(tenureText) < 1) {
        setError('Enter the tenure in months as a whole number, for example 24.');
        return;
      }
      let emiPaise: number | undefined;
      if (emi.trim() !== '') {
        const parsedEmi = rupeesToPaise(emi);
        if (parsedEmi === null || parsedEmi <= 0) {
          setError('Enter the EMI in rupees, or leave it blank to calculate it.');
          return;
        }
        emiPaise = parsedEmi;
      }
      let openingPaidCount: number | undefined;
      if (openingPaid.trim() !== '') {
        if (!/^\d+$/.test(openingPaid.trim())) {
          setError('Enter the number of EMIs already paid as a whole number, or leave it blank.');
          return;
        }
        openingPaidCount = Number(openingPaid.trim());
        if (openingPaidCount >= Number(tenureText)) {
          setError('EMIs already paid must be less than the tenure. A fully paid loan is closed.');
          return;
        }
      }
      body.tenure_months = Number(tenureText);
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
    <section className="panel">
      <h2 className="serif">Add loan</h2>
      <p className="panel-intro">
        Record a personal, shop, gold or other loan. EMIs are calculated from principal, rate and
        tenure; for a loan already running, enter the EMIs already paid (or leave it blank to
        count past due dates). Gold loans are bullet loans with a pledging date and a closing date.
      </p>
      <form className="form" onSubmit={handleSubmit} noValidate>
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
                setError(null);
              }}
            >
              {LOAN_TYPES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Loan name" htmlFor="loan-name">
            <input
              id="loan-name"
              className="input"
              type="text"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="e.g. Shop loan"
              autoComplete="off"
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
          <Field label="Owner" htmlFor="loan-owner" hint="Whose loan this is. Add family members in Settings.">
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
          <Field label="Principal (₹)" htmlFor="loan-principal">
            <input
              id="loan-principal"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={principal}
              onChange={(event) => setPrincipal(event.target.value)}
              placeholder="e.g. 500000"
              autoComplete="off"
            />
          </Field>

          {!isGold && (
            <>
              <Field label="Annual interest rate (% p.a.)" htmlFor="loan-rate">
                <input
                  id="loan-rate"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={rate}
                  onChange={(event) => setRate(event.target.value)}
                  placeholder="e.g. 9.5"
                  autoComplete="off"
                />
              </Field>
              <Field label="Tenure (months)" htmlFor="loan-tenure">
                <input
                  id="loan-tenure"
                  className="input fig"
                  type="text"
                  inputMode="numeric"
                  value={tenure}
                  onChange={(event) => setTenure(event.target.value)}
                  placeholder="e.g. 24"
                  autoComplete="off"
                />
              </Field>
              <Field
                label="EMI (₹)"
                htmlFor="loan-emi"
                hint="Optional. Leave blank to let the ledger calculate it."
              >
                <input
                  id="loan-emi"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={emi}
                  onChange={(event) => setEmi(event.target.value)}
                  placeholder="Calculated automatically"
                  autoComplete="off"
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
              >
                <input
                  id="loan-opening-paid"
                  className="input fig"
                  type="text"
                  inputMode="numeric"
                  value={openingPaid}
                  onChange={(event) => setOpeningPaid(event.target.value)}
                  placeholder="e.g. 57"
                  autoComplete="off"
                />
              </Field>
            </>
          )}

          {isGold && (
            <>
              <Field label="Start date (pledging)" htmlFor="loan-gold-start">
                <input
                  id="loan-gold-start"
                  className="input"
                  type="date"
                  value={goldStart}
                  onChange={(event) => changeGoldStart(event.target.value)}
                />
              </Field>
              <Field
                label="Closing date"
                htmlFor="loan-gold-closing"
                hint="Usually 11 months from the start date. You can change it."
              >
                <input
                  id="loan-gold-closing"
                  className="input"
                  type="date"
                  value={goldClosing}
                  onChange={(event) => setGoldClosing(event.target.value)}
                />
              </Field>
              <Field
                label="Annual interest rate (% p.a.)"
                htmlFor="loan-gold-rate"
                hint="Interest rate charged on the gold loan."
              >
                <input
                  id="loan-gold-rate"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={rate}
                  onChange={(event) => setRate(event.target.value)}
                  placeholder="e.g. 11.5"
                  autoComplete="off"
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
                  placeholder="e.g. 8323980030"
                  autoComplete="off"
                />
              </Field>
              <Field
                label="Gross weight (g)"
                htmlFor="loan-gross-weight"
                hint="Weight of the gold pledged."
              >
                <input
                  id="loan-gross-weight"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={grossWeight}
                  onChange={(event) => setGrossWeight(event.target.value)}
                  placeholder="e.g. 82.9"
                  autoComplete="off"
                />
              </Field>
            </>
          )}
        </div>
        {error && <ErrorNote message={error} />}
        <div className="form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Adding loan…' : 'Add loan'}
          </button>
          <button type="button" className="btn-quiet" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
    </section>
  );
}
