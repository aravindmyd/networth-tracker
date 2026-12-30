import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from 'react';
import {
  api,
  errorMessage,
  type CreditCard,
  type ExpenseCategory,
  type ExpensePaymentMethod,
  type RecurringCadence,
  type RecurringExpense,
  type RecurringExpenseCreateInput,
} from '../api';
import { cardDisplayName, expenseCreditCardOptions } from '../creditCards';
import {
  EXPENSE_PAYMENT_OPTIONS,
  PAYMENT_METHOD_LABELS,
  expenseCategoryColor,
  isExpensePaymentMethod,
} from '../expenses';
import {
  daysUntil,
  formatInr,
  formatShortDate,
  paiseToRupeesInput,
  relativeDueLabel,
  rupeesToPaise,
  todayKolkata,
} from '../format';
import {
  focusInvalidField,
  invalidFieldProps,
  type FieldErrors,
} from '../formErrors';
import { ConfirmPanel } from './ConfirmPanel';
import { ExpenseCategoryPicker } from './ExpenseCategoryPicker';
import { FormErrorSummary, FormSheet } from './FormSheet';
import { IconEdit, IconPlus, IconTrash } from './icons';
import { EmptyState, ErrorBlock, Field, Loading, Notice } from './ui';
import './RecurringExpenses.css';

type RecurringFieldKey = 'label' | 'amount' | 'day_of_month' | 'next_due_date';

const FIELD_IDS: Record<RecurringFieldKey, string> = {
  label: 'rec-label',
  amount: 'rec-amount',
  day_of_month: 'rec-day-of-month',
  next_due_date: 'rec-next-due-date',
};

const FIELD_ORDER: readonly RecurringFieldKey[] = [
  'label',
  'amount',
  'day_of_month',
  'next_due_date',
];

const CADENCE_OPTIONS: { value: RecurringCadence; label: string }[] = [
  { value: 'monthly', label: 'Monthly' },
  { value: 'quarterly', label: 'Quarterly' },
  { value: 'yearly', label: 'Yearly' },
];

const CADENCE_LABELS: Record<RecurringCadence, string> = {
  monthly: 'Monthly',
  quarterly: 'Quarterly',
  yearly: 'Yearly',
};

type RecurringDraft = {
  id?: number;
  label: string;
  amount: string;
  category_id: string;
  owner: string;
  payment_method: ExpensePaymentMethod;
  credit_card_id: string;
  cadence: RecurringCadence;
  day_of_month: string;
  next_due_date: string;
  note: string;
  active: boolean;
};

function emptyDraft(defaultOwner: string): RecurringDraft {
  const today = todayKolkata();
  const day = String(Number(today.slice(8, 10)) || 1);
  return {
    label: '',
    amount: '',
    category_id: '',
    owner: defaultOwner,
    payment_method: 'upi',
    credit_card_id: '',
    cadence: 'monthly',
    day_of_month: day,
    next_due_date: today,
    note: '',
    active: true,
  };
}

function draftFromItem(item: RecurringExpense): RecurringDraft {
  return {
    id: item.id,
    label: item.label,
    amount: paiseToRupeesInput(item.amount_paise),
    category_id: item.category_id != null ? String(item.category_id) : '',
    owner: item.owner ?? '',
    payment_method: isExpensePaymentMethod(item.payment_method)
      ? item.payment_method
      : 'upi',
    credit_card_id: item.credit_card_id != null ? String(item.credit_card_id) : '',
    cadence: item.cadence,
    day_of_month: String(item.day_of_month),
    next_due_date: item.next_due_date,
    note: item.note ?? '',
    active: item.active,
  };
}

function dueTone(item: RecurringExpense): 'overdue' | 'soon' | 'normal' {
  if (!item.active) return 'normal';
  const days = daysUntil(item.next_due_date);
  if (days == null) return 'normal';
  if (days < 0) return 'overdue';
  if (days <= 7) return 'soon';
  return 'normal';
}

