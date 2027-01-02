import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type RefObject,
} from 'react';
import {
  api,
  errorMessage,
  type Asset,
  type CreditCard,
  type ExpenseCategory,
  type ExpensePaymentMethod,
  type IncomeCategory,
  type Owner,
} from '../api';
import { EXPENSE_PAYMENT_OPTIONS, loadDefaultPaymentMethod } from '../expenses';
import {
  currentMonthKolkata,
  formatInr,
  rupeesToPaise,
  todayKolkata,
} from '../format';
import { type FieldErrors } from '../formErrors';
import { INCOME_CATEGORY_OPTIONS } from '../income';
import { categoryLabel } from '../labels';
import { ExpenseCategoryPicker } from './ExpenseCategoryPicker';
import { FormErrorSummary } from './FormSheet';
import { Field, Sheet } from './ui';
import './QuickAddSheet.css';

export type QuickAddTab = 'expense' | 'income' | 'valuation';

const TAB_ITEMS: readonly { id: QuickAddTab; label: string }[] = [
  { id: 'expense', label: 'Expense' },
  { id: 'income', label: 'Income' },
  { id: 'valuation', label: 'Valuation' },
];

type ExpenseField = 'label' | 'amount' | 'on';
type IncomeField = 'label' | 'amount' | 'month';
type ValuationField = 'assetId' | 'value' | 'on';

export interface QuickAddSheetProps {
  open: boolean;
  onClose: () => void;
  returnFocusRef?: RefObject<HTMLElement | null>;
  onSaved?: (message: string) => void;
  initialTab?: QuickAddTab;
}

