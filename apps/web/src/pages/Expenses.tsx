import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  api,
  errorMessage,
  type Asset,
  type BusinessTransaction,
  type CreditCard,
  type Expense,
  type ExpenseCategory,
  type ExpenseCreateInput,
  type ExpensePaymentMethod,
  type Income,
  type InvestmentTransaction,
  type Loan,
  type LoanPayment,
  type Policy,
  type PremiumPayment,
} from '../api';
import { DonutChart, type DonutSegment } from '../components/charts';
import { ConfirmPanel } from '../components/ConfirmPanel';
import { ExpenseCategoryPicker } from '../components/ExpenseCategoryPicker';
import { FormSheet } from '../components/FormSheet';
import {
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
  EXPENSE_BUCKET_OPTIONS,
  EXPENSE_PAYMENT_OPTIONS,
  PAYMENT_METHOD_LABELS,
  buildCombinedExpenseRows,
  buildMoneyFlowSegments,
  currentMonthKey,
  expenseCategoryColor,
  filterEntriesForScope,
  formatMonthLabel,
  formatPctOfIncome,
  isBusinessAsset,
  isExpenseBucket,
  isExpensePaymentMethod,
  shiftMonthKey,
  sumEntryAmounts,
  todayIsoDate,
  type LoanPaymentRowInput,
} from '../expenses';
import { formatInr, formatInrSummary, formatShortDate, paiseToRupeesInput, rupeesToPaise } from '../format';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';

type ScopeMode = 'month' | 'all';
type ExpenseSection = 'expenses' | 'reports';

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

type QuickEditTarget =
  | { kind: 'loan'; entry: LoanPayment }
  | { kind: 'investment'; entry: InvestmentTransaction }
  | { kind: 'business'; entry: BusinessTransaction };

type QuickRemoveTarget = {
  kind: 'loan' | 'investment' | 'business';
  id: number;
  label: string;
  amount_paise: number;
  on: string;
};

const INVESTMENT_KIND_LABELS: Record<string, string> = {
  investment: 'Investment',
  redemption: 'Redemption',
  value_update: 'Value update',
};

const BUSINESS_KIND_LABELS: Record<string, string> = {
  investment: 'Investment',
  profit: 'Profit',
  capital_withdrawal: 'Withdrawal',
};

const SCOPE_OPTIONS: { value: ScopeMode; label: string }[] = [
  { value: 'month', label: 'This month' },
  { value: 'all', label: 'All time' },
];

