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
import { formatInr, formatRateNumber, rupeesToPaise } from '../format';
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
  const { owner } = useOwnerFilter();
  const ownerParam = owner ?? undefined;
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState<LoanTab>('active');
  const [showForm, setShowForm] = useState(params.get('new') === '1');
  const [notice, setNotice] = useState<string | null>(null);
  const { data: loans, loading, error, reload } = useApi(
    () => api.listLoans('all', ownerParam),
    [ownerParam],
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
    clearNewParam();
    setNotice(`${loan.name} added.`);
    if (tab !== 'active') setTab('active');
    reload();
  }

  const empty = EMPTY_COPY[tab];

  return (
    <div className="page">
      <PageHead
        title="Loans"
        sub={
          loans
            ? `${activeLoans.length} active, ${closedLoans.length} closed${owner ? ` · ${owner}'s loans` : ''}`
            : undefined
        }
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
        <AddLoanForm defaultOwner={owner ?? ''} onCreated={handleCreated} onCancel={closeForm} />
      )}

      <section className="section section-list">
        <Tabs
          label="Loan status"
          value={tab}
          options={tabOptions}
          onChange={(value) => {
            setTab(value);
            setNotice(null);
          }}
        />

        {loading ? (
          <Loading label="Loading loans…" />
        ) : error ? (
          <ErrorBlock message={error} onRetry={reload} />
        ) : visible.length === 0 ? (
          <EmptyState title={empty.title}>{empty.body}</EmptyState>
        ) : (
          <div className="ledger loan-ledger">
            <div className="ledger-head loan-cols">
              <span>Loan</span>
              <span className="col-progress">Progress</span>
              <span className="num col-emi">EMI</span>
              <span className="num">Remaining</span>
            </div>
            {visible.map((loan) => (
              <LoanRow key={loan.id} loan={loan} />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

function LoanRow({ loan }: { loan: Loan }) {
  const isActive = loan.status === 'active';
  const isBullet = loan.tenure_months === 0;
  const repaidPct =
    isActive && loan.principal_paise > 0
      ? (1 - loan.outstanding_principal_paise / loan.principal_paise) * 100
      : 0;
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
    if (isBullet) {
      metaParts.push('bullet repayment');
    } else {
      metaParts.push(`${formatRateNumber(loan.annual_rate_pct)}% p.a.`);
    }
  }

  return (
    <Link to={`/loans/${loan.id}`} className="row row-link loan-cols">
      <div className="row-main">
        <div className="row-title">
          {loan.name}
          {!isActive && <span className="tag tag-gap">Closed</span>}
        </div>
        <div className="row-meta muted">{metaParts.join(', ')}</div>
      </div>
      <div className="col-progress">{isActive ? <Meter value={repaidPct} /> : null}</div>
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
    </Link>
  );
}

function AddLoanForm({
  defaultOwner,
  onCreated,
  onCancel,
}: {
  defaultOwner: string;
  onCreated: (loan: Loan) => void;
  onCancel: () => void;
}) {
  const [type, setType] = useState<LoanType>('personal');
  const [name, setName] = useState('');
  const [lender, setLender] = useState('');
  const [owner, setOwner] = useState(defaultOwner);
  const [principal, setPrincipal] = useState('');
  const [rate, setRate] = useState('');
  const [tenure, setTenure] = useState('');
  const [emi, setEmi] = useState('');
  const [firstDue, setFirstDue] = useState('');
  const [openingPaid, setOpeningPaid] = useState('');
  const [loanAccountId, setLoanAccountId] = useState('');
  const [grossWeight, setGrossWeight] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const isGold = type === 'gold';
  const { data: owners } = useApi(() => api.listOwners(), []);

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

    if (!isGold) {
      const rateText = rate.trim();
      if (!/^\d+(\.\d+)?$/.test(rateText)) {
        setError('Enter the annual interest rate as a number, for example 9.5.');
        return;
      }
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
      body.annual_rate_pct = rateText;
      body.tenure_months = Number(tenureText);
      if (emiPaise !== undefined) body.emi_paise = emiPaise;
      if (firstDue) body.first_due_on = firstDue;
      if (openingPaidCount !== undefined) body.opening_paid_instalments = openingPaidCount;
    } else {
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
        Record a personal, shop, gold or other loan. The ledger builds the payment schedule from
        the principal, rate and tenure. For a loan that is already running, enter how many EMIs
        you have already paid — or leave that blank and the ledger counts past due dates from the
        first EMI date.
      </p>
      <form className="form" onSubmit={handleSubmit} noValidate>
        <div className="form-grid">
          <Field
            label="Type"
            htmlFor="loan-type"
            hint={isGold ? 'Gold loans are recorded as bullet loans: no tenure, no EMI and no interest rate.' : undefined}
            className={isGold ? 'span-2' : undefined}
          >
            <select
              id="loan-type"
              className="input"
              value={type}
              onChange={(event) => setType(event.target.value as LoanType)}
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
          <Field
            label="Annual interest rate (% p.a.)"
            htmlFor="loan-rate"
            hint={isGold ? 'Bullet loans carry no rate here.' : undefined}
          >
            <input
              id="loan-rate"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={isGold ? '0' : rate}
              onChange={(event) => setRate(event.target.value)}
              placeholder="e.g. 9.5"
              disabled={isGold}
              autoComplete="off"
            />
          </Field>
          <Field label="Tenure (months)" htmlFor="loan-tenure">
            <input
              id="loan-tenure"
              className="input fig"
              type="text"
              inputMode="numeric"
              value={isGold ? '0' : tenure}
              onChange={(event) => setTenure(event.target.value)}
              placeholder="e.g. 24"
              disabled={isGold}
              autoComplete="off"
            />
          </Field>
          <Field
            label="EMI (₹)"
            htmlFor="loan-emi"
            hint={isGold ? 'Bullet loans have no monthly EMI.' : 'Optional. Leave blank to let the ledger calculate it.'}
          >
            <input
              id="loan-emi"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={isGold ? '' : emi}
              onChange={(event) => setEmi(event.target.value)}
              placeholder={isGold ? '' : 'Calculated automatically'}
              disabled={isGold}
              autoComplete="off"
            />
          </Field>
          <Field label="First EMI due on" htmlFor="loan-first-due" hint="Optional.">
            <input
              id="loan-first-due"
              className="input"
              type="date"
              value={isGold ? '' : firstDue}
              onChange={(event) => setFirstDue(event.target.value)}
              disabled={isGold}
            />
          </Field>
          <Field
            label="EMIs already paid"
            htmlFor="loan-opening-paid"
            hint={
              isGold
                ? undefined
                : 'For loans already running. Leave blank to count EMIs whose due date has passed.'
            }
          >
            <input
              id="loan-opening-paid"
              className="input fig"
              type="text"
              inputMode="numeric"
              value={isGold ? '' : openingPaid}
              onChange={(event) => setOpeningPaid(event.target.value)}
              placeholder={isGold ? '' : 'e.g. 57'}
              disabled={isGold}
              autoComplete="off"
            />
          </Field>
          {isGold && (
            <>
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