export function QuickAddSheet({
  open,
  onClose,
  returnFocusRef,
  onSaved,
  initialTab = 'expense',
}: QuickAddSheetProps) {
  const baseId = useId();
  const tabRefs = useRef<Record<QuickAddTab, HTMLButtonElement | null>>({
    expense: null,
    income: null,
    valuation: null,
  });

  const [tab, setTab] = useState<QuickAddTab>(initialTab);
  const [busy, setBusy] = useState(false);

  // Lookup data loaded whenever the sheet opens.
  const [loadingLookups, setLoadingLookups] = useState(false);
  const [lookupError, setLookupError] = useState<string | null>(null);
  const [categories, setCategories] = useState<ExpenseCategory[]>([]);
  const [creditCards, setCreditCards] = useState<CreditCard[]>([]);
  const [owners, setOwners] = useState<Owner[]>([]);
  const [assets, setAssets] = useState<Asset[]>([]);

  // Expense form state.
  const [expLabel, setExpLabel] = useState('');
  const [expAmount, setExpAmount] = useState('');
  const [expDate, setExpDate] = useState(() => todayKolkata());
  const [expCategoryId, setExpCategoryId] = useState('');
  const [expPaymentMethod, setExpPaymentMethod] = useState<ExpensePaymentMethod>(
    () => loadDefaultPaymentMethod() ?? 'upi',
  );
  const [expCreditCardId, setExpCreditCardId] = useState('');
  const [expOwner, setExpOwner] = useState('');
  const [expNote, setExpNote] = useState('');
  const [expErrors, setExpErrors] = useState<FieldErrors<ExpenseField>>({});
  const [expServerError, setExpServerError] = useState<string | null>(null);

  // Income form state.
  const [incLabel, setIncLabel] = useState('');
  const [incAmount, setIncAmount] = useState('');
  const [incMonth, setIncMonth] = useState(() => currentMonthKolkata());
  const [incCategory, setIncCategory] = useState<IncomeCategory>('salary');
  const [incOwner, setIncOwner] = useState('');
  const [incReceivedOn, setIncReceivedOn] = useState('');
  const [incNote, setIncNote] = useState('');
  const [incErrors, setIncErrors] = useState<FieldErrors<IncomeField>>({});
  const [incServerError, setIncServerError] = useState<string | null>(null);

  // Valuation form state.
  const [valAssetId, setValAssetId] = useState('');
  const [valAmount, setValAmount] = useState('');
  const [valDate, setValDate] = useState(() => todayKolkata());
  const [valNote, setValNote] = useState('');
  const [valErrors, setValErrors] = useState<FieldErrors<ValuationField>>({});
  const [valServerError, setValServerError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setTab(initialTab);
    setBusy(false);

    const today = todayKolkata();
    const month = currentMonthKolkata();

    setExpLabel('');
    setExpAmount('');
    setExpDate(today);
    setExpCategoryId('');
    setExpPaymentMethod(loadDefaultPaymentMethod() ?? 'upi');
    setExpCreditCardId('');
    setExpOwner('');
    setExpNote('');
    setExpErrors({});
    setExpServerError(null);

    setIncLabel('');
    setIncAmount('');
    setIncMonth(month);
    setIncCategory('salary');
    setIncOwner('');
    setIncReceivedOn('');
    setIncNote('');
    setIncErrors({});
    setIncServerError(null);

    setValAssetId('');
    setValAmount('');
    setValDate(today);
    setValNote('');
    setValErrors({});
    setValServerError(null);

    let alive = true;
    setLoadingLookups(true);
    setLookupError(null);

    Promise.all([
      api.listExpenseCategories(),
      api.listCreditCards('active'),
      api.listOwners(),
      api.listAssets('active'),
    ])
      .then(([cats, cards, ownerRows, assetRows]) => {
        if (!alive) return;
        setCategories(cats);
        setCreditCards(cards);
        setOwners(ownerRows.filter((item) => item.active));
        setAssets(assetRows);
      })
      .catch((err) => {
        if (!alive) return;
        setLookupError(errorMessage(err));
      })
      .finally(() => {
        if (alive) setLoadingLookups(false);
      });

    return () => {
      alive = false;
    };
  }, [open, initialTab]);

  const selectableCategories = useMemo(
    () => categories.filter((cat) => cat.bucket !== 'loan' && cat.bucket !== 'investment'),
    [categories],
  );

  const selectedAsset = useMemo(
    () => (valAssetId ? assets.find((item) => String(item.id) === valAssetId) ?? null : null),
    [assets, valAssetId],
  );

  function selectTab(next: QuickAddTab, focusTab = false) {
    setTab(next);
    if (focusTab) {
      window.requestAnimationFrame(() => {
        tabRefs.current[next]?.focus();
      });
    }
  }

  function handleTabKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let nextIndex: number | null = null;
    if (event.key === 'ArrowRight') nextIndex = (index + 1) % TAB_ITEMS.length;
    else if (event.key === 'ArrowLeft') nextIndex = (index - 1 + TAB_ITEMS.length) % TAB_ITEMS.length;
    else if (event.key === 'Home') nextIndex = 0;
    else if (event.key === 'End') nextIndex = TAB_ITEMS.length - 1;
    if (nextIndex === null) return;
    event.preventDefault();
    selectTab(TAB_ITEMS[nextIndex].id, true);
  }

  function finishSave(kind: QuickAddTab, message: string) {
    window.dispatchEvent(new CustomEvent('wt:data-changed', { detail: { kind } }));
    onSaved?.(message);
    onClose();
  }

  async function handleExpenseSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const errors: FieldErrors<ExpenseField> = {};
    const label = expLabel.trim();
    if (!label) errors.label = 'Enter a short description for this expense.';
    const paise = rupeesToPaise(expAmount);
    if (paise === null || paise <= 0) {
      errors.amount = 'Enter a valid amount greater than zero.';
    }
    if (!expDate) errors.on = 'Choose a date.';
    setExpErrors(errors);
    setExpServerError(null);
    if (Object.keys(errors).length > 0 || paise === null) return;

    setBusy(true);
    try {
      await api.createExpense({
        label,
        amount_paise: paise,
        on: expDate,
        category_id: expCategoryId ? Number(expCategoryId) : null,
        payment_method: expPaymentMethod,
        credit_card_id:
          expPaymentMethod === 'credit_card' && expCreditCardId
            ? Number(expCreditCardId)
            : null,
        owner: expOwner || null,
        note: expNote.trim() || null,
      });
      finishSave('expense', `Added expense "${label}" (${formatInr(paise)}).`);
    } catch (err) {
      setExpServerError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleIncomeSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const errors: FieldErrors<IncomeField> = {};
    const label = incLabel.trim();
    if (!label) errors.label = 'Enter a source label for this income entry.';
    const paise = rupeesToPaise(incAmount);
    if (paise === null || paise <= 0) {
      errors.amount = 'Enter a valid amount greater than zero.';
    }
    if (!/^\d{4}-\d{2}$/.test(incMonth)) errors.month = 'Choose a valid month.';
    setIncErrors(errors);
    setIncServerError(null);
    if (Object.keys(errors).length > 0 || paise === null) return;

    setBusy(true);
    try {
      await api.createIncomeEntry({
        label,
        amount_paise: paise,
        month: incMonth,
        category: incCategory,
        owner: incOwner || null,
        received_on: incReceivedOn || null,
        note: incNote.trim() || null,
      });
      finishSave('income', `Added income "${label}" (${formatInr(paise)}).`);
    } catch (err) {
      setIncServerError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleValuationSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const errors: FieldErrors<ValuationField> = {};
    const assetId = valAssetId ? Number(valAssetId) : NaN;
    if (!Number.isFinite(assetId)) errors.assetId = 'Select an active asset.';
    const paise = rupeesToPaise(valAmount);
    if (paise === null || paise < 0) {
      errors.value = 'Enter a valid value (zero or greater).';
    }
    if (!valDate) errors.on = 'Choose a valuation date.';
    setValErrors(errors);
    setValServerError(null);
    if (Object.keys(errors).length > 0 || paise === null || !Number.isFinite(assetId)) return;

    const assetName = assets.find((item) => item.id === assetId)?.name ?? 'asset';
    setBusy(true);
    try {
      await api.addValuation(assetId, {
        value_paise: paise,
        on: valDate,
        note: valNote.trim() || null,
        source: 'manual',
      });
      finishSave('valuation', `Recorded valuation for "${assetName}" (${formatInr(paise)}).`);
    } catch (err) {
      setValServerError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const expLabelId = `${baseId}-exp-label`;
  const expAmountId = `${baseId}-exp-amount`;
  const expDateId = `${baseId}-exp-date`;
  const expCategoryIdField = `${baseId}-exp-category`;
  const expPaymentId = `${baseId}-exp-payment`;
  const expCardId = `${baseId}-exp-card`;
  const expOwnerId = `${baseId}-exp-owner`;
  const expNoteId = `${baseId}-exp-note`;

  const incLabelId = `${baseId}-inc-label`;
  const incAmountId = `${baseId}-inc-amount`;
  const incMonthId = `${baseId}-inc-month`;
  const incCategoryIdField = `${baseId}-inc-category`;
  const incOwnerId = `${baseId}-inc-owner`;
  const incReceivedOnId = `${baseId}-inc-received`;
  const incNoteId = `${baseId}-inc-note`;

  const valAssetFieldId = `${baseId}-val-asset`;
  const valAmountId = `${baseId}-val-amount`;
  const valDateId = `${baseId}-val-date`;
  const valNoteId = `${baseId}-val-note`;

  return (
    <Sheet
      open={open}
      title="Quick add"
      onClose={onClose}
      busy={busy}
      returnFocusRef={returnFocusRef}
      className="quick-add-sheet"
    >
      <div className="quick-add-tabs" role="tablist" aria-label="Quick add entry type">
        {TAB_ITEMS.map((item, index) => {
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              ref={(el) => {
                tabRefs.current[item.id] = el;
              }}
              id={`${baseId}-tab-${item.id}`}
              type="button"
              role="tab"
              aria-selected={active}
              aria-controls={`${baseId}-panel-${item.id}`}
              tabIndex={active ? 0 : -1}
              className={`quick-add-tab${active ? ' is-active' : ''}`}
              disabled={busy}
              onClick={() => selectTab(item.id)}
              onKeyDown={(event) => handleTabKeyDown(event, index)}
            >
              {item.label}
            </button>
          );
        })}
      </div>

      {lookupError && (
        <p className="form-error" role="alert">
          Could not load dropdown options: {lookupError}
        </p>
      )}
      {loadingLookups && (
        <p className="muted quick-add-loading" role="status">
          Loading categories, members and assets...
        </p>
      )}

      {tab === 'expense' && (
        <div
          id={`${baseId}-panel-expense`}
          role="tabpanel"
          aria-labelledby={`${baseId}-tab-expense`}
          className="quick-add-panel"
        >
          <form className="quick-add-form" onSubmit={handleExpenseSubmit} noValidate>
            <FormErrorSummary errors={expErrors} serverError={expServerError} />

            <Field label="Description" htmlFor={expLabelId} error={expErrors.label}>
              <input
                id={expLabelId}
                type="text"
                className="input"
                data-autofocus
                placeholder="e.g. Groceries, Auto fare"
                value={expLabel}
                onChange={(event) => {
                  setExpLabel(event.target.value);
                  if (expErrors.label) setExpErrors((prev) => ({ ...prev, label: undefined }));
                }}
                aria-invalid={Boolean(expErrors.label)}
                aria-describedby={expErrors.label ? `${expLabelId}-error` : undefined}
                disabled={busy}
                maxLength={200}
              />
            </Field>

            <div className="form-grid">
              <Field label="Amount (INR)" htmlFor={expAmountId} error={expErrors.amount}>
                <input
                  id={expAmountId}
                  type="text"
                  inputMode="decimal"
                  className="input fig"
                  placeholder="0"
                  value={expAmount}
                  onChange={(event) => {
                    setExpAmount(event.target.value);
                    if (expErrors.amount) {
                      setExpErrors((prev) => ({ ...prev, amount: undefined }));
                    }
                  }}
                  aria-invalid={Boolean(expErrors.amount)}
                  aria-describedby={expErrors.amount ? `${expAmountId}-error` : undefined}
                  disabled={busy}
                />
              </Field>

              <Field label="Date" htmlFor={expDateId} error={expErrors.on}>
                <input
                  id={expDateId}
                  type="date"
                  className="input"
                  value={expDate}
                  onChange={(event) => {
                    setExpDate(event.target.value);
                    if (expErrors.on) setExpErrors((prev) => ({ ...prev, on: undefined }));
                  }}
                  aria-invalid={Boolean(expErrors.on)}
                  aria-describedby={expErrors.on ? `${expDateId}-error` : undefined}
                  disabled={busy}
                />
              </Field>
            </div>

            <Field label="Category" htmlFor={expCategoryIdField}>
              <ExpenseCategoryPicker
                id={expCategoryIdField}
                categories={selectableCategories}
                knownCategories={categories}
                value={expCategoryId}
                onChange={setExpCategoryId}
                onCategoryCreated={(created) => {
                  setCategories((prev) => [...prev, created]);
                }}
                disabled={busy}
              />
            </Field>

            <div className="form-grid">
              <Field label="Payment method" htmlFor={expPaymentId}>
                <select
                  id={expPaymentId}
                  className="input"
                  value={expPaymentMethod}
                  onChange={(event) => {
                    const next = event.target.value as ExpensePaymentMethod;
                    setExpPaymentMethod(next);
                    if (next !== 'credit_card') setExpCreditCardId('');
                  }}
                  disabled={busy}
                >
                  {EXPENSE_PAYMENT_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </Field>

              <Field label="Member" htmlFor={expOwnerId}>
                <select
                  id={expOwnerId}
                  className="input"
                  value={expOwner}
                  onChange={(event) => setExpOwner(event.target.value)}
                  disabled={busy}
                >
                  <option value="">Household / unassigned</option>
                  {owners.map((item) => (
                    <option key={item.id} value={item.name}>
                      {item.name}
                    </option>
                  ))}
                </select>
              </Field>
            </div>

            {expPaymentMethod === 'credit_card' && (
              <Field
                label="Credit card (optional)"
                htmlFor={expCardId}
                hint={
                  creditCards.length === 0
                    ? 'No active credit cards found.'
                    : 'Link this expense to a credit card.'
                }
              >
                <select
                  id={expCardId}
                  className="input"
                  value={expCreditCardId}
                  onChange={(event) => setExpCreditCardId(event.target.value)}
                  disabled={busy || creditCards.length === 0}
                >
                  <option value="">No specific card</option>
                  {creditCards.map((card) => (
                    <option key={card.id} value={String(card.id)}>
                      {card.name}
                      {card.last4 ? ` •••• ${card.last4}` : ''}
                    </option>
                  ))}
                </select>
              </Field>
            )}

            <Field label="Note (optional)" htmlFor={expNoteId}>
              <textarea
                id={expNoteId}
                className="input textarea"
                rows={2}
                placeholder="Any extra context"
                value={expNote}
                onChange={(event) => setExpNote(event.target.value)}
                disabled={busy}
              />
            </Field>

            <div className="quick-add-actions">
              <button type="submit" className="btn" disabled={busy}>
                {busy ? 'Saving...' : 'Save expense'}
              </button>
              <button type="button" className="btn-quiet" onClick={onClose} disabled={busy}>
                Cancel
              </button>
            </div>
          </form>
        </div>
      )}

      {tab === 'income' && (
        <div
          id={`${baseId}-panel-income`}
          role="tabpanel"
          aria-labelledby={`${baseId}-tab-income`}
          className="quick-add-panel"
        >
          <form className="quick-add-form" onSubmit={handleIncomeSubmit} noValidate>
            <FormErrorSummary errors={incErrors} serverError={incServerError} />

            <Field label="Label" htmlFor={incLabelId} error={incErrors.label}>
              <input
                id={incLabelId}
                type="text"
                className="input"
                placeholder="e.g. Monthly salary, Consulting invoice"
                value={incLabel}
                onChange={(event) => {
                  setIncLabel(event.target.value);
                  if (incErrors.label) setIncErrors((prev) => ({ ...prev, label: undefined }));
                }}
                aria-invalid={Boolean(incErrors.label)}
                aria-describedby={incErrors.label ? `${incLabelId}-error` : undefined}
                disabled={busy}
                maxLength={200}
              />
            </Field>

            <div className="form-grid">
              <Field label="Amount (INR)" htmlFor={incAmountId} error={incErrors.amount}>
                <input
                  id={incAmountId}
                  type="text"
                  inputMode="decimal"
                  className="input fig"
                  placeholder="0"
                  value={incAmount}
                  onChange={(event) => {
                    setIncAmount(event.target.value);
                    if (incErrors.amount) {
                      setIncErrors((prev) => ({ ...prev, amount: undefined }));
                    }
                  }}
                  aria-invalid={Boolean(incErrors.amount)}
                  aria-describedby={incErrors.amount ? `${incAmountId}-error` : undefined}
                  disabled={busy}
                />
              </Field>

              <Field label="Month" htmlFor={incMonthId} error={incErrors.month}>
                <input
                  id={incMonthId}
                  type="month"
                  className="input"
                  value={incMonth}
                  onChange={(event) => {
                    setIncMonth(event.target.value);
                    if (incErrors.month) setIncErrors((prev) => ({ ...prev, month: undefined }));
                  }}
                  aria-invalid={Boolean(incErrors.month)}
                  aria-describedby={incErrors.month ? `${incMonthId}-error` : undefined}
                  disabled={busy}
                />
              </Field>
            </div>

            <div className="form-grid">
              <Field label="Category" htmlFor={incCategoryIdField}>
                <select
                  id={incCategoryIdField}
                  className="input"
                  value={incCategory}
                  onChange={(event) => setIncCategory(event.target.value as IncomeCategory)}
                  disabled={busy}
                >
                  {INCOME_CATEGORY_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </Field>

              <Field label="Member" htmlFor={incOwnerId}>
                <select
                  id={incOwnerId}
                  className="input"
                  value={incOwner}
                  onChange={(event) => setIncOwner(event.target.value)}
                  disabled={busy}
                >
                  <option value="">Household / unassigned</option>
                  {owners.map((item) => (
                    <option key={item.id} value={item.name}>
                      {item.name}
                    </option>
                  ))}
                </select>
              </Field>
            </div>

            <Field label="Received on (optional)" htmlFor={incReceivedOnId}>
              <input
                id={incReceivedOnId}
                type="date"
                className="input"
                value={incReceivedOn}
                onChange={(event) => setIncReceivedOn(event.target.value)}
                disabled={busy}
              />
            </Field>

            <Field label="Note (optional)" htmlFor={incNoteId}>
              <textarea
                id={incNoteId}
                className="input textarea"
                rows={2}
                placeholder="Any extra context"
                value={incNote}
                onChange={(event) => setIncNote(event.target.value)}
                disabled={busy}
              />
            </Field>

            <div className="quick-add-actions">
              <button type="submit" className="btn" disabled={busy}>
                {busy ? 'Saving...' : 'Save income'}
              </button>
              <button type="button" className="btn-quiet" onClick={onClose} disabled={busy}>
                Cancel
              </button>
            </div>
          </form>
        </div>
      )}

      {tab === 'valuation' && (
        <div
          id={`${baseId}-panel-valuation`}
          role="tabpanel"
          aria-labelledby={`${baseId}-tab-valuation`}
          className="quick-add-panel"
        >
          <form className="quick-add-form" onSubmit={handleValuationSubmit} noValidate>
            <FormErrorSummary errors={valErrors} serverError={valServerError} />

            <Field
              label="Asset"
              htmlFor={valAssetFieldId}
              error={valErrors.assetId}
              hint={
                selectedAsset
                  ? `Current value: ${formatInr(selectedAsset.current_value_paise)}`
                  : assets.length === 0 && !loadingLookups
                    ? 'No active assets found.'
                    : undefined
              }
            >
              <select
                id={valAssetFieldId}
                className="input"
                value={valAssetId}
                onChange={(event) => {
                  setValAssetId(event.target.value);
                  if (valErrors.assetId) {
                    setValErrors((prev) => ({ ...prev, assetId: undefined }));
                  }
                }}
                aria-invalid={Boolean(valErrors.assetId)}
                aria-describedby={valErrors.assetId ? `${valAssetFieldId}-error` : undefined}
                disabled={busy || assets.length === 0}
              >
                <option value="">Select an asset</option>
                {assets.map((asset) => (
                  <option key={asset.id} value={String(asset.id)}>
                    {asset.name} ({categoryLabel(asset.category)})
                  </option>
                ))}
              </select>
            </Field>

            <div className="form-grid">
              <Field label="Value (INR)" htmlFor={valAmountId} error={valErrors.value}>
                <input
                  id={valAmountId}
                  type="text"
                  inputMode="decimal"
                  className="input fig"
                  placeholder="0"
                  value={valAmount}
                  onChange={(event) => {
                    setValAmount(event.target.value);
                    if (valErrors.value) {
                      setValErrors((prev) => ({ ...prev, value: undefined }));
                    }
                  }}
                  aria-invalid={Boolean(valErrors.value)}
                  aria-describedby={valErrors.value ? `${valAmountId}-error` : undefined}
                  disabled={busy}
                />
              </Field>

              <Field label="Date" htmlFor={valDateId} error={valErrors.on}>
                <input
                  id={valDateId}
                  type="date"
                  className="input"
                  value={valDate}
                  onChange={(event) => {
                    setValDate(event.target.value);
                    if (valErrors.on) setValErrors((prev) => ({ ...prev, on: undefined }));
                  }}
                  aria-invalid={Boolean(valErrors.on)}
                  aria-describedby={valErrors.on ? `${valDateId}-error` : undefined}
                  disabled={busy}
                />
              </Field>
            </div>

            <Field label="Note (optional)" htmlFor={valNoteId}>
              <textarea
                id={valNoteId}
                className="input textarea"
                rows={2}
                placeholder="e.g. Monthly statement update"
                value={valNote}
                onChange={(event) => setValNote(event.target.value)}
                disabled={busy}
              />
            </Field>

            <div className="quick-add-actions">
              <button type="submit" className="btn" disabled={busy || assets.length === 0}>
                {busy ? 'Saving...' : 'Save valuation'}
              </button>
              <button type="button" className="btn-quiet" onClick={onClose} disabled={busy}>
                Cancel
              </button>
            </div>
          </form>
        </div>
      )}
    </Sheet>
  );
}
