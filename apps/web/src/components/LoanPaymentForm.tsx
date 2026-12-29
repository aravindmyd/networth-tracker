import { useEffect, useState, type FormEvent } from 'react';
import {
  api,
  errorMessage,
  type Loan,
  type PaymentInput,
  type ScheduleItem,
} from '../api';
import { formatDate, formatInr, rupeesToPaise, todayISO } from '../format';
import { ErrorNote, Field, Notice, Tabs, type TabOption } from './ui';

export type LoanPaymentMode = 'emi' | 'custom';

export interface LoanPaymentFormProps {
  loan: Loan;
  /** Next unpaid scheduled instalment (when available, e.g. on LoanDetail). */
  nextEmi?: ScheduleItem | null;
  /** Whether the Scheduled EMI tab should be offered. */
  canMarkEmi?: boolean;
  /** Prefix for input IDs so dialog and inline instances never collide. */
  idPrefix: string;
  /** Layout variant: modal sheet vs inline detail panel. */
  variant?: 'sheet' | 'panel';
  /** Auto-focus the amount input when opening directly on the custom tab inside a sheet. */
  autoFocusAmount?: boolean;
  onCancel: () => void;
  /** Called after the scheduled EMI is marked paid. */
  onEmiPaid: (message: string) => void;
  /** Called after a custom payment is recorded. */
  onCustomPaid: (message: string) => void;
}

