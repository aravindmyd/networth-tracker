import { useEffect, useState, type FormEvent } from 'react';
import { useParams } from 'react-router-dom';
import {
  api,
  ApiError,
  errorMessage,
  type CloseLoanInput,
  type Loan,
  type PaymentInput,
  type PrepaymentMode,
  type ScheduleItem,
} from '../api';
import {
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Notice,
  PageHead,
} from '../components/ui';
import {
  formatDate,
  formatInr,
  formatRateNumber,
  paiseToRupeesInput,
  rupeesToPaise,
} from '../format';
import { loanTypeLabel, statusLabel } from '../labels';
import { useApi } from '../useApi';

interface LoanDetailData {
  loan: Loan;
  schedule: ScheduleItem[];
}

export default function LoanDetailPage() {
  const { id } = useParams<{ id: string }>();
  const loanId = Number(id);
  const validId = Number.isInteger(loanId) && loanId > 0;

  const {
    data,
    loading,
    error,
    reload,
  } = useApi<LoanDetailData>(() => {
    if (!validId) return Promise.reject(new ApiError(404, 'That loan could not be found.'));
    return Promise.all([api.getLoan(loanId), api.getLoanSchedule(loanId)]).then(
      ([loan, schedule]) => ({ loan, schedule }),
    );
  }, [loanId, validId]);

  const [closeNotice, setCloseNotice] = useState<string | null>(null);
  const loan = data?.loan ?? null;
  const schedule = data?.schedule ?? [];
  const isActive = loan?.status === 'active';
  const isBullet = loan ? loan.tenure_months === 0 : false;

  function handleClosed(message: string) {
    setCloseNotice(message);
    reload();
    window.scrollTo(0, 0);
  }

  const sub = loan
    ? [loanTypeLabel(loan.type), loan.lender, statusLabel(loan.status)].filter(Boolean).join(', ')
    : undefined;

  return (
    <div className="page">
      <PageHead
        title={loan?.name ?? 'Loan'}
        sub={sub}
        back={{ to: '/loans', label: 'Back to loans' }}
      />

      {loading && !loan && !error && <Loading label="Loading loan…" />}

      {error && (
        <div className="section section-flush">
          <ErrorBlock message={error} onRetry={reload} />
        </div>
      )}

      {loan && (
        <>
          <section className="section detail-summary">
            <div className="detail-figure">
              <p className="label muted">Remaining total</p>
              <p className="detail-big serif fig debit">{formatInr(loan.remaining_total_paise)}</p>
              <p className="muted detail-sub">
                Outstanding principal{' '}
                <span className="fig">{formatInr(loan.outstanding_principal_paise)}</span>
              </p>
            </div>

            <dl className="kv">
              <div className="kv-row">
                <dt className="muted">Loan type</dt>
                <dd>{loanTypeLabel(loan.type)}</dd>
              </div>
              {loan.lender && (
                <div className="kv-row">
                  <dt className="muted">Lender</dt>
                  <dd>{loan.lender}</dd>
                </div>
              )}
              <div className="kv-row">
                <dt className="muted">Principal borrowed</dt>
                <dd className="fig num">{formatInr(loan.principal_paise)}</dd>
              </div>
              <div className="kv-row">
                <dt className="muted">Interest rate</dt>
                <dd>{isBullet ? 'None' : `${formatRateNumber(loan.annual_rate_pct)}% p.a.`}</dd>
              </div>
              <div className="kv-row">
                <dt className="muted">Tenure</dt>
                <dd>{isBullet ? 'Bullet repayment' : `${loan.tenure_months} months`}</dd>
              </div>
              {!isBullet && loan.opening_paid_instalments > 0 && (
                <div className="kv-row">
                  <dt className="muted">EMIs paid before adding</dt>
                  <dd className="fig num">{loan.opening_paid_instalments}</dd>
                </div>
              )}
              <div className="kv-row">
                <dt className="muted">Monthly EMI</dt>
                <dd className="fig num">
                  {loan.emi_paise > 0 ? formatInr(loan.emi_paise) : <span className="muted">None</span>}
                </dd>
              </div>
              <div className="kv-row">
                <dt className="muted">Status</dt>
                <dd>
                  <span className="tag">{statusLabel(loan.status)}</span>
                </dd>
              </div>
              {loan.owner && (
                <div className="kv-row">
                  <dt className="muted">Owner</dt>
                  <dd>{loan.owner}</dd>
                </div>
              )}
            </dl>
          </section>

          {!isActive && (
            <>
              <p className="state-note">
                This loan is closed. It is kept for your records and no longer counts towards net
                worth or monthly EMI.
              </p>
              {closeNotice && <Notice>{closeNotice}</Notice>}
            </>
          )}

          {isActive && (
            <div className="loan-detail">
              <section className="loan-schedule">
                <h2 className="serif">Payment schedule</h2>
                {schedule.length === 0 ? (
                  <p className="muted schedule-note">
                    This is a bullet loan, so there is no instalment schedule. Pay the principal or
                    close the loan when it is settled.
                  </p>
                ) : (
                  <ScheduleTable items={schedule} />
                )}
              </section>

              <div className="loan-forms">
                <PaymentForm loan={loan} onChanged={reload} />
                <PrepaymentForm loan={loan} onChanged={reload} />
                <CloseLoanForm loan={loan} onClosed={handleClosed} />
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function ScheduleTable({ items }: { items: ScheduleItem[] }) {
  return (
    <div className="table-scroll">
      <table className="ledger-table">
        <thead>
          <tr>
            <th scope="col">#</th>
            <th scope="col">Due</th>
            <th scope="col" className="num">EMI</th>
            <th scope="col" className="num">Principal</th>
            <th scope="col" className="num">Interest</th>
            <th scope="col" className="num">Balance</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.number}>
              <td className="fig muted">{item.number}</td>
              <td className="fig">{item.due_on ? formatDate(item.due_on) : '—'}</td>
              <td className="num">{formatInr(item.emi_paise)}</td>
              <td className="num">{formatInr(item.principal_paise)}</td>
              <td className="num">{formatInr(item.interest_paise)}</td>
              <td className="num">{formatInr(item.balance_paise)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PaymentForm({ loan, onChanged }: { loan: Loan; onChanged: () => void }) {
  const [amount, setAmount] = useState(loan.emi_paise > 0 ? paiseToRupeesInput(loan.emi_paise) : '');
  const [principal, setPrincipal] = useState('');
  const [interest, setInterest] = useState('');
  const [mode, setMode] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Refresh the prefilled amount when the EMI or status changes (for example after a recast).
  const prefillKey = `${loan.id}:${loan.emi_paise}:${loan.status}`;
  useEffect(() => {
    setAmount(loan.status === 'active' && loan.emi_paise > 0 ? paiseToRupeesInput(loan.emi_paise) : '');
    setPrincipal('');
    setInterest('');
    setMode('');
    setNote('');
    setError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefillKey]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setSuccess(null);
    const amountPaise = rupeesToPaise(amount);
    if (amountPaise === null || amountPaise <= 0) {
      setError('Enter the payment amount in rupees, for example 48117.');
      return;
    }
    const principalText = principal.trim();
    const interestText = interest.trim();
    let principalPaise: number | null = null;
    let interestPaise: number | null = null;
    if (principalText !== '') {
      principalPaise = rupeesToPaise(principalText);
      if (principalPaise === null || principalPaise < 0) {
        setError('Enter the principal part of the payment in rupees, for example 35000.');
        return;
      }
    }
    if (interestText !== '') {
      interestPaise = rupeesToPaise(interestText);
      if (interestPaise === null || interestPaise < 0) {
        setError('Enter the interest part of the payment in rupees, for example 13117.');
        return;
      }
    }
    if ((principalPaise === null) !== (interestPaise === null)) {
      setError(
        'Enter both principal and interest to set a split, or leave both blank to use the schedule.',
      );
      return;
    }
    if (
      principalPaise !== null &&
      interestPaise !== null &&
      principalPaise + interestPaise !== amountPaise
    ) {
      setError('Principal and interest should add up to the payment amount.');
      return;
    }

    const body: PaymentInput = { amount_paise: amountPaise };
    if (principalPaise !== null && interestPaise !== null) {
      body.principal_paise = principalPaise;
      body.interest_paise = interestPaise;
    }
    if (mode) body.mode = mode;
    if (note.trim()) body.note = note.trim();

    setBusy(true);
    setError(null);
    try {
      await api.recordLoanPayment(loan.id, body);
      setAmount(loan.emi_paise > 0 ? paiseToRupeesInput(loan.emi_paise) : '');
      setPrincipal('');
      setInterest('');
      setMode('');
      setNote('');
      setSuccess(`Payment of ${formatInr(amountPaise)} recorded.`);
      onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <h2 className="serif">Record payment</h2>
      <p className="panel-intro">
        Record an EMI or other payment against this loan.
        {loan.emi_paise > 0 ? ' The amount is prefilled with the monthly EMI.' : ''}
      </p>
      <form className="form" onSubmit={handleSubmit} noValidate>
        <Field label="Amount (₹)" htmlFor="pay-amount">
          <input
            id="pay-amount"
            className="input fig"
            type="text"
            inputMode="decimal"
            value={amount}
            onChange={(event) => setAmount(event.target.value)}
            placeholder="e.g. 48117"
            autoComplete="off"
          />
        </Field>
        <div className="form-grid form-grid-2">
          <Field label="Principal part (₹)" htmlFor="pay-principal">
            <input
              id="pay-principal"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={principal}
              onChange={(event) => setPrincipal(event.target.value)}
              placeholder="Optional"
              autoComplete="off"
            />
          </Field>
          <Field label="Interest part (₹)" htmlFor="pay-interest">
            <input
              id="pay-interest"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={interest}
              onChange={(event) => setInterest(event.target.value)}
              placeholder="Optional"
              autoComplete="off"
            />
          </Field>
        </div>
        <p className="hint form-hint">
          Leave both split fields blank to use the scheduled split for the next instalment.
        </p>
        <Field label="Payment mode" htmlFor="pay-mode">
          <select
            id="pay-mode"
            className="input"
            value={mode}
            onChange={(event) => setMode(event.target.value)}
          >
            <option value="">Not specified</option>
            <option value="UPI">UPI</option>
            <option value="Bank transfer">Bank transfer</option>
            <option value="Cash">Cash</option>
            <option value="Cheque">Cheque</option>
            <option value="Auto debit">Auto debit</option>
          </select>
        </Field>
        <Field label="Note" htmlFor="pay-note">
          <input
            id="pay-note"
            className="input"
            type="text"
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="Optional"
            autoComplete="off"
          />
        </Field>
        {error && <ErrorNote message={error} />}
        {success && <Notice>{success}</Notice>}
        <div className="form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Recording payment…' : 'Record payment'}
          </button>
        </div>
      </form>
    </section>
  );
}

function PrepaymentForm({ loan, onChanged }: { loan: Loan; onChanged: () => void }) {
  const [amount, setAmount] = useState('');
  const [mode, setMode] = useState<PrepaymentMode>('reduce_tenure');
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const hasSchedule = loan.tenure_months > 0;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setSuccess(null);
    const paise = rupeesToPaise(amount);
    if (paise === null || paise <= 0) {
      setError('Enter the prepayment amount in rupees, for example 100000.');
      return;
    }
    if (loan.outstanding_principal_paise <= 0) {
      setError('There is no outstanding principal to prepay. Close the loan instead.');
      return;
    }
    if (paise > loan.outstanding_principal_paise) {
      setError(
        `Enter up to the outstanding principal of ${formatInr(loan.outstanding_principal_paise)}. Use Close loan to settle the full balance.`,
      );
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.recordPrepayment(loan.id, { amount_paise: paise, mode });
      setAmount('');
      setSuccess(`Prepayment of ${formatInr(paise)} recorded.`);
      onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <h2 className="serif">Prepayment</h2>
      <p className="panel-intro">
        Pay a lump sum against the outstanding principal, separate from the regular EMI.
      </p>
      <form className="form" onSubmit={handleSubmit} noValidate>
        <Field label="Amount (₹)" htmlFor="prepay-amount">
          <input
            id="prepay-amount"
            className="input fig"
            type="text"
            inputMode="decimal"
            value={amount}
            onChange={(event) => setAmount(event.target.value)}
            placeholder="e.g. 100000"
            autoComplete="off"
          />
        </Field>
        {hasSchedule ? (
          <Field label="Effect on the loan" htmlFor="prepay-mode">
            <select
              id="prepay-mode"
              className="input"
              value={mode}
              onChange={(event) => setMode(event.target.value as PrepaymentMode)}
            >
              <option value="reduce_tenure">Reduce tenure, keep the EMI</option>
              <option value="reduce_emi">Reduce EMI, keep the remaining tenure</option>
            </select>
          </Field>
        ) : (
          <p className="hint form-hint">
            This is a bullet loan, so a prepayment simply reduces the principal outstanding.
          </p>
        )}
        {error && <ErrorNote message={error} />}
        {success && <Notice>{success}</Notice>}
        <div className="form-actions">
          <button type="submit" className="btn-quiet" disabled={busy}>
            {busy ? 'Recording prepayment…' : 'Record prepayment'}
          </button>
        </div>
      </form>
    </section>
  );
}

function CloseLoanForm({
  loan,
  onClosed,
}: {
  loan: Loan;
  onClosed: (message: string) => void;
}) {
  const [finalPayment, setFinalPayment] = useState('');
  const [closureType, setClosureType] = useState('normal');
  const [note, setNote] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function buildPayload(): CloseLoanInput | null {
    let finalPaise: number | undefined;
    if (finalPayment.trim() !== '') {
      const parsed = rupeesToPaise(finalPayment);
      if (parsed === null || parsed < 0) {
        setError('Enter the final payment in rupees, or leave it blank if nothing more is due.');
        return null;
      }
      if (parsed > 0) finalPaise = parsed;
    }
    const body: CloseLoanInput = { closure_type: closureType };
    if (finalPaise !== undefined) body.final_payment_paise = finalPaise;
    if (note.trim()) body.note = note.trim();
    return body;
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    if (!buildPayload()) return;
    setConfirming(true);
  }

  async function handleConfirm() {
    if (busy) return;
    const body = buildPayload();
    if (!body) {
      setConfirming(false);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const closed = await api.closeLoan(loan.id, body);
      onClosed(`${closed.name} closed.`);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
      setConfirming(false);
    }
  }

  return (
    <section className="panel">
      <h2 className="serif">Close loan</h2>
      <p className="panel-intro">
        Close this loan when it is repaid or settled. It stays in your records as closed and stops
        counting towards your liabilities.
      </p>
      <form className="form" onSubmit={handleSubmit} noValidate>
        <Field
          label="Final payment (₹)"
          htmlFor="close-final"
          hint="Optional. Leave blank if nothing more is due."
        >
          <input
            id="close-final"
            className="input fig"
            type="text"
            inputMode="decimal"
            value={finalPayment}
            onChange={(event) => {
              setFinalPayment(event.target.value);
              setConfirming(false);
            }}
            placeholder="Optional"
            autoComplete="off"
          />
        </Field>
        <Field label="How it was closed" htmlFor="close-type">
          <select
            id="close-type"
            className="input"
            value={closureType}
            onChange={(event) => {
              setClosureType(event.target.value);
              setConfirming(false);
            }}
          >
            <option value="normal">Normal repayment</option>
            <option value="foreclosed">Foreclosed or settled early</option>
          </select>
        </Field>
        <Field label="Note" htmlFor="close-note">
          <input
            id="close-note"
            className="input"
            type="text"
            value={note}
            onChange={(event) => {
              setNote(event.target.value);
              setConfirming(false);
            }}
            placeholder="Optional"
            autoComplete="off"
          />
        </Field>
        {error && <ErrorNote message={error} />}
        {confirming ? (
          <div className="confirm-box" role="group" aria-label="Confirm closing loan">
            <p>Close {loan.name}? This cannot be undone from here.</p>
            <div className="form-actions">
              <button type="button" className="btn-quiet" onClick={handleConfirm} disabled={busy}>
                {busy ? 'Closing loan…' : 'Close loan now'}
              </button>
              <button
                type="button"
                className="lnk-btn"
                onClick={() => setConfirming(false)}
                disabled={busy}
              >
                Keep it open
              </button>
            </div>
          </div>
        ) : (
          <div className="form-actions">
            <button type="submit" className="btn-quiet" disabled={busy}>
              Close loan
            </button>
          </div>
        )}
      </form>
    </section>
  );
}
