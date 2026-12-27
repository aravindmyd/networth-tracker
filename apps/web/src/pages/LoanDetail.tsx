import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import {
  api,
  ApiError,
  errorMessage,
  type CloseLoanInput,
  type Loan,
  type LoanPayment,
  type LoanPaymentUpdateInput,
  type LoanType,
  type LoanUpdateInput,
  type PaymentInput,
  type PrepaymentMode,
  type ScheduleItem,
} from '../api';
import { FormErrorSummary, FormSheet } from '../components/FormSheet';
import {
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Money,
  Notice,
  PageHead,
  Tabs,
  type TabOption,
} from '../components/ui';
import {
  focusInvalidField,
  invalidFieldProps,
  type FieldErrors,
} from '../formErrors';
import {
  IconCalendar,
  IconCheck,
  IconChevronRight,
  IconCreditCard,
  IconEdit,
  IconFileText,
  IconHistory,
  IconInfo,
  IconWallet,
} from '../components/icons';
import { loanEditCopy } from '../editCopy';
import {
  LOAN_PANEL_META,
  availableLoanPanels,
  loanOverviewGroups,
  type LoanOverviewInput,
  type LoanPanelId,
} from '../detailSections';
import { DocumentsPanel } from '../components/DocumentsPanel';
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
  const location = useLocation();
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
  const [editNotice, setEditNotice] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState<string | null>(null);
  const [emiNotice, setEmiNotice] = useState<string | null>(null);
  const [confirmPayment, setConfirmPayment] = useState<LoanPayment | null>(null);
  const [paymentRemoving, setPaymentRemoving] = useState(false);
  const [paymentRemoveError, setPaymentRemoveError] = useState<string | null>(null);
  const [paymentNotice, setPaymentNotice] = useState<string | null>(null);
  const [editPayment, setEditPayment] = useState<LoanPayment | null>(null);
  const [pendingPaymentFocusId, setPendingPaymentFocusId] = useState<number | null>(null);
  const [pendingNoticeFocus, setPendingNoticeFocus] = useState(false);
  const paymentHeadingRef = useRef<HTMLHeadingElement>(null);
  const paymentTriggerIdRef = useRef<string | null>(null);
  const editTriggerIdRef = useRef<string | null>(null);
  const cancelDeleteRef = useRef<HTMLButtonElement>(null);
  const detailPanelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!confirmRemove) return;
    const frame = window.requestAnimationFrame(() => {
      cancelDeleteRef.current?.focus();
    });
    return () => window.cancelAnimationFrame(frame);
  }, [confirmRemove]);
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
  const paymentsEditable = isActive;
  const hasLegacyPrepayment = loan?.has_legacy_prepayment === true;
  const latestPaymentId = payments.reduce(
    (latest, payment) => Math.max(latest, payment.id),
    -1,
  );

  function canEditPayment(): boolean {
    return paymentsEditable && !hasLegacyPrepayment;
  }

  function canRemovePayment(payment: LoanPayment): boolean {
    if (!paymentsEditable) return false;
    if (hasLegacyPrepayment) {
      return !payment.is_prepayment && payment.id === latestPaymentId;
    }
    return true;
  }

  function openRecordPaymentPanel() {
    setEditNotice(null);
    setCloseNotice(null);
    setConfirmRemove(false);
    setConfirmPayment(null);
    setPaymentRemoveError(null);
    setPaymentNotice(null);
    setEmiNotice(null);
    navigate(`/loans/${loanId}#record-payment`);
  }

  function startRemovePayment(payment: LoanPayment) {
    paymentTriggerIdRef.current = `remove-payment-trigger-${payment.id}`;
    setConfirmPayment(payment);
    setEditPayment(null);
    setPaymentRemoveError(null);
    setPaymentNotice(null);
    setEditNotice(null);
    setEmiNotice(null);
    setConfirmRemove(false);
    setPendingPaymentFocusId(null);
    setPendingNoticeFocus(false);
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

  function startEditPayment(payment: LoanPayment) {
    editTriggerIdRef.current = `edit-payment-trigger-${payment.id}`;
    setEditPayment(payment);
    setConfirmPayment(null);
    setPaymentRemoveError(null);
    setPaymentNotice(null);
    setEditNotice(null);
    setEmiNotice(null);
    setConfirmRemove(false);
    setPendingPaymentFocusId(null);
    setPendingNoticeFocus(false);
    window.requestAnimationFrame(() => {
      document.getElementById('edit-payment-panel')?.scrollIntoView({ block: 'nearest' });
    });
  }

  function closeEditPayment() {
    const triggerId = editTriggerIdRef.current;
    setEditPayment(null);
    if (triggerId) {
      window.requestAnimationFrame(() => document.getElementById(triggerId)?.focus());
    }
  }

  function handlePaymentEdited(updated: LoanPayment, message: string) {
    setEditPayment(null);
    setPaymentNotice(message);
    setPendingPaymentFocusId(updated.id);
    setPendingNoticeFocus(false);
    reload();
  }

  async function handleRemovePayment() {
    if (!loan || !confirmPayment || paymentRemoving) return;
    const payment = confirmPayment;
    setPaymentRemoving(true);
    setPaymentRemoveError(null);
    try {
      await api.removeLoanPayment(loan.id, payment.id);
      setConfirmPayment(null);
      const label = payment.is_prepayment ? 'Prepayment' : 'Payment';
      const recalculationCopy =
        loan.type === 'gold'
          ? 'Gold-loan accrued interest, balance and later payment allocations recalculated.'
          : 'Loan balance, schedule and later payment allocations recalculated.';
      setPaymentNotice(
        `${label} of ${formatInr(payment.amount_paise)} on ${formatDate(payment.on)} removed. ${recalculationCopy}`,
      );
      setPendingPaymentFocusId(null);
      setPendingNoticeFocus(true);
      reload();
    } catch (err) {
      setPaymentRemoveError(errorMessage(err));
    } finally {
      setPaymentRemoving(false);
    }
  }

  function handleEmiPaid(message: string) {
    setEmiNotice(message);
    setPaymentNotice(null);
    reload();
    window.scrollTo(0, 0);
  }

  function handleClosed(message: string) {
    setCloseNotice(message);
    reload();
    navigate(`/loans/${loanId}`, { replace: true });
    window.scrollTo(0, 0);
  }

  function handleSaved(updated: Loan) {
    setEditNotice(`${updated.name} updated.`);
    setPaymentNotice(null);
    reload();
    navigate(`/loans/${loanId}`, { replace: true });
    window.scrollTo(0, 0);
  }

  function openEditPanel() {
    setEditNotice(null);
    setConfirmRemove(false);
    setConfirmPayment(null);
    setPaymentRemoveError(null);
    setPaymentNotice(null);
    navigate(`/loans/${loanId}#edit`);
  }

  function closeEditPanel() {
    navigate(`/loans/${loanId}`);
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

  useEffect(() => {
    if (editPayment && !payments.some((payment) => payment.id === editPayment.id)) {
      setEditPayment(null);
    }
  }, [payments, editPayment]);

  useEffect(() => {
    if (pendingPaymentFocusId === null) return;
    if (!payments.some((payment) => payment.id === pendingPaymentFocusId)) {
      if (!loading) setPendingPaymentFocusId(null);
      return;
    }
    const frame = window.requestAnimationFrame(() => {
      document.getElementById(`edit-payment-trigger-${pendingPaymentFocusId}`)?.focus({
        preventScroll: true,
      });
      setPendingPaymentFocusId(null);
    });
    return () => window.cancelAnimationFrame(frame);
  }, [payments, pendingPaymentFocusId, loading]);

  useEffect(() => {
    if (!pendingNoticeFocus) return;
    const frame = window.requestAnimationFrame(() => {
      document.getElementById('payment-notice')?.focus({ preventScroll: true });
      setPendingNoticeFocus(false);
    });
    return () => window.cancelAnimationFrame(frame);
  }, [pendingNoticeFocus, paymentNotice]);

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

  const overviewInput: LoanOverviewInput = {
    status: loan?.status ?? 'active',
    hasPayments: payments.length > 0,
  };
  const overviewGroups = loan ? loanOverviewGroups(overviewInput) : [];
  const availablePanels = loan ? availableLoanPanels(overviewInput) : [];
  const hashId = location.hash.startsWith('#') ? location.hash.slice(1) : '';
  const activePanel = availablePanels.includes(hashId as LoanPanelId)
    ? (hashId as LoanPanelId)
    : null;
  const panelKey = activePanel ?? 'overview';
  const previousPanelRef = useRef<string>(panelKey);

  useEffect(() => {
    if (previousPanelRef.current === panelKey) return;
    const previous = previousPanelRef.current;
    previousPanelRef.current = panelKey;
    if (activePanel === 'edit' || previous === 'edit') return;
    window.scrollTo(0, 0);
    if (activePanel) {
      window.requestAnimationFrame(() => {
        detailPanelRef.current?.querySelector<HTMLElement>('h2')?.focus({ preventScroll: true });
      });
    } else if (previous !== 'overview') {
      window.requestAnimationFrame(() => {
        document.getElementById('main-content')?.focus({ preventScroll: true });
      });
    }
  }, [panelKey, activePanel]);

  const sub = loan
    ? [loanTypeLabel(loan.type), loan.lender, statusLabel(loan.status)].filter(Boolean).join(', ')
    : undefined;

  const overviewSummaries: Partial<Record<LoanPanelId, string>> = {};
  if (loan) {
    if (overviewInput.status === 'active') {
      if (remainingSchedule.length > 0) {
        overviewSummaries.schedule = nextEmi?.due_on
          ? `${remainingSchedule.length} ${remainingSchedule.length === 1 ? 'EMI' : 'EMIs'} remaining · next ${formatDate(nextEmi.due_on)}`
          : `${remainingSchedule.length} ${remainingSchedule.length === 1 ? 'EMI' : 'EMIs'} remaining`;
      } else if (schedule.length === 0) {
        overviewSummaries.schedule = loan.type === 'gold' ? 'Gold loan bullet repayment' : 'Bullet repayment';
      } else {
        overviewSummaries.schedule = 'All scheduled EMIs recorded';
      }
      overviewSummaries['record-payment'] = nextEmi
        ? `Next EMI ${formatInr(nextEmi.emi_paise)}${nextEmi.due_on ? ` due ${formatDate(nextEmi.due_on)}` : ''} — or record a custom or dated payment.`
        : loan.emi_paise > 0
          ? `Monthly EMI ${formatInr(loan.emi_paise)} — record a custom or dated payment.`
          : 'Record a custom or dated payment against this loan.';
      overviewSummaries.prepayment = `Outstanding principal ${formatInr(loan.outstanding_principal_paise)} (separate from regular EMI)`;
    }
    if (payments.length > 0) {
      overviewSummaries.payments = `${payments.length} recorded ${payments.length === 1 ? 'entry' : 'entries'}`;
    }
    overviewSummaries.edit =
      payments.length > 0
        ? 'Update name, lender or family member (terms are locked).'
        : 'Update name, lender, family member or terms.';
  }

  const LOAN_CARD_ICONS: Record<LoanPanelId, typeof IconInfo> = {
    details: IconInfo,
    schedule: IconCalendar,
    'record-payment': IconCreditCard,
    prepayment: IconWallet,
    payments: IconHistory,
    close: IconCheck,
    edit: IconEdit,
    documents: IconFileText,
  };

  function renderSchedulePanel(current: Loan) {
    return (
      <section className="panel detail-section" id="schedule">
        <h2 className="serif" tabIndex={-1}>
          Payment schedule
        </h2>
        <p className="panel-intro">
          {current.type === 'gold'
            ? 'Gold loans are repaid as a bullet; pay interest or close the loan when settled.'
            : 'Upcoming instalments from the remaining repayment schedule.'}
        </p>
        {schedule.length === 0 ? (
          <p className="muted schedule-note">
            {current.type === 'gold'
              ? `Gold loan — bullet repayment${current.maturity_on ? `, closing ${formatDate(current.maturity_on)}` : ''}. There is no EMI schedule; pay interest or close the loan when settled.`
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
    );
  }

  function renderPaymentsPanel(loan: Loan) {
    return (
                <section className="panel detail-section" id="payments">
                  <h2 className="serif" tabIndex={-1}>Payments</h2>
                  {!paymentsEditable ? (
                    <p className="hint payments-note">
                      This loan is closed, so its payments are locked and cannot be edited or
                      removed.
                    </p>
                  ) : (
                    <>
                      <p className="hint payments-note">
                        Edit or remove any recorded payment or prepayment. Balances, schedules and
                        later payment allocations are recalculated from the remaining history;
                        removing a regular-loan prepayment reverses its recast.
                      </p>
                      {hasLegacyPrepayment && (
                        <p className="hint payments-note">
                          This loan has a legacy prepayment without a recast snapshot. Editing
                          and prepayment reversal are locked; only removing the latest payment
                          is available when it is a regular payment.
                        </p>
                      )}
                    </>
                  )}
                  {editPayment && (
                    <PaymentEditPanel
                      key={editPayment.id}
                      loan={loan}
                      payment={editPayment}
                      onCancel={closeEditPayment}
                      onSaved={handlePaymentEdited}
                    />
                  )}
                  {confirmPayment && (
                    <section
                      className="panel confirm-panel confirm-panel-danger"
                      id="remove-payment-panel"
                      role="group"
                      aria-labelledby="remove-payment-title"
                      onKeyDown={(event) => {
                        if (event.key === 'Escape' && !paymentRemoving) {
                          event.preventDefault();
                          closePaymentConfirm();
                        }
                      }}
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
                        dated {formatDate(confirmPayment.on)} from {loan.name}?{' '}
                        {loan.type === 'gold'
                          ? 'Gold-loan accrued interest, the outstanding balance and later payment allocations will be recalculated from the pledge date.'
                          : confirmPayment.is_prepayment
                            ? 'Its recast will be reversed and the loan schedule, balance and later payment allocations recalculated from the remaining history.'
                            : 'The loan balance, schedule and later payment allocations will be recalculated from the remaining history.'}{' '}
                        This cannot be undone.
                      </p>
                      {paymentRemoveError && <ErrorNote message={paymentRemoveError} />}
                      <div className="form-actions">
                        <button
                          type="button"
                          className="btn btn-danger"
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
                              {paymentsEditable ? (
                                <div className="payment-row-actions">
                                  <button
                                    type="button"
                                    id={`edit-payment-trigger-${payment.id}`}
                                    className="lnk-btn"
                                    disabled={!canEditPayment()}
                                    title={
                                      !canEditPayment()
                                        ? 'Editing is locked on a loan with a legacy prepayment'
                                        : undefined
                                    }
                                    aria-label={`Edit ${payment.is_prepayment ? 'prepayment' : 'payment'} of ${formatInr(payment.amount_paise)} on ${formatDate(payment.on)}${!canEditPayment() ? ' (locked: legacy prepayment)' : ''}`}
                                    onClick={() => startEditPayment(payment)}
                                  >
                                    Edit
                                  </button>
                                  <button
                                    type="button"
                                    id={`remove-payment-trigger-${payment.id}`}
                                    className="lnk-btn"
                                    disabled={!canRemovePayment(payment)}
                                    title={
                                      !canRemovePayment(payment)
                                        ? payment.is_prepayment
                                          ? 'Prepayments cannot be reversed on a loan with a legacy prepayment'
                                          : 'Only the latest payment can be removed on a loan with a legacy prepayment, and only when it is a regular payment'
                                        : undefined
                                    }
                                    aria-label={`Remove ${payment.is_prepayment ? 'prepayment' : 'payment'} of ${formatInr(payment.amount_paise)} on ${formatDate(payment.on)}${!canRemovePayment(payment) ? ' (locked: legacy prepayment)' : ''}`}
                                    onClick={() => startRemovePayment(payment)}
                                  >
                                    Remove
                                  </button>
                                </div>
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
    );
  }

  function renderActivePanel(loan: Loan) {
    if (activePanel === 'details') {
      return (
        <section className="panel detail-section" id="details">
          <h2 className="serif" tabIndex={-1}>
            Loan details
          </h2>
          <p className="panel-intro">Terms, dates, status and reference details for {loan.name}.</p>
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
                  <dt className="muted">Family member</dt>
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
      );
    }
    if (activePanel === 'schedule') return renderSchedulePanel(loan);
    if (activePanel === 'record-payment') {
      return (
        <PaymentForm
          loan={loan}
          nextEmi={nextEmi}
          onChanged={reload}
          onEmiPaid={handleEmiPaid}
          onCancel={closeEditPanel}
        />
      );
    }
    if (activePanel === 'prepayment') return <PrepaymentForm loan={loan} onChanged={reload} />;
    if (activePanel === 'payments') return renderPaymentsPanel(loan);
    if (activePanel === 'close') return <CloseLoanForm loan={loan} onClosed={handleClosed} />;
    if (activePanel === 'edit') return null;
    if (activePanel === 'documents') {
      return <DocumentsPanel kind="loan" entityId={loan.id} />;
    }
    return null;
  }

  return (
    <div className="page detail-page">
      <PageHead
        title={loan?.name ?? 'Loan'}
        sub={sub}
        back={
          activePanel
            ? { to: `/loans/${loanId}`, label: 'Loan overview' }
            : { to: '/loans', label: 'Back to loans' }
        }
        actions={
          loan ? (
            <>
              {isActive && activePanel !== 'record-payment' && (
                <button type="button" className="btn" onClick={openRecordPaymentPanel}>
                  Record payment
                </button>
              )}
              <button
                type="button"
                className="btn-quiet"
                onClick={openEditPanel}
              >
                Edit loan
              </button>
              <button
                type="button"
                className="btn-quiet"
                onClick={() => {
                  setEditNotice(null);
                  setConfirmPayment(null);
                  setPaymentRemoveError(null);
                  setPaymentNotice(null);
                  setRemoveError(null);
                  setConfirmRemove(true);
                  window.scrollTo(0, 0);
                }}
              >
                Delete loan
              </button>
            </>
          ) : undefined
        }
      />

      {editNotice && <Notice>{editNotice}</Notice>}
      {emiNotice && <Notice>{emiNotice}</Notice>}
      {paymentNotice && <Notice id="payment-notice">{paymentNotice}</Notice>}
      {closeNotice && !isActive && <Notice>{closeNotice}</Notice>}

      {confirmRemove && loan && (
        <section
          className="panel confirm-panel confirm-panel-danger"
          role="group"
          aria-labelledby="delete-loan-heading"
          onKeyDown={(event) => {
            if (event.key === 'Escape' && !removing) {
              event.preventDefault();
              setConfirmRemove(false);
              setRemoveError(null);
            }
          }}
        >
          <h2 id="delete-loan-heading" className="serif">
            Delete {loan.name} permanently?
          </h2>
          <p className="panel-intro">
            This permanently deletes the loan, its schedule and all payment history. This cannot be
            undone. To keep a record after paying it off, use “Close loan” instead.
          </p>
          {removeError && <ErrorNote message={removeError} />}
          <div className="form-actions">
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void handleRemove()}
              disabled={removing}
            >
              {removing ? 'Deleting…' : 'Delete loan permanently'}
            </button>
            <button
              ref={cancelDeleteRef}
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
          <section className="section detail-summary detail-hero" aria-label="Loan summary">
    <div className="detail-figure">
      <p className="label muted">Remaining total</p>
      <p className="detail-big serif fig">
        <Money value={formatInr(loan.remaining_total_paise)} />
      </p>
      <p className="muted detail-sub">
        Outstanding principal{' '}
        <span className="fig">
          <Money value={formatInr(loan.outstanding_principal_paise)} />
        </span>
      </p>
      {loan.type === 'gold' && (
        <p className="muted small">
          Remaining total includes simple interest accrued to date.
        </p>
      )}
    </div>
            <dl className="kv detail-hero-kv">
              <div className="kv-row">
                <dt className="muted">Loan type</dt>
                <dd>{loanTypeLabel(loan.type)}</dd>
              </div>
              <div className="kv-row">
                <dt className="muted">Monthly EMI</dt>
                <dd className="fig num">
                  {loan.emi_paise > 0 ? formatInr(loan.emi_paise) : <span className="muted">None</span>}
                </dd>
              </div>
              <div className="kv-row">
                <dt className="muted">Interest rate</dt>
                <dd>
                  {loan.type === 'gold' || !isBullet
                    ? `${formatRateNumber(loan.annual_rate_pct)}% p.a.`
                    : 'None'}
                </dd>
              </div>
              <div className="kv-row">
                <dt className="muted">Tenure</dt>
                <dd>{isBullet ? 'Bullet repayment' : `${loan.tenure_months} months`}</dd>
              </div>
              {loan.owner && (
                <div className="kv-row">
                  <dt className="muted">Family member</dt>
                  <dd>{loan.owner}</dd>
                </div>
              )}
              <div className="kv-row">
                <dt className="muted">Status</dt>
                <dd>
                  <span className="tag">{statusLabel(loan.status)}</span>
                </dd>
              </div>
            </dl>
          </section>

          {!isActive && (
            <p className="state-note">
              This loan is closed. It is kept for your records and no longer counts towards net
              worth or monthly EMI.
            </p>
          )}

          {activePanel === 'edit' && (
            <EditLoanForm
              loan={loan}
              canEditTerms={isActive && payments.length === 0}
              onSaved={handleSaved}
              onCancel={closeEditPanel}
            />
          )}

          {activePanel && activePanel !== 'edit' ? (
            <div className="detail-panel" ref={detailPanelRef}>
              {renderActivePanel(loan)}
            </div>
          ) : (
            <div className="detail-overview">
              {overviewGroups.map((group) => (
                <section
                  key={group.id}
                  className="settings-group detail-group"
                  aria-labelledby={`loan-group-${group.id}`}
                >
                  <div className="settings-group-head">
                    <h2 id={`loan-group-${group.id}`} className="settings-group-title">
                      {group.label}
                    </h2>
                    <p className="settings-group-desc">{group.description}</p>
                  </div>
                  <div className="settings-card-grid detail-card-grid">
                    {group.cards.map((card) => {
                      const Icon = LOAN_CARD_ICONS[card.id];
                      const meta = LOAN_PANEL_META[card.id];
                      return (
                        <Link
                          key={card.id}
                          to={`/loans/${loan.id}#${card.id}`}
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
          )}
        </>
      )}
    </div>
  );
}

const PAYMENT_MODES = ['', 'UPI', 'Bank transfer', 'Cash', 'Cheque', 'Auto debit'];

function PaymentEditPanel({
  loan,
  payment,
  onCancel,
  onSaved,
}: {
  loan: Loan;
  payment: LoanPayment;
  onCancel: () => void;
  onSaved: (payment: LoanPayment, message: string) => void;
}) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const isGold = loan.type === 'gold';
  const isPrepayment = payment.is_prepayment;
  const hasRecastMode = isPrepayment && !isGold && loan.tenure_months > 0;
  const [onDate, setOnDate] = useState(payment.on);
  const [amount, setAmount] = useState(paiseToRupeesInput(payment.amount_paise));
  const [prepayMode, setPrepayMode] = useState<PrepaymentMode>(
    payment.mode === 'reduce_emi' ? 'reduce_emi' : 'reduce_tenure',
  );
  const [paymentMode, setPaymentMode] = useState(payment.mode ?? '');
  const [note, setNote] = useState(payment.note ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    headingRef.current?.focus({ preventScroll: true });
  }, []);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    if (!onDate) {
      setError('Choose a payment date.');
      return;
    }
    if (onDate > todayISO()) {
      setError('Payment date cannot be in the future.');
      return;
    }
    const amountPaise = rupeesToPaise(amount);
    if (amountPaise === null || amountPaise <= 0) {
      setError('Enter a payment amount greater than zero, for example 48117.');
      return;
    }
    const body: LoanPaymentUpdateInput = { on: onDate, amount_paise: amountPaise };
    if (hasRecastMode) body.mode = prepayMode;
    else if (!isPrepayment) body.mode = paymentMode.trim() ? paymentMode.trim() : null;
    body.note = note.trim() ? note.trim() : null;
    setBusy(true);
    try {
      const updated = await api.updateLoanPayment(loan.id, payment.id, body);
      const label = isPrepayment ? 'Prepayment' : 'Payment';
      const recalculationCopy =
        isGold
          ? 'Gold-loan accrued interest, balance and later payment allocations recalculated.'
          : 'Loan balance, schedule and later payment allocations recalculated.';
      onSaved(
        updated,
        `${label} of ${formatInr(amountPaise)} on ${formatDate(onDate)} updated. ${recalculationCopy}`,
      );
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <section
      className="panel"
      id="edit-payment-panel"
      aria-labelledby="edit-payment-title"
      onKeyDown={(event) => {
        if (event.key === 'Escape' && !busy) {
          event.preventDefault();
          onCancel();
        }
      }}
    >
      <h3 ref={headingRef} tabIndex={-1} className="serif form-subhead" id="edit-payment-title">
        Edit {isPrepayment ? 'prepayment' : 'payment'}
      </h3>
      <p className="panel-intro">
        Correct the recorded {isPrepayment ? 'prepayment' : 'payment'} on {loan.name}. Saving
        recalculates the loan balance and remaining EMIs from the corrected history.
        {hasRecastMode
          ? ' Changing a prepayment re-runs its recast and can change later payment splits and the schedule.'
          : ''}
      </p>
      <form className="form" onSubmit={handleSubmit} noValidate>
        <div className="form-grid form-grid-2">
          <Field label="Payment date" htmlFor="edit-payment-date">
            <input
              id="edit-payment-date"
              className="input"
              type="date"
              value={onDate}
              max={todayISO()}
              onChange={(event) => setOnDate(event.target.value)}
            />
          </Field>
          <Field label="Amount (₹)" htmlFor="edit-payment-amount">
            <input
              id="edit-payment-amount"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              placeholder="e.g. 25000"
              autoComplete="off"
            />
          </Field>
        </div>
        {hasRecastMode ? (
          <Field label="Effect on the loan" htmlFor="edit-payment-mode">
            <select
              id="edit-payment-mode"
              className="input"
              value={prepayMode}
              onChange={(event) => setPrepayMode(event.target.value as PrepaymentMode)}
            >
              <option value="reduce_tenure">Reduce tenure, keep the EMI</option>
              <option value="reduce_emi">Reduce EMI, keep the remaining tenure</option>
            </select>
          </Field>
        ) : !isPrepayment ? (
          <Field label="Payment mode" htmlFor="edit-payment-mode">
            <select
              id="edit-payment-mode"
              className="input"
              value={paymentMode}
              onChange={(event) => setPaymentMode(event.target.value)}
            >
              {paymentMode && !PAYMENT_MODES.includes(paymentMode) && (
                <option value={paymentMode}>{paymentMode}</option>
              )}
              {PAYMENT_MODES.map((option) => (
                <option key={option || 'none'} value={option}>
                  {option || 'Not specified'}
                </option>
              ))}
            </select>
          </Field>
        ) : null}
        <Field label="Note" htmlFor="edit-payment-note">
          <input
            id="edit-payment-note"
            className="input"
            type="text"
            value={note}
            maxLength={500}
            onChange={(event) => setNote(event.target.value)}
            placeholder="Optional"
            autoComplete="off"
          />
        </Field>
        {isGold && isPrepayment ? (
          <p className="hint form-hint">
            Gold-loan payments clear accrued interest first; saving recalculates interest for
            this date and all later payments from the pledge date.
          </p>
        ) : null}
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

type EditLoanErrors = {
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

const EDIT_LOAN_ERROR_ORDER: readonly (keyof EditLoanErrors)[] = [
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
  const [errors, setErrors] = useState<FieldErrors<keyof EditLoanErrors>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const fieldIds: Record<keyof EditLoanErrors, string> = {
    name: 'edit-loan-name',
    principal: 'edit-loan-principal',
    rate: 'edit-loan-rate',
    tenure: 'edit-loan-tenure',
    emi: 'edit-loan-emi',
    openingPaid: 'edit-loan-opening-paid',
    goldStart: 'edit-loan-gold-start',
    goldClosing: 'edit-loan-gold-closing',
    grossWeight: 'edit-loan-gross-weight',
  };

  const ownerOptions = (owners ?? []).filter(
    (option) => option.active || option.name === loan.owner,
  );
  if (loan.owner && !ownerOptions.some((option) => option.name === loan.owner)) {
    ownerOptions.push({ id: -1, name: loan.owner, active: false });
  }

  function clearFieldError(field: keyof EditLoanErrors) {
    setErrors((current) => (current[field] ? { ...current, [field]: undefined } : current));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const trimmedName = name.trim();
    const nextErrors: FieldErrors<keyof EditLoanErrors> = {};
    if (!trimmedName) nextErrors.name = 'Enter a name for the loan.';

    let grossWeightValue: number | undefined;
    if (type === 'gold' && grossWeight.trim() !== '') {
      if (!/^\d+(\.\d+)?$/.test(grossWeight.trim()) || Number(grossWeight.trim()) <= 0) {
        nextErrors.grossWeight =
          'Enter the gross weight in grams as a positive number, or leave it blank.';
      } else {
        grossWeightValue = Number(grossWeight.trim());
      }
    }

    let principalPaise: number | null = null;
    let rateText = rate.trim();
    let tenureMonths = 0;
    let emiPaise: number | null = null;
    let openingPaidCount: number | null = null;
    if (canEditTerms) {
      principalPaise = rupeesToPaise(principal);
      if (principalPaise === null || principalPaise <= 0) {
        nextErrors.principal = 'Enter the loan principal in rupees, for example 500000.';
      }
      if (!isGold && isBullet) {
        rateText = '0';
      } else if (!/^\d+(\.\d+)?$/.test(rateText)) {
        nextErrors.rate = 'Enter the annual interest rate as a number, for example 9.5.';
      }
      if (isGold) {
        if (!goldStart) nextErrors.goldStart = 'Enter the start (pledging) date.';
        if (!goldClosing) nextErrors.goldClosing = 'Enter the closing date.';
        if (goldStart && goldClosing && goldClosing <= goldStart) {
          nextErrors.goldClosing = 'Closing date must be after the start date.';
        }
      } else if (!isBullet) {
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
    }

    if (Object.values(nextErrors).some(Boolean)) {
      setErrors(nextErrors);
      setError(null);
      window.requestAnimationFrame(() =>
        focusInvalidField(nextErrors, EDIT_LOAN_ERROR_ORDER, fieldIds),
      );
      return;
    }
    setErrors({});

    const body: LoanUpdateInput = {
      name: trimmedName,
      type,
      lender: lender.trim(),
      owner,
    };

    if (type === 'gold') {
      const collateral: Record<string, unknown> = {};
      if (loanAccountId.trim()) collateral.loan_id = loanAccountId.trim();
      if (grossWeightValue !== undefined) collateral.gross_weight_g = grossWeightValue;
      body.collateral = collateral;
    } else if (loan.type === 'gold') {
      body.collateral = {};
    }

    if (canEditTerms) {
      body.principal_paise = principalPaise ?? 0;
      if (isGold) {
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
        body.annual_rate_pct = rateText;
        body.tenure_months = tenureMonths;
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

  const copy = loanEditCopy(canEditTerms);
  const termsHint = isGold
    ? 'Set the pledge period and simple interest. Closing date is usually 11 months after the start date.'
    : isBullet
      ? 'This is a bullet loan. Only the principal is edited here; record repayments from the loan overview.'
      : 'Leave EMI blank to calculate it from principal, rate and tenure. Terms lock after the first payment.';

  return (
    <FormSheet
      open
      title="Edit loan"
      intro={copy.intro}
      onClose={onCancel}
      onSubmit={handleSubmit}
      busy={busy}
      submitLabel="Save changes"
      busyLabel="Saving…"
      errorSummary={<FormErrorSummary errors={errors} serverError={error} />}
    >
      {copy.lockedNote && (
        <p className="edit-note" role="note">
          {copy.lockedNote}
        </p>
      )}
      <section className="edit-form-section" aria-labelledby="edit-loan-identity-title">
        <div className="edit-form-section-head">
          <h3 id="edit-loan-identity-title" className="serif form-subhead">
            Loan identity
          </h3>
          <p className="hint">Name the loan, choose its type, lender and family member.</p>
        </div>
        <div className="form-grid">
          <Field label="Loan name" htmlFor="edit-loan-name" error={errors.name}>
            <input
              id="edit-loan-name"
              className="input"
              type="text"
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                clearFieldError('name');
              }}
              autoComplete="off"
              {...invalidFieldProps('edit-loan-name', errors.name)}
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
          <Field label="Family member" htmlFor="edit-loan-owner">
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
                  placeholder="e.g. 1234567890"
                  autoComplete="off"
                />
              </Field>
              <Field
                label="Gross weight (g)"
                htmlFor="edit-loan-gross-weight"
                hint="Weight of the gold pledged."
                error={errors.grossWeight}
              >
                <input
                  id="edit-loan-gross-weight"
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
                  {...invalidFieldProps('edit-loan-gross-weight', errors.grossWeight)}
                />
              </Field>
            </>
          )}
        </div>
      </section>

      {canEditTerms && (
        <section className="edit-form-section" aria-labelledby="edit-loan-terms-title">
          <div className="edit-form-section-head">
            <h3 id="edit-loan-terms-title" className="serif form-subhead">
              Loan terms
            </h3>
            <p className="hint">{termsHint}</p>
          </div>
          <div className="form-grid">
            <Field label="Principal (₹)" htmlFor="edit-loan-principal" error={errors.principal}>
              <input
                id="edit-loan-principal"
                className="input fig"
                type="text"
                inputMode="decimal"
                value={principal}
                onChange={(event) => {
                  setPrincipal(event.target.value);
                  clearFieldError('principal');
                }}
                autoComplete="off"
                {...invalidFieldProps('edit-loan-principal', errors.principal)}
              />
            </Field>
            {isGold && (
              <>
                <Field
                  label="Start date (pledging)"
                  htmlFor="edit-loan-gold-start"
                  error={errors.goldStart}
                >
                  <input
                    id="edit-loan-gold-start"
                    className="input"
                    type="date"
                    value={goldStart}
                    onChange={(event) => {
                      const value = event.target.value;
                      setGoldStart(value);
                      clearFieldError('goldStart');
                      clearFieldError('goldClosing');
                      if (value) setGoldClosing(addMonthsIso(value, 11));
                    }}
                    {...invalidFieldProps('edit-loan-gold-start', errors.goldStart)}
                  />
                </Field>
                <Field
                  label="Closing date"
                  htmlFor="edit-loan-gold-closing"
                  hint="Usually 11 months from the start date."
                  error={errors.goldClosing}
                >
                  <input
                    id="edit-loan-gold-closing"
                    className="input"
                    type="date"
                    value={goldClosing}
                    onChange={(event) => {
                      setGoldClosing(event.target.value);
                      clearFieldError('goldClosing');
                    }}
                    {...invalidFieldProps('edit-loan-gold-closing', errors.goldClosing)}
                  />
                </Field>
                <Field
                  label="Annual interest rate (% p.a.)"
                  htmlFor="edit-loan-rate"
                  error={errors.rate}
                >
                  <input
                    id="edit-loan-rate"
                    className="input fig"
                    type="text"
                    inputMode="decimal"
                    value={rate}
                    onChange={(event) => {
                      setRate(event.target.value);
                      clearFieldError('rate');
                    }}
                    autoComplete="off"
                    {...invalidFieldProps('edit-loan-rate', errors.rate)}
                  />
                </Field>
              </>
            )}
            {!isGold && !isBullet && (
              <>
                <Field
                  label="Annual interest rate (% p.a.)"
                  htmlFor="edit-loan-rate"
                  error={errors.rate}
                >
                  <input
                    id="edit-loan-rate"
                    className="input fig"
                    type="text"
                    inputMode="decimal"
                    value={rate}
                    onChange={(event) => {
                      setRate(event.target.value);
                      clearFieldError('rate');
                    }}
                    autoComplete="off"
                    {...invalidFieldProps('edit-loan-rate', errors.rate)}
                  />
                </Field>
                <Field label="Tenure (months)" htmlFor="edit-loan-tenure" error={errors.tenure}>
                  <input
                    id="edit-loan-tenure"
                    className="input fig"
                    type="text"
                    inputMode="numeric"
                    value={tenure}
                    onChange={(event) => {
                      setTenure(event.target.value);
                      clearFieldError('tenure');
                    }}
                    autoComplete="off"
                    {...invalidFieldProps('edit-loan-tenure', errors.tenure)}
                  />
                </Field>
                <Field
                  label="EMI (₹)"
                  htmlFor="edit-loan-emi"
                  hint="Leave blank to recalculate from principal, rate and tenure."
                  error={errors.emi}
                >
                  <input
                    id="edit-loan-emi"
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
                    {...invalidFieldProps('edit-loan-emi', errors.emi)}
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
                  error={errors.openingPaid}
                >
                  <input
                    id="edit-loan-opening-paid"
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
                    {...invalidFieldProps('edit-loan-opening-paid', errors.openingPaid)}
                  />
                </Field>
              </>
            )}
          </div>
        </section>
      )}
    </FormSheet>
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

type RecordPaymentMode = 'emi' | 'partial' | 'dated';

function PaymentForm({
  loan,
  nextEmi,
  onChanged,
  onEmiPaid,
  onCancel,
}: {
  loan: Loan;
  nextEmi: ScheduleItem | null;
  onChanged: () => void;
  onEmiPaid: (message: string) => void;
  onCancel: () => void;
}) {
  const canMarkEmi = Boolean(nextEmi);
  const [entryMode, setEntryMode] = useState<RecordPaymentMode>(canMarkEmi ? 'emi' : 'partial');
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

  const modeOptions: TabOption<RecordPaymentMode>[] = [
    ...(canMarkEmi ? [{ value: 'emi' as const, label: 'EMI due' }] : []),
    { value: 'partial', label: 'Partial / custom' },
    { value: 'dated', label: 'Dated payment' },
  ];

  // Fall back to partial/custom if the final scheduled EMI was just paid.
  useEffect(() => {
    if (!canMarkEmi && entryMode === 'emi') {
      setEntryMode('partial');
    }
  }, [canMarkEmi, entryMode]);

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

  function changeEntryMode(next: RecordPaymentMode) {
    setEntryMode(next);
    setError(null);
    setSuccess(null);
    if (next === 'partial') {
      setAmount('');
    } else if (next === 'dated' && !amount.trim() && loan.emi_paise > 0) {
      setAmount(paiseToRupeesInput(loan.emi_paise));
    }
  }

  async function handleConfirmEmiPaid() {
    if (!nextEmi || busy) return;
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const payment = await api.markEmiPaid(loan.id);
      const dueLabel = nextEmi.due_on ? ` (due ${formatDate(nextEmi.due_on)})` : '';
      onEmiPaid(
        `EMI #${nextEmi.number}${dueLabel} of ${formatInr(payment.amount_paise)} marked paid.`,
      );
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setSuccess(null);
    const amountPaise = rupeesToPaise(amount);
    if (amountPaise === null || amountPaise <= 0) {
      setError('Enter the payment amount in rupees, for example 48117.');
      return;
    }
    if (entryMode === 'dated' && !paymentDate) {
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
    if (entryMode === 'dated' && paymentDate) body.on = paymentDate;
    if (note.trim()) body.note = note.trim();

    setBusy(true);
    setError(null);
    try {
      await api.recordLoanPayment(loan.id, body);
      setAmount(
        entryMode === 'dated' && loan.emi_paise > 0 ? paiseToRupeesInput(loan.emi_paise) : '',
      );
      setPrincipal('');
      setInterest('');
      setMode('');
      setPaymentDate(todayISO());
      setNote('');
      const dateText = entryMode === 'dated' && paymentDate ? ` on ${formatDate(paymentDate)}` : '';
      setSuccess(
        entryMode === 'partial'
          ? `Partial payment of ${formatInr(amountPaise)} recorded.`
          : `Payment of ${formatInr(amountPaise)} recorded${dateText}.`,
      );
      onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <h2 className="serif" tabIndex={-1}>
        Record payment
      </h2>
      <p className="panel-intro">
        {entryMode === 'emi'
          ? 'Record the next scheduled EMI as paid today, using its scheduled principal and interest split. Use Prepayment for a lump-sum principal payment.'
          : entryMode === 'partial'
            ? 'Record a partial or custom payment amount against this loan. This is logged as a regular payment, separate from a lump-sum principal prepayment.'
            : 'Record a payment with the date it was made. Use Prepayment for a lump-sum principal payment.'}
      </p>
      <Tabs
        label="Payment type"
        variant="pills"
        className="payment-mode-tabs"
        value={entryMode}
        options={modeOptions}
        onChange={changeEntryMode}
      />

      {entryMode === 'emi' && nextEmi ? (
        <>
          <dl className="sheet-kv">
            <div>
              <dt>Loan</dt>
              <dd>{loan.name}</dd>
            </div>
            <div>
              <dt>Instalment</dt>
              <dd className="fig">EMI #{nextEmi.number}</dd>
            </div>
            {nextEmi.due_on && (
              <div>
                <dt>Due date</dt>
                <dd>{formatDate(nextEmi.due_on)}</dd>
              </div>
            )}
            <div>
              <dt>Amount</dt>
              <dd className="fig">{formatInr(nextEmi.emi_paise)}</dd>
            </div>
            <div>
              <dt>Principal</dt>
              <dd className="fig">{formatInr(nextEmi.principal_paise)}</dd>
            </div>
            <div>
              <dt>Interest</dt>
              <dd className="fig">{formatInr(nextEmi.interest_paise)}</dd>
            </div>
            <div>
              <dt>Recorded on</dt>
              <dd>{formatDate(todayISO())}</dd>
            </div>
          </dl>
          {error && <ErrorNote message={error} />}
          {success && <Notice>{success}</Notice>}
          <div className="form-actions">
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
        </>
      ) : (
        <form className="form" onSubmit={handleSubmit} noValidate>
          <Field
            label="Amount (₹)"
            htmlFor="pay-amount"
            hint={`Outstanding balance ${formatInr(loan.remaining_total_paise)}${loan.emi_paise > 0 ? ` · Monthly EMI ${formatInr(loan.emi_paise)}` : ''}`}
          >
            <input
              id="pay-amount"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              placeholder="e.g. 25000"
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
          <div className={entryMode === 'dated' ? 'form-grid form-grid-2' : undefined}>
            {entryMode === 'dated' && (
              <Field label="Payment date" htmlFor="pay-date">
                <input
                  id="pay-date"
                  className="input"
                  type="date"
                  value={paymentDate}
                  onChange={(event) => setPaymentDate(event.target.value)}
                />
              </Field>
            )}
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
              maxLength={500}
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
            <button type="button" className="btn-quiet" onClick={onCancel} disabled={busy}>
              Cancel
            </button>
          </div>
        </form>
      )}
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
  const cancelCloseRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!confirming) return;
    const frame = window.requestAnimationFrame(() => {
      cancelCloseRef.current?.focus();
    });
    return () => window.cancelAnimationFrame(frame);
  }, [confirming]);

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
          <div
            className="panel confirm-panel confirm-panel-danger"
            role="group"
            aria-labelledby="close-loan-confirm-title"
            onKeyDown={(event) => {
              if (event.key === 'Escape' && !busy) {
                event.preventDefault();
                setConfirming(false);
              }
            }}
          >
            <h3 id="close-loan-confirm-title" className="serif form-subhead">
              Close {loan.name}?
            </h3>
            <p className="panel-intro">
              This marks the loan closed and stops counting it towards your liabilities. This
              cannot be undone from here.
            </p>
            <div className="form-actions">
              <button
                type="button"
                className="btn btn-danger"
                onClick={handleConfirm}
                disabled={busy}
              >
                {busy ? 'Closing loan…' : 'Close loan now'}
              </button>
              <button
                ref={cancelCloseRef}
                type="button"
                className="btn-quiet"
                onClick={() => setConfirming(false)}
                disabled={busy}
              >
                Cancel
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