export function LoanPaymentForm({
  loan,
  nextEmi = null,
  canMarkEmi: canMarkEmiProp,
  idPrefix,
  variant = 'sheet',
  autoFocusAmount = false,
  onCancel,
  onEmiPaid,
  onCustomPaid,
}: LoanPaymentFormProps) {
  const canMarkEmi =
    canMarkEmiProp ??
    (loan.status === 'active' && loan.tenure_months > 0 && loan.emi_paise > 0);
  const [entryMode, setEntryMode] = useState<LoanPaymentMode>(canMarkEmi ? 'emi' : 'custom');
  const [emiDate, setEmiDate] = useState(() => todayISO());
  const [amount, setAmount] = useState('');
  const [paymentDate, setPaymentDate] = useState(() => todayISO());
  const [paymentMode, setPaymentMode] = useState('');
  const [note, setNote] = useState('');
  const [principal, setPrincipal] = useState('');
  const [interest, setInterest] = useState('');
  const [splitOpen, setSplitOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const isGoldLoan = loan.type === 'gold';

  // Fall back to custom payment if the final scheduled EMI was just paid.
  useEffect(() => {
    if (!canMarkEmi && entryMode === 'emi') {
      setEntryMode('custom');
    }
  }, [canMarkEmi, entryMode]);

  // Reset form state when the loan identity, EMI, or status changes (e.g. after a recast).
  const prefillKey = `${loan.id}:${loan.emi_paise}:${loan.status}`;
  useEffect(() => {
    const today = todayISO();
    setEmiDate(today);
    setAmount('');
    setPaymentDate(today);
    setPaymentMode('');
    setNote('');
    setPrincipal('');
    setInterest('');
    setSplitOpen(false);
    setError(null);
  }, [prefillKey]);

  const emiAmountPaise = nextEmi ? nextEmi.emi_paise : loan.emi_paise;
  const modeOptions: TabOption<LoanPaymentMode>[] = [
    ...(canMarkEmi
      ? [
          {
            value: 'emi' as const,
            label: `Scheduled EMI (${formatInr(emiAmountPaise)})`,
          },
        ]
      : []),
    { value: 'custom', label: 'Custom payment' },
  ];

  function changeEntryMode(next: LoanPaymentMode) {
    setEntryMode(next);
    setError(null);
    setSuccess(null);
  }

  async function handleConfirmEmiPaid() {
    if (busy) return;
    if (!emiDate) {
      setError('Choose the date the EMI was paid.');
      return;
    }
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const payment = await api.markEmiPaid(loan.id, emiDate);
      const dateSuffix = emiDate !== todayISO() ? ` on ${formatDate(emiDate)}` : '';
      if (nextEmi) {
        const dueLabel = nextEmi.due_on ? ` (due ${formatDate(nextEmi.due_on)})` : '';
        onEmiPaid(
          `EMI #${nextEmi.number}${dueLabel} of ${formatInr(payment.amount_paise)} marked paid${dateSuffix}.`,
        );
      } else {
        onEmiPaid(
          `EMI of ${formatInr(payment.amount_paise)} marked paid for ${loan.name}${dateSuffix}.`,
        );
      }
      setEmiDate(todayISO());
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    setSuccess(null);

    const amountPaise = rupeesToPaise(amount);
    if (amountPaise === null || amountPaise <= 0) {
      setError('Enter the payment amount in rupees, for example 25000.');
      return;
    }
    if (amountPaise > loan.remaining_total_paise) {
      setError(
        `Amount cannot be more than the outstanding balance of ${formatInr(loan.remaining_total_paise)}.`,
      );
      return;
    }
    if (!paymentDate) {
      setError('Choose the date the payment was made.');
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
          setSplitOpen(true);
          setError('Enter the principal part of the payment in rupees, for example 35000.');
          return;
        }
      }
      if (interestText !== '') {
        interestPaise = rupeesToPaise(interestText);
        if (interestPaise === null || interestPaise < 0) {
          setSplitOpen(true);
          setError('Enter the interest part of the payment in rupees, for example 13117.');
          return;
        }
      }
      if ((principalPaise === null) !== (interestPaise === null)) {
        setSplitOpen(true);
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
        setSplitOpen(true);
        setError('Principal and interest should add up to the payment amount.');
        return;
      }
    }

    const body: PaymentInput = {
      amount_paise: amountPaise,
      on: paymentDate,
    };
    if (principalPaise !== null && interestPaise !== null) {
      body.principal_paise = principalPaise;
      body.interest_paise = interestPaise;
    }
    if (paymentMode) body.mode = paymentMode;
    if (note.trim()) body.note = note.trim();

    setBusy(true);
    try {
      await api.recordLoanPayment(loan.id, body);
      const message = `Payment of ${formatInr(amountPaise)} recorded for ${loan.name} on ${formatDate(paymentDate)}.`;
      setAmount('');
      setPrincipal('');
      setInterest('');
      setPaymentMode('');
      setPaymentDate(todayISO());
      setNote('');
      setSplitOpen(false);
      if (variant === 'panel') {
        setSuccess(message);
      }
      onCustomPaid(message);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const actionsClass = variant === 'sheet' ? 'form-actions sheet-actions' : 'form-actions';
  const amountHint =
    loan.emi_paise > 0
      ? `Monthly EMI ${formatInr(loan.emi_paise)}`
      : `Outstanding ${formatInr(loan.remaining_total_paise)}`;

  return (
    <>
      {canMarkEmi && (
        <Tabs
          label="Payment type"
          variant="pills"
          className="payment-mode-tabs"
          value={entryMode}
          options={modeOptions}
          onChange={changeEntryMode}
        />
      )}

      {entryMode === 'emi' && canMarkEmi ? (
        <>
          <dl className="sheet-kv">
            <div>
              <dt>Loan</dt>
              <dd>{loan.name}</dd>
            </div>
            {nextEmi && (
              <div>
                <dt>Instalment</dt>
                <dd className="fig">EMI #{nextEmi.number}</dd>
              </div>
            )}
            {nextEmi?.due_on && (
              <div>
                <dt>Due date</dt>
                <dd>{formatDate(nextEmi.due_on)}</dd>
              </div>
            )}
            <div>
              <dt>EMI amount</dt>
              <dd className="fig">{formatInr(emiAmountPaise)}</dd>
            </div>
            {nextEmi && (
              <>
                <div>
                  <dt>Principal</dt>
                  <dd className="fig">{formatInr(nextEmi.principal_paise)}</dd>
                </div>
                <div>
                  <dt>Interest</dt>
                  <dd className="fig">{formatInr(nextEmi.interest_paise)}</dd>
                </div>
              </>
            )}
          </dl>
          <div className="form">
            <Field
              label="Payment date"
              htmlFor={`${idPrefix}-emi-date`}
              hint="Defaults to today · change if backdated"
            >
              <input
                id={`${idPrefix}-emi-date`}
                className="input"
                type="date"
                value={emiDate}
                onChange={(event) => setEmiDate(event.target.value)}
              />
            </Field>
            {error && <ErrorNote message={error} />}
            {success && <Notice>{success}</Notice>}
            <div className={actionsClass}>
              <button
                type="button"
                className="btn"
                onClick={() => void handleConfirmEmiPaid()}
                disabled={busy}
              >
                {busy ? 'Recording…' : 'Confirm EMI paid'}
              </button>
              <button type="button" className="btn-quiet" onClick={onCancel} disabled={busy}>
                Cancel
              </button>
            </div>
          </div>
        </>
      ) : (
        <form className="form" onSubmit={handleSubmit} noValidate>
          <div className="form-grid form-grid-2">
            <Field
              label="Amount (₹)"
              htmlFor={`${idPrefix}-amount`}
              hint={amountHint}
            >
              <input
                id={`${idPrefix}-amount`}
                className="input fig"
                type="text"
                inputMode="decimal"
                value={amount}
                onChange={(event) => setAmount(event.target.value)}
                placeholder="e.g. 25000"
                autoComplete="off"
                data-autofocus={autoFocusAmount || undefined}
              />
            </Field>
            <Field
              label="Payment date"
              htmlFor={`${idPrefix}-date`}
              hint="Defaults to today · change if backdated"
            >
              <input
                id={`${idPrefix}-date`}
                className="input"
                type="date"
                value={paymentDate}
                onChange={(event) => setPaymentDate(event.target.value)}
              />
            </Field>
          </div>
          <div className="form-grid form-grid-2">
            <Field label="Payment mode (optional)" htmlFor={`${idPrefix}-mode`}>
              <select
                id={`${idPrefix}-mode`}
                className="input"
                value={paymentMode}
                onChange={(event) => setPaymentMode(event.target.value)}
              >
                <option value="">Not specified</option>
                <option value="UPI">UPI</option>
                <option value="Bank transfer">Bank transfer</option>
                <option value="Cash">Cash</option>
                <option value="Cheque">Cheque</option>
                <option value="Auto debit">Auto debit</option>
              </select>
            </Field>
            <Field label="Note (optional)" htmlFor={`${idPrefix}-note`}>
              <input
                id={`${idPrefix}-note`}
                className="input"
                type="text"
                value={note}
                maxLength={500}
                onChange={(event) => setNote(event.target.value)}
                placeholder="e.g. Part payment"
                autoComplete="off"
              />
            </Field>
          </div>
          {isGoldLoan ? (
            <p className="hint form-hint">
              Interest is calculated on the outstanding principal for the days since the last
              payment (simple interest, actual days ÷ 365). The payment clears accrued interest
              first; only the remainder reduces principal.
            </p>
          ) : (
            <details
              className="payment-split-details"
              open={splitOpen}
              onToggle={(event) => setSplitOpen(event.currentTarget.open)}
            >
              <summary>
                Customize principal / interest split{' '}
                <span className="muted">(auto-calculated from schedule)</span>
              </summary>
              <div className="payment-split-body">
                <div className="form-grid form-grid-2">
                  <Field label="Principal part (₹)" htmlFor={`${idPrefix}-principal`}>
                    <input
                      id={`${idPrefix}-principal`}
                      className="input fig"
                      type="text"
                      inputMode="decimal"
                      value={principal}
                      onChange={(event) => setPrincipal(event.target.value)}
                      placeholder="Optional"
                      autoComplete="off"
                    />
                  </Field>
                  <Field label="Interest part (₹)" htmlFor={`${idPrefix}-interest`}>
                    <input
                      id={`${idPrefix}-interest`}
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
                    ? 'Leave both blank to use the scheduled split for the next instalment.'
                    : 'For a bullet loan, enter both to split the payment; if blank, it reduces principal first.'}
                </p>
              </div>
            </details>
          )}
          {error && <ErrorNote message={error} />}
          {success && <Notice>{success}</Notice>}
          <div className={actionsClass}>
            <button type="submit" className="btn" disabled={busy}>
              {busy ? 'Recording…' : 'Record payment'}
            </button>
            <button type="button" className="btn-quiet" onClick={onCancel} disabled={busy}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </>
  );
}