export interface RecurringExpensesPanelProps {
  categories: ExpenseCategory[];
  knownCategories: ExpenseCategory[];
  creditCards: CreditCard[];
  owners: string[];
  defaultOwner: string;
  onCategoryCreated: (category: ExpenseCategory) => void;
  onExpenseLogged: () => void;
}

export function RecurringExpensesPanel({
  categories,
  knownCategories,
  creditCards,
  owners,
  defaultOwner,
  onCategoryCreated,
  onExpenseLogged,
}: RecurringExpensesPanelProps) {
  const [items, setItems] = useState<RecurringExpense[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);

  const [draft, setDraft] = useState<RecurringDraft | null>(null);
  const [draftErrors, setDraftErrors] = useState<FieldErrors<RecurringFieldKey>>({});
  const [saving, setSaving] = useState(false);

  const [removeTarget, setRemoveTarget] = useState<RecurringExpense | null>(null);
  const [deleting, setDeleting] = useState(false);
  const addBtnRef = useRef<HTMLButtonElement>(null);

  const categoryById = useMemo(() => {
    const map = new Map<number, ExpenseCategory>();
    for (const cat of knownCategories) map.set(cat.id, cat);
    return map;
  }, [knownCategories]);

  const selectableCards = useMemo(() => {
    const currentCardId = draft?.credit_card_id ? Number(draft.credit_card_id) : null;
    return expenseCreditCardOptions(creditCards, currentCardId);
  }, [creditCards, draft?.credit_card_id]);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const data = await api.listRecurringExpenses();
      setItems(data);
    } catch (err) {
      setLoadError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  function openCreate() {
    setActionError(null);
    setDraftErrors({});
    setDraft(emptyDraft(defaultOwner));
  }

  function openEdit(item: RecurringExpense) {
    setActionError(null);
    setDraftErrors({});
    setDraft(draftFromItem(item));
  }

  function closeDraft() {
    if (saving) return;
    setDraft(null);
    setDraftErrors({});
    setActionError(null);
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft) return;

    const errors: FieldErrors<RecurringFieldKey> = {};
    const label = draft.label.trim();
    if (!label) errors.label = 'Enter a label for this recurring bill.';
    const amountPaise = rupeesToPaise(draft.amount);
    if (amountPaise == null || amountPaise <= 0) {
      errors.amount = 'Enter a valid amount greater than zero.';
    }
    const dayNum = Number(draft.day_of_month);
    if (!Number.isInteger(dayNum) || dayNum < 1 || dayNum > 31) {
      errors.day_of_month = 'Enter a day between 1 and 31.';
    }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(draft.next_due_date)) {
      errors.next_due_date = 'Choose a valid next due date.';
    }

    if (Object.keys(errors).length > 0) {
      setDraftErrors(errors);
      focusInvalidField(errors, FIELD_ORDER, FIELD_IDS);
      return;
    }

    const payload: RecurringExpenseCreateInput = {
      label,
      amount_paise: amountPaise as number,
      category_id: draft.category_id ? Number(draft.category_id) : null,
      owner: draft.owner.trim() || null,
      payment_method: draft.payment_method,
      credit_card_id:
        draft.payment_method === 'credit_card' && draft.credit_card_id
          ? Number(draft.credit_card_id)
          : null,
      cadence: draft.cadence,
      day_of_month: dayNum,
      next_due_date: draft.next_due_date,
      note: draft.note.trim() || null,
      active: draft.active,
    };

    setSaving(true);
    setActionError(null);
    try {
      if (draft.id != null) {
        await api.updateRecurringExpense(draft.id, payload);
        setNotice(`Updated recurring expense "${label}".`);
      } else {
        await api.createRecurringExpense(payload);
        setNotice(`Added recurring expense "${label}".`);
      }
      setDraft(null);
      setDraftErrors({});
      await load();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  async function handleLog(item: RecurringExpense) {
    setBusyId(item.id);
    setActionError(null);
    setNotice(null);
    try {
      const result = await api.logRecurringExpense(item.id);
      setNotice(
        `Logged "${item.label}" for ${formatShortDate(result.expense.on)}. Next due ${formatShortDate(
          result.recurring_expense.next_due_date,
        )}.`,
      );
      await load();
      onExpenseLogged();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  async function handleToggleActive(item: RecurringExpense) {
    setBusyId(item.id);
    setActionError(null);
    setNotice(null);
    try {
      const nextActive = !item.active;
      await api.updateRecurringExpense(item.id, { active: nextActive });
      setNotice(
        nextActive
          ? `Resumed "${item.label}".`
          : `Paused "${item.label}".`,
      );
      await load();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  async function handleConfirmDelete() {
    if (!removeTarget) return;
    setDeleting(true);
    setActionError(null);
    setNotice(null);
    try {
      await api.deleteRecurringExpense(removeTarget.id);
      setNotice(`Deleted "${removeTarget.label}".`);
      setRemoveTarget(null);
      await load();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setDeleting(false);
    }
  }

  return (
    <section className="rec-panel" aria-labelledby="rec-heading">
      <div className="rec-header">
        <div className="rec-header-copy">
          <h2 id="rec-heading" className="serif">
            Recurring bills
          </h2>
          <p>
            Track repeat bills and log them as expenses in one click. Logging advances the next due date automatically.
          </p>
        </div>
        <button
          ref={addBtnRef}
          type="button"
          className="btn"
          onClick={openCreate}
        >
          <IconPlus /> Add recurring
        </button>
      </div>

      {notice && <Notice>{notice}</Notice>}
      {actionError && !draft && <ErrorBlock message={actionError} />}

      {removeTarget && (
        <ConfirmPanel
          title={`Delete ${removeTarget.label} permanently?`}
          onCancel={() => {
            if (!deleting) setRemoveTarget(null);
          }}
          busy={deleting}
        >
          <p className="confirm-copy">
            This removes the recurring bill template only. Expenses you already logged stay on record.
          </p>
          <div className="form-actions">
            <button
              type="button"
              className="btn btn-danger"
              disabled={deleting}
              onClick={() => void handleConfirmDelete()}
            >
              {deleting ? 'Deleting…' : 'Delete recurring bill permanently'}
            </button>
            <button
              type="button"
              className="btn-quiet"
              disabled={deleting}
              onClick={() => setRemoveTarget(null)}
            >
              Cancel
            </button>
          </div>
        </ConfirmPanel>
      )}

      {loading ? (
        <Loading label="Loading recurring bills…" />
      ) : loadError ? (
        <div>
          <ErrorBlock message={loadError} />
          <button type="button" className="btn-quiet" onClick={() => void load()}>
            Retry
          </button>
        </div>
      ) : items.length === 0 ? (
        <EmptyState
          title="No recurring bills yet"
          action={{ label: 'Add recurring', onClick: openCreate }}
        >
          Add rent, internet, utilities, or subscriptions to log them quickly each cycle.
        </EmptyState>
      ) : (
        <div className="rec-list" role="list" aria-label="Recurring bills">
          {items.map((item) => {
            const category = item.category_id != null ? categoryById.get(item.category_id) : undefined;
            const days = daysUntil(item.next_due_date);
            const tone = dueTone(item);
            const dueText = item.active && days != null ? relativeDueLabel(days) : null;
            const isBusy = busyId === item.id;

            return (
              <article
                key={item.id}
                role="listitem"
                className={`rec-row${item.active ? '' : ' is-paused'}`}
              >
                <div className="rec-row-main">
                  <div className="rec-row-title-line">
                    <span className="rec-row-label">{item.label}</span>
                    <span className={`rec-status-pill ${item.active ? 'is-active' : 'is-paused'}`}>
                      {item.active ? 'Active' : 'Paused'}
                    </span>
                  </div>
                  <div className="rec-row-meta">
                    <span className="rec-meta-chip">{CADENCE_LABELS[item.cadence]}</span>
                    {category && (
                      <span className="rec-meta-chip">
                        <span
                          className="rec-cat-dot"
                          style={{ background: expenseCategoryColor(category.color, category.id) }}
                          aria-hidden="true"
                        />
                        {category.name}
                      </span>
                    )}
                    {item.owner && <span className="rec-meta-chip">{item.owner}</span>}
                    <span className="rec-meta-chip">
                      {PAYMENT_METHOD_LABELS[item.payment_method] ?? item.payment_method}
                    </span>
                    <span
                      className={`rec-due${
                        tone === 'overdue' ? ' is-overdue' : tone === 'soon' ? ' is-soon' : ''
                      }`}
                    >
                      Due {formatShortDate(item.next_due_date)}
                      {dueText ? ` · ${dueText}` : ''}
                    </span>
                    {item.last_logged_on && (
                      <span>Last logged {formatShortDate(item.last_logged_on)}</span>
                    )}
                  </div>
                  {item.note && <p className="rec-note">{item.note}</p>}
                </div>

                <div className="rec-row-right">
                  <span className="rec-amount">{formatInr(item.amount_paise)}</span>
                  <div className="rec-actions">
                    <button
                      type="button"
                      className="btn"
                      disabled={isBusy}
                      onClick={() => void handleLog(item)}
                    >
                      {isBusy ? 'Logging…' : 'Log expense'}
                    </button>
                    <button
                      type="button"
                      className="btn-quiet"
                      disabled={isBusy}
                      onClick={() => openEdit(item)}
                      aria-label={`Edit ${item.label}`}
                    >
                      <IconEdit />
                    </button>
                    <button
                      type="button"
                      className="btn-quiet"
                      disabled={isBusy}
                      onClick={() => void handleToggleActive(item)}
                    >
                      {item.active ? 'Pause' : 'Resume'}
                    </button>
                    <button
                      type="button"
                      className="btn-quiet"
                      disabled={isBusy}
                      onClick={() => setRemoveTarget(item)}
                      aria-label={`Delete ${item.label}`}
                    >
                      <IconTrash />
                    </button>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}

      <FormSheet
        open={draft != null}
        title={draft?.id != null ? 'Edit recurring bill' : 'Add recurring bill'}
        onClose={closeDraft}
        onSubmit={(event) => void handleSave(event)}
        busy={saving}
        submitLabel={draft?.id != null ? 'Save changes' : 'Save recurring bill'}
        busyLabel="Saving…"
        returnFocusRef={addBtnRef}
        errorSummary={
          <FormErrorSummary errors={draftErrors} serverError={actionError} />
        }
      >
        {draft && (
          <>
            <Field label="Label" htmlFor={FIELD_IDS.label} error={draftErrors.label}>
              <input
                id={FIELD_IDS.label}
                type="text"
                maxLength={200}
                value={draft.label}
                onChange={(e) => {
                  setDraft({ ...draft, label: e.target.value });
                  if (draftErrors.label) setDraftErrors({ ...draftErrors, label: undefined });
                }}
                placeholder="e.g. House rent, Fiber internet"
                {...invalidFieldProps(FIELD_IDS.label, draftErrors.label)}
              />
            </Field>

            <div className="rec-form-grid">
              <Field label="Amount (INR)" htmlFor={FIELD_IDS.amount} error={draftErrors.amount}>
                <input
                  id={FIELD_IDS.amount}
                  type="text"
                  inputMode="decimal"
                  value={draft.amount}
                  onChange={(e) => {
                    setDraft({ ...draft, amount: e.target.value });
                    if (draftErrors.amount) setDraftErrors({ ...draftErrors, amount: undefined });
                  }}
                  placeholder="0.00"
                  {...invalidFieldProps(FIELD_IDS.amount, draftErrors.amount)}
                />
              </Field>

              <Field label="Cadence" htmlFor="rec-cadence">
                <select
                  id="rec-cadence"
                  value={draft.cadence}
                  onChange={(e) =>
                    setDraft({ ...draft, cadence: e.target.value as RecurringCadence })
                  }
                >
                  {CADENCE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </Field>
            </div>

            <div className="rec-form-grid">
              <Field
                label="Day of month (1-31)"
                htmlFor={FIELD_IDS.day_of_month}
                error={draftErrors.day_of_month}
              >
                <input
                  id={FIELD_IDS.day_of_month}
                  type="number"
                  min={1}
                  max={31}
                  value={draft.day_of_month}
                  onChange={(e) => {
                    setDraft({ ...draft, day_of_month: e.target.value });
                    if (draftErrors.day_of_month) {
                      setDraftErrors({ ...draftErrors, day_of_month: undefined });
                    }
                  }}
                  {...invalidFieldProps(FIELD_IDS.day_of_month, draftErrors.day_of_month)}
                />
              </Field>

              <Field
                label="Next due date"
                htmlFor={FIELD_IDS.next_due_date}
                error={draftErrors.next_due_date}
              >
                <input
                  id={FIELD_IDS.next_due_date}
                  type="date"
                  value={draft.next_due_date}
                  onChange={(e) => {
                    setDraft({ ...draft, next_due_date: e.target.value });
                    if (draftErrors.next_due_date) {
                      setDraftErrors({ ...draftErrors, next_due_date: undefined });
                    }
                  }}
                  {...invalidFieldProps(FIELD_IDS.next_due_date, draftErrors.next_due_date)}
                />
              </Field>
            </div>

            <Field label="Category" htmlFor="rec-category">
              <ExpenseCategoryPicker
                id="rec-category"
                categories={categories}
                knownCategories={knownCategories}
                value={draft.category_id}
                onChange={(category_id) => setDraft({ ...draft, category_id })}
                onCategoryCreated={onCategoryCreated}
                disabled={saving}
              />
            </Field>

            <div className="rec-form-grid">
              <Field label="Member" htmlFor="rec-owner">
                <select
                  id="rec-owner"
                  value={draft.owner}
                  onChange={(e) => setDraft({ ...draft, owner: e.target.value })}
                >
                  <option value="">Household / Shared</option>
                  {owners.map((owner) => (
                    <option key={owner} value={owner}>
                      {owner}
                    </option>
                  ))}
                </select>
              </Field>

              <Field label="Payment method" htmlFor="rec-payment">
                <select
                  id="rec-payment"
                  value={draft.payment_method}
                  onChange={(e) => {
                    const next = e.target.value as ExpensePaymentMethod;
                    setDraft({
                      ...draft,
                      payment_method: next,
                      credit_card_id: next === 'credit_card' ? draft.credit_card_id : '',
                    });
                  }}
                >
                  {EXPENSE_PAYMENT_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </Field>
            </div>

            {draft.payment_method === 'credit_card' && (
              <Field label="Credit card" htmlFor="rec-card">
                <select
                  id="rec-card"
                  value={draft.credit_card_id}
                  onChange={(e) => setDraft({ ...draft, credit_card_id: e.target.value })}
                >
                  <option value="">Select card (optional)</option>
                  {selectableCards.map((card) => (
                    <option key={card.id} value={String(card.id)}>
                      {cardDisplayName(card)}
                    </option>
                  ))}
                </select>
              </Field>
            )}

            <Field label="Note" htmlFor="rec-note">
              <textarea
                id="rec-note"
                rows={2}
                maxLength={500}
                value={draft.note}
                onChange={(e) => setDraft({ ...draft, note: e.target.value })}
                placeholder="Optional note or auto-pay details"
              />
            </Field>
          </>
        )}
      </FormSheet>
    </section>
  );
}
