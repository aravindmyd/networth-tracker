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
  formatInrSummary,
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
import { tableColumnClass } from '../tableLayout';
import {
  DEFAULT_RECURRING_SORT,
  RECURRING_SORT_OPTIONS,
  defaultRecurringSortDirection,
  sortRecurringItems,
  toggleSort,
  type RecurringSortKey,
  type RecurringSortState,
} from '../sorting';
import { ConfirmPanel } from './ConfirmPanel';
import { MobileSortControl, SortHeader } from './TableSort';
import { ExpenseCategoryPicker } from './ExpenseCategoryPicker';
import { FormErrorSummary, FormSheet } from './FormSheet';
import {
  IconCalendar,
  IconEdit,
  IconList,
  IconPlus,
  IconTrash,
  IconWallet,
} from './icons';
import {
  ActionMenu,
  EmptyState,
  ErrorBlock,
  Field,
  Loading,
  Notice,
  StatCard,
  type MenuAction,
} from './ui';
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

function monthlyEquivalentPaise(item: RecurringExpense): number {
  if (!item.active) return 0;
  if (item.cadence === 'quarterly') return Math.round(item.amount_paise / 3);
  if (item.cadence === 'yearly') return Math.round(item.amount_paise / 12);
  return item.amount_paise;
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
  const [sort, setSort] = useState<RecurringSortState>(DEFAULT_RECURRING_SORT);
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

  const visibleItems = useMemo(
    () =>
      sortRecurringItems(items, sort, (categoryId) =>
        categoryId != null ? (categoryById.get(categoryId)?.name ?? null) : null,
      ),
    [items, sort, categoryById],
  );

  function handleSort(key: RecurringSortKey) {
    setSort((current) => toggleSort(current, key, defaultRecurringSortDirection));
  }

  const selectableCards = useMemo(() => {
    const currentCardId = draft?.credit_card_id ? Number(draft.credit_card_id) : null;
    return expenseCreditCardOptions(creditCards, currentCardId);
  }, [creditCards, draft?.credit_card_id]);

  const stats = useMemo(() => {
    let activeCount = 0;
    let pausedCount = 0;
    let overdueCount = 0;
    let dueSoonCount = 0;
    let monthlyTotalPaise = 0;

    for (const item of items) {
      if (item.active) {
        activeCount += 1;
        monthlyTotalPaise += monthlyEquivalentPaise(item);
        const days = daysUntil(item.next_due_date);
        if (days != null) {
          if (days < 0) overdueCount += 1;
          else if (days <= 7) dueSoonCount += 1;
        }
      } else {
        pausedCount += 1;
      }
    }

    return {
      activeCount,
      pausedCount,
      overdueCount,
      dueSoonCount,
      dueAlertCount: overdueCount + dueSoonCount,
      monthlyTotalPaise,
    };
  }, [items]);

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

  function rowMenuActions(item: RecurringExpense, isBusy: boolean): MenuAction[] {
    return [
      {
        label: 'Edit',
        icon: <IconEdit size={15} />,
        disabled: isBusy,
        onSelect: () => openEdit(item),
      },
      {
        label: item.active ? 'Pause' : 'Resume',
        disabled: isBusy,
        onSelect: () => void handleToggleActive(item),
      },
      {
        label: 'Delete',
        icon: <IconTrash size={15} />,
        danger: true,
        disabled: isBusy,
        onSelect: () => setRemoveTarget(item),
      },
    ];
  }

  const dueHint =
    stats.overdueCount > 0
      ? `${stats.overdueCount} overdue`
      : stats.dueSoonCount > 0
        ? 'Due in next 7 days'
        : 'All caught up';

  return (
    <section className="rec-panel" aria-labelledby="rec-heading">
      <div className="rec-header">
        <div className="rec-header-copy">
          <h2 id="rec-heading">Recurring bills</h2>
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
          <IconPlus size={16} /> Add recurring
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
        <ErrorBlock message={loadError} onRetry={() => void load()} />
      ) : items.length === 0 ? (
        <div className="card empty-card">
          <EmptyState
            title="No recurring bills yet"
            action={{ label: 'Add recurring', onClick: openCreate }}
          >
            Add rent, internet, utilities, or subscriptions to log them quickly each cycle.
          </EmptyState>
        </div>
      ) : (
        <>
          <div className="summary-cards summary-cards-3 rec-kpi-strip">
            <StatCard
              label="Active bills"
              value={stats.activeCount}
              hint={
                stats.pausedCount > 0
                  ? `${stats.pausedCount} paused`
                  : `${items.length} total`
              }
              icon={<IconList size={20} />}
              tone="blue"
            />
            <StatCard
              label="Due soon / overdue"
              value={stats.dueAlertCount}
              hint={dueHint}
              hintTone={stats.overdueCount > 0 ? 'negative' : 'muted'}
              icon={<IconCalendar size={20} />}
              tone={
                stats.overdueCount > 0
                  ? 'red'
                  : stats.dueSoonCount > 0
                    ? 'amber'
                    : 'neutral'
              }
            />
            <StatCard
              label="Monthly equivalent"
              value={formatInrSummary(stats.monthlyTotalPaise)}
              hint="Normalized from active bills"
              icon={<IconWallet size={20} />}
              tone="neutral"
            />
          </div>

          <div
            className="card desktop-only rec-table-card"
            role="region"
            aria-label="Recurring bills table"
            tabIndex={0}
          >
            <div className="table-scroll in-card">
              <table className="data-table rec-table">
                <thead>
                  <tr>
                    <SortHeader label="Bill" column="label" sort={sort} onSort={handleSort} />
                    <SortHeader
                      label="Category"
                      column="category"
                      sort={sort}
                      onSort={handleSort}
                    />
                    <SortHeader
                      label="Cadence"
                      column="cadence"
                      sort={sort}
                      onSort={handleSort}
                    />
                    <SortHeader
                      label="Next due"
                      column="due"
                      align="num"
                      sort={sort}
                      onSort={handleSort}
                    />
                    <SortHeader
                      label="Amount"
                      column="amount"
                      align="num"
                      sort={sort}
                      onSort={handleSort}
                    />
                    <SortHeader label="Status" column="status" sort={sort} onSort={handleSort} />
                    <th scope="col" className={tableColumnClass('actions')}>
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {visibleItems.map((item) => {
                    const category =
                      item.category_id != null ? categoryById.get(item.category_id) : undefined;
                    const days = daysUntil(item.next_due_date);
                    const tone = dueTone(item);
                    const dueText = item.active && days != null ? relativeDueLabel(days) : null;
                    const isBusy = busyId === item.id;
                    const paymentLabel =
                      PAYMENT_METHOD_LABELS[item.payment_method] ?? item.payment_method;
                    const metaParts = [item.owner, paymentLabel].filter(Boolean).join(' · ');

                    return (
                      <tr
                        key={item.id}
                        className={item.active ? undefined : 'is-paused'}
                      >
                        <td>
                          <div className="rec-bill-name">{item.label}</div>
                          <div className="table-secondary-text rec-bill-sub">
                            {metaParts}
                            {item.last_logged_on
                              ? ` · Last logged ${formatShortDate(item.last_logged_on)}`
                              : ''}
                          </div>
                          {item.note && (
                            <div className="table-secondary-text rec-bill-note">{item.note}</div>
                          )}
                        </td>
                        <td>
                          {category ? (
                            <span className="rec-category-cell">
                              <span
                                className="rec-cat-dot"
                                style={{
                                  background: expenseCategoryColor(category.color, category.id),
                                }}
                                aria-hidden="true"
                              />
                              <span>{category.name}</span>
                            </span>
                          ) : (
                            <span className="muted">—</span>
                          )}
                        </td>
                        <td className="rec-cadence-cell">{CADENCE_LABELS[item.cadence]}</td>
                        <td className={tableColumnClass('num')}>
                          <div className="fig rec-due-date">
                            {formatShortDate(item.next_due_date)}
                          </div>
                          {dueText && (
                            <div
                              className={`rec-due-rel${
                                tone === 'overdue'
                                  ? ' is-overdue'
                                  : tone === 'soon'
                                    ? ' is-soon'
                                    : ''
                              }`}
                            >
                              {dueText}
                            </div>
                          )}
                        </td>
                        <td className="num fig strong rec-amount-cell">
                          {formatInr(item.amount_paise)}
                        </td>
                        <td>
                          <span
                            className={`status-pill ${
                              item.active ? 'status-active' : 'rec-status-paused'
                            }`}
                          >
                            {item.active ? 'Active' : 'Paused'}
                          </span>
                        </td>
                        <td className="cell-actions">
                          <button
                            type="button"
                            className="btn-outline btn-sm"
                            disabled={isBusy}
                            onClick={() => void handleLog(item)}
                          >
                            {isBusy ? 'Logging…' : 'Log expense'}
                          </button>
                          <ActionMenu
                            label={`Actions for ${item.label}`}
                            actions={rowMenuActions(item, isBusy)}
                          />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          <div className="rec-mobile-sort-wrap">
            <MobileSortControl
              label="Sort recurring bills"
              options={RECURRING_SORT_OPTIONS}
              sort={sort}
              defaultDirection={defaultRecurringSortDirection}
              onChange={setSort}
            />
          </div>

          <div
            className="mobile-card-list rec-mobile-list"
            role="list"
            aria-label="Recurring bills"
          >
            {visibleItems.map((item) => {
              const category =
                item.category_id != null ? categoryById.get(item.category_id) : undefined;
              const days = daysUntil(item.next_due_date);
              const tone = dueTone(item);
              const dueText = item.active && days != null ? relativeDueLabel(days) : null;
              const isBusy = busyId === item.id;
              const paymentLabel =
                PAYMENT_METHOD_LABELS[item.payment_method] ?? item.payment_method;

              return (
                <article
                  key={item.id}
                  role="listitem"
                  className={`mobile-card rec-mobile-card${item.active ? '' : ' is-paused'}`}
                >
                  <div className="mobile-card-row">
                    <div className="mobile-card-main">
                      <div className="rec-mobile-title-line">
                        <span className="mobile-card-title">{item.label}</span>
                        <span
                          className={`status-pill ${
                            item.active ? 'status-active' : 'rec-status-paused'
                          }`}
                        >
                          {item.active ? 'Active' : 'Paused'}
                        </span>
                      </div>
                      <div className="mobile-card-meta rec-mobile-meta">
                        <span>{CADENCE_LABELS[item.cadence]}</span>
                        {category && (
                          <span className="rec-category-inline">
                            <span
                              className="rec-cat-dot"
                              style={{
                                background: expenseCategoryColor(category.color, category.id),
                              }}
                              aria-hidden="true"
                            />
                            {category.name}
                          </span>
                        )}
                        {item.owner && <span>{item.owner}</span>}
                        <span>{paymentLabel}</span>
                      </div>
                      <div
                        className={`mobile-card-meta rec-mobile-due${
                          tone === 'overdue'
                            ? ' is-overdue'
                            : tone === 'soon'
                              ? ' is-soon'
                              : ''
                        }`}
                      >
                        Due {formatShortDate(item.next_due_date)}
                        {dueText ? ` · ${dueText}` : ''}
                      </div>
                      {item.last_logged_on && (
                        <div className="mobile-card-meta">
                          Last logged {formatShortDate(item.last_logged_on)}
                        </div>
                      )}
                      {item.note && <p className="rec-note">{item.note}</p>}
                    </div>
                    <div className="mobile-card-side">
                      <div className="mobile-card-value fig">{formatInr(item.amount_paise)}</div>
                    </div>
                  </div>
                  <div className="mobile-card-foot rec-mobile-foot">
                    <button
                      type="button"
                      className="btn-outline btn-sm rec-mobile-log-btn"
                      disabled={isBusy}
                      onClick={() => void handleLog(item)}
                    >
                      {isBusy ? 'Logging…' : 'Log expense'}
                    </button>
                    <ActionMenu
                      label={`Actions for ${item.label}`}
                      actions={rowMenuActions(item, isBusy)}
                    />
                  </div>
                </article>
              );
            })}
          </div>
        </>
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
                className="input"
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

            <div className="form-grid">
              <Field label="Amount (INR)" htmlFor={FIELD_IDS.amount} error={draftErrors.amount}>
                <input
                  id={FIELD_IDS.amount}
                  className="input"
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
                  className="input"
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

            <div className="form-grid">
              <Field
                label="Day of month (1-31)"
                htmlFor={FIELD_IDS.day_of_month}
                error={draftErrors.day_of_month}
              >
                <input
                  id={FIELD_IDS.day_of_month}
                  className="input"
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
                  className="input"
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

            <div className="form-grid">
              <Field label="Member" htmlFor="rec-owner">
                <select
                  id="rec-owner"
                  className="input"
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
                  className="input"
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
                  className="input"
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
                className="input textarea"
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
