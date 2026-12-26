import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  api,
  ApiError,
  errorMessage,
  type CloseLoanInput,
  type Loan,
  type LoanPayment,
  type LoanType,
  type LoanUpdateInput,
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
  addMonthsIso,
  formatDate,
  formatInr,
  formatRateNumber,
  paiseToRupeesInput,
  rupeesToPaise,
  todayISO,
} from '../format';
import { LOAN_TYPES, loanTypeLabel, statusLabel } from '../labels';
import { useApi } from '../useApi';

interface LoanDetailData {
  loan: Loan;
  schedule: ScheduleItem[];
  payments: LoanPayment[];
}

export default function LoanDetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const loanId = Number(id);
  const validId = Number.isInteger(loanId) && loanId > 0;

  const {
    data,
    loading,
    error,
    reload,
  } = useApi<LoanDetailData>(() => {
    if (!validId) return Promise.reject(new ApiError(404, 'That loan could not be found.'));
    return Promise.all([
      api.getLoan(loanId),
      api.getLoanSchedule(loanId),
      api.listLoanPayments(loanId),
    ]).then(([loan, schedule, payments]) => ({ loan, schedule, payments }));
  }, [loanId, validId]);

  const [closeNotice, setCloseNotice] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [editNotice, setEditNotice] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState<string | null>(null);
  const [confirmEmiPaid, setConfirmEmiPaid] = useState(false);
  const [emiNotice, setEmiNotice] = useState<string | null>(null);
  const [emiError, setEmiError] = useState<string | null>(null);
  const [emiBusy, setEmiBusy] = useState(false);
  const [confirmPayment, setConfirmPayment] = useState<LoanPayment | null>(null);
  const [paymentRemoving, setPaymentRemoving] = useState(false);
  const [paymentRemoveError, setPaymentRemoveError] = useState<string | null>(null);
  const [paymentNotice, setPaymentNotice] = useState<string | null>(null);
  const paymentHeadingRef = useRef<HTMLHeadingElement>(null);
  const paymentTriggerIdRef = useRef<string | null>(null);
  const loan = data?.loan ?? null;
  const schedule = data?.schedule ?? [];
  const payments = data?.payments ?? [];
  const isActive = loan?.status === 'active';
  const isBullet = loan ? loan.tenure_months === 0 : false;
  const collateral = loan?.collateral ?? {};
  const goldLoanAccountId =
    typeof collateral.loan_id === 'string' ? collateral.loan_id.trim() : '';
  const goldGrossWeight =
    typeof collateral.gross_weight_g === 'number' ||
    (typeof collateral.gross_weight_g === 'string' && collateral.gross_weight_g.trim())
      ? String(collateral.gross_weight_g)
      : '';
  const nonPrepaymentCount = payments.filter((payment) => !payment.is_prepayment).length;
  const paidInstalments = loan ? loan.opening_paid_instalments + nonPrepaymentCount : 0;
  const remainingSchedule = schedule.filter((item) => item.number > paidInstalments);
  const nextEmi = isActive && remainingSchedule.length > 0 ? remainingSchedule[0] : null;
  const latestPaymentId = payments.reduce((latest, payment) => Math.max(latest, payment.id), -1);
  const latestPayment = payments.find((payment) => payment.id === latestPaymentId) ?? null;
  const latestPaymentIsLockedPrepayment =
    isActive && latestPayment?.is_prepayment === true && loan?.type !== 'gold';
  const latestPaymentBlockedNoSchedule =
    isActive &&
    loan?.type !== 'gold' &&
    latestPayment !== null &&
    !latestPayment.is_prepayment &&
    schedule.length === 0 &&
    payments.some((payment) => payment.is_prepayment);

  function canRemovePayment(payment: LoanPayment): boolean {
    if (paymentRemoving || !loan || loan.status !== 'active') return false;
    if (payment.id !== latestPaymentId) return false;
    if (loan.type === 'gold') return true;
    if (payment.is_prepayment) return false;
    return !(schedule.length === 0 && payments.some((entry) => entry.is_prepayment));
  }

  function startMarkEmiPaid() {
    setEditNotice(null);
    setCloseNotice(null);
    setEditing(false);
    setConfirmRemove(false);
    setConfirmPayment(null);
    setPaymentRemoveError(null);
    setPaymentNotice(null);
    setEmiError(null);
    setEmiNotice(null);
    setConfirmEmiPaid(true);
    window.scrollTo(0, 0);
  }

  function startRemovePayment(payment: LoanPayment) {
    paymentTriggerIdRef.current = `remove-payment-trigger-${payment.id}`;
    setConfirmPayment(payment);
    setPaymentRemoveError(null);
    setPaymentNotice(null);
    setEditNotice(null);
    setEmiNotice(null);
    setConfirmEmiPaid(false);
    setConfirmRemove(false);
    window.requestAnimationFrame(() => {
      document.getElementById('remove-payment-panel')?.scrollIntoView({ block: 'nearest' });
    });
  }

  function closePaymentConfirm() {
    const triggerId = paymentTriggerIdRef.current;
    setConfirmPayment(null);
    setPaymentRemoveError(null);
    if (triggerId) {
      window.requestAnimationFrame(() => document.getElementById(triggerId)?.focus());
    }
  }

  async function handleRemovePayment() {
    if (!loan || !confirmPayment || paymentRemoving) return;
    const payment = confirmPayment;
    setPaymentRemoving(true);
    setPaymentRemoveError(null);
    try {
      await api.removeLoanPayment(loan.id, payment.id);
      setConfirmPayment(null);
      setPaymentNotice(
        `Payment of ${formatInr(payment.amount_paise)} on ${formatDate(payment.on)} removed. Loan balance and schedule updated.`,
      );
      reload();
    } catch (err) {
      setPaymentRemoveError(errorMessage(err));
    } finally {
      setPaymentRemoving(false);
    }
  }

  async function markEmiPaid() {
    if (!loan || !nextEmi || emiBusy) return;
    setEmiBusy(true);
    setEmiError(null);
    try {
      const payment = await api.markEmiPaid(loan.id);
      const dueLabel = nextEmi.due_on ? ` (due ${formatDate(nextEmi.due_on)})` : '';
      setConfirmEmiPaid(false);
      setEmiNotice(
        `EMI #${nextEmi.number}${dueLabel} of ${formatInr(payment.amount_paise)} marked paid.`,
      );
      reload();
      window.scrollTo(0, 0);
    } catch (err) {
      setEmiError(errorMessage(err));
    } finally {
      setEmiBusy(false);
    }
  }

  function handleClosed(message: string) {
    setCloseNotice(message);
    reload();
    window.scrollTo(0, 0);
  }

  function handleSaved(updated: Loan) {
    setEditing(false);
    setEditNotice(`${updated.name} updated.`);
    setPaymentNotice(null);
    reload();
  }

  useEffect(() => {
    if (!confirmPayment) return;
    paymentHeadingRef.current?.focus({ preventScroll: true });
  }, [confirmPayment]);

  useEffect(() => {
    if (confirmPayment && !payments.some((payment) => payment.id === confirmPayment.id)) {
      setConfirmPayment(null);
      setPaymentRemoveError(null);
    }
  }, [payments, confirmPayment]);

  async function handleRemove() {
    if (!loan || removing) return;
    setRemoving(true);
    setRemoveError(null);
    try {
      await api.removeLoan(loan.id);
      navigate('/loans', { replace: true });
    } catch (err) {
      setRemoveError(errorMessage(err));
      setRemoving(false);
    }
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
        actions={
          loan ? (
            <>
              {nextEmi && (
                <button type="button" className="btn" onClick={startMarkEmiPaid}>
                  Mark EMI paid
                </button>
              )}
              <button
                type="button"
                className="btn-quiet"
                onClick={() => {
                  setEditNotice(null);
                  setConfirmRemove(false);
                  setConfirmEmiPaid(false);
                  setConfirmPayment(null);
                  setPaymentRemoveError(null);
                  setPaymentNotice(null);
                  setEditing((open) => !open);
                }}
              >
                {editing ? 'Close edit' : 'Edit loan'}
              </button>
              <button
                type="button"
                className="btn-quiet"
                onClick={() => {
                  setEditNotice(null);
                  setEditing(false);
                  setConfirmPayment(null);
                  setPaymentRemoveError(null);
                  setPaymentNotice(null);
                  setRemoveError(null);
                  setConfirmRemove(true);
                }}
              >
                Remove loan
              </button>
            </>
          ) : undefined
        }
      />

      {editNotice && <Notice>{editNotice}</Notice>}
      {emiNotice && <Notice>{emiNotice}</Notice>}
      {paymentNotice && <Notice>{paymentNotice}</Notice>}

      {confirmEmiPaid && loan && nextEmi && (
        <section className="panel">
          <h2 className="serif">Mark EMI paid?</h2>
          <p className="panel-intro">
            Record EMI #{nextEmi.number}
            {nextEmi.due_on ? ` due ${formatDate(nextEmi.due_on)}` : ''} of{' '}
            <span className="fig">{formatInr(nextEmi.emi_paise)}</span> for {loan.name} as paid
            today. Principal {formatInr(nextEmi.principal_paise)}, interest{' '}
            {formatInr(nextEmi.interest_paise)}.
          </p>
          {emiError && <ErrorNote message={emiError} />}
          <div className="form-actions">
            <button
              type="button"
              className="btn"
              onClick={() => void markEmiPaid()}
              disabled={emiBusy}
            >
              {emiBusy ? 'Recording…' : 'Confirm EMI paid'}
            </button>
            <button
              type="button"
              className="btn-quiet"
              onClick={() => {
                setConfirmEmiPaid(false);
                setEmiError(null);
              }}
              disabled={emiBusy}
            >
              Cancel
            </button>
          </div>
        </section>
      )}

      {confirmRemove && loan && (
        <section className="panel">
          <h2 className="serif">Remove {loan.name}?</h2>
          <p className="panel-intro">
            This permanently deletes the loan, its schedule and any payment history. It cannot be
            undone. To keep a record, close the loan instead.
          </p>
          {removeError && <ErrorNote message={removeError} />}
          <div className="form-actions">
            <button
              type="button"
              className="btn"
              onClick={() => void handleRemove()}
              disabled={removing}
            >
              {removing ? 'Removing…' : 'Remove permanently'}
            </button>
            <button
              type="button"
              className="btn-quiet"
              onClick={() => {
                setConfirmRemove(false);
                setRemoveError(null);
              }}
              disabled={removing}
            >
              Cancel
            </button>
          </div>
        </section>
      )}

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
              {loan.type === 'gold' && (
                <p className="muted small">
                  Remaining total includes simple interest accrued to date.
                </p>
              )}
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
                <dd>
                  {loan.type === 'gold' || !isBullet
                    ? `${formatRateNumber(loan.annual_rate_pct)}% p.a.`
                    : 'None'}
                </dd>
              </div>
              {loan.type === 'gold' && (
                <>
                  <div className="kv-row">
                    <dt className="muted">Start date</dt>
                    <dd>{loan.start_on ? formatDate(loan.start_on) : 'Not set'}</dd>
                  </div>
                  <div className="kv-row">
                    <dt className="muted">Closing date</dt>
                    <dd>{loan.maturity_on ? formatDate(loan.maturity_on) : 'Not set'}</dd>
                  </div>
                </>
              )}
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
              {loan.closed_on && (
                <div className="kv-row">
                  <dt className="muted">Closed on</dt>
                  <dd>{formatDate(loan.closed_on)}</dd>
                </div>
              )}
              {loan.type === 'gold' && goldLoanAccountId && (
                <div className="kv-row">
                  <dt className="muted">Loan / account ID</dt>
                  <dd className="fig">{goldLoanAccountId}</dd>
                </div>
              )}
              {loan.type === 'gold' && goldGrossWeight && (
                <div className="kv-row">
                  <dt className="muted">Gross weight</dt>
                  <dd className="fig num">{goldGrossWeight} g</dd>
                </div>
              )}
            </dl>
          </section>

          {editing && (
            <EditLoanForm
              loan={loan}
              canEditTerms={isActive && payments.length === 0}
              onSaved={handleSaved}
              onCancel={() => setEditing(false)}
            />
          )}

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
                    {loan.type === 'gold'
                      ? `Gold loan — bullet repayment${loan.maturity_on ? `, closing ${formatDate(loan.maturity_on)}` : ''}. There is no EMI schedule; pay interest or close the loan when settled.`
                      : 'This is a bullet loan, so there is no instalment schedule. Pay the principal or close the loan when it is settled.'}
                  </p>
                ) : remainingSchedule.length === 0 ? (
                  <p className="muted schedule-note">
                    All scheduled instalments have been recorded. Close the loan once it is settled.
                  </p>
                ) : (
                  <>
                    <ScheduleTable items={remainingSchedule} />
                    {paidInstalments > 0 && (
                      <p className="muted small chart-note">
                        Instalments already paid are hidden from this schedule.
                      </p>
                    )}
                  </>
                )}
              </section>

              <div className="loan-forms">
                <PaymentForm loan={loan} onChanged={reload} />
                <PrepaymentForm loan={loan} onChanged={reload} />
                <CloseLoanForm loan={loan} onClosed={handleClosed} />
              </div>
            </div>
          )}

          {payments.length > 0 && (
            <section className="section">
              <h2 className="serif">Payments</h2>
              {(latestPaymentIsLockedPrepayment || latestPaymentBlockedNoSchedule) && (
                <p className="hint payments-note">
                  {latestPaymentBlockedNoSchedule
                    ? 'Only the most recent payment can be removed. This regular payment cannot be reversed after a full prepayment cleared the schedule.'
                    : 'Only the most recent payment can be removed. Prepayments recast the loan schedule and cannot be removed here.'}
                </p>
              )}
              {confirmPayment && (
                <section
                  className="panel"
                  id="remove-payment-panel"
                  aria-labelledby="remove-payment-title"
                >
                  <h3
                    ref={paymentHeadingRef}
                    tabIndex={-1}
                    className="serif form-subhead"
                    id="remove-payment-title"
                  >
                    Remove this payment?
                  </h3>
                  <p className="panel-intro">
                    Remove the {confirmPayment.is_prepayment ? 'prepayment' : 'payment'} of{' '}
                    <strong className="fig">{formatInr(confirmPayment.amount_paise)}</strong>{' '}
                    dated {formatDate(confirmPayment.on)} from {loan.name}? The loan balance and
                    remaining EMIs will be recalculated from the remaining payment history.
                    This cannot be undone.
                  </p>
                  {paymentRemoveError && <ErrorNote message={paymentRemoveError} />}
                  <div className="form-actions">
                    <button
                      type="button"
                      className="btn"
                      onClick={() => void handleRemovePayment()}
                      disabled={paymentRemoving}
                    >
                      {paymentRemoving ? 'Removing…' : 'Remove payment'}
                    </button>
                    <button
                      type="button"
                      className="btn-quiet"
                      onClick={closePaymentConfirm}
                      disabled={paymentRemoving}
                    >
                      Cancel
                    </button>
                  </div>
                </section>
              )}
              <div
                className="table-scroll"
                role="region"
                aria-label="Loan payment history"
                tabIndex={0}
              >
                <table className="ledger-table">
                  <thead>
                    <tr>
                      <th scope="col">Date</th>
                      <th scope="col">Type</th>
                      <th scope="col" className="num">
                        Amount
                      </th>
                      <th scope="col" className="num">
                        Principal
                      </th>
                      <th scope="col" className="num">
                        Interest
                      </th>
                      <th scope="col">Note</th>
                      <th scope="col">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {payments.map((payment) => (
                      <tr key={payment.id}>
                        <td className="fig">{formatDate(payment.on)}</td>
                        <td>
                          {payment.is_prepayment
                            ? 'Prepayment'
                            : payment.mode
                              ? `Payment (${payment.mode})`
                              : 'Payment'}
                        </td>
                        <td className="num">{formatInr(payment.amount_paise)}</td>
                        <td className="num">{formatInr(payment.principal_paise)}</td>
                        <td className="num">{formatInr(payment.interest_paise)}</td>
                        <td>{payment.note || '—'}</td>
                        <td>
                          {canRemovePayment(payment) ? (
                            <button
                              type="button"
                              id={`remove-payment-trigger-${payment.id}`}
                              className="lnk-btn"
                              aria-label={`Remove payment of ${formatInr(payment.amount_paise)} on ${formatDate(payment.on)}`}
                              onClick={() => startRemovePayment(payment)}
                            >
                              Remove
                            </button>
                          ) : (
                            <span className="muted">—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}

function EditLoanForm({
  loan,
  canEditTerms,
  onSaved,
  onCancel,
}: {
  loan: Loan;
  canEditTerms: boolean;
  onSaved: (loan: Loan) => void;
  onCancel: () => void;
}) {
  const { data: owners } = useApi(() => api.listOwners(), []);
  const [type, setType] = useState<LoanType>(loan.type as LoanType);
  const isGold = type === 'gold';
  const isBullet = !isGold && loan.type !== 'gold' && loan.tenure_months === 0;
  const [name, setName] = useState(loan.name);
  const [lender, setLender] = useState(loan.lender ?? '');
  const [owner, setOwner] = useState(loan.owner ?? '');
  const [loanAccountId, setLoanAccountId] = useState(
    typeof loan.collateral?.loan_id === 'string' ? loan.collateral.loan_id : '',
  );
  const [grossWeight, setGrossWeight] = useState(
    typeof loan.collateral?.gross_weight_g === 'number' ||
      typeof loan.collateral?.gross_weight_g === 'string'
      ? String(loan.collateral.gross_weight_g)
      : '',
  );
  const [principal, setPrincipal] = useState(paiseToRupeesInput(loan.principal_paise));
  const [rate, setRate] = useState(formatRateNumber(loan.annual_rate_pct));
  const [tenure, setTenure] = useState(String(loan.tenure_months));
  const [emi, setEmi] = useState(loan.emi_paise > 0 ? paiseToRupeesInput(loan.emi_paise) : '');
  const [firstDue, setFirstDue] = useState(loan.first_due_on ?? '');
  const [goldStart, setGoldStart] = useState(loan.start_on ?? '');
  const [goldClosing, setGoldClosing] = useState(loan.maturity_on ?? '');
  const [openingPaid, setOpeningPaid] = useState(String(loan.opening_paid_instalments));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const ownerOptions = (owners ?? []).filter(
    (option) => option.active || option.name === loan.owner,
  );
  if (loan.owner && !ownerOptions.some((option) => option.name === loan.owner)) {
    ownerOptions.push({ id: -1, name: loan.owner, active: false });
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const trimmedName = name.trim();
    if (!trimmedName) {
      setError('Enter a name for the loan.');
      return;
    }

    const body: LoanUpdateInput = {
      name: trimmedName,
      type,
      lender: lender.trim(),
      owner,
    };

    if (type === 'gold') {
      const collateral: Record<string, unknown> = {};
      if (loanAccountId.trim()) collateral.loan_id = loanAccountId.trim();
      if (grossWeight.trim() !== '') {
        if (!/^\d+(\.\d+)?$/.test(grossWeight.trim()) || Number(grossWeight.trim()) <= 0) {
          setError('Enter the gross weight in grams as a positive number, or leave it blank.');
          return;
        }
        collateral.gross_weight_g = Number(grossWeight.trim());
      }
      body.collateral = collateral;
    } else if (loan.type === 'gold') {
      body.collateral = {};
    }

    if (canEditTerms) {
      const principalPaise = rupeesToPaise(principal);
      if (principalPaise === null || principalPaise <= 0) {
        setError('Enter the loan principal in rupees, for example 500000.');
        return;
      }
      body.principal_paise = principalPaise;
      const rateText = rate.trim();
      if (!/^\d+(\.\d+)?$/.test(rateText)) {
        setError('Enter the annual interest rate as a number, for example 9.5.');
        return;
      }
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
        body.annual_rate_pct = rateText;
        body.tenure_months = 0;
        body.emi_paise = null;
        body.first_due_on = null;
        body.opening_paid_instalments = 0;
        body.start_on = goldStart;
        body.maturity_on = goldClosing;
      } else if (isBullet) {
        body.annual_rate_pct = '0';
        body.tenure_months = 0;
        body.emi_paise = null;
        body.first_due_on = null;
        body.start_on = null;
        body.maturity_on = null;
        body.opening_paid_instalments = 0;
      } else {
        const tenureText = tenure.trim();
        if (!/^\d+$/.test(tenureText) || Number(tenureText) < 1) {
          setError('Enter the tenure in months as a whole number, for example 24.');
          return;
        }
        let emiPaise: number | null = null;
        if (emi.trim() !== '') {
          const parsedEmi = rupeesToPaise(emi);
          if (parsedEmi === null || parsedEmi <= 0) {
            setError('Enter the EMI in rupees, or leave it blank to calculate it.');
            return;
          }
          emiPaise = parsedEmi;
        }
        let openingPaidCount: number | null = null;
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
        body.emi_paise = emiPaise;
        body.first_due_on = firstDue || null;
        body.start_on = null;
        body.maturity_on = null;
        body.opening_paid_instalments = openingPaidCount;
      }
    }

    setBusy(true);
    setError(null);
    try {
      const updated = await api.updateLoan(loan.id, body);
      onSaved(updated);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <h2 className="serif">Edit loan</h2>
      <p className="panel-intro">
        Update the loan&apos;s name, type, lender, owner or terms. Terms (including gold-loan start
        and closing dates and rate) can be corrected until the first payment is recorded.
      </p>
      <form className="form" onSubmit={handleSubmit} noValidate>
        <div className="form-grid">
          <Field label="Loan name" htmlFor="edit-loan-name">
            <input
              id="edit-loan-name"
              className="input"
              type="text"
              value={name}
              onChange={(event) => setName(event.target.value)}
              autoComplete="off"
            />
          </Field>
          <Field label="Type" htmlFor="edit-loan-type">
            <select
              id="edit-loan-type"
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
          <Field label="Lender" htmlFor="edit-loan-lender" hint="Optional.">
            <input
              id="edit-loan-lender"
              className="input"
              type="text"
              value={lender}
              onChange={(event) => setLender(event.target.value)}
              placeholder="e.g. HDFC Bank"
              autoComplete="off"
            />
          </Field>
          <Field label="Owner" htmlFor="edit-loan-owner">
            <select
              id="edit-loan-owner"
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
          {type === 'gold' && (
            <>
              <Field
                label="Loan / account ID"
                htmlFor="edit-loan-account-id"
                hint="As printed on the bank receipt."
              >
                <input
                  id="edit-loan-account-id"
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
                htmlFor="edit-loan-gross-weight"
                hint="Weight of the gold pledged."
              >
                <input
                  id="edit-loan-gross-weight"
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

        {canEditTerms ? (
          <>
            <h3 className="serif form-subhead">Loan terms</h3>
            <div className="form-grid">
              <Field label="Principal (₹)" htmlFor="edit-loan-principal">
                <input
                  id="edit-loan-principal"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={principal}
                  onChange={(event) => setPrincipal(event.target.value)}
                  autoComplete="off"
                />
              </Field>
              {isGold && (
                <>
                  <Field label="Start date (pledging)" htmlFor="edit-loan-gold-start">
                    <input
                      id="edit-loan-gold-start"
                      className="input"
                      type="date"
                      value={goldStart}
                      onChange={(event) => {
                        const value = event.target.value;
                        setGoldStart(value);
                        if (value) setGoldClosing(addMonthsIso(value, 11));
                      }}
                    />
                  </Field>
                  <Field
                    label="Closing date"
                    htmlFor="edit-loan-gold-closing"
                    hint="Usually 11 months from the start date."
                  >
                    <input
                      id="edit-loan-gold-closing"
                      className="input"
                      type="date"
                      value={goldClosing}
                      onChange={(event) => setGoldClosing(event.target.value)}
                    />
                  </Field>
                  <Field label="Annual interest rate (% p.a.)" htmlFor="edit-loan-rate">
                    <input
                      id="edit-loan-rate"
                      className="input fig"
                      type="text"
                      inputMode="decimal"
                      value={rate}
                      onChange={(event) => setRate(event.target.value)}
                      autoComplete="off"
                    />
                  </Field>
                </>
              )}
              {!isGold && !isBullet && (
                <>
                  <Field label="Annual interest rate (% p.a.)" htmlFor="edit-loan-rate">
                    <input
                      id="edit-loan-rate"
                      className="input fig"
                      type="text"
                      inputMode="decimal"
                      value={rate}
                      onChange={(event) => setRate(event.target.value)}
                      autoComplete="off"
                    />
                  </Field>
                  <Field label="Tenure (months)" htmlFor="edit-loan-tenure">
                    <input
                      id="edit-loan-tenure"
                      className="input fig"
                      type="text"
                      inputMode="numeric"
                      value={tenure}
                      onChange={(event) => setTenure(event.target.value)}
                      autoComplete="off"
                    />
                  </Field>
                  <Field
                    label="EMI (₹)"
                    htmlFor="edit-loan-emi"
                    hint="Leave blank to recalculate from principal, rate and tenure."
                  >
                    <input
                      id="edit-loan-emi"
                      className="input fig"
                      type="text"
                      inputMode="decimal"
                      value={emi}
                      onChange={(event) => setEmi(event.target.value)}
                      placeholder="Calculated automatically"
                      autoComplete="off"
                    />
                  </Field>
                  <Field label="First EMI due on" htmlFor="edit-loan-first-due" hint="Optional.">
                    <input
                      id="edit-loan-first-due"
                      className="input"
                      type="date"
                      value={firstDue}
                      onChange={(event) => setFirstDue(event.target.value)}
                    />
                  </Field>
                  <Field
                    label="EMIs already paid"
                    htmlFor="edit-loan-opening-paid"
                    hint="Leave blank to count EMIs whose due date has passed."
                  >
                    <input
                      id="edit-loan-opening-paid"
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
            </div>
          </>
        ) : (
          <p className="hint form-hint">
            Payments have been recorded (or the loan is closed), so principal, rate, dates, tenure,
            EMI and EMIs already paid are locked. Name, type, lender and owner can still be edited.
            Close and re-add the loan to change its structure.
          </p>
        )}

        {error && <ErrorNote message={error} />}
        <div className="form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Saving…' : 'Save changes'}
          </button>
          <button type="button" className="btn-quiet" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
    </section>
  );
}

function ScheduleTable({ items }: { items: ScheduleItem[] }) {
  return (
    <div
      className="table-scroll"
      role="region"
      aria-label="Payment schedule"
      tabIndex={0}
    >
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
  const [paymentDate, setPaymentDate] = useState(todayISO());
  const [note, setNote] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const isGoldLoan = loan.type === 'gold';

  // Refresh the prefilled amount when the EMI or status changes (for example after a recast).
  const prefillKey = `${loan.id}:${loan.emi_paise}:${loan.status}`;
  useEffect(() => {
    setAmount(loan.status === 'active' && loan.emi_paise > 0 ? paiseToRupeesInput(loan.emi_paise) : '');
    setPrincipal('');
    setInterest('');
    setMode('');
    setPaymentDate(todayISO());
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
    if (!isGoldLoan) {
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
    }

    const body: PaymentInput = { amount_paise: amountPaise };
    if (principalPaise !== null && interestPaise !== null) {
      body.principal_paise = principalPaise;
      body.interest_paise = interestPaise;
    }
    if (mode) body.mode = mode;
    if (paymentDate) body.on = paymentDate;
    if (note.trim()) body.note = note.trim();

    setBusy(true);
    setError(null);
    try {
      await api.recordLoanPayment(loan.id, body);
      setAmount(loan.emi_paise > 0 ? paiseToRupeesInput(loan.emi_paise) : '');
      setPrincipal('');
      setInterest('');
      setMode('');
      setPaymentDate(todayISO());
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
        {isGoldLoan ? (
          <p className="hint form-hint">
            Interest is calculated on the outstanding principal for the days since the last
            payment (simple interest, actual days ÷ 365). The payment clears accrued interest
            first; only the remainder reduces principal, and future interest is charged on that
            lower principal.
          </p>
        ) : (
          <>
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
              {loan.tenure_months > 0
                ? 'Leave both split fields blank to use the scheduled split for the next instalment.'
                : 'For a bullet loan, enter principal and interest parts to split the payment; if left blank, the payment reduces principal first.'}
            </p>
          </>
        )}
        <div className="form-grid form-grid-2">
          <Field label="Payment date" htmlFor="pay-date">
            <input
              id="pay-date"
              className="input"
              type="date"
              value={paymentDate}
              onChange={(event) => setPaymentDate(event.target.value)}
            />
          </Field>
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
        </div>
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
  const [closeDate, setCloseDate] = useState(todayISO());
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
    if (closeDate) body.on = closeDate;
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
        <Field label="Closed on" htmlFor="close-date" hint="Actual date the loan was closed.">
          <input
            id="close-date"
            className="input"
            type="date"
            value={closeDate}
            onChange={(event) => {
              setCloseDate(event.target.value);
              setConfirming(false);
            }}
          />
        </Field>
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
