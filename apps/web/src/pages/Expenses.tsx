import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  api,
  errorMessage,
  type Asset,
  type CreditCard,
  type Expense,
  type ExpenseBucket,
  type ExpenseCategory,
  type ExpenseCreateInput,
  type ExpensePaymentMethod,
  type Income,
  type Loan,
  type Policy,
} from '../api';
import { DonutChart, type DonutSegment } from '../components/charts';
import { ConfirmPanel } from '../components/ConfirmPanel';
import { FormSheet } from '../components/FormSheet';
import {
  IconChevronDown,
  IconChevronLeft,
  IconChevronRight,
  IconCoins,
  IconEdit,
  IconLoans,
  IconPiggyBank,
  IconPlus,
  IconTrash,
  IconWallet,
} from '../components/icons';
import {
  EmptyState,
  ErrorBlock,
  Field,
  Loading,
  Notice,
  PageHead,
  StatCard,
  Tabs,
} from '../components/ui';
import {
  BUCKET_LABELS,
  EXPENSE_BUCKET_OPTIONS,
  EXPENSE_PAYMENT_OPTIONS,
  PAYMENT_METHOD_LABELS,
  buildMoneyFlowSegments,
  currentMonthKey,
  expenseCategoryColor,
  formatMonthLabel,
  formatPctOfIncome,
  isExpenseBucket,
  isExpensePaymentMethod,
  shiftMonthKey,
  todayIsoDate,
} from '../expenses';
import { formatInr, formatInrSummary, formatShortDate, paiseToRupeesInput, rupeesToPaise } from '../format';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';

type ScopeMode = 'month' | 'all';

type ExpenseDraft = {
  id?: number;
  on: string;
  label: string;
  amount: string;
  category_id: string;
  owner: string;
  payment_method: ExpensePaymentMethod;
  credit_card_id: string;
  note: string;
};

type QuickLedgerModal = 'income' | 'loan' | 'investment' | 'insurance' | null;

const SCOPE_OPTIONS: { value: ScopeMode; label: string }[] = [
  { value: 'month', label: 'This month' },
  { value: 'all', label: 'All time' },
];

const emptyExpenseDraft = (defaultOwner: string): ExpenseDraft => ({
  on: todayIsoDate(),
  label: '',
  amount: '',
  category_id: '',
  owner: defaultOwner,
  payment_method: 'upi',
  credit_card_id: '',
  note: '',
});

function draftFromExpense(expense: Expense): ExpenseDraft {
  return {
    id: expense.id,
    on: expense.on,
    label: expense.label,
    amount: paiseToRupeesInput(expense.amount_paise),
    category_id: expense.category_id != null ? String(expense.category_id) : '',
    owner: expense.owner ?? '',
    payment_method: expense.payment_method,
    credit_card_id: expense.credit_card_id != null ? String(expense.credit_card_id) : '',
    note: expense.note ?? '',
  };
}