const SECTION_OPTIONS: { value: ExpenseSection; label: string }[] = [
  { value: 'expenses', label: 'Expenses' },
  { value: 'reports', label: 'Reports' },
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
  const [section, setSection] = useState<ExpenseSection>('expenses');

  // Filters
  const [search, setSearch] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [filterCategoryId, setFilterCategoryId] = useState<string>('');
  const [filterBucket, setFilterBucket] = useState<string>('');
  const [filterPayment, setFilterPayment] = useState<string>('');

  // Expense list + cursor pagination
  const [expenses, setExpenses] = useState<Expense[]>([]);
  const [loanPaymentRows, setLoanPaymentRows] = useState<LoanPaymentRowInput[]>([]);
  const [loadingLoanPayments, setLoadingLoanPayments] = useState(true);
  const [loanPaymentsError, setLoanPaymentsError] = useState<string | null>(null);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [listError, setListError] = useState<string | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);
  const listRequestIdRef = useRef(0);
  const loanPaymentsRequestIdRef = useRef(0);

  // Modals & status
  const [draft, setDraft] = useState<ExpenseDraft | null>(null);
  const [removeTarget, setRemoveTarget] = useState<Expense | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [activeDonutId, setActiveDonutId] = useState<string | null>(null);
  const [createdCategories, setCreatedCategories] = useState<ExpenseCategory[]>([]);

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
  const [quickEdit, setQuickEdit] = useState<QuickEditTarget | null>(null);
  const [quickRemoveTarget, setQuickRemoveTarget] = useState<QuickRemoveTarget | null>(null);
  const [quickEntriesLoading, setQuickEntriesLoading] = useState(false);
  const [quickEntriesError, setQuickEntriesError] = useState<string | null>(null);
  const [quickLoanPayments, setQuickLoanPayments] = useState<LoanPayment[]>([]);
  const [quickInvestmentTxns, setQuickInvestmentTxns] = useState<InvestmentTransaction[]>([]);
  const [quickBusinessTxns, setQuickBusinessTxns] = useState<BusinessTransaction[]>([]);
  const [quickPremiums, setQuickPremiums] = useState<PremiumPayment[]>([]);
  const [quickLedgerTick, setQuickLedgerTick] = useState(0);
  const quickRequestIdRef = useRef(0);

  const addBtnRef = useRef<HTMLButtonElement>(null);
  const activeMonth = scopeMode === 'month' ? month : null;
  const effectiveOwner = scope.owner || null;

  const {
    data: summary,
    loading: loadingSummary,
    error: summaryError,
    reload: reloadSummary,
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

  const categories: ExpenseCategory[] = useMemo(() => {
    const base = categoriesData ?? [];
    if (createdCategories.length === 0) return base;
    const seen = new Set(base.map((cat) => cat.id));
    const extras = createdCategories.filter((cat) => !seen.has(cat.id));
    return extras.length > 0 ? [...base, ...extras] : base;
  }, [categoriesData, createdCategories]);
  const cards: CreditCard[] = cardsData ?? [];
  const loans: Loan[] = loansData ?? [];
  const assets: Asset[] = assetsData ?? [];
  const policies: Policy[] = policiesData ?? [];
  const incomeRows: Income[] = incomeData ?? [];

  const categoryMap = useMemo(
    () => new Map(categories.map((cat) => [cat.id, cat])),
    [categories],
  );
  const categoryBucketMap = useMemo(
    () => new Map(categories.map((cat) => [cat.id, cat.bucket])),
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

  const selectedQuickAsset = useMemo(
    () => assets.find((asset) => String(asset.id) === quickAssetId) ?? null,
    [assets, quickAssetId],
  );
  const quickAssetIsBusiness = isBusinessAsset(selectedQuickAsset);

  const visibleLoanPayments = useMemo(
    () => filterEntriesForScope(quickLoanPayments, activeMonth),
    [quickLoanPayments, activeMonth],
  );
  const visibleInvestmentTxns = useMemo(
    () => filterEntriesForScope(quickInvestmentTxns, activeMonth),
    [quickInvestmentTxns, activeMonth],
  );
  const visibleBusinessTxns = useMemo(
    () => filterEntriesForScope(quickBusinessTxns, activeMonth),
    [quickBusinessTxns, activeMonth],
  );
  const visiblePremiums = useMemo(
    () => filterEntriesForScope(quickPremiums, activeMonth),
    [quickPremiums, activeMonth],
  );

  useEffect(() => {
    const requestId = ++quickRequestIdRef.current;
    if (quickModal !== 'loan' && quickModal !== 'investment' && quickModal !== 'insurance') {
      setQuickEntriesLoading(false);
      setQuickEntriesError(null);
      return;
    }

    const loadEntries = async () => {
      setQuickEntriesLoading(true);
      setQuickEntriesError(null);
      try {
        if (quickModal === 'loan') {
          if (!quickLoanId) {
            setQuickLoanPayments([]);
            return;
          }
          const rows = await api.listLoanPayments(Number(quickLoanId));
          if (requestId === quickRequestIdRef.current) setQuickLoanPayments(rows);
        } else if (quickModal === 'investment') {
          if (!quickAssetId) {
            setQuickInvestmentTxns([]);
            setQuickBusinessTxns([]);
            return;
          }
          if (quickAssetIsBusiness) {
            const summary = await api.getBusinessSummary(Number(quickAssetId));
            if (requestId === quickRequestIdRef.current) {
              setQuickBusinessTxns(summary.transactions);
              setQuickInvestmentTxns([]);
            }
          } else {
            const summary = await api.getInvestmentSummary(Number(quickAssetId));
            if (requestId === quickRequestIdRef.current) {
              setQuickInvestmentTxns(summary.transactions);
              setQuickBusinessTxns([]);
            }
          }
        } else if (quickModal === 'insurance') {
          if (!quickPolicyId) {
            setQuickPremiums([]);
            return;
          }
          const rows = await api.listPremiums(Number(quickPolicyId));
          if (requestId === quickRequestIdRef.current) setQuickPremiums(rows);
        }
      } catch (err) {
        if (requestId === quickRequestIdRef.current) {
          setQuickLoanPayments([]);
          setQuickInvestmentTxns([]);
          setQuickBusinessTxns([]);
          setQuickPremiums([]);
          setQuickEntriesError(errorMessage(err));
        }
      } finally {
        if (requestId === quickRequestIdRef.current) {
          setQuickEntriesLoading(false);
        }
      }
    };

    void loadEntries();
  }, [quickModal, quickLoanId, quickAssetId, quickAssetIsBusiness, quickPolicyId, quickLedgerTick]);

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

  // Load recorded loan payments across all loans in the active owner scope.
  useEffect(() => {
    const requestId = ++loanPaymentsRequestIdRef.current;
    let cancelled = false;

    const loadLoanPayments = async () => {
      setLoadingLoanPayments(true);
      setLoanPaymentsError(null);
      try {
        const allLoans = await api.listLoans('all', effectiveOwner);
        if (cancelled || requestId !== loanPaymentsRequestIdRef.current) return;
        if (allLoans.length === 0) {
          setLoanPaymentRows([]);
          return;
        }
        const results = await Promise.allSettled(
          allLoans.map(async (loan) => {
            const payments = await api.listLoanPayments(loan.id);
            return payments.map(
              (payment): LoanPaymentRowInput => ({
                id: payment.id,
                loanId: loan.id,
                loanName: loan.name,
                on: payment.on,
                amount_paise: payment.amount_paise,
                is_prepayment: payment.is_prepayment,
                mode: payment.mode,
                note: payment.note,
              }),
            );
          }),
        );
        if (cancelled || requestId !== loanPaymentsRequestIdRef.current) return;
        const rows: LoanPaymentRowInput[] = [];
        let failedCount = 0;
        let firstError: string | null = null;
        for (const result of results) {
          if (result.status === 'fulfilled') {
            rows.push(...result.value);
          } else {
            failedCount += 1;
            if (!firstError) firstError = errorMessage(result.reason);
          }
        }
        setLoanPaymentRows(rows);
        if (failedCount > 0) {
          setLoanPaymentsError(
            failedCount === 1
              ? `Could not load payments for 1 loan (${firstError}).`
              : `Could not load payments for ${failedCount} loans (${firstError}).`,
          );
        }
      } catch (err) {
        if (!cancelled && requestId === loanPaymentsRequestIdRef.current) {
          setLoanPaymentRows([]);
          setLoanPaymentsError(`Could not load loan payments (${errorMessage(err)}).`);
        }
      } finally {
        if (!cancelled && requestId === loanPaymentsRequestIdRef.current) {
          setLoadingLoanPayments(false);
        }
      }
    };

    void loadLoanPayments();
    return () => {
      cancelled = true;
    };
  }, [effectiveOwner, refreshTick]);

  // Open Add expense sheet when routed with ?new=1
  useEffect(() => {
    if (searchParams.get('new') !== '1') return;
    setSection('expenses');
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
    setQuickEdit(null);
    setQuickRemoveTarget(null);
    setQuickEntriesError(null);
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
    setQuickEdit(null);
    setQuickRemoveTarget(null);
    setQuickEntriesError(null);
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

  function resetQuickFormFields() {
    setQuickEdit(null);
    setQuickDate(todayIsoDate());
    setQuickAmount('');
    setQuickNote('');
    setActionError(null);
  }

  function startEditQuickEntry(target: QuickEditTarget) {
    setQuickRemoveTarget(null);
    setActionError(null);
    setQuickEdit(target);
    setQuickDate(target.entry.on);
    setQuickAmount(paiseToRupeesInput(target.entry.amount_paise));
    setQuickNote(target.entry.note ?? '');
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

  function handleCategoryCreated(created: ExpenseCategory) {
    setCreatedCategories((prev) =>
      prev.some((cat) => cat.id === created.id) ? prev : [...prev, created],
    );
    refreshAll();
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
      if (quickEdit) {
        if (quickEdit.kind === 'loan') {
          await api.updateLoanPayment(Number(quickLoanId), quickEdit.entry.id, {
            amount_paise: amountPaise,
            on: quickDate || undefined,
            note: quickNote.trim() || null,
          });
          setNotice('Loan payment updated.');
        } else if (quickEdit.kind === 'investment') {
          await api.updateInvestmentTransaction(Number(quickAssetId), quickEdit.entry.id, {
            kind: quickEdit.entry.kind,
            amount_paise: amountPaise,
            on: quickDate || null,
            note: quickNote.trim() || null,
          });
          setNotice('Investment transaction updated.');
        } else if (quickEdit.kind === 'business') {
          await api.updateBusinessTransaction(Number(quickAssetId), quickEdit.entry.id, {
            kind: quickEdit.entry.kind,
            amount_paise: amountPaise,
            on: quickDate || null,
            owner: quickEdit.entry.owner,
            reinvested_paise: quickEdit.entry.reinvested_paise,
            note: quickNote.trim() || null,
          });
          setNotice('Business transaction updated.');
        }
        resetQuickFormFields();
      } else if (quickModal === 'loan') {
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
        setQuickAmount('');
        setQuickNote('');
      } else if (quickModal === 'investment') {
        if (!quickAssetId) {
          setActionError('Select an asset.');
          return;
        }
        if (quickAssetIsBusiness) {
          await api.addBusinessTransaction(Number(quickAssetId), {
            kind: 'investment',
            amount_paise: amountPaise,
            owner: scope.defaultOwnerName || null,
            on: quickDate || undefined,
            note: quickNote.trim() || undefined,
          });
          setNotice('Business investment recorded.');
        } else {
          await api.addInvestmentTransaction(Number(quickAssetId), {
            kind: 'investment',
            amount_paise: amountPaise,
            on: quickDate || undefined,
            note: quickNote.trim() || undefined,
          });
          setNotice('Investment recorded.');
        }
        setQuickAmount('');
        setQuickNote('');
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
        setQuickAmount('');
        setQuickNote('');
      }
      setQuickLedgerTick((t) => t + 1);
      refreshAll();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function confirmRemoveQuickEntry() {
    if (!quickRemoveTarget) return;
    setBusy(true);
    setActionError(null);
    try {
      if (quickRemoveTarget.kind === 'loan') {
        await api.removeLoanPayment(Number(quickLoanId), quickRemoveTarget.id);
        setNotice('Loan payment removed.');
      } else if (quickRemoveTarget.kind === 'investment') {
        await api.removeInvestmentTransaction(Number(quickAssetId), quickRemoveTarget.id);
        setNotice('Investment transaction removed.');
      } else if (quickRemoveTarget.kind === 'business') {
        await api.removeBusinessTransaction(Number(quickAssetId), quickRemoveTarget.id);
        setNotice('Business transaction removed.');
      }
      if (quickEdit && quickEdit.kind === quickRemoveTarget.kind && quickEdit.entry.id === quickRemoveTarget.id) {
        resetQuickFormFields();
      }
      setQuickRemoveTarget(null);
      setQuickLedgerTick((t) => t + 1);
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

  const todayIso = todayIsoDate();
  const combinedRows = useMemo(
    () =>
      buildCombinedExpenseRows(expenses, loanPaymentRows, {
        month: activeMonth,
        todayIso,
        search: debouncedSearch,
        categoryId: filterCategoryId,
        bucket: filterBucket,
        paymentMethod: filterPayment,
        categoryBuckets: categoryBucketMap,
      }),
    [
      expenses,
      loanPaymentRows,
      activeMonth,
      todayIso,
      debouncedSearch,
      filterCategoryId,
      filterBucket,
      filterPayment,
      categoryBucketMap,
    ],
  );

  const scopedLoanPaymentCount = useMemo(
    () =>
      loanPaymentRows.filter(
        (payment) => payment.on <= todayIso && (!activeMonth || payment.on.startsWith(`${activeMonth}-`)),
      ).length,
    [loanPaymentRows, activeMonth, todayIso],
  );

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
        sub={`${scope.label} · ${periodLabel} · ${
          loadingSummary
            ? 'Loading…'
            : summaryError
            ? 'Summary unavailable'
            : `${summary?.total_expense_count ?? 0} expenses on record${
                scopedLoanPaymentCount > 0
                  ? ` · ${scopedLoanPaymentCount} loan ${scopedLoanPaymentCount === 1 ? 'payment' : 'payments'}`
                  : ''
              }`
        }`}
        actions={
          <div className="exp-head-controls">
            <Tabs
              label="Period scope"
              value={scopeMode}
              options={SCOPE_OPTIONS}
              onChange={setScopeMode}
              variant="pills"
            />
            {scopeMode === 'month' && (
              <div className="exp-month-stepper" role="group" aria-label="Select month">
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
      <Tabs
        label="Expense sections"
        value={section}
        options={SECTION_OPTIONS}
        onChange={setSection}
        className="exp-section-tabs"
      />

      {section === 'reports' && (
        <div id="expense-reports">
          {loadingSummary ? (
            <Loading label="Loading reports…" />
          ) : summaryError ? (
            <>
              <ErrorBlock message={summaryError} />
              <button type="button" className="btn-quiet" onClick={reloadSummary}>Retry reports</button>
            </>
          ) : null}
          {(loadingSummary || summaryError) && (
            <div className="exp-report-actions" aria-label="Ledger actions">
              <button type="button" className="btn-quiet" onClick={() => openQuickModal('income')}>Manage income</button>
              <button type="button" className="btn-quiet" onClick={() => openQuickModal('loan')}>Add loan payment</button>
              <button type="button" className="btn-quiet" onClick={() => openQuickModal('investment')}>Add investment</button>
              <button type="button" className="btn-quiet" onClick={() => openQuickModal('insurance')}>Record premium</button>
              <Link to="/settings#expense-categories" className="btn-link">Manage categories</Link>
            </div>
          )}
          {!loadingSummary && !summaryError && summary && (
            <>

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

      {/* Money Flow bar + quick ledger actions */}
      <section className="panel exp-flow-panel">
        <div className="exp-flow-head">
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
                <> · Excluded from Spent: {formatInr(totalExcluded)}</>
              ) : null}
            </p>
          </div>
          <Link to="/settings#expense-categories" className="btn-link exp-manage-cats-link">
            Manage categories
          </Link>
        </div>
        <p className="muted exp-report-sources">
          Income comes from income records. Spent includes Needs and Wants expenses (including
          uncategorized expenses). Loan repayments come from recorded payments up to today;
          investments and insurance come from their respective ledgers. Loan, investment and
          excluded expense categories are excluded from Spent. Recorded credit-card purchases count
          as expenses; paying a card bill does not automatically create an expense. If entered
          manually, categorize the bill payment as excluded to avoid counting it twice.
        </p>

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
                  setSection('expenses');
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
                        setSection('expenses');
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
                    <div className="exp-bar-row-head">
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
            </>
          )}
        </div>
      )}

      {/* Recent expenses table */}
      {section === 'expenses' && <section className="panel" id="expense-entries">
        <div className="exp-table-head">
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

        {loanPaymentsError && !listError && <ErrorBlock message={loanPaymentsError} />}

        {loadingList || (loadingLoanPayments && combinedRows.length === 0) ? (
          <Loading label="Loading expenses…" />
        ) : listError ? (
          <ErrorBlock message={listError} />
        ) : combinedRows.length === 0 ? (
          <EmptyState
            title="No expenses match"
            action={{ label: 'Add expense', onClick: openCreateExpense }}
          >
            <p>Add an expense or adjust your filters.</p>
          </EmptyState>
        ) : (
          <>
            <div className="table-scroll" role="region" aria-label="Recent expenses" tabIndex={0}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Label</th>
                    <th>Category</th>
                    <th>Payment</th>
                    <th className="num">Amount</th>
                    <th className="cell-action" aria-label="Actions" />
                  </tr>
                </thead>
                <tbody>
                  {combinedRows.map((row) => {
                    if (row.kind === 'loan_payment') {
                      return (
                        <tr key={`loan-payment-${row.loanId}-${row.id}`}>
                          <td className="exp-nowrap">{formatShortDate(row.on)}</td>
                          <td>
                            <div>
                              <Link to={`/loans/${row.loanId}`}>{row.loanName}</Link>
                            </div>
                            {(row.is_prepayment || row.note) && (
                              <div className="muted exp-note">
                                {row.is_prepayment ? 'Prepayment' : ''}
                                {row.is_prepayment && row.note ? ' · ' : ''}
                                {row.note ?? ''}
                              </div>
                            )}
                          </td>
                          <td>
                            <span className="pill">Loan</span>
                          </td>
                          <td>
                            <span>{row.mode || 'Loan payment'}</span>
                          </td>
                          <td className="num exp-nowrap">
                            <strong>{formatInr(row.amount_paise)}</strong>
                          </td>
                          <td className="cell-action exp-nowrap">
                            <div className="exp-row-actions">
                              <Link to={`/loans/${row.loanId}`} className="btn-link">
                                View loan
                              </Link>
                            </div>
                          </td>
                        </tr>
                      );
                    }
                    const expense = row.expense;
                    const cat =
                      expense.category_id != null ? categoryMap.get(expense.category_id) : null;
                    const card =
                      expense.credit_card_id != null ? cardMap.get(expense.credit_card_id) : null;
                    const methodLabel =
                      PAYMENT_METHOD_LABELS[expense.payment_method] ?? expense.payment_method;
                    return (
                      <tr key={`expense-${expense.id}`}>
                        <td className="exp-nowrap">{formatShortDate(expense.on)}</td>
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
                        <td className="num exp-nowrap">
                          <strong>{formatInr(expense.amount_paise)}</strong>
                        </td>
                        <td className="cell-action exp-nowrap">
                          <div className="exp-row-actions">
                            <button
                              type="button"
                              className="btn-quiet exp-icon-btn"
                              aria-label={`Edit ${expense.label}`}
                              onClick={() => openEditExpense(expense)}
                            >
                              <IconEdit />
                            </button>
                            <button
                              type="button"
                              className="btn-quiet exp-icon-btn is-danger"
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
              <div className="exp-load-more">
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
      </section>}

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
              <ExpenseCategoryPicker
                id="exp-category"
                categories={categories}
                value={draft.category_id}
                onChange={(categoryId) => setDraft({ ...draft, category_id: categoryId })}
                onCategoryCreated={handleCategoryCreated}
                disabled={busy}
              />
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
        {notice && !actionError && <Notice>{notice}</Notice>}
        <p className="muted">
          Updates write straight to the household income records for {formatMonthLabel(month)}.
        </p>
        {monthIncomeRows.length > 0 && (
          <div className="exp-income-list">
            {monthIncomeRows.map((row) => (
              <div className="exp-income-row" key={`${row.month}-${row.owner ?? 'shared'}`}>
                <span>{row.owner || 'Unassigned'}</span>
                <div className="exp-income-row-end">
                  <strong>{formatInr(row.take_home_paise)}</strong>
                  <button
                    type="button"
                    className="btn-quiet exp-icon-btn is-danger"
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
            ? quickEdit
              ? 'Edit loan payment'
              : 'Loan repayments'
            : quickModal === 'investment'
              ? quickEdit
                ? 'Edit transaction'
                : 'Investments'
              : 'Insurance premiums'
        }
        onClose={closeQuickModal}
        onSubmit={saveQuickLedgerEntry}
        busy={busy}
        submitLabel={
          quickEdit
            ? 'Save changes'
            : quickModal === 'loan'
              ? 'Add payment'
              : quickModal === 'investment'
                ? 'Add investment'
                : 'Add premium'
        }
      >
        {actionError && <p className="form-error" role="alert">{actionError}</p>}
        {notice && !actionError && <Notice>{notice}</Notice>}
        <p className="muted">
          Saved directly to the authoritative ledger so Money Flow stays synced with zero
          double-counting.
        </p>
        {quickEdit && (
          <div className="exp-ledger-edit-bar">
            <span>
              Editing entry on {formatShortDate(quickEdit.entry.on)} (
              {formatInr(quickEdit.entry.amount_paise)})
            </span>
            <button
              type="button"
              className="btn-quiet"
              disabled={busy}
              onClick={resetQuickFormFields}
            >
              Cancel edit
            </button>
          </div>
        )}
        {quickModal === 'loan' && (
          <Field label="Loan" htmlFor="ql-loan">
            <select
              id="ql-loan"
              className="input"
              value={quickLoanId}
              disabled={quickEdit !== null}
              onChange={(event) => {
                setQuickLoanId(event.target.value);
                setQuickLoanPayments([]);
                setQuickEntriesError(null);
                setQuickEdit(null);
                setQuickRemoveTarget(null);
              }}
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
              disabled={quickEdit !== null}
              onChange={(event) => {
                setQuickAssetId(event.target.value);
                setQuickInvestmentTxns([]);
                setQuickBusinessTxns([]);
                setQuickEntriesError(null);
                setQuickEdit(null);
                setQuickRemoveTarget(null);
              }}
              required
            >
              <option value="">Choose an asset…</option>
              {assets.map((asset) => (
                <option key={asset.id} value={asset.id}>
                  {asset.name}
                  {asset.category === 'business' ? ' (Business)' : ''}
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
              onChange={(event) => {
                setQuickPolicyId(event.target.value);
                setQuickPremiums([]);
                setQuickEntriesError(null);
                setQuickEdit(null);
                setQuickRemoveTarget(null);
              }}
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

        {/* Inline ledger entries for the selected loan, asset, or policy */}
        {(quickModal === 'loan' ? quickLoanId : quickModal === 'investment' ? quickAssetId : quickPolicyId) && (
          <div className="exp-ledger-section">
            <div className="exp-ledger-head">
              <h3 className="exp-ledger-title">
                {scopeMode === 'month' ? formatMonthLabel(month) : 'Recent entries'}
              </h3>
              {!quickEntriesLoading && !quickEntriesError && (
                <span className="muted exp-ledger-meta">
                  {quickModal === 'loan'
                    ? `${visibleLoanPayments.length} ${visibleLoanPayments.length === 1 ? 'entry' : 'entries'} · ${formatInr(sumEntryAmounts(visibleLoanPayments))}`
                    : quickModal === 'investment'
                      ? quickAssetIsBusiness
                        ? `${visibleBusinessTxns.length} ${visibleBusinessTxns.length === 1 ? 'entry' : 'entries'} · ${formatInr(sumEntryAmounts(visibleBusinessTxns))}`
                        : `${visibleInvestmentTxns.length} ${visibleInvestmentTxns.length === 1 ? 'entry' : 'entries'} · ${formatInr(sumEntryAmounts(visibleInvestmentTxns))}`
                      : `${visiblePremiums.length} ${visiblePremiums.length === 1 ? 'entry' : 'entries'} · ${formatInr(sumEntryAmounts(visiblePremiums))}`}
                </span>
              )}
            </div>

            {quickModal === 'insurance' && (
              <p className="muted exp-ledger-hint">
                Editing and removing recorded premiums are not yet available from the backend API.
              </p>
            )}

            {quickRemoveTarget && (
              <ConfirmPanel
                title="Remove this entry?"
                headingLevel={3}
                busy={busy}
                onCancel={() => {
                  setQuickRemoveTarget(null);
                  setActionError(null);
                }}
              >
                <p>
                  Remove <strong>{quickRemoveTarget.label}</strong> (
                  {formatInr(quickRemoveTarget.amount_paise)}) on{' '}
                  {formatShortDate(quickRemoveTarget.on)}?
                </p>
                <div className="exp-confirm-actions">
                  <button
                    className="btn-danger"
                    type="button"
                    disabled={busy}
                    onClick={() => void confirmRemoveQuickEntry()}
                  >
                    {busy ? 'Removing…' : 'Remove entry'}
                  </button>
                  <button
                    className="btn-quiet"
                    type="button"
                    disabled={busy}
                    onClick={() => {
                      setQuickRemoveTarget(null);
                      setActionError(null);
                    }}
                  >
                    Cancel
                  </button>
                </div>
              </ConfirmPanel>
            )}

            {quickEntriesLoading ? (
              <Loading label="Loading entries…" />
            ) : quickEntriesError ? (
              <ErrorBlock message={quickEntriesError} />
            ) : quickModal === 'loan' ? (
              visibleLoanPayments.length === 0 ? (
                <p className="muted exp-ledger-empty">
                  No payments recorded for {scopeMode === 'month' ? formatMonthLabel(month) : 'this loan'}.
                </p>
              ) : (
                <div className="exp-ledger-list">
                  {visibleLoanPayments.map((payment) => (
                    <div className="exp-ledger-row" key={payment.id}>
                      <div className="exp-ledger-row-main">
                        <div className="exp-ledger-row-top">
                          <span className="exp-nowrap">{formatShortDate(payment.on)}</span>
                          {payment.is_prepayment && <span className="pill">Prepayment</span>}
                        </div>
                        {payment.note && (
                          <div className="muted exp-ledger-row-note">{payment.note}</div>
                        )}
                      </div>
                      <div className="exp-ledger-row-end">
                        <strong className="exp-nowrap">{formatInr(payment.amount_paise)}</strong>
                        <button
                          type="button"
                          className="btn-quiet exp-icon-btn"
                          aria-label={`Edit payment on ${formatShortDate(payment.on)}`}
                          disabled={busy}
                          onClick={() => startEditQuickEntry({ kind: 'loan', entry: payment })}
                        >
                          <IconEdit />
                        </button>
                        <button
                          type="button"
                          className="btn-quiet exp-icon-btn is-danger"
                          aria-label={`Remove payment on ${formatShortDate(payment.on)}`}
                          disabled={busy}
                          onClick={() => {
                            setActionError(null);
                            setQuickRemoveTarget({
                              kind: 'loan',
                              id: payment.id,
                              label: payment.is_prepayment ? 'prepayment' : 'loan payment',
                              amount_paise: payment.amount_paise,
                              on: payment.on,
                            });
                          }}
                        >
                          <IconTrash />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )
            ) : quickModal === 'investment' && quickAssetIsBusiness ? (
              visibleBusinessTxns.length === 0 ? (
                <p className="muted exp-ledger-empty">
                  No transactions recorded for {scopeMode === 'month' ? formatMonthLabel(month) : 'this business'}.
                </p>
              ) : (
                <div className="exp-ledger-list">
                  {visibleBusinessTxns.map((txn) => (
                    <div className="exp-ledger-row" key={txn.id}>
                      <div className="exp-ledger-row-main">
                        <div className="exp-ledger-row-top">
                          <span className="exp-nowrap">{formatShortDate(txn.on)}</span>
                          <span className="pill">{BUSINESS_KIND_LABELS[txn.kind] ?? txn.kind}</span>
                          {txn.owner && <span className="muted">{txn.owner}</span>}
                        </div>
                        {txn.note && <div className="muted exp-ledger-row-note">{txn.note}</div>}
                      </div>
                      <div className="exp-ledger-row-end">
                        <strong className="exp-nowrap">{formatInr(txn.amount_paise)}</strong>
                        <button
                          type="button"
                          className="btn-quiet exp-icon-btn"
                          aria-label={`Edit transaction on ${formatShortDate(txn.on)}`}
                          disabled={busy}
                          onClick={() => startEditQuickEntry({ kind: 'business', entry: txn })}
                        >
                          <IconEdit />
                        </button>
                        <button
                          type="button"
                          className="btn-quiet exp-icon-btn is-danger"
                          aria-label={`Remove transaction on ${formatShortDate(txn.on)}`}
                          disabled={busy}
                          onClick={() => {
                            setActionError(null);
                            setQuickRemoveTarget({
                              kind: 'business',
                              id: txn.id,
                              label: (BUSINESS_KIND_LABELS[txn.kind] ?? txn.kind).toLowerCase(),
                              amount_paise: txn.amount_paise,
                              on: txn.on,
                            });
                          }}
                        >
                          <IconTrash />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )
            ) : quickModal === 'investment' ? (
              visibleInvestmentTxns.length === 0 ? (
                <p className="muted exp-ledger-empty">
                  No transactions recorded for {scopeMode === 'month' ? formatMonthLabel(month) : 'this asset'}.
                </p>
              ) : (
                <div className="exp-ledger-list">
                  {visibleInvestmentTxns.map((txn) => (
                    <div className="exp-ledger-row" key={txn.id}>
                      <div className="exp-ledger-row-main">
                        <div className="exp-ledger-row-top">
                          <span className="exp-nowrap">{formatShortDate(txn.on)}</span>
                          <span className="pill">{INVESTMENT_KIND_LABELS[txn.kind] ?? txn.kind}</span>
                        </div>
                        {txn.note && <div className="muted exp-ledger-row-note">{txn.note}</div>}
                      </div>
                      <div className="exp-ledger-row-end">
                        <strong className="exp-nowrap">{formatInr(txn.amount_paise)}</strong>
                        {txn.units == null && txn.nav_paise == null && (
                          <button
                            type="button"
                            className="btn-quiet exp-icon-btn"
                            aria-label={`Edit transaction on ${formatShortDate(txn.on)}`}
                            disabled={busy}
                            onClick={() => startEditQuickEntry({ kind: 'investment', entry: txn })}
                          >
                            <IconEdit />
                          </button>
                        )}
                        <button
                          type="button"
                          className="btn-quiet exp-icon-btn is-danger"
                          aria-label={`Remove transaction on ${formatShortDate(txn.on)}`}
                          disabled={busy}
                          onClick={() => {
                            setActionError(null);
                            setQuickRemoveTarget({
                              kind: 'investment',
                              id: txn.id,
                              label: (INVESTMENT_KIND_LABELS[txn.kind] ?? txn.kind).toLowerCase(),
                              amount_paise: txn.amount_paise,
                              on: txn.on,
                            });
                          }}
                        >
                          <IconTrash />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )
            ) : visiblePremiums.length === 0 ? (
              <p className="muted exp-ledger-empty">
                No premiums recorded for {scopeMode === 'month' ? formatMonthLabel(month) : 'this policy'}.
              </p>
            ) : (
              <div className="exp-ledger-list">
                {visiblePremiums.map((premium) => (
                  <div className="exp-ledger-row" key={premium.id}>
                    <div className="exp-ledger-row-main">
                      <div className="exp-ledger-row-top">
                        <span className="exp-nowrap">{formatShortDate(premium.on)}</span>
                        {premium.period_covered && (
                          <span className="pill">{premium.period_covered}</span>
                        )}
                      </div>
                      {premium.note && (
                        <div className="muted exp-ledger-row-note">{premium.note}</div>
                      )}
                    </div>
                    <div className="exp-ledger-row-end">
                      <strong className="exp-nowrap">{formatInr(premium.amount_paise)}</strong>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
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
          <div className="exp-confirm-actions">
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