export default function ExpensesPage() {
  const scope = useOwnerFilter();
  const [searchParams, setSearchParams] = useSearchParams();
  const [scopeMode, setScopeMode] = useState<ScopeMode>('month');
  const [month, setMonth] = useState<string>(() => currentMonthKey());

  // Filters
  const [search, setSearch] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [filterCategoryId, setFilterCategoryId] = useState<string>('');
  const [filterBucket, setFilterBucket] = useState<string>('');
  const [filterPayment, setFilterPayment] = useState<string>('');

  // Expense list + cursor pagination
  const [expenses, setExpenses] = useState<Expense[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [listError, setListError] = useState<string | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);
  const listRequestIdRef = useRef(0);

  // Modals & status
  const [draft, setDraft] = useState<ExpenseDraft | null>(null);
  const [removeTarget, setRemoveTarget] = useState<Expense | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [activeDonutId, setActiveDonutId] = useState<string | null>(null);
  const [mappingOpen, setMappingOpen] = useState(false);
  const [newCatName, setNewCatName] = useState('');
  const [newCatBucket, setNewCatBucket] = useState<ExpenseBucket>('needs');
  const [catBusyId, setCatBusyId] = useState<number | 'new' | null>(null);

  // Quick ledger modal for Income / Loan / Investment / Insurance
  const [quickModal, setQuickModal] = useState<QuickLedgerModal>(null);
  const [incomeDraftAmount, setIncomeDraftAmount] = useState('');
  const [incomeDraftOwner, setIncomeDraftOwner] = useState('');
  const [quickAssetId, setQuickAssetId] = useState('');
  const [quickLoanId, setQuickLoanId] = useState('');
  const [quickPolicyId, setQuickPolicyId] = useState('');
  const [quickDate, setQuickDate] = useState(() => todayIsoDate());
  const [quickAmount, setQuickAmount] = useState('');
  const [quickNote, setQuickNote] = useState('');

  const addBtnRef = useRef<HTMLButtonElement>(null);
  const activeMonth = scopeMode === 'month' ? month : null;
  const effectiveOwner = scope.owner || null;

  const {
    data: summary,
    loading: loadingSummary,
    error: summaryError,
  } = useApi(
    () => api.moneyFlowSummary({ month: activeMonth, owner: effectiveOwner }),
    [activeMonth, effectiveOwner, refreshTick],
  );

  const { data: categoriesData } = useApi(
    () => api.listExpenseCategories(),
    [refreshTick],
  );
  const { data: cardsData } = useApi(() => api.listCreditCards(), []);
  const { data: incomeData } = useApi(() => api.listIncome(), [refreshTick]);
  const { data: loansData } = useApi(() => api.listLoans('active'), []);
  const { data: assetsData } = useApi(() => api.listAssets('active'), []);
  const { data: policiesData } = useApi(() => api.listPolicies('active'), []);

  const categories: ExpenseCategory[] = categoriesData ?? [];
  const cards: CreditCard[] = cardsData ?? [];
  const loans: Loan[] = loansData ?? [];
  const assets: Asset[] = assetsData ?? [];
  const policies: Policy[] = policiesData ?? [];
  const incomeRows: Income[] = incomeData ?? [];

  const categoryMap = useMemo(
    () => new Map(categories.map((cat) => [cat.id, cat])),
    [categories],
  );
  const cardMap = useMemo(
    () => new Map(cards.map((card) => [card.id, card])),
    [cards],
  );

  const monthIncomeRows = useMemo(
    () => incomeRows.filter((row) => row.month === month),
    [incomeRows, month],
  );

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(search), 200);
    return () => window.clearTimeout(timer);
  }, [search]);

  useEffect(() => {
    setNotice(null);
  }, [activeMonth, effectiveOwner]);

  const loadExpensesPage = useCallback(
    async (cursor: string | null) => {
      const requestId = ++listRequestIdRef.current;
      if (cursor) {
        setLoadingMore(true);
      } else {
        setLoadingList(true);
        setLoadingMore(false);
      }
      setListError(null);
      try {
        const page = await api.listExpenses({
          month: activeMonth,
          owner: effectiveOwner,
          category_id: filterCategoryId ? Number(filterCategoryId) : null,
          bucket: isExpenseBucket(filterBucket) ? filterBucket : null,
          payment_method: isExpensePaymentMethod(filterPayment) ? filterPayment : null,
          q: debouncedSearch.trim() || null,
          limit: 50,
          cursor,
        });
        if (requestId !== listRequestIdRef.current) return;
        setExpenses((prev) => (cursor ? [...prev, ...page.items] : page.items));
        setNextCursor(page.next_cursor);
      } catch (err) {
        if (requestId !== listRequestIdRef.current) return;
        setListError(errorMessage(err));
      } finally {
        if (requestId === listRequestIdRef.current) {
          if (cursor) setLoadingMore(false);
          else setLoadingList(false);
        }
      }
    },
    [activeMonth, effectiveOwner, filterCategoryId, filterBucket, filterPayment, debouncedSearch],
  );

  useEffect(() => {
    void loadExpensesPage(null);
  }, [loadExpensesPage, refreshTick]);

  // Open Add expense sheet when routed with ?new=1
  useEffect(() => {
    if (searchParams.get('new') !== '1') return;
    setActionError(null);
    setNotice(null);
    setDraft(emptyExpenseDraft(scope.defaultOwnerName || ''));
    const next = new URLSearchParams(searchParams);
    next.delete('new');
    setSearchParams(next, { replace: true });
  }, [scope.defaultOwnerName, searchParams, setSearchParams]);

  function refreshAll() {
    setRefreshTick((t) => t + 1);
  }

  function closeExpenseSheet() {
    if (busy) return;
    setDraft(null);
    setActionError(null);
  }

  function closeQuickModal() {
    if (busy) return;
    setQuickModal(null);
    setActionError(null);
  }

  function openCreateExpense() {
    setActionError(null);
    setNotice(null);
    setDraft(emptyExpenseDraft(scope.defaultOwnerName || ''));
  }

  function openEditExpense(expense: Expense) {
    setActionError(null);
    setNotice(null);
    setDraft(draftFromExpense(expense));
  }

  function openQuickModal(kind: Exclude<QuickLedgerModal, null>) {
    setActionError(null);
    setNotice(null);
    setQuickDate(todayIsoDate());
    setQuickAmount('');
    setQuickNote('');
    if (kind === 'income') {
      setIncomeDraftOwner(scope.defaultOwnerName || '');
      setIncomeDraftAmount('');
    } else if (kind === 'loan') {
      setQuickLoanId(loans[0] ? String(loans[0].id) : '');
    } else if (kind === 'investment') {
      setQuickAssetId(assets[0] ? String(assets[0].id) : '');
    } else if (kind === 'insurance') {
      setQuickPolicyId(policies[0] ? String(policies[0].id) : '');
    }
    setQuickModal(kind);
  }

  async function saveExpense(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft) return;
    const amountPaise = rupeesToPaise(draft.amount);
    if (!draft.on || !draft.label.trim() || amountPaise === null || amountPaise <= 0) {
      setActionError('Enter a date, label, and amount greater than zero.');
      return;
    }
    const body: ExpenseCreateInput = {
      on: draft.on,
      label: draft.label.trim(),
      amount_paise: amountPaise,
      category_id: draft.category_id ? Number(draft.category_id) : null,
      owner: draft.owner || null,
      payment_method: draft.payment_method,
      credit_card_id:
        draft.payment_method === 'credit_card' && draft.credit_card_id
          ? Number(draft.credit_card_id)
          : null,
      note: draft.note.trim() || null,
    };
    setBusy(true);
    setActionError(null);
    try {
      if (draft.id) {
        await api.updateExpense(draft.id, body);
        setNotice('Expense updated.');
      } else {
        await api.createExpense(body);
        setNotice('Expense added.');
      }
      setDraft(null);
      refreshAll();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function confirmRemoveExpense() {
    if (!removeTarget) return;
    setBusy(true);
    setActionError(null);
    try {
      await api.deleteExpense(removeTarget.id);
      setRemoveTarget(null);
      setNotice('Expense removed.');
      refreshAll();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function addCategory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const name = newCatName.trim();
    if (!name) return;
    setCatBusyId('new');
    setActionError(null);
    try {
      await api.createExpenseCategory({ name, bucket: newCatBucket });
      setNewCatName('');
      setNotice(`Category "${name}" added.`);
      refreshAll();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setCatBusyId(null);
    }
  }

  async function changeCategoryBucket(category: ExpenseCategory, bucket: ExpenseBucket) {
    if (category.bucket === bucket) return;
    setCatBusyId(category.id);
    setActionError(null);
    try {
      await api.updateExpenseCategory(category.id, { bucket });
      setNotice(`Moved "${category.name}" to ${BUCKET_LABELS[bucket]}.`);
      refreshAll();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setCatBusyId(null);
    }
  }

  async function saveIncome(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const amountPaise = rupeesToPaise(incomeDraftAmount);
    if (amountPaise === null || amountPaise < 0) {
      setActionError('Enter a valid non-negative take-home amount.');
      return;
    }
    setBusy(true);
    setActionError(null);
    try {
      await api.putIncome(month, amountPaise, incomeDraftOwner || null);
      setIncomeDraftAmount('');
      setNotice(`Income saved for ${formatMonthLabel(month)}.`);
      refreshAll();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function clearIncomeRow(row: Income) {
    setBusy(true);
    setActionError(null);
    try {
      await api.putIncome(row.month, 0, row.owner ?? null);
      setNotice('Income cleared for this member and month.');
      refreshAll();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function saveQuickLedgerEntry(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const amountPaise = rupeesToPaise(quickAmount);
    if (amountPaise === null || amountPaise <= 0) {
      setActionError('Enter an amount greater than zero.');
      return;
    }
    setBusy(true);
    setActionError(null);
    try {
      if (quickModal === 'loan') {
        if (!quickLoanId) {
          setActionError('Select a loan.');
          return;
        }
        await api.recordLoanPayment(Number(quickLoanId), {
          amount_paise: amountPaise,
          on: quickDate || undefined,
          note: quickNote.trim() || undefined,
        });
        setNotice('Loan payment recorded.');
      } else if (quickModal === 'investment') {
        if (!quickAssetId) {
          setActionError('Select an asset.');
          return;
        }
        await api.addInvestmentTransaction(Number(quickAssetId), {
          kind: 'investment',
          amount_paise: amountPaise,
          on: quickDate || undefined,
          note: quickNote.trim() || undefined,
        });
        setNotice('Investment recorded.');
      } else if (quickModal === 'insurance') {
        if (!quickPolicyId) {
          setActionError('Select an insurance policy.');
          return;
        }
        await api.recordPremium(Number(quickPolicyId), {
          amount_paise: amountPaise,
          on: quickDate || undefined,
          note: quickNote.trim() || undefined,
        });
        setNotice('Insurance premium recorded.');
      }
      setQuickModal(null);
      refreshAll();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const flowSegments = useMemo(
    () => (summary ? buildMoneyFlowSegments(summary) : []),
    [summary],
  );

  const donutSegments = useMemo<DonutSegment[]>(() => {
    if (!summary || summary.spent_paise <= 0) return [];
    return summary.by_category.map((item, index) => {
      const share = item.amount_paise / summary.spent_paise;
      const pct = item.pct_of_spent ?? share * 100;
      return {
        id: item.category_id != null ? String(item.category_id) : 'uncategorized',
        label: item.name,
        value: item.amount_paise,
        share,
        shareLabel: `${pct.toFixed(1)}%`,
        color: expenseCategoryColor(item.color, index),
      };
    });
  }, [summary]);

  const topCategories = summary?.top_categories ?? [];
  const topMax = topCategories.reduce((max, item) => Math.max(max, item.amount_paise), 0);

  const isOverspent = (summary?.cash_in_hand_paise ?? 0) < 0;
  const periodLabel = scopeMode === 'month' ? formatMonthLabel(month) : 'All time';
  const totalExcluded =
    (summary?.excluded_loan_paise ?? 0) +
    (summary?.excluded_investment_paise ?? 0) +
    (summary?.excluded_other_paise ?? 0);

  return (
    <div className="page">
      <PageHead
        title="Expenses"
        sub={`${scope.label} · ${periodLabel} · ${loadingSummary ? 'Loading…' : `${summary?.total_expense_count ?? 0} expenses on record`}`}
        actions={
          <div className="row gap-sm exp-head-controls">
            <Tabs
              label="Period scope"
              value={scopeMode}
              options={SCOPE_OPTIONS}
              onChange={setScopeMode}
              variant="pills"
            />
            {scopeMode === 'month' && (
              <div className="row exp-month-stepper" role="group" aria-label="Select month">
                <button
                  type="button"
                  className="btn-quiet"
                  aria-label="Previous month"
                  onClick={() => setMonth((m) => shiftMonthKey(m, -1))}
                >
                  <IconChevronLeft />
                </button>
                <span className="exp-month-label">{formatMonthLabel(month)}</span>
                <button
                  type="button"
                  className="btn-quiet"
                  aria-label="Next month"
                  onClick={() => setMonth((m) => shiftMonthKey(m, 1))}
                >
                  <IconChevronRight />
                </button>
              </div>
            )}
            <button ref={addBtnRef} className="btn" type="button" onClick={openCreateExpense}>
              <IconPlus /> Add expense
            </button>
          </div>
        }
      />

      {notice && <Notice>{notice}</Notice>}
      {actionError && !draft && !quickModal && <ErrorBlock message={actionError} />}
      {summaryError && <ErrorBlock message={summaryError} />}

      {/* 5 Money Flow StatCards */}
      <div className="exp-stats">
        <StatCard
          label="Income"
          labelAction={
            <button
              type="button"
              className="btn-link exp-stat-action"
              onClick={() => openQuickModal('income')}
            >
              {scopeMode === 'all' ? `Edit ${formatMonthLabel(month)}` : 'Manage'}
            </button>
          }
          value={loadingSummary ? '…' : formatInrSummary(summary?.income_paise ?? 0)}
          hint={scopeMode === 'month' ? formatMonthLabel(month) : 'All recorded months'}
          icon={<IconCoins />}
          tone="blue"
        />
        <StatCard
          label="Spent"
          value={loadingSummary ? '…' : formatInrSummary(summary?.spent_paise ?? 0)}
          hint={
            summary?.spent_pct != null
              ? `${formatPctOfIncome(summary.spent_pct)} · Needs + wants`
              : 'Needs + wants · excl. loans & investments'
          }
          icon={<IconWallet />}
          tone="neutral"
        />
        <StatCard
          label="Loan repayment"
          labelAction={
            <button
              type="button"
              className="btn-link exp-stat-action"
              onClick={() => openQuickModal('loan')}
            >
              + Add
            </button>
          }
          value={loadingSummary ? '…' : formatInrSummary(summary?.loan_repayment_paise ?? 0)}
          hint={formatPctOfIncome(summary?.loan_repayment_pct)}
          icon={<IconLoans />}
          tone="red"
        />
        <StatCard
          label="Invested"
          labelAction={
            <button
              type="button"
              className="btn-link exp-stat-action"
              onClick={() => openQuickModal('investment')}
            >
              + Add
            </button>
          }
          value={loadingSummary ? '…' : formatInrSummary(summary?.invested_paise ?? 0)}
          hint={formatPctOfIncome(summary?.invested_pct)}
          icon={<IconPiggyBank />}
          tone="green"
        />
        <StatCard
          label={isOverspent ? 'Overspent' : 'Cash in hand'}
          value={
            loadingSummary
              ? '…'
              : formatInrSummary(Math.abs(summary?.cash_in_hand_paise ?? 0))
          }
          hint={
            summary?.cash_in_hand_pct != null
              ? formatPctOfIncome(summary.cash_in_hand_pct)
              : 'Income minus outflows'
          }
          hintTone={isOverspent ? 'negative' : 'positive'}
          icon={<IconCoins />}
          tone={isOverspent ? 'red' : 'green'}
        />
      </div>

      {/* Money Flow bar + quick ledger actions + collapsible Category mapping */}
      <section className="panel exp-flow-panel">
        <div className="row-between gap-sm exp-flow-head">
          <div>
            <h2 className="serif">Money flow</h2>
            <p className="muted">
              Insurance premiums: {formatInr(summary?.insurance_paise ?? 0)}
              {' · '}
              <button
                type="button"
                className="btn-link"
                onClick={() => openQuickModal('insurance')}
              >
                + Record premium
              </button>
              {totalExcluded > 0 ? (
                <> · Excluded from Spent (already tracked): {formatInr(totalExcluded)}</>
              ) : null}
            </p>
          </div>
          <button
            type="button"
            className="btn-quiet"
            aria-expanded={mappingOpen}
            onClick={() => setMappingOpen((open) => !open)}
          >
            Category mapping{' '}
            <span className={`exp-chevron${mappingOpen ? ' exp-chevron-open' : ''}`}>
              <IconChevronDown />
            </span>
          </button>
        </div>

        {flowSegments.length > 0 ? (
          <>
            <div className="money-flow-bar" role="img" aria-label="Money flow breakdown">
              {flowSegments
                .filter((seg) => seg.key !== 'overspent')
                .map((seg) => (
                  <div
                    key={seg.key}
                    className="money-flow-seg"
                    style={{ width: `${seg.widthPct}%`, backgroundColor: seg.color }}
                    title={`${seg.label}: ${formatInr(seg.amount_paise)}`}
                  />
                ))}
            </div>
            <div className="money-flow-legend">
              {flowSegments.map((seg) => (
                <span key={seg.key} className="money-flow-legend-item">
                  <span
                    className="money-flow-dot"
                    style={{ backgroundColor: seg.color }}
                    aria-hidden="true"
                  />
                  <span>{seg.label}</span>
                  <strong>{formatInrSummary(seg.amount_paise)}</strong>
                </span>
              ))}
            </div>
          </>
        ) : (
          <p className="muted">No income or outflows recorded for this period yet.</p>
        )}

        {mappingOpen && (
          <div className="exp-mapping">
            <p className="muted">
              Classify categories server-side so loans, investments, and transfers are never
              double-counted in Spent.
            </p>
            <form className="row gap-sm exp-cat-create" onSubmit={addCategory}>
              <input
                type="text"
                className="input"
                placeholder="New category name"
                value={newCatName}
                maxLength={80}
                onChange={(event) => setNewCatName(event.target.value)}
                aria-label="New category name"
              />
              <select
                className="input"
                value={newCatBucket}
                onChange={(event) => setNewCatBucket(event.target.value as ExpenseBucket)}
                aria-label="New category bucket"
              >
                {EXPENSE_BUCKET_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
              <button
                type="submit"
                className="btn"
                disabled={catBusyId === 'new' || !newCatName.trim()}
              >
                {catBusyId === 'new' ? 'Adding…' : 'Add category'}
              </button>
            </form>

            {categories.length === 0 ? (
              <p className="muted">No expense categories yet.</p>
            ) : (
              <div className="exp-cat-grid">
                {categories.map((cat) => (
                  <div className="exp-cat-row" key={cat.id}>
                    <span className="exp-cat-name">{cat.name}</span>
                    <select
                      className="input exp-cat-select"
                      aria-label={`Bucket for ${cat.name}`}
                      value={cat.bucket}
                      disabled={catBusyId === cat.id}
                      onChange={(event) =>
                        void changeCategoryBucket(cat, event.target.value as ExpenseBucket)
                      }
                    >
                      {EXPENSE_BUCKET_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </section>

      {/* Charts row */}
      <div className="exp-charts">
        <section className="panel">
          <h2 className="serif">Spending by category</h2>
          {donutSegments.length === 0 ? (
            <EmptyState title="No spending to chart">
              Add an expense in a Needs or Wants category to see the breakdown.
            </EmptyState>
          ) : (
            <div className="exp-donut-wrap">
              <DonutChart
                segments={donutSegments}
                centerValue={formatInrSummary(summary?.spent_paise ?? 0)}
                centerLabel="Total spent"
                ariaLabel="Spending by category"
                externalActiveId={activeDonutId}
                onSegmentAction={(seg) => {
                  const id = seg.id && seg.id !== 'uncategorized' ? seg.id : '';
                  setFilterCategoryId((prev) => (prev === id ? '' : id));
                }}
              />
              <ul className="exp-donut-legend">
                {donutSegments.map((seg) => (
                  <li key={seg.id}>
                    <button
                      type="button"
                      className={`exp-legend-btn${activeDonutId === seg.id ? ' active' : ''}`}
                      onMouseEnter={() => setActiveDonutId(seg.id ?? null)}
                      onMouseLeave={() => setActiveDonutId(null)}
                      onFocus={() => setActiveDonutId(seg.id ?? null)}
                      onBlur={() => setActiveDonutId(null)}
                      onClick={() => {
                        const id = seg.id && seg.id !== 'uncategorized' ? seg.id : '';
                        setFilterCategoryId((prev) => (prev === id ? '' : id));
                      }}
                    >
                      <span
                        className="money-flow-dot"
                        style={{ backgroundColor: seg.color }}
                        aria-hidden="true"
                      />
                      <span className="exp-legend-label">{seg.label}</span>
                      <span className="muted">{seg.shareLabel}</span>
                      <strong>{formatInrSummary(seg.value)}</strong>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>

        <section className="panel">
          <h2 className="serif">Top expense categories</h2>
          {topCategories.length === 0 ? (
            <EmptyState title="No categories yet">
              Spending totals for your top 8 categories will appear here.
            </EmptyState>
          ) : (
            <div className="exp-top-bars">
              {topCategories.map((item, index) => {
                const widthPct = topMax > 0 ? Math.max(2, (item.amount_paise / topMax) * 100) : 0;
                const color = expenseCategoryColor(item.color, index);
                return (
                  <div className="exp-bar-row" key={item.category_id ?? 'uncategorized'}>
                    <div className="row-between gap-sm">
                      <span className="exp-bar-label">{item.name}</span>
                      <span className="muted">
                        {formatInrSummary(item.amount_paise)}
                        {item.pct_of_spent != null ? ` · ${item.pct_of_spent.toFixed(1)}%` : ''}
                      </span>
                    </div>
                    <div className="exp-bar-track">
                      <div
                        className="exp-bar-fill"
                        style={{ width: `${widthPct}%`, backgroundColor: color }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>

      {/* Recent expenses table */}
      <section className="panel">
        <div className="row-between gap-sm exp-table-head">
          <h2 className="serif">Recent expenses</h2>
          <div className="exp-filters">
            <input
              type="search"
              className="input"
              placeholder="Search label or note"
              aria-label="Search expenses"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
            <select
              className="input"
              aria-label="Filter by category"
              value={filterCategoryId}
              onChange={(event) => setFilterCategoryId(event.target.value)}
            >
              <option value="">All categories</option>
              {categories.map((cat) => (
                <option key={cat.id} value={cat.id}>
                  {cat.name}
                </option>
              ))}
            </select>
            <select
              className="input"
              aria-label="Filter by bucket"
              value={filterBucket}
              onChange={(event) => setFilterBucket(event.target.value)}
            >
              <option value="">All buckets</option>
              {EXPENSE_BUCKET_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
            <select
              className="input"
              aria-label="Filter by payment method"
              value={filterPayment}
              onChange={(event) => setFilterPayment(event.target.value)}
            >
              <option value="">All payments</option>
              {EXPENSE_PAYMENT_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        {loadingList ? (
          <Loading label="Loading expenses…" />
        ) : listError ? (
          <ErrorBlock message={listError} />
        ) : expenses.length === 0 ? (
          <EmptyState title="No expenses match">
            Add an expense or adjust your filters.
            <button type="button" className="btn" onClick={openCreateExpense}>
              <IconPlus /> Add expense
            </button>
          </EmptyState>
        ) : (
          <>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Label</th>
                    <th>Category</th>
                    <th>Payment</th>
                    <th className="num">Amount</th>
                    <th aria-label="Actions" />
                  </tr>
                </thead>
                <tbody>
                  {expenses.map((expense) => {
                    const cat =
                      expense.category_id != null ? categoryMap.get(expense.category_id) : null;
                    const card =
                      expense.credit_card_id != null ? cardMap.get(expense.credit_card_id) : null;
                    const methodLabel =
                      PAYMENT_METHOD_LABELS[expense.payment_method] ?? expense.payment_method;
                    return (
                      <tr key={expense.id}>
                        <td className="nowrap">{formatShortDate(expense.on)}</td>
                        <td>
                          <div>{expense.label}</div>
                          {expense.note && <div className="muted exp-note">{expense.note}</div>}
                        </td>
                        <td>
                          {cat ? (
                            <span className="pill">{cat.name}</span>
                          ) : (
                            <span className="muted">Uncategorized</span>
                          )}
                        </td>
                        <td>
                          <span>{methodLabel}</span>
                          {card ? (
                            <span className="muted"> · {card.name}</span>
                          ) : null}
                        </td>
                        <td className="num nowrap">
                          <strong>{formatInr(expense.amount_paise)}</strong>
                        </td>
                        <td className="num nowrap">
                          <div className="row gap-xs exp-row-actions">
                            <button
                              type="button"
                              className="btn-quiet"
                              aria-label={`Edit ${expense.label}`}
                              onClick={() => openEditExpense(expense)}
                            >
                              <IconEdit />
                            </button>
                            <button
                              type="button"
                              className="btn-quiet danger"
                              aria-label={`Remove ${expense.label}`}
                              onClick={() => {
                                setActionError(null);
                                setRemoveTarget(expense);
                              }}
                            >
                              <IconTrash />
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {nextCursor && (
              <div className="row exp-load-more">
                <button
                  type="button"
                  className="btn-quiet"
                  disabled={loadingMore}
                  onClick={() => void loadExpensesPage(nextCursor)}
                >
                  {loadingMore ? 'Loading…' : 'Load more'}
                </button>
              </div>
            )}
          </>
        )}
      </section>

      {/* Add / Edit Expense FormSheet */}
      <FormSheet
        open={draft !== null}
        title={draft?.id ? 'Edit expense' : 'Add expense'}
        onClose={closeExpenseSheet}
        onSubmit={saveExpense}
        busy={busy}
        submitLabel={draft?.id ? 'Save changes' : 'Add expense'}
        returnFocusRef={addBtnRef}
      >
        {actionError && <p className="form-error" role="alert">{actionError}</p>}
        {draft && (
          <>
            <Field label="Date" htmlFor="exp-date">
              <input
                id="exp-date"
                className="input"
                type="date"
                value={draft.on}
                onChange={(event) => setDraft({ ...draft, on: event.target.value })}
                required
              />
            </Field>
            <Field label="Label" htmlFor="exp-label">
              <input
                id="exp-label"
                className="input"
                type="text"
                maxLength={200}
                placeholder="Groceries, electricity, dinner…"
                value={draft.label}
                onChange={(event) => setDraft({ ...draft, label: event.target.value })}
                required
              />
            </Field>
            <Field label="Amount (₹)" htmlFor="exp-amount">
              <input
                id="exp-amount"
                className="input"
                inputMode="decimal"
                placeholder="0.00"
                value={draft.amount}
                onChange={(event) => setDraft({ ...draft, amount: event.target.value })}
                required
              />
            </Field>
            <Field label="Category" htmlFor="exp-category">
              <select
                id="exp-category"
                className="input"
                value={draft.category_id}
                onChange={(event) => setDraft({ ...draft, category_id: event.target.value })}
              >
                <option value="">Uncategorized (counts as Wants)</option>
                {categories.map((cat) => (
                  <option key={cat.id} value={cat.id}>
                    {cat.name} ({BUCKET_LABELS[cat.bucket]})
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Owner" htmlFor="exp-owner">
              <select
                id="exp-owner"
                className="input"
                value={draft.owner}
                onChange={(event) => setDraft({ ...draft, owner: event.target.value })}
              >
                <option value="">Shared household</option>
                {draft.owner &&
                  !scope.owners.some((owner) => owner.active && owner.name === draft.owner) && (
                    <option value={draft.owner}>{draft.owner} (inactive)</option>
                  )}
                {scope.owners
                  .filter((owner) => owner.active)
                  .map((owner) => (
                    <option key={owner.id} value={owner.name}>
                      {owner.name}
                    </option>
                  ))}
              </select>
            </Field>
            <Field label="Payment method" htmlFor="exp-payment">
              <select
                id="exp-payment"
                className="input"
                value={draft.payment_method}
                onChange={(event) => {
                  const method = event.target.value as ExpensePaymentMethod;
                  setDraft({
                    ...draft,
                    payment_method: method,
                    credit_card_id: method === 'credit_card' ? draft.credit_card_id : '',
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
            {draft.payment_method === 'credit_card' && (
              <Field label="Credit card (optional)" htmlFor="exp-card">
                <select
                  id="exp-card"
                  className="input"
                  value={draft.credit_card_id}
                  onChange={(event) =>
                    setDraft({ ...draft, credit_card_id: event.target.value })
                  }
                >
                  <option value="">No specific card</option>
                  {cards.map((card) => (
                    <option key={card.id} value={card.id}>
                      {card.name}
                      {card.last4 ? ` · ••${card.last4}` : ''}
                      {card.status !== 'active' ? ' (closed)' : ''}
                    </option>
                  ))}
                </select>
              </Field>
            )}
            <Field label="Note (optional)" htmlFor="exp-note">
              <textarea
                id="exp-note"
                className="input"
                rows={2}
                maxLength={500}
                value={draft.note}
                onChange={(event) => setDraft({ ...draft, note: event.target.value })}
              />
            </Field>
          </>
        )}
      </FormSheet>

      {/* Income management sheet */}
      <FormSheet
        open={quickModal === 'income'}
        title={`Income for ${formatMonthLabel(month)}`}
        onClose={closeQuickModal}
        onSubmit={saveIncome}
        busy={busy}
        submitLabel="Save income"
      >
        {actionError && <p className="form-error" role="alert">{actionError}</p>}
        <p className="muted">
          Updates write straight to the household income records for {formatMonthLabel(month)}.
        </p>
        {monthIncomeRows.length > 0 && (
          <div className="exp-income-list">
            {monthIncomeRows.map((row) => (
              <div className="row-between gap-sm" key={`${row.month}-${row.owner ?? 'shared'}`}>
                <span>{row.owner || 'Unassigned'}</span>
                <div className="row gap-xs">
                  <strong>{formatInr(row.take_home_paise)}</strong>
                  <button
                    type="button"
                    className="btn-quiet danger"
                    aria-label={`Clear income for ${row.owner || 'Unassigned'}`}
                    disabled={busy}
                    onClick={() => void clearIncomeRow(row)}
                  >
                    <IconTrash />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
        <Field label="Family member" htmlFor="inc-owner">
          <select
            id="inc-owner"
            className="input"
            value={incomeDraftOwner}
            onChange={(event) => setIncomeDraftOwner(event.target.value)}
          >
            <option value="">Unassigned / Household</option>
            {scope.owners
              .filter((owner) => owner.active)
              .map((owner) => (
                <option key={owner.id} value={owner.name}>
                  {owner.name}
                </option>
              ))}
          </select>
        </Field>
        <Field label="Take-home amount (₹)" htmlFor="inc-amount">
          <input
            id="inc-amount"
            className="input"
            inputMode="decimal"
            placeholder="0.00"
            value={incomeDraftAmount}
            onChange={(event) => setIncomeDraftAmount(event.target.value)}
            required
          />
        </Field>
      </FormSheet>

      {/* Quick Loan / Investment / Insurance sheet */}
      <FormSheet
        open={
          quickModal === 'loan' ||
          quickModal === 'investment' ||
          quickModal === 'insurance'
        }
        title={
          quickModal === 'loan'
            ? 'Record loan payment'
            : quickModal === 'investment'
              ? 'Record investment'
              : 'Record insurance premium'
        }
        onClose={closeQuickModal}
        onSubmit={saveQuickLedgerEntry}
        busy={busy}
        submitLabel={
          quickModal === 'loan'
            ? 'Save payment'
            : quickModal === 'investment'
              ? 'Save investment'
              : 'Save premium'
        }
      >
        {actionError && <p className="form-error" role="alert">{actionError}</p>}
        <p className="muted">
          Saved directly to the authoritative ledger so Money Flow stays synced with zero
          double-counting.
        </p>
        {quickModal === 'loan' && (
          <Field label="Loan" htmlFor="ql-loan">
            <select
              id="ql-loan"
              className="input"
              value={quickLoanId}
              onChange={(event) => setQuickLoanId(event.target.value)}
              required
            >
              <option value="">Choose a loan…</option>
              {loans.map((loan) => (
                <option key={loan.id} value={loan.id}>
                  {loan.name}
                </option>
              ))}
            </select>
          </Field>
        )}
        {quickModal === 'investment' && (
          <Field label="Asset" htmlFor="ql-asset">
            <select
              id="ql-asset"
              className="input"
              value={quickAssetId}
              onChange={(event) => setQuickAssetId(event.target.value)}
              required
            >
              <option value="">Choose an asset…</option>
              {assets.map((asset) => (
                <option key={asset.id} value={asset.id}>
                  {asset.name}
                </option>
              ))}
            </select>
          </Field>
        )}
        {quickModal === 'insurance' && (
          <Field label="Policy" htmlFor="ql-policy">
            <select
              id="ql-policy"
              className="input"
              value={quickPolicyId}
              onChange={(event) => setQuickPolicyId(event.target.value)}
              required
            >
              <option value="">Choose a policy…</option>
              {policies.map((policy) => (
                <option key={policy.id} value={policy.id}>
                  {policy.name}
                </option>
              ))}
            </select>
          </Field>
        )}
        <Field label="Date" htmlFor="ql-date">
          <input
            id="ql-date"
            className="input"
            type="date"
            value={quickDate}
            onChange={(event) => setQuickDate(event.target.value)}
            required
          />
        </Field>
        <Field label="Amount (₹)" htmlFor="ql-amount">
          <input
            id="ql-amount"
            className="input"
            inputMode="decimal"
            placeholder="0.00"
            value={quickAmount}
            onChange={(event) => setQuickAmount(event.target.value)}
            required
          />
        </Field>
        <Field label="Note (optional)" htmlFor="ql-note">
          <input
            id="ql-note"
            className="input"
            type="text"
            maxLength={300}
            value={quickNote}
            onChange={(event) => setQuickNote(event.target.value)}
          />
        </Field>
      </FormSheet>

      {removeTarget && (
        <ConfirmPanel
          title="Remove this expense?"
          onCancel={() => {
            setRemoveTarget(null);
            setActionError(null);
          }}
          busy={busy}
        >
          <p>
            Remove <strong>{removeTarget.label}</strong> ({formatInr(removeTarget.amount_paise)})
            on {formatShortDate(removeTarget.on)}?
          </p>
          <div className="row gap-sm">
            <button
              className="btn-danger"
              type="button"
              disabled={busy}
              onClick={() => void confirmRemoveExpense()}
            >
              {busy ? 'Removing…' : 'Remove expense'}
            </button>
            <button
              className="btn-quiet"
              type="button"
              disabled={busy}
              onClick={() => setRemoveTarget(null)}
            >
              Cancel
            </button>
          </div>
        </ConfirmPanel>
      )}
    </div>
  );
}
