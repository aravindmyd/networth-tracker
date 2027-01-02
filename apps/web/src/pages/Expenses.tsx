import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent as ReactKeyboardEvent,
} from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  api,
  errorMessage,
  type Asset,
  type BusinessTransaction,
  type CreditCard,
  type ExpenseCalendarEntry,
  type ExpenseCalendarTotals,
  type ExpenseCategory,
  type ExpenseCreateInput,
  type ExpensePaymentMethod,
  type Income,
  type IncomeCategory,
  type IncomeEntry,
  type InvestmentTransaction,
  type Loan,
  type LoanPayment,
  type Policy,
  type PremiumPayment,
} from '../api';
import { DonutChart, type DonutSegment } from '../components/charts';
import { ConfirmPanel } from '../components/ConfirmPanel';
import { ExpenseCategoryPicker } from '../components/ExpenseCategoryPicker';
import { FormErrorSummary, FormSheet } from '../components/FormSheet';
import { IncomeEntriesList } from '../components/IncomeEntriesPanel';
import { RecurringExpensesPanel } from '../components/RecurringExpensesPanel';
import {
  IconChevronDown,
  IconChevronLeft,
  IconChevronRight,
  IconCoins,
  IconEdit,
  IconFilter,
  IconLoans,
  IconPlus,
  IconTrash,
  IconWallet,
} from '../components/icons';
import './ExpensesReports.css';
import {
  buildCashflowTrend,
  recentMonthKeys,
} from '../analytics';
import {
  EmptyState,
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Notice,
  PageHead,
  Sheet,
  StatCard,
  Tabs,
} from '../components/ui';
import {
  expenseCreditCardOptions,
  loadDefaultCreditCardId,
  resolveDefaultCreditCardId,
  saveDefaultCreditCardId,
} from '../creditCards';
import {
  EXPENSE_BUCKET_OPTIONS,
  EXPENSE_PAYMENT_OPTIONS,
  PAYMENT_METHOD_LABELS,
  buildCalendarTotalsMap,
  buildExpenseCalendarRange,
  expenseCategoryColor,
  filterEntriesForScope,
  formatCalendarDayTotal,
  formatExpenseCalendarDate,
  formatExpenseCalendarPeriodLabel,
  formatExpenseCalendarPeriodShortLabel,
  formatExpenseCalendarShortDate,
  formatMonthLabel,
  formatMonthShortLabel,
  isBusinessAsset,
  isExpenseBucket,
  isExpensePaymentMethod,
  isValidIsoDate,
  loadDefaultPaymentMethod,
  reportExpenseDefaultDate,
  saveDefaultPaymentMethod,
  shiftExpenseCalendarAnchor,
  suggestExpenseCategoryId,
  sumEntryAmounts,
  type ExpenseCalendarView,
} from '../expenses';
import {
  buildCategoryBudgetSummary,
  formatBudgetPercent,
  isBudgetTrackedBucket,
} from '../expenseBudgets';
import {
  formatInr,
  formatInrSummary,
  formatShortDate,
  paiseToRupeesInput,
  rupeesToPaise,
  todayKolkata,
} from '../format';
import {
  INCOME_CATEGORY_OPTIONS,
  summarizeIncomeCategories,
  unitemizedIncomeRows,
} from '../income';
import {
  focusInvalidField,
  invalidFieldProps,
  type FieldErrors,
} from '../formErrors';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';

type ScopeMode = 'month' | 'all';
type ExpenseSection = 'expenses' | 'reports' | 'recurring';
type CategoryBreakdownView = 'donut' | 'bars';
type ExpenseFieldKey = 'on' | 'label' | 'amount';

const EXPENSE_FIELD_IDS: Record<ExpenseFieldKey, string> = {
  on: 'exp-date',
  label: 'exp-label',
  amount: 'exp-amount',
};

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

type ExpenseDraftSource = {
  id: number;
  on: string;
  label: string;
  amount_paise: number;
  category_id: number | null;
  owner: string | null;
  payment_method: string | null;
  credit_card_id: number | null;
  note: string | null;
};

type CalendarEntriesState = {
  queryKey: string;
  entries: ExpenseCalendarEntry[];
  nextCursor: string | null;
  error: string | null;
  loaded: boolean;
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

const SECTION_OPTIONS: { value: ExpenseSection; label: string }[] = [
  { value: 'expenses', label: 'Expenses' },
  { value: 'reports', label: 'Reports' },
  { value: 'recurring', label: 'Recurring' },
];

const CALENDAR_VIEW_OPTIONS: { value: ExpenseCalendarView; label: string }[] = [
  { value: 'month', label: 'Month' },
  { value: 'week', label: 'Week' },
];

const BREAKDOWN_VIEW_OPTIONS: { value: CategoryBreakdownView; label: string }[] = [
  { value: 'donut', label: 'Donut' },
  { value: 'bars', label: 'Bars' },
];

const WEEKDAY_LABELS = [
  { short: 'Mon', long: 'Monday' },
  { short: 'Tue', long: 'Tuesday' },
  { short: 'Wed', long: 'Wednesday' },
  { short: 'Thu', long: 'Thursday' },
  { short: 'Fri', long: 'Friday' },
  { short: 'Sat', long: 'Saturday' },
  { short: 'Sun', long: 'Sunday' },
] as const;

const emptyExpenseDraft = (
  defaultOwner: string,
  date: string = todayKolkata(),
  paymentMethod: ExpensePaymentMethod = 'upi',
  creditCardId = '',
): ExpenseDraft => ({
  on: date,
  label: '',
  amount: '',
  category_id: '',
  owner: defaultOwner,
  payment_method: paymentMethod,
  credit_card_id: paymentMethod === 'credit_card' ? creditCardId : '',
  note: '',
});

function draftFromExpense(expense: ExpenseDraftSource): ExpenseDraft {
  return {
    id: expense.id,
    on: expense.on,
    label: expense.label,
    amount: paiseToRupeesInput(expense.amount_paise),
    category_id: expense.category_id != null ? String(expense.category_id) : '',
    owner: expense.owner ?? '',
    payment_method: isExpensePaymentMethod(expense.payment_method)
      ? expense.payment_method
      : 'upi',
    credit_card_id: expense.credit_card_id != null ? String(expense.credit_card_id) : '',
    note: expense.note ?? '',
  };
}

export default function ExpensesPage() {
  const scope = useOwnerFilter();
  const [searchParams, setSearchParams] = useSearchParams();
  const [scopeMode, setScopeMode] = useState<ScopeMode>('month');
  const [selectedDate, setSelectedDate] = useState<string>(() => todayKolkata());
  const month = selectedDate.slice(0, 7);
  const [calendarView, setCalendarView] = useState<ExpenseCalendarView>('month');
  const [section, setSection] = useState<ExpenseSection>('expenses');

  // Filters
  const [search, setSearch] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [filterCategoryId, setFilterCategoryId] = useState<string>('');
  const [filterBucket, setFilterBucket] = useState<string>('');
  const [filterPayment, setFilterPayment] = useState<string>('');
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [dayTrayExpanded, setDayTrayExpanded] = useState(false);
  const [loadingMoreError, setLoadingMoreError] = useState<string | null>(null);
  const [selectionAnnouncement, setSelectionAnnouncement] = useState('');

  // Calendar entries + cursor pagination
  const [calendarEntriesState, setCalendarEntriesState] = useState<CalendarEntriesState>({
    queryKey: '',
    entries: [],
    nextCursor: null,
    error: null,
    loaded: false,
  });
  const [loadingMoreCalendarEntries, setLoadingMoreCalendarEntries] = useState(false);
  const [refreshTick, setRefreshTick] = useState(0);
  const calendarEntriesRequestIdRef = useRef(0);

  // Modals & status
  const [draft, setDraft] = useState<ExpenseDraft | null>(null);
  const [draftErrors, setDraftErrors] = useState<FieldErrors<ExpenseFieldKey>>({});
  const [categoryAutoSelected, setCategoryAutoSelected] = useState(false);
  const categoryTouchedRef = useRef(false);
  const [removeTarget, setRemoveTarget] = useState<ExpenseDraftSource | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [activeDonutId, setActiveDonutId] = useState<string | null>(null);
  const [breakdownView, setBreakdownView] = useState<CategoryBreakdownView>('donut');
  const [createdCategories, setCreatedCategories] = useState<ExpenseCategory[]>([]);
  const [defaultCreditCardId, setDefaultCreditCardId] = useState<number | null>(() =>
    loadDefaultCreditCardId(),
  );
  const [defaultCardNotice, setDefaultCardNotice] = useState<string | null>(null);
  const [defaultPaymentMethod, setDefaultPaymentMethod] =
    useState<ExpensePaymentMethod | null>(() => loadDefaultPaymentMethod());
  const [defaultPaymentMethodNotice, setDefaultPaymentMethodNotice] = useState<string | null>(
    null,
  );
  const pendingDefaultCardRef = useRef(false);

  // Quick ledger modal for Income / Loan / Investment / Insurance
  const [quickModal, setQuickModal] = useState<QuickLedgerModal>(null);
  const [incomeEditId, setIncomeEditId] = useState<number | null>(null);
  const [incomeDraftLabel, setIncomeDraftLabel] = useState('');
  const [incomeDraftCategory, setIncomeDraftCategory] = useState<IncomeCategory>('salary');
  const [incomeDraftAmount, setIncomeDraftAmount] = useState('');
  const [incomeDraftOwner, setIncomeDraftOwner] = useState('');
  const [incomeDraftReceivedOn, setIncomeDraftReceivedOn] = useState('');
  const [incomeDraftNote, setIncomeDraftNote] = useState('');
  const [quickAssetId, setQuickAssetId] = useState('');
  const [quickLoanId, setQuickLoanId] = useState('');
  const [quickPolicyId, setQuickPolicyId] = useState('');
  const [quickDate, setQuickDate] = useState(() => todayKolkata());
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
  const incomeTriggerRef = useRef<HTMLButtonElement | null>(null);

  const addBtnRef = useRef<HTMLButtonElement>(null);
  const expFabRef = useRef<HTMLButtonElement>(null);
  const dayBodyRef = useRef<HTMLDivElement>(null);
  const dayPanelRef = useRef<HTMLElement>(null);
  const addTriggerRef = useRef<HTMLElement | null>(null);
  const removeTriggerRef = useRef<HTMLButtonElement | null>(null);
  const previousSectionRef = useRef<ExpenseSection>('expenses');
  const calendarTableRef = useRef<HTMLTableElement>(null);
  const pendingCalendarFocusDateRef = useRef<string | null>(null);
  const activeMonth = scopeMode === 'month' ? month : null;
  const effectiveOwner = scope.owner || null;

  const {
    data: summary,
    loading: loadingSummary,
    error: summaryError,
    reload: reloadSummary,
  } = useApi(
    () =>
      api.moneyFlowSummary({
        month: activeMonth,
        owner: effectiveOwner,
        viewId: scope.viewId,
      }),
    [activeMonth, effectiveOwner, scope.viewId, refreshTick],
  );

  const {
    data: categoriesData,
    loading: categoriesLoading,
    error: categoriesError,
    reload: reloadCategories,
  } = useApi(
    () => api.listExpenseCategories(),
    [refreshTick],
  );
  const { data: cardsData } = useApi(() => api.listCreditCards(), []);
  const { data: recentExpensesData } = useApi(
    () => api.listExpenses({ limit: 200 }),
    [refreshTick],
  );
  const { data: incomeData } = useApi(() => api.listIncome(), [refreshTick]);
  const { data: incomeEntriesData } = useApi(() => api.listIncomeEntries(), [refreshTick]);
  const trendMonths = useMemo(() => recentMonthKeys(month, 12), [month]);
  const { data: trendSummaryRows } = useApi(
    () =>
      section === 'reports' && trendMonths.length > 0
        ? Promise.all(
            trendMonths.map((m) =>
              api
                .moneyFlowSummary({
                  month: m,
                  owner: effectiveOwner,
                  viewId: scope.viewId,
                })
                .then((row) => ({ month: m, spentPaise: row.spent_paise }))
                .catch(() => null),
            ),
          )
        : Promise.resolve(null),
    [section, trendMonths, effectiveOwner, scope.viewId, refreshTick],
  );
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
  const selectableCategories = useMemo(
    () => categories.filter((cat) => cat.bucket !== 'loan'),
    [categories],
  );
  const recentExpenses = useMemo(
    () => recentExpensesData?.items ?? [],
    [recentExpensesData],
  );
  const cards: CreditCard[] = cardsData ?? [];
  const loans: Loan[] = loansData ?? [];
  const assets: Asset[] = assetsData ?? [];
  const policies: Policy[] = policiesData ?? [];
  const incomeRows: Income[] = incomeData ?? [];
  const incomeEntries: IncomeEntry[] = incomeEntriesData ?? [];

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
  const monthIncomeEntries = useMemo(
    () => incomeEntries.filter((entry) => entry.month === month),
    [incomeEntries, month],
  );
  const monthLegacyIncomeRows = useMemo(
    () => unitemizedIncomeRows(monthIncomeRows, monthIncomeEntries),
    [monthIncomeRows, monthIncomeEntries],
  );
  const monthIncomeSplit = useMemo(
    () => summarizeIncomeCategories(monthIncomeEntries),
    [monthIncomeEntries],
  );
  const monthIncomeTotalPaise = useMemo(
    () =>
      monthIncomeEntries.reduce((sum, entry) => sum + entry.amount_paise, 0) +
      monthLegacyIncomeRows.reduce((sum, row) => sum + row.take_home_paise, 0),
    [monthIncomeEntries, monthLegacyIncomeRows],
  );
  const activeIncomeEntries = useMemo(
    () => (scopeMode === 'month' ? monthIncomeEntries : incomeEntries),
    [scopeMode, monthIncomeEntries, incomeEntries],
  );
  const activeIncomeSplit = useMemo(
    () => summarizeIncomeCategories(activeIncomeEntries),
    [activeIncomeEntries],
  );
  const cashflowTrend = useMemo(() => {
    const expenseByMonth: Record<string, number> = {};
    for (const row of trendSummaryRows ?? []) {
      if (row) expenseByMonth[row.month] = row.spentPaise;
    }
    const incomeByMonth: Record<string, number> = {};
    const scopedEntries = effectiveOwner
      ? incomeEntries.filter((entry) => entry.owner === effectiveOwner)
      : incomeEntries;
    const scopedRows = effectiveOwner
      ? incomeRows.filter((row) => row.owner === effectiveOwner)
      : incomeRows;
    for (const m of trendMonths) {
      const mEntries = scopedEntries.filter((entry) => entry.month === m);
      const mRows = scopedRows.filter((row) => row.month === m);
      const legacy = unitemizedIncomeRows(mRows, mEntries);
      incomeByMonth[m] =
        mEntries.reduce((sum, entry) => sum + entry.amount_paise, 0) +
        legacy.reduce((sum, row) => sum + row.take_home_paise, 0);
    }
    return buildCashflowTrend(trendMonths, incomeByMonth, expenseByMonth);
  }, [trendSummaryRows, incomeEntries, incomeRows, trendMonths, effectiveOwner]);
  const cashflowMaxPaise = useMemo(
    () =>
      cashflowTrend.points.reduce(
        (max, pt) => Math.max(max, pt.incomePaise, pt.expensePaise),
        0,
      ),
    [cashflowTrend],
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
  }, [activeMonth, effectiveOwner, scope.viewId]);

  useEffect(() => {
    if (filterCategoryId || filterBucket || filterPayment) setFiltersOpen(true);
  }, [filterCategoryId, filterBucket, filterPayment]);

  useEffect(() => {
    if (section === 'expenses' && previousSectionRef.current === 'reports') {
      if (
        search.trim() ||
        debouncedSearch.trim() ||
        filterCategoryId ||
        filterBucket ||
        filterPayment
      ) {
        setDayTrayExpanded(true);
      }
    }
    previousSectionRef.current = section;
  }, [section, search, debouncedSearch, filterCategoryId, filterBucket, filterPayment]);

  const todayIso = todayKolkata();
  const scopeOptions = useMemo<{ value: ScopeMode; label: string }[]>(
    () => [
      {
        value: 'month',
        label: month === todayIso.slice(0, 7) ? 'This month' : 'Selected month',
      },
      { value: 'all', label: 'All time' },
    ],
    [month, todayIso],
  );
  const calendarRange = useMemo(
    () => buildExpenseCalendarRange(calendarView, selectedDate),
    [calendarView, selectedDate],
  );

  // Restore focus to a day button after selecting an adjacent-month date remounts the grid.
  useEffect(() => {
    const pendingDate = pendingCalendarFocusDateRef.current;
    if (!pendingDate) return;
    pendingCalendarFocusDateRef.current = null;
    calendarTableRef.current
      ?.querySelector<HTMLButtonElement>(`button[data-date="${pendingDate}"]`)
      ?.focus();
  }, [selectedDate, calendarRange.monthKey]);

  const {
    data: calendarTotalsData,
    loading: loadingCalendarTotals,
    error: calendarTotalsError,
    reload: reloadCalendarTotals,
  } = useApi(
    () =>
      section === 'expenses'
        ? api.expenseCalendarTotals({
            date_from: calendarRange.date_from,
            date_to: calendarRange.date_to,
            category_id: filterCategoryId ? Number(filterCategoryId) : null,
            bucket: isExpenseBucket(filterBucket) ? filterBucket : null,
            owner: effectiveOwner,
            view_id: scope.viewId,
            payment_method: isExpensePaymentMethod(filterPayment) ? filterPayment : null,
            q: debouncedSearch.trim() || null,
          })
        : Promise.resolve({ days: [] } as ExpenseCalendarTotals),
    [
      section,
      calendarRange.date_from,
      calendarRange.date_to,
      filterCategoryId,
      filterBucket,
      filterPayment,
      effectiveOwner,
      scope.viewId,
      debouncedSearch,
      refreshTick,
    ],
  );
  const calendarTotalsMap = useMemo(
    () => buildCalendarTotalsMap(calendarTotalsData?.days ?? []),
    [calendarTotalsData],
  );

  const calendarEntriesQueryKey = useMemo(
    () =>
      JSON.stringify([
        selectedDate,
        filterCategoryId,
        filterBucket,
        filterPayment,
        effectiveOwner,
        scope.viewId,
        debouncedSearch.trim(),
        refreshTick,
      ]),
    [
      selectedDate,
      filterCategoryId,
      filterBucket,
      filterPayment,
      effectiveOwner,
      scope.viewId,
      debouncedSearch,
      refreshTick,
    ],
  );

  const loadCalendarEntries = useCallback(
    async (cursor: string | null) => {
      if (section !== 'expenses') return;
      const queryKey = calendarEntriesQueryKey;
      const requestId = ++calendarEntriesRequestIdRef.current;
      if (cursor) {
        setLoadingMoreCalendarEntries(true);
        setLoadingMoreError(null);
      } else {
        setLoadingMoreCalendarEntries(false);
        setLoadingMoreError(null);
        setCalendarEntriesState({
          queryKey,
          entries: [],
          nextCursor: null,
          error: null,
          loaded: false,
        });
      }
      try {
        const page = await api.expenseCalendarEntries({
          on: selectedDate,
          category_id: filterCategoryId ? Number(filterCategoryId) : null,
          bucket: isExpenseBucket(filterBucket) ? filterBucket : null,
          owner: effectiveOwner,
          view_id: scope.viewId,
          payment_method: isExpensePaymentMethod(filterPayment) ? filterPayment : null,
          q: debouncedSearch.trim() || null,
          limit: 50,
          cursor,
        });
        if (requestId !== calendarEntriesRequestIdRef.current) return;
        setCalendarEntriesState((prev) => {
          if (cursor) {
            if (prev.queryKey !== queryKey) return prev;
            return {
              ...prev,
              entries: [...prev.entries, ...page.items],
              nextCursor: page.next_cursor ?? null,
              error: null,
              loaded: true,
            };
          }
          return {
            queryKey,
            entries: page.items,
            nextCursor: page.next_cursor ?? null,
            error: null,
            loaded: true,
          };
        });
      } catch (err) {
        if (requestId !== calendarEntriesRequestIdRef.current) return;
        const message = errorMessage(err);
        if (cursor) {
          setLoadingMoreError(message);
          return;
        }
        setCalendarEntriesState({
          queryKey,
          entries: [],
          nextCursor: null,
          error: message,
          loaded: true,
        });
      } finally {
        if (requestId === calendarEntriesRequestIdRef.current) {
          if (cursor) setLoadingMoreCalendarEntries(false);
        }
      }
    },
    [
      section,
      calendarEntriesQueryKey,
      selectedDate,
      filterCategoryId,
      filterBucket,
      filterPayment,
      effectiveOwner,
      scope.viewId,
      debouncedSearch,
    ],
  );

  useEffect(() => {
    if (section !== 'expenses') return;
    void loadCalendarEntries(null);
  }, [loadCalendarEntries, section]);

  useEffect(() => {
    if (dayBodyRef.current) dayBodyRef.current.scrollTop = 0;
  }, [selectedDate, calendarEntriesQueryKey]);

  const calendarEntriesCurrent =
    calendarEntriesState.loaded && calendarEntriesState.queryKey === calendarEntriesQueryKey;
  const calendarEntries = calendarEntriesCurrent ? calendarEntriesState.entries : [];
  const calendarEntriesNextCursor = calendarEntriesCurrent
    ? calendarEntriesState.nextCursor
    : null;
  const calendarEntriesError = calendarEntriesCurrent ? calendarEntriesState.error : null;
  const loadingCalendarEntries = section === 'expenses' && !calendarEntriesCurrent;

  // Keep the selected calendar cell above the expanded mobile day tray.
  useEffect(() => {
    if (!dayTrayExpanded || draft !== null) return;
    if (
      typeof window === 'undefined' ||
      !window.matchMedia('(max-width: 768px)').matches
    ) {
      return;
    }
    const cell = calendarTableRef.current?.querySelector<HTMLButtonElement>(
      `button[data-date="${selectedDate}"]`,
    );
    const panel = dayPanelRef.current;
    if (!cell || !panel) return;
    const rect = cell.getBoundingClientRect();
    const trayTop = panel.getBoundingClientRect().top;
    const safeBottom = trayTop - 16;
    if (rect.bottom > safeBottom) {
      window.scrollBy({ top: rect.bottom - safeBottom, behavior: 'auto' });
    } else if (rect.top < 72) {
      window.scrollBy({ top: rect.top - 72, behavior: 'auto' });
    }
  }, [
    selectedDate,
    calendarView,
    dayTrayExpanded,
    draft,
    loadingCalendarEntries,
    calendarEntriesQueryKey,
  ]);


  // Open Add expense sheet when routed with ?new=1
  useEffect(() => {
    if (searchParams.get('new') !== '1') return;
    setSection('expenses');
    setScopeMode('month');
    setActionError(null);
    setNotice(null);
    setDefaultCardNotice(null);
    setDefaultPaymentMethodNotice(null);
    const savedCard = loadDefaultCreditCardId();
    const savedMethod = loadDefaultPaymentMethod();
    setDefaultCreditCardId(savedCard);
    setDefaultPaymentMethod(savedMethod);
    const initialMethod: ExpensePaymentMethod = savedMethod ?? 'upi';
    const initialCardId =
      initialMethod === 'credit_card'
        ? resolveDefaultCreditCardId(cards, savedCard)
        : null;
    pendingDefaultCardRef.current =
      initialMethod === 'credit_card' && cardsData === null;
    const today = todayKolkata();
    setSelectedDate(today);
    addTriggerRef.current = currentAddTrigger();
    categoryTouchedRef.current = false;
    setCategoryAutoSelected(false);
    setDraft(
      emptyExpenseDraft(
        scope.defaultOwnerName || '',
        today,
        initialMethod,
        initialCardId !== null ? String(initialCardId) : '',
      ),
    );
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
    setDraftErrors({});
    setCategoryAutoSelected(false);
    setDefaultCardNotice(null);
    setDefaultPaymentMethodNotice(null);
    pendingDefaultCardRef.current = false;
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

  function currentAddTrigger(): HTMLElement | null {
    const mobile =
      typeof window !== 'undefined' && window.matchMedia('(max-width: 768px)').matches;
    if (mobile && section === 'expenses') {
      return expFabRef.current ?? addBtnRef.current;
    }
    return addBtnRef.current ?? expFabRef.current;
  }

  function openCreateExpense(date: string = todayKolkata()) {
    setActionError(null);
    setDraftErrors({});
    setNotice(null);
    setDefaultCardNotice(null);
    setDefaultPaymentMethodNotice(null);
    const savedMethod = loadDefaultPaymentMethod();
    setDefaultPaymentMethod(savedMethod);
    const initialMethod: ExpensePaymentMethod = savedMethod ?? 'upi';
    const initialCardId =
      initialMethod === 'credit_card' ? resolveActiveDefaultCardId() : '';
    pendingDefaultCardRef.current =
      initialMethod === 'credit_card' && cardsData === null;
    categoryTouchedRef.current = false;
    setCategoryAutoSelected(false);
    addTriggerRef.current = currentAddTrigger();
    setDraft(
      emptyExpenseDraft(
        scope.defaultOwnerName || '',
        date,
        initialMethod,
        initialCardId,
      ),
    );
  }

  function openEditExpense(expense: ExpenseDraftSource) {
    setActionError(null);
    setDraftErrors({});
    setNotice(null);
    setDefaultCardNotice(null);
    setDefaultPaymentMethodNotice(null);
    setDefaultCreditCardId(loadDefaultCreditCardId());
    setDefaultPaymentMethod(loadDefaultPaymentMethod());
    pendingDefaultCardRef.current = false;
    categoryTouchedRef.current = true;
    setCategoryAutoSelected(false);
    setDraft(draftFromExpense(expense));
  }

  function applyCategorySuggestion(currentDraft: ExpenseDraft, nextLabel: string) {
    if (currentDraft.id || categoryTouchedRef.current) {
      return { ...currentDraft, label: nextLabel };
    }
    const suggestedId = suggestExpenseCategoryId(
      nextLabel,
      selectableCategories,
      recentExpenses,
    );
    if (suggestedId !== null) {
      setCategoryAutoSelected(true);
      return { ...currentDraft, label: nextLabel, category_id: String(suggestedId) };
    }
    if (categoryAutoSelected) {
      setCategoryAutoSelected(false);
      return { ...currentDraft, label: nextLabel, category_id: '' };
    }
    return { ...currentDraft, label: nextLabel };
  }

  // Re-evaluate auto-selection if categories or recent expenses arrive after the user started typing.
  useEffect(() => {
    if (!draft || draft.id || categoryTouchedRef.current || !draft.label.trim()) return;
    if (draft.category_id && !categoryAutoSelected) return;
    const suggestedId = suggestExpenseCategoryId(
      draft.label,
      selectableCategories,
      recentExpenses,
    );
    if (suggestedId !== null) {
      const nextId = String(suggestedId);
      if (draft.category_id !== nextId) {
        setCategoryAutoSelected(true);
        setDraft((current) =>
          current && !current.id && !categoryTouchedRef.current
            ? { ...current, category_id: nextId }
            : current,
        );
      }
    }
  }, [draft, categoryAutoSelected, selectableCategories, recentExpenses]);

  const resolvedDefaultCardId = useMemo(
    () =>
      cardsData !== null
        ? resolveDefaultCreditCardId(cards, defaultCreditCardId)
        : defaultCreditCardId,
    [cardsData, cards, defaultCreditCardId],
  );

  function resolveActiveDefaultCardId(): string {
    const saved = loadDefaultCreditCardId();
    if (saved === null) {
      if (defaultCreditCardId !== null) setDefaultCreditCardId(null);
      return '';
    }
    const resolved = resolveDefaultCreditCardId(cards, saved);
    if (resolved === null) {
      if (cardsData !== null) {
        saveDefaultCreditCardId(null);
        setDefaultCreditCardId(null);
      }
      return '';
    }
    if (defaultCreditCardId !== resolved) {
      setDefaultCreditCardId(resolved);
    }
    return String(resolved);
  }

  useEffect(() => {
    if (!pendingDefaultCardRef.current || cardsData === null) return;
    pendingDefaultCardRef.current = false;
    const saved = loadDefaultCreditCardId();
    const resolved = resolveDefaultCreditCardId(cards, saved);
    if (resolved === null) {
      if (saved !== null) {
        saveDefaultCreditCardId(null);
        setDefaultCreditCardId(null);
      }
      return;
    }
    setDefaultCreditCardId(resolved);
    setDraft((current) =>
      current &&
      !current.id &&
      current.payment_method === 'credit_card' &&
      !current.credit_card_id
        ? { ...current, credit_card_id: String(resolved) }
        : current,
    );
  }, [cardsData, cards]);

  function handleSetDefaultCard(card: CreditCard) {
    if (card.status !== 'active') return;
    saveDefaultCreditCardId(card.id);
    setDefaultCreditCardId(card.id);
    setDefaultCardNotice('Saved as default for new credit card expenses.');
  }

  function handleClearDefaultCard() {
    saveDefaultCreditCardId(null);
    setDefaultCreditCardId(null);
    setDefaultCardNotice('Default credit card cleared.');
  }

  function handleSetDefaultPaymentMethod(method: ExpensePaymentMethod) {
    saveDefaultPaymentMethod(method);
    setDefaultPaymentMethod(method);
    setDefaultPaymentMethodNotice('Saved as default payment method for new expenses.');
  }

  function handleClearDefaultPaymentMethod() {
    saveDefaultPaymentMethod(null);
    setDefaultPaymentMethod(null);
    setDefaultPaymentMethodNotice('Default payment method cleared.');
  }

  function openReportExpense() {
    openCreateExpense(
      reportExpenseDefaultDate(scopeMode, month, selectedDate, todayIso),
    );
  }

  function navigatePeriod(delta: number) {
    setSelectedDate((current) =>
      shiftExpenseCalendarAnchor(
        section === 'expenses' ? calendarView : 'month',
        current,
        delta,
      ),
    );
  }

  function announceSelectedDay(dateIso: string) {
    const totalText = loadingCalendarTotals
      ? 'Loading total.'
      : calendarTotalsError
        ? 'Total unavailable.'
        : `${formatInr(calendarTotalsMap.get(dateIso) ?? 0)} spent.`;
    setSelectionAnnouncement(
      `Selected ${formatExpenseCalendarDate(dateIso)}. ${totalText}`,
    );
  }

  function selectCalendarDate(dateIso: string) {
    if (dateIso.slice(0, 7) !== calendarRange.monthKey) {
      pendingCalendarFocusDateRef.current = dateIso;
    }
    setSelectedDate(dateIso);
    setDayTrayExpanded(true);
    announceSelectedDay(dateIso);
  }

  function selectToday() {
    setSelectedDate(todayIso);
    setDayTrayExpanded(true);
    announceSelectedDay(todayIso);
  }

  function clearFilters() {
    setSearch('');
    setDebouncedSearch('');
    setFilterCategoryId('');
    setFilterBucket('');
    setFilterPayment('');
    setLoadingMoreError(null);
  }

  function changeSection(next: ExpenseSection) {
    setSection(next);
    if (next === 'expenses' && scopeMode === 'all') setScopeMode('month');
  }

  function handleCalendarKeyDown(event: ReactKeyboardEvent<HTMLButtonElement>) {
    const table = event.currentTarget.closest('table');
    if (!table) return;
    const buttons = Array.from(
      table.querySelectorAll<HTMLButtonElement>('button[data-date]'),
    );
    const currentIndex = buttons.indexOf(event.currentTarget);
    if (currentIndex < 0) return;
    let nextIndex = -1;
    if (event.key === 'ArrowLeft') nextIndex = currentIndex - 1;
    else if (event.key === 'ArrowRight') nextIndex = currentIndex + 1;
    else if (event.key === 'ArrowUp') nextIndex = currentIndex - 7;
    else if (event.key === 'ArrowDown') nextIndex = currentIndex + 7;
    else if (event.key === 'Home') nextIndex = 0;
    else if (event.key === 'End') nextIndex = buttons.length - 1;
    if (nextIndex >= 0 && nextIndex < buttons.length) {
      event.preventDefault();
      buttons[nextIndex].focus();
    }
  }

  function openQuickModal(kind: Exclude<QuickLedgerModal, null>) {
    setActionError(null);
    setNotice(null);
    setQuickEdit(null);
    setQuickRemoveTarget(null);
    setQuickEntriesError(null);
    setQuickDate(todayKolkata());
    setQuickAmount('');
    setQuickNote('');
    if (kind === 'income') {
      setIncomeEditId(null);
      setIncomeDraftLabel('');
      setIncomeDraftCategory('salary');
      setIncomeDraftOwner(scope.defaultOwnerName || '');
      setIncomeDraftAmount('');
      setIncomeDraftReceivedOn('');
      setIncomeDraftNote('');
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
    setQuickDate(todayKolkata());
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
    if (!draft || busy) return;
    setActionError(null);
    const nextErrors: FieldErrors<ExpenseFieldKey> = {};

    if (!draft.on.trim()) {
      nextErrors.on = 'Enter a date.';
    } else if (!isValidIsoDate(draft.on)) {
      nextErrors.on = 'Enter a valid date.';
    }

    const label = draft.label.trim();
    if (!label) {
      nextErrors.label = 'Enter a label.';
    }

    const amountText = draft.amount.trim();
    let amountPaise: number | null = null;
    if (!amountText) {
      nextErrors.amount = 'Enter an amount.';
    } else {
      amountPaise = rupeesToPaise(amountText);
      if (amountPaise === null) {
        nextErrors.amount = 'Enter a valid amount.';
      } else if (amountPaise <= 0) {
        nextErrors.amount = 'Enter an amount greater than 0.';
      }
    }

    setDraftErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) {
      focusInvalidField(nextErrors, ['on', 'label', 'amount'], EXPENSE_FIELD_IDS);
      return;
    }
    if (amountPaise === null) return;

    const body: ExpenseCreateInput = {
      on: draft.on.trim(),
      label,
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
      const savedOn = draft.on;
      if (draft.id) {
        await api.updateExpense(draft.id, body);
        setNotice('Expense updated.');
      } else {
        await api.createExpense(body);
        setNotice('Expense added.');
      }
      if (section === 'expenses') {
        setSelectedDate(savedOn);
        setDayTrayExpanded(true);
      }
      setDraft(null);
      setCategoryAutoSelected(false);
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

  function cancelRemoveExpense() {
    if (busy) return;
    setRemoveTarget(null);
    setActionError(null);
  }

  function handleCategoryCreated(created: ExpenseCategory) {
    setCreatedCategories((prev) =>
      prev.some((cat) => cat.id === created.id) ? prev : [...prev, created],
    );
    refreshAll();
  }

  function resetIncomeForm() {
    setIncomeEditId(null);
    setIncomeDraftLabel('');
    setIncomeDraftCategory('salary');
    setIncomeDraftOwner(scope.defaultOwnerName || '');
    setIncomeDraftAmount('');
    setIncomeDraftReceivedOn('');
    setIncomeDraftNote('');
    setActionError(null);
  }

  function startEditIncomeEntry(entry: IncomeEntry) {
    setActionError(null);
    setNotice(null);
    setIncomeEditId(entry.id);
    setIncomeDraftLabel(entry.label);
    setIncomeDraftCategory(entry.category);
    setIncomeDraftAmount(paiseToRupeesInput(entry.amount_paise));
    setIncomeDraftOwner(entry.owner || '');
    setIncomeDraftReceivedOn(entry.received_on || '');
    setIncomeDraftNote(entry.note || '');
  }

  async function saveIncomeEntry(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cleanedLabel = incomeDraftLabel.trim();
    if (!cleanedLabel) {
      setActionError('Enter a label for this income entry.');
      return;
    }
    const amountPaise = rupeesToPaise(incomeDraftAmount);
    if (amountPaise === null || amountPaise <= 0) {
      setActionError('Enter an amount greater than zero.');
      return;
    }
    setBusy(true);
    setActionError(null);
    try {
      const payload = {
        month,
        owner: incomeDraftOwner || null,
        label: cleanedLabel,
        category: incomeDraftCategory,
        amount_paise: amountPaise,
        received_on: incomeDraftReceivedOn || null,
        note: incomeDraftNote.trim() || null,
      };
      if (incomeEditId !== null) {
        await api.updateIncomeEntry(incomeEditId, payload);
        setNotice(`Income entry updated for ${formatMonthLabel(month)}.`);
      } else {
        await api.createIncomeEntry(payload);
        setNotice(`Income entry added for ${formatMonthLabel(month)}.`);
      }
      resetIncomeForm();
      refreshAll();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function deleteIncomeEntry(entry: IncomeEntry) {
    setBusy(true);
    setActionError(null);
    try {
      await api.deleteIncomeEntry(entry.id);
      if (incomeEditId === entry.id) {
        resetIncomeForm();
      }
      setNotice(`Deleted "${entry.label}".`);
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
  const budgetSummary = useMemo(
    () => buildCategoryBudgetSummary(categories, summary?.by_category ?? []),
    [categories, summary],
  );
  const hiddenExcludedBudgetCount = categories.filter(
    (category) =>
      category.monthly_budget_paise !== null &&
      !isBudgetTrackedBucket(category.bucket),
  ).length;

  const needsWantsHint = useMemo(() => {
    if (!summary) return 'Needs + wants';
    const parts: string[] = [];
    if (summary.needs_paise > 0) parts.push(`Needs ${formatInrSummary(summary.needs_paise)}`);
    if (summary.wants_paise > 0) parts.push(`Wants ${formatInrSummary(summary.wants_paise)}`);
    return parts.length > 0 ? parts.join(' · ') : 'Needs + wants';
  }, [summary]);

  const loansAndInvestmentsPaise =
    (summary?.loan_repayment_paise ?? 0) + (summary?.invested_paise ?? 0);
  const showLoansInvestmentsCard = loansAndInvestmentsPaise > 0;
  const loansAndInvestmentsHint = useMemo(() => {
    if (!summary) return '';
    const parts: string[] = [];
    if (summary.loan_repayment_paise > 0) {
      parts.push(`Loans ${formatInrSummary(summary.loan_repayment_paise)}`);
    }
    if (summary.invested_paise > 0) {
      parts.push(`Invested ${formatInrSummary(summary.invested_paise)}`);
    }
    return parts.join(' · ');
  }, [summary]);

  const hasPeriodActivity = Boolean(
    summary &&
      (summary.income_paise > 0 ||
        summary.spent_paise > 0 ||
        summary.loan_repayment_paise > 0 ||
        summary.invested_paise > 0 ||
        summary.insurance_paise > 0),
  );

  const showBudgetsCard =
    scopeMode === 'month' &&
    ((categoriesLoading && categoriesData === null) ||
      (categoriesError !== null && categoriesData === null) ||
      budgetSummary.rows.length > 0);

  const calendarWeeks = useMemo(() => {
    const weeks: string[][] = [];
    for (let index = 0; index < calendarRange.dates.length; index += 7) {
      weeks.push(calendarRange.dates.slice(index, index + 7));
    }
    return weeks;
  }, [calendarRange.dates]);
  const selectedDayTotal = calendarTotalsMap.get(selectedDate) ?? 0;
  const calendarTotalsReady = !loadingCalendarTotals && !calendarTotalsError;
  const calendarHasSpending = calendarTotalsMap.size > 0;
  const hasActiveFilters = Boolean(
    search.trim() || filterCategoryId || filterBucket || filterPayment,
  );
  const activeFilterCount = [filterCategoryId, filterBucket, filterPayment].filter(
    Boolean,
  ).length;
  const calendarEntriesComplete =
    calendarEntriesCurrent &&
    !loadingCalendarEntries &&
    !calendarEntriesError &&
    calendarEntriesNextCursor == null;
  const entryCountLabel = `${calendarEntries.length} ${
    calendarEntries.length === 1 ? 'entry' : 'entries'
  }`;

  const isOverspent = (summary?.cash_in_hand_paise ?? 0) < 0;
  const periodLabel =
    section === 'reports'
      ? scopeMode === 'month'
        ? formatMonthLabel(month)
        : 'All time'
      : formatExpenseCalendarPeriodLabel(calendarView, selectedDate);
  const shortPeriodLabel =
    section === 'reports'
      ? scopeMode === 'month'
        ? formatMonthShortLabel(month)
        : 'All time'
      : formatExpenseCalendarPeriodShortLabel(calendarView, selectedDate);

  return (
    <div
      className={`page exp-page${section === 'expenses' ? ' has-day-tray' : ''}${
        section === 'expenses' && dayTrayExpanded ? ' is-tray-expanded' : ''
      }`}
    >
      <PageHead
        title="Expenses"
        sub={`${scope.label} · ${periodLabel} · ${
          loadingSummary
            ? 'Loading…'
            : summaryError
            ? 'Summary unavailable'
            : (() => {
                const count = summary?.total_expense_count ?? 0;
                return `${count} ${count === 1 ? 'expense' : 'expenses'} on record`;
              })()
        }`}
        actions={
          section !== 'recurring' ? (
            <div className="exp-head-controls">
              {section === 'reports' && (
                <>
                  <Tabs
                    label="Period scope"
                    value={scopeMode}
                    options={scopeOptions}
                    onChange={setScopeMode}
                    variant="pills"
                  />
                  {scopeMode === 'month' && (
                    <div className="exp-month-stepper" role="group" aria-label="Select month">
                      <button
                        type="button"
                        className="btn-quiet"
                        aria-label="Previous month"
                        onClick={() => navigatePeriod(-1)}
                      >
                        <IconChevronLeft />
                      </button>
                      <span className="exp-month-label">
                        <span className="exp-month-label-long">{formatMonthLabel(month)}</span>
                        <span className="exp-month-label-short" aria-hidden="true">
                          {shortPeriodLabel}
                        </span>
                      </span>
                      <button
                        type="button"
                        className="btn-quiet"
                        aria-label="Next month"
                        onClick={() => navigatePeriod(1)}
                      >
                        <IconChevronRight />
                      </button>
                    </div>
                  )}
                </>
              )}
              <button
                ref={addBtnRef}
                className={`btn exp-head-add${section === 'expenses' ? ' is-calendar' : ''}`}
                type="button"
                onClick={() =>
                  section === 'reports' ? openReportExpense() : openCreateExpense(selectedDate)
                }
              >
                <IconPlus /> Add expense
              </button>
            </div>
          ) : undefined
        }
      />

      {notice && !quickModal && <Notice>{notice}</Notice>}
      {actionError && !draft && !quickModal && !removeTarget && (
        <ErrorBlock message={actionError} />
      )}
      <Tabs
        label="Expense sections"
        value={section}
        options={SECTION_OPTIONS}
        onChange={changeSection}
        className="exp-section-tabs"
      />

      {section === 'expenses' && (
        <>
          <div className="sr-only" role="status" aria-live="polite">
            {selectionAnnouncement}
          </div>
          <div className="exp-calendar-layout">
            <section
              className="panel exp-calendar-panel"
              aria-labelledby="exp-calendar-heading"
            >
              <div className="exp-calendar-toolbar">
                <h2 id="exp-calendar-heading" className="serif">
                  Spending calendar
                </h2>
                <div className="exp-calendar-toolbar-controls">
                  <Tabs
                    label="Calendar view"
                    value={calendarView}
                    options={CALENDAR_VIEW_OPTIONS}
                    onChange={setCalendarView}
                    variant="pills"
                  />
                  <div
                    className="exp-month-stepper"
                    role="group"
                    aria-label={calendarView === 'month' ? 'Select month' : 'Select week'}
                  >
                    <button
                      type="button"
                      className="btn-quiet"
                      aria-label={
                        calendarView === 'month' ? 'Previous month' : 'Previous week'
                      }
                      onClick={() => navigatePeriod(-1)}
                    >
                      <IconChevronLeft />
                    </button>
                    <span className="exp-month-label">
                      <span className="exp-month-label-long">{periodLabel}</span>
                      <span className="exp-month-label-short" aria-hidden="true">
                        {shortPeriodLabel}
                      </span>
                    </span>
                    <button
                      type="button"
                      className="btn-quiet"
                      aria-label={calendarView === 'month' ? 'Next month' : 'Next week'}
                      onClick={() => navigatePeriod(1)}
                    >
                      <IconChevronRight />
                    </button>
                  </div>
                  <button type="button" className="btn-quiet" onClick={selectToday}>
                    Today
                  </button>
                </div>
              </div>

              <div className="exp-filters">
                <input
                  type="search"
                  className="input exp-filter-search"
                  placeholder="Search label or note"
                  aria-label="Search expenses"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                />
                <button
                  type="button"
                  className="btn-quiet exp-filters-toggle"
                  aria-expanded={filtersOpen}
                  aria-controls="exp-mobile-filters"
                  aria-label={
                    activeFilterCount > 0
                      ? `Filters, ${activeFilterCount} active`
                      : 'Filters'
                  }
                  onClick={() => setFiltersOpen((prev) => !prev)}
                >
                  <IconFilter />
                  Filters
                  {activeFilterCount > 0 && (
                    <span className="exp-filter-count" aria-hidden="true">
                      {activeFilterCount}
                    </span>
                  )}
                </button>
                <div
                  id="exp-mobile-filters"
                  className={`exp-filter-selects${filtersOpen ? ' is-open' : ''}`}
                >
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
                {hasActiveFilters && (
                  <button
                    type="button"
                    className="btn-link exp-clear-filters"
                    onClick={clearFilters}
                  >
                    Clear filters
                  </button>
                )}
              </div>

              {loadingCalendarTotals && <Loading label="Loading calendar totals…" />}
              {calendarTotalsError && (
                <ErrorBlock message={calendarTotalsError} onRetry={reloadCalendarTotals} />
              )}

              <div className="exp-calendar-grid-wrap">
                <table
                  ref={calendarTableRef}
                  className={`exp-calendar-grid${calendarView === 'week' ? ' is-week' : ''}`}
                  aria-label="Expense calendar"
                >
                  <thead>
                    <tr>
                      {WEEKDAY_LABELS.map((day) => (
                        <th key={day.short} scope="col">
                          <span aria-hidden="true">{day.short}</span>
                          <span className="sr-only">{day.long}</span>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {calendarWeeks.map((week, weekIndex) => (
                      <tr key={`${calendarRange.date_from}-week-${weekIndex}`}>
                        {week.map((dateIso) => {
                          const inDisplayedMonth =
                            dateIso.slice(0, 7) === calendarRange.monthKey;
                          const isSelected = dateIso === selectedDate;
                          const isToday = dateIso === todayIso;
                          const dayTotal = calendarTotalsMap.get(dateIso);
                          const hasTotal =
                            calendarTotalsReady && dayTotal != null && dayTotal > 0;
                          const totalText = calendarTotalsReady
                            ? dayTotal != null && dayTotal > 0
                              ? `${formatInr(dayTotal)} spent`
                              : 'no spending'
                            : 'total unavailable';
                          const dayLabel = `${formatExpenseCalendarDate(dateIso)}, ${totalText}${
                            isToday ? ', today' : ''
                          }`;
                          return (
                            <td key={dateIso}>
                              <button
                                type="button"
                                data-date={dateIso}
                                className={`exp-calendar-day${
                                  isSelected ? ' is-selected' : ''
                                }${isToday ? ' is-today' : ''}${
                                  !inDisplayedMonth ? ' is-outside' : ''
                                }`}
                                aria-pressed={isSelected}
                                aria-current={isToday ? 'date' : undefined}
                                aria-label={dayLabel}
                                title={dayLabel}
                                tabIndex={isSelected ? 0 : -1}
                                onClick={() => selectCalendarDate(dateIso)}
                                onKeyDown={handleCalendarKeyDown}
                              >
                                <span className="exp-calendar-day-num" aria-hidden="true">
                                  {Number(dateIso.slice(8, 10))}
                                </span>
                                {hasTotal && (
                                  <span className="exp-calendar-day-total" aria-hidden="true">
                                    {formatCalendarDayTotal(dayTotal)}
                                  </span>
                                )}
                              </button>
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {calendarTotalsReady && !calendarHasSpending && (
                <p className="muted exp-calendar-empty-note">
                  {hasActiveFilters
                    ? 'No spending matches these filters in this period.'
                    : 'No spending recorded in this period yet.'}
                </p>
              )}
            </section>

            <section
              ref={dayPanelRef}
              className={`panel exp-day-panel${dayTrayExpanded ? ' is-expanded' : ''}`}
              id="expense-entries"
              aria-labelledby="exp-day-heading"
            >
              <div className="exp-day-head">
                <div className="exp-day-heading">
                  <p className="exp-day-kicker">Selected day</p>
                  <h2
                    id="exp-day-heading"
                    className="serif"
                    aria-label={formatExpenseCalendarDate(selectedDate)}
                  >
                    <span className="exp-day-date-long" aria-hidden="true">
                      {formatExpenseCalendarDate(selectedDate)}
                    </span>
                    <span className="exp-day-date-short" aria-hidden="true">
                      {formatExpenseCalendarShortDate(selectedDate)}
                    </span>
                  </h2>
                  <p className="muted exp-day-total">
                    {loadingCalendarTotals ? (
                      'Loading total…'
                    ) : calendarTotalsError ? (
                      'Total unavailable'
                    ) : (
                      <>
                        <strong>{formatInr(selectedDayTotal)} spent</strong>
                        {calendarEntriesComplete && calendarEntries.length > 0
                          ? ` · ${entryCountLabel}`
                          : ''}
                      </>
                    )}
                    {calendarTotalsReady && selectedDayTotal > 0 && (
                      <span className="exp-day-tap-hint"> · Tap to view</span>
                    )}
                  </p>
                </div>
                <button
                  ref={expFabRef}
                  type="button"
                  className="exp-fab"
                  aria-label={`Add expense for ${formatShortDate(selectedDate)}`}
                  onClick={() => openCreateExpense(selectedDate)}
                >
                  <IconPlus size={20} />
                </button>
                <button
                  type="button"
                  className="btn-quiet exp-tray-toggle"
                  aria-expanded={dayTrayExpanded}
                  aria-controls="exp-day-body"
                  aria-label={
                    dayTrayExpanded ? 'Collapse selected day' : 'Expand selected day'
                  }
                  onClick={() => setDayTrayExpanded((prev) => !prev)}
                >
                  <IconChevronDown size={18} />
                </button>
              </div>

              <div className="exp-day-body" id="exp-day-body" ref={dayBodyRef}>
                {calendarEntriesError && (
                  <ErrorBlock
                    message={calendarEntriesError}
                    onRetry={() => void loadCalendarEntries(null)}
                  />
                )}

                {loadingCalendarEntries ? (
                  <Loading label="Loading day entries…" />
                ) : calendarEntries.length === 0 && !calendarEntriesError ? (
                  <div className="exp-day-empty-wrap">
                    <EmptyState
                      title={
                        hasActiveFilters
                          ? 'No expenses match these filters'
                          : 'No expenses on this day'
                      }
                      secondaryAction={
                        hasActiveFilters
                          ? { label: 'Clear filters', onClick: clearFilters }
                          : undefined
                      }
                    >
                      {hasActiveFilters ? (
                        <p>Clear filters or choose another day on the calendar.</p>
                      ) : (
                        <>
                          <p className="exp-empty-copy-desktop">
                            Add a spend for {formatShortDate(selectedDate)} or choose another
                            day on the calendar.
                          </p>
                          <p className="exp-empty-copy-mobile">
                            Tap + to add a spend for {formatShortDate(selectedDate)}.
                          </p>
                        </>
                      )}
                    </EmptyState>
                  </div>
                ) : calendarEntries.length > 0 ? (
                  <>
                    <ul className="exp-day-list" aria-label="Day entries">
                      {calendarEntries.map((entry) => {
                        if (entry.kind === 'loan_payment') {
                          return (
                            <li
                              key={`loan-payment-${entry.id}`}
                              className="exp-day-row exp-day-row-loan"
                            >
                              <div className="exp-day-main">
                                <div className="exp-day-top">
                                  {entry.loan_id != null ? (
                                    <Link
                                      to={`/loans/${entry.loan_id}`}
                                      className="exp-day-label exp-day-loan-link"
                                    >
                                      <span>{entry.label}</span>
                                      <span className="exp-loan-link-arrow" aria-hidden="true">
                                        ↗
                                      </span>
                                    </Link>
                                  ) : (
                                    <span className="exp-day-label">{entry.label}</span>
                                  )}
                                  <span className="tag exp-loan-tag">Loan payment</span>
                                </div>
                                {entry.note && (
                                  <div className="exp-day-meta muted">{entry.note}</div>
                                )}
                              </div>
                              <div className="exp-day-end">
                                <strong>{formatInr(entry.amount_paise)}</strong>
                              </div>
                            </li>
                          );
                        }
                        const cat =
                          entry.category_id != null
                            ? categoryMap.get(entry.category_id)
                            : null;
                        const card =
                          entry.credit_card_id != null
                            ? cardMap.get(entry.credit_card_id)
                            : null;
                        const methodLabel = entry.payment_method
                          ? (PAYMENT_METHOD_LABELS[
                              entry.payment_method as ExpensePaymentMethod
                            ] ?? entry.payment_method)
                          : '—';
                        return (
                          <li key={`expense-${entry.id}`} className="exp-day-row">
                            <div className="exp-day-main">
                              <div className="exp-day-top">
                                <span className="exp-day-label">{entry.label}</span>
                                {cat ? (
                                  <span className="pill">{cat.name}</span>
                                ) : (
                                  <span className="muted">Uncategorized</span>
                                )}
                              </div>
                              <div className="exp-day-meta muted">
                                {methodLabel}
                                {card ? ` · ${card.name}` : ''}
                                {entry.owner ? ` · ${entry.owner}` : ''}
                                {entry.note ? ` · ${entry.note}` : ''}
                              </div>
                            </div>
                            <div className="exp-day-end">
                              <strong>{formatInr(entry.amount_paise)}</strong>
                              <div className="exp-row-actions">
                                <button
                                  type="button"
                                  className="btn-quiet exp-icon-btn"
                                  aria-label={`Edit ${entry.label}`}
                                  onClick={() => openEditExpense(entry)}
                                >
                                  <IconEdit />
                                </button>
                                <button
                                  type="button"
                                  className="btn-quiet exp-icon-btn is-danger"
                                  aria-label={`Remove ${entry.label}`}
                                  onClick={(event) => {
                                    removeTriggerRef.current = event.currentTarget;
                                    setActionError(null);
                                    setRemoveTarget(entry);
                                  }}
                                >
                                  <IconTrash />
                                </button>
                              </div>
                            </div>
                          </li>
                        );
                      })}
                    </ul>
                    {loadingMoreError && calendarEntriesNextCursor && (
                      <div className="exp-load-more-error" role="alert">
                        <span>Couldn't load more</span>
                        <button
                          type="button"
                          className="btn-link"
                          onClick={() => void loadCalendarEntries(calendarEntriesNextCursor)}
                        >
                          Try again
                        </button>
                      </div>
                    )}
                    {calendarEntriesNextCursor && (
                      <div className="exp-load-more">
                        <button
                          type="button"
                          className="btn-quiet"
                          disabled={loadingMoreCalendarEntries}
                          onClick={() => void loadCalendarEntries(calendarEntriesNextCursor)}
                        >
                          {loadingMoreCalendarEntries ? 'Loading…' : 'Load more'}
                        </button>
                      </div>
                    )}
                  </>
                ) : null}
              </div>
            </section>
          </div>
        </>
      )}

      {section === 'recurring' && (
        <RecurringExpensesPanel
          categories={selectableCategories}
          knownCategories={categories}
          creditCards={cards}
          owners={scope.owners.filter((o) => o.active).map((o) => o.name)}
          defaultOwner={effectiveOwner ?? ''}
          onCategoryCreated={handleCategoryCreated}
          onExpenseLogged={() => setRefreshTick((t) => t + 1)}
        />
      )}

      {section === 'reports' && (
        <div id="expense-reports" className="exp-reports">
          {loadingSummary ? (
            <Loading label="Loading reports…" />
          ) : summaryError ? (
            <div>
              <ErrorBlock message={summaryError} />
              <div className="exp-reports-error-actions">
                <button type="button" className="btn-quiet" onClick={reloadSummary}>
                  Retry reports
                </button>
                <button
                  type="button"
                  className="btn-quiet"
                  onClick={() => openQuickModal('income')}
                >
                  Manage income
                </button>
                <Link to="/settings#expense-categories" className="btn-link">
                  Manage categories
                </Link>
              </div>
            </div>
          ) : summary ? (
            <>
              {/* Compact 3-4 KPI strip */}
              <div
                className={`exp-reports-stats${
                  showLoansInvestmentsCard ? ' has-four' : ''
                }`}
              >
                <StatCard
                  label="Income"
                  labelAction={
                    <button
                      ref={incomeTriggerRef}
                      type="button"
                      className="btn-link exp-stat-action"
                      onClick={() => openQuickModal('income')}
                    >
                      {scopeMode === 'all' ? 'Edit income' : 'Manage'}
                    </button>
                  }
                  value={formatInrSummary(summary.income_paise)}
                  hint={
                    activeIncomeSplit.length >= 2 || activeIncomeEntries.length >= 2 ? (
                      <>
                        <span>{scopeMode === 'month' ? formatMonthLabel(month) : 'All recorded months'}</span>
                        <span className="exp-income-split-hint">
                          {activeIncomeSplit.map((part) => part.label).join(' · ')}
                        </span>
                      </>
                    ) : scopeMode === 'month' ? (
                      formatMonthLabel(month)
                    ) : (
                      'All recorded months'
                    )
                  }
                  icon={<IconCoins />}
                  tone="blue"
                />
                <StatCard
                  label="Spent"
                  value={formatInrSummary(summary.spent_paise)}
                  hint={needsWantsHint}
                  icon={<IconWallet />}
                  tone="neutral"
                />
                <StatCard
                  label={isOverspent ? 'Overspent' : 'Saved'}
                  value={formatInrSummary(Math.abs(summary.cash_in_hand_paise))}
                  hint={
                    summary.cash_in_hand_pct != null
                      ? isOverspent
                        ? `−${Math.abs(summary.cash_in_hand_pct).toFixed(1)}% of income`
                        : `${summary.cash_in_hand_pct.toFixed(1)}% savings rate`
                      : 'Income minus outflows'
                  }
                  hintTone={isOverspent ? 'negative' : 'positive'}
                  icon={<IconCoins />}
                  tone={isOverspent ? 'red' : 'green'}
                />
                {showLoansInvestmentsCard && (
                  <StatCard
                    label="Loans & investments"
                    value={formatInrSummary(loansAndInvestmentsPaise)}
                    hint={loansAndInvestmentsHint}
                    icon={<IconLoans />}
                    tone="neutral"
                  />
                )}
              </div>

              {!hasPeriodActivity ? (
                <section className="exp-reports-empty-panel" aria-label="Empty report">
                  <EmptyState
                    title="No spending recorded for this period yet"
                    action={{
                      label: 'Add expense',
                      onClick: openReportExpense,
                    }}
                    secondaryAction={{
                      label: 'Set income',
                      onClick: () => openQuickModal('income'),
                    }}
                  >
                    Add an expense or record income to see your breakdown here.
                  </EmptyState>
                </section>
              ) : (
                <>
                  {/* Income by category breakdown (only when the viewed month has itemized entries) */}
                  {scopeMode === 'month' && monthIncomeEntries.length > 0 && (
                    <section
                      className="panel exp-income-breakdown-panel exp-reports-card"
                      aria-labelledby="exp-income-breakdown-heading"
                    >
                      <div className="exp-flow-head">
                        <h2 id="exp-income-breakdown-heading" className="serif">
                          Income by category
                        </h2>
                        <button
                          type="button"
                          className="btn-link exp-stat-action"
                          onClick={() => openQuickModal('income')}
                        >
                          Manage income
                        </button>
                      </div>
                      <div className="exp-top-bars" aria-label="Income by category breakdown">
                        {monthIncomeSplit.map((part) => (
                          <div className="exp-bar-row" key={part.category}>
                            <div className="exp-bar-row-head">
                              <span className="exp-bar-label">{part.label}</span>
                              <span className="muted fig">
                                {formatInrSummary(part.amountPaise)} · {part.sharePct.toFixed(1)}%
                              </span>
                            </div>
                            <div className="exp-bar-track">
                              <div
                                className="exp-bar-fill"
                                style={{
                                  width: `${Math.max(2, part.sharePct)}%`,
                                  backgroundColor: part.color,
                                }}
                              />
                            </div>
                          </div>
                        ))}
                      </div>
                    </section>
                  )}

                  {/* Category breakdown (single card with Donut / Bars toggle) */}
                  <section
                    className="panel exp-breakdown-panel exp-reports-card"
                    aria-labelledby="exp-breakdown-heading"
                  >
                    <div className="exp-flow-head">
                      <h2 id="exp-breakdown-heading" className="serif">
                        Spending by category
                      </h2>
                      {(donutSegments.length > 0 || topCategories.length > 0) && (
                        <Tabs
                          label="Category breakdown view"
                          value={breakdownView}
                          options={BREAKDOWN_VIEW_OPTIONS}
                          onChange={setBreakdownView}
                          variant="pills"
                        />
                      )}
                    </div>
                    {donutSegments.length === 0 ? (
                      <EmptyState
                        title="No spending to chart"
                        action={{
                          label: 'Add expense',
                          onClick: openReportExpense,
                        }}
                      >
                        Add an expense in a Needs or Wants category to see the breakdown.
                      </EmptyState>
                    ) : breakdownView === 'donut' ? (
                      <div className="exp-donut-wrap">
                        <DonutChart
                          segments={donutSegments}
                          centerValue={formatInrSummary(summary.spent_paise)}
                          centerLabel="Total spent"
                          ariaLabel="Spending by category"
                          externalActiveId={activeDonutId}
                          onSegmentAction={(seg) => {
                            const id = seg.id && seg.id !== 'uncategorized' ? seg.id : '';
                            setFilterCategoryId((prev) => (prev === id ? '' : id));
                            changeSection('expenses');
                          }}
                        />
                        <ul className="exp-donut-legend">
                          {donutSegments.map((seg) => (
                            <li key={seg.id}>
                              <button
                                type="button"
                                className={`exp-legend-btn${
                                  activeDonutId === seg.id ? ' active' : ''
                                }`}
                                onMouseEnter={() => setActiveDonutId(seg.id ?? null)}
                                onMouseLeave={() => setActiveDonutId(null)}
                                onFocus={() => setActiveDonutId(seg.id ?? null)}
                                onBlur={() => setActiveDonutId(null)}
                                onClick={() => {
                                  const id =
                                    seg.id && seg.id !== 'uncategorized' ? seg.id : '';
                                  setFilterCategoryId((prev) => (prev === id ? '' : id));
                                  changeSection('expenses');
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
                    ) : (
                      <div className="exp-top-bars">
                        {topCategories.map((item, index) => {
                          const widthPct =
                            topMax > 0
                              ? Math.max(2, (item.amount_paise / topMax) * 100)
                              : 0;
                          const color = expenseCategoryColor(item.color, index);
                          return (
                            <button
                              type="button"
                              className="exp-bar-row exp-bar-row-btn"
                              key={item.category_id ?? 'uncategorized'}
                              onClick={() => {
                                const id =
                                  item.category_id != null
                                    ? String(item.category_id)
                                    : '';
                                setFilterCategoryId((prev) => (prev === id ? '' : id));
                                changeSection('expenses');
                              }}
                            >
                              <div className="exp-bar-row-head">
                                <span className="exp-bar-label">{item.name}</span>
                                <span className="muted">
                                  {formatInrSummary(item.amount_paise)}
                                  {item.pct_of_spent != null
                                    ? ` · ${item.pct_of_spent.toFixed(1)}%`
                                    : ''}
                                </span>
                              </div>
                              <div className="exp-bar-track">
                                <div
                                  className="exp-bar-fill"
                                  style={{
                                    width: `${widthPct}%`,
                                    backgroundColor: color,
                                  }}
                                />
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </section>

                  {/* Monthly budgets (only shown when at least one tracked budget exists, or loading/error) */}
                </>
              )}

              {cashflowTrend.hasData && (
                <section
                  className="panel exp-reports-card exp-cashflow-card"
                  aria-labelledby="exp-cashflow-heading"
                >
                  <div className="exp-flow-head exp-cashflow-head">
                    <div>
                      <h2 id="exp-cashflow-heading" className="serif">
                        12-month cashflow
                      </h2>
                      <p className="muted small exp-cashflow-sub">
                        Avg monthly spend{' '}
                        <strong className="fig">
                          {formatInrSummary(cashflowTrend.avgMonthlyExpensePaise)}
                        </strong>
                        {cashflowTrend.avgSavingsRatePct != null && (
                          <>
                            {' · '}Avg savings rate{' '}
                            <strong
                              className={`fig ${
                                cashflowTrend.avgSavingsRatePct < 0 ? 'loss' : 'gain'
                              }`}
                            >
                              {cashflowTrend.avgSavingsRatePct.toFixed(1)}%
                            </strong>
                          </>
                        )}
                      </p>
                    </div>
                    <div className="exp-cashflow-legend" aria-hidden="true">
                      <span className="exp-cashflow-legend-item">
                        <span className="exp-cashflow-dot is-income" />
                        Income
                      </span>
                      <span className="exp-cashflow-legend-item">
                        <span className="exp-cashflow-dot is-expense" />
                        Expenses
                      </span>
                    </div>
                  </div>
                  <div className="exp-cashflow-scroll" role="img" aria-label="12-month income versus expenses bar chart">
                    <div className="exp-cashflow-grid">
                      {cashflowTrend.points.map((pt) => {
                        const incomePct =
                          cashflowMaxPaise > 0 && pt.incomePaise > 0
                            ? Math.max(4, Math.round((pt.incomePaise / cashflowMaxPaise) * 100))
                            : 0;
                        const expensePct =
                          cashflowMaxPaise > 0 && pt.expensePaise > 0
                            ? Math.max(4, Math.round((pt.expensePaise / cashflowMaxPaise) * 100))
                            : 0;
                        const rateTitle =
                          pt.savingsRatePct != null
                            ? `, savings rate ${pt.savingsRatePct.toFixed(1)}%`
                            : '';
                        return (
                          <div
                            key={pt.month}
                            className="exp-cashflow-col"
                            title={`${pt.month}: Income ${formatInrSummary(pt.incomePaise)}, Expenses ${formatInrSummary(pt.expensePaise)}${rateTitle}`}
                          >
                            <div className="exp-cashflow-bars">
                              <span
                                className="exp-cashflow-bar is-income"
                                style={{ height: `${incomePct}%` }}
                              />
                              <span
                                className="exp-cashflow-bar is-expense"
                                style={{ height: `${expensePct}%` }}
                              />
                            </div>
                            <span className="exp-cashflow-month">{pt.label}</span>
                            {pt.savingsRatePct != null ? (
                              <span
                                className={`exp-cashflow-rate fig ${
                                  pt.savingsRatePct < 0 ? 'loss' : 'gain'
                                }`}
                              >
                                {Math.round(pt.savingsRatePct)}%
                              </span>
                            ) : (
                              <span className="exp-cashflow-rate muted">-</span>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </section>
              )}

              {showBudgetsCard && (
                <section
                  className="panel exp-budget-panel exp-reports-card"
                  aria-labelledby="exp-category-budgets-heading"
                >
                  <div className="exp-flow-head">
                    <div>
                      <h2 className="serif" id="exp-category-budgets-heading">
                        Monthly budgets
                      </h2>
                      <p className="muted exp-budget-intro">
                        Spending vs target for {formatMonthLabel(month)}.
                      </p>
                    </div>
                  </div>

                  {categoriesLoading && categoriesData === null ? (
                    <Loading label="Loading category budgets…" />
                  ) : categoriesError && categoriesData === null ? (
                    <ErrorBlock
                      message={categoriesError}
                      onRetry={reloadCategories}
                    />
                  ) : (
                    <>
                      <div className="exp-budget-list exp-reports-budget-list">
                        {budgetSummary.rows.map((row) => (
                          <div
                            className={`exp-budget-row${row.overBudget ? ' is-over' : ''}`}
                            key={row.categoryId}
                          >
                            <div className="exp-budget-row-head">
                              <span className="exp-budget-name">{row.name}</span>
                              <span className="exp-budget-amounts fig">
                                {formatInr(row.spentPaise)} of{' '}
                                {formatInr(row.budgetPaise)}
                              </span>
                            </div>
                            <div
                              className="exp-budget-track"
                              role="progressbar"
                              aria-label={`${row.name} budget progress`}
                              aria-valuemin={0}
                              aria-valuemax={100}
                              aria-valuenow={Math.round(row.barWidthPct)}
                              aria-valuetext={`${formatInr(
                                row.spentPaise,
                              )} of ${formatInr(
                                row.budgetPaise,
                              )} spent, ${formatBudgetPercent(
                                row.percentUsed,
                              )} used${
                                row.overBudget
                                  ? `, over by ${formatInr(row.overByPaise)}`
                                  : ''
                              }`}
                            >
                              <div
                                className={`exp-budget-fill${
                                  row.overBudget ? ' is-over' : ''
                                }`}
                                style={{ width: `${row.barWidthPct}%` }}
                              />
                            </div>
                            <div className="exp-budget-meta">
                              <span>{formatBudgetPercent(row.percentUsed)} used</span>
                              <span
                                className={row.overBudget ? 'exp-budget-over' : 'muted'}
                              >
                                {row.overBudget
                                  ? `Over by ${formatInr(row.overByPaise)}`
                                  : `${formatInr(row.remainingPaise)} remaining`}
                              </span>
                            </div>
                          </div>
                        ))}
                      </div>
                      {budgetSummary.unbudgetedPaise > 0 && (
                        <p className="muted exp-budget-note">
                          {formatInr(budgetSummary.unbudgetedPaise)} spent outside
                          budgeted categories
                          {budgetSummary.uncategorizedPaise > 0
                            ? `, including ${formatInr(
                                budgetSummary.uncategorizedPaise,
                              )} uncategorized`
                            : ''}
                          .
                        </p>
                      )}
                      {hiddenExcludedBudgetCount > 0 && (
                        <p className="muted exp-budget-note">
                          Budgets saved on excluded categories are not tracked.
                        </p>
                      )}
                      {(scope.owner || scope.viewId) && (
                        <p className="muted exp-budget-note">
                          Spending follows the selected owner or view. Budgets remain
                          household targets.
                        </p>
                      )}
                    </>
                  )}
                </section>
              )}

              <div className="exp-reports-meta-bar">
                <details className="exp-report-disclosure exp-reports-disclosure">
                  <summary className="exp-report-disclosure-summary">
                    How totals are calculated
                  </summary>
                  <p className="muted exp-report-sources">
                    Spent counts Needs, Wants, and uncategorized expenses. Loan repayments,
                    investments, and insurance come from their respective ledgers. Loan,
                    investment, and excluded categories are left out of Spent. Credit card
                    purchases count when recorded; paying a card bill does not add a second
                    expense.
                  </p>
                </details>
                <div className="exp-reports-links">
                  <Link
                    to="/settings#expense-categories"
                    className="btn-link exp-manage-cats-link"
                  >
                    Manage categories
                  </Link>
                </div>
              </div>
            </>
          ) : null}
        </div>
      )}

      {/* Add / Edit Expense FormSheet */}
      <FormSheet
        open={draft !== null}
        title={draft?.id ? 'Edit expense' : 'Add expense'}
        onClose={closeExpenseSheet}
        onSubmit={saveExpense}
        busy={busy}
        submitLabel={draft?.id ? 'Save changes' : 'Add expense'}
        returnFocusRef={addTriggerRef}
        errorSummary={<FormErrorSummary errors={draftErrors} serverError={actionError} />}
      >
        {draft && (
          <>
            <Field label="Date" htmlFor={EXPENSE_FIELD_IDS.on} error={draftErrors.on}>
              <input
                id={EXPENSE_FIELD_IDS.on}
                className="input"
                type="date"
                value={draft.on}
                onChange={(event) => setDraft({ ...draft, on: event.target.value })}
                required
                {...invalidFieldProps(EXPENSE_FIELD_IDS.on, draftErrors.on)}
              />
            </Field>
            <Field label="Label" htmlFor={EXPENSE_FIELD_IDS.label} error={draftErrors.label}>
              <input
                id={EXPENSE_FIELD_IDS.label}
                className="input"
                type="text"
                maxLength={200}
                placeholder="Groceries, electricity, dinner…"
                value={draft.label}
                onChange={(event) =>
                  setDraft(applyCategorySuggestion(draft, event.target.value))
                }
                onBlur={() =>
                  setDraft((current) =>
                    current ? applyCategorySuggestion(current, current.label) : current,
                  )
                }
                required
                {...invalidFieldProps(EXPENSE_FIELD_IDS.label, draftErrors.label)}
              />
            </Field>
            <Field
              label="Amount (₹)"
              htmlFor={EXPENSE_FIELD_IDS.amount}
              error={draftErrors.amount}
            >
              <input
                id={EXPENSE_FIELD_IDS.amount}
                className="input"
                inputMode="decimal"
                placeholder="0.00"
                value={draft.amount}
                onChange={(event) => setDraft({ ...draft, amount: event.target.value })}
                required
                {...invalidFieldProps(EXPENSE_FIELD_IDS.amount, draftErrors.amount)}
              />
            </Field>
            <Field label="Category" htmlFor="exp-category">
              <ExpenseCategoryPicker
                id="exp-category"
                categories={categories.filter(
                  (cat) => cat.bucket !== 'loan' || String(cat.id) === draft.category_id,
                )}
                knownCategories={categories}
                value={draft.category_id}
                onChange={(categoryId) => {
                  categoryTouchedRef.current = true;
                  setCategoryAutoSelected(false);
                  setDraft({ ...draft, category_id: categoryId });
                }}
                onCategoryCreated={(created) => {
                  categoryTouchedRef.current = true;
                  setCategoryAutoSelected(false);
                  handleCategoryCreated(created);
                }}
                disabled={busy}
              />
              {categoryAutoSelected && draft.category_id && (
                <p className="hint" aria-live="polite">
                  Auto-selected from label
                </p>
              )}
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
                  let nextCardId = '';
                  if (method === 'credit_card') {
                    nextCardId =
                      draft.credit_card_id ||
                      (!draft.id ? resolveActiveDefaultCardId() : '');
                  }
                  pendingDefaultCardRef.current = false;
                  setDefaultCardNotice(null);
                  setDefaultPaymentMethodNotice(null);
                  setDraft({
                    ...draft,
                    payment_method: method,
                    credit_card_id: nextCardId,
                  });
                }}
              >
                {EXPENSE_PAYMENT_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
              <div className="exp-default-card-row">
                {draft.payment_method === defaultPaymentMethod ? (
                  <>
                    <span className="pill neutral exp-default-card-badge">
                      Default payment method
                    </span>
                    <button
                      type="button"
                      className="btn-link exp-default-card-action"
                      onClick={handleClearDefaultPaymentMethod}
                    >
                      Clear default
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    className="btn-link exp-default-card-action"
                    onClick={() => handleSetDefaultPaymentMethod(draft.payment_method)}
                  >
                    Set as default
                  </button>
                )}
                {defaultPaymentMethodNotice && (
                  <span className="hint exp-default-card-notice" role="status">
                    {defaultPaymentMethodNotice}
                  </span>
                )}
              </div>
            </Field>
            {draft.payment_method === 'credit_card' && (() => {
              const selectedCard = draft.credit_card_id
                ? cards.find((card) => String(card.id) === draft.credit_card_id) ?? null
                : null;
              const selectedCardIsActive = selectedCard?.status === 'active';
              const isSelectedDefault =
                selectedCard !== null &&
                selectedCardIsActive &&
                resolvedDefaultCardId === selectedCard.id;
              return (
                <Field label="Credit card (optional)" htmlFor="exp-card">
                  <select
                    id="exp-card"
                    className="input"
                    value={draft.credit_card_id}
                    onChange={(event) => {
                      pendingDefaultCardRef.current = false;
                      setDefaultCardNotice(null);
                      setDraft({ ...draft, credit_card_id: event.target.value });
                    }}
                  >
                    <option value="">No specific card</option>
                    {expenseCreditCardOptions(cards, draft.credit_card_id).map((card) => (
                      <option key={card.id} value={card.id}>
                        {card.name}
                        {card.last4 ? ` · ••${card.last4}` : ''}
                        {card.status !== 'active' ? ' (closed)' : ''}
                      </option>
                    ))}
                  </select>
                  <div className="exp-default-card-row">
                    {selectedCard !== null && selectedCardIsActive && isSelectedDefault && (
                      <>
                        <span className="pill neutral exp-default-card-badge">
                          Default card for new expenses
                        </span>
                        <button
                          type="button"
                          className="btn-link exp-default-card-action"
                          onClick={handleClearDefaultCard}
                        >
                          Clear default
                        </button>
                      </>
                    )}
                    {selectedCard !== null && selectedCardIsActive && !isSelectedDefault && (
                      <button
                        type="button"
                        className="btn-link exp-default-card-action"
                        onClick={() => handleSetDefaultCard(selectedCard)}
                      >
                        Set as default card
                      </button>
                    )}
                    {selectedCard !== null && !selectedCardIsActive && (
                      <span className="hint exp-default-card-hint">
                        Closed cards cannot be set as default.
                      </span>
                    )}
                    {selectedCard === null && resolvedDefaultCardId === null && (
                      <span className="hint exp-default-card-hint">
                        Pick a card and click Set as default, or configure it under Credit cards → All cards.
                      </span>
                    )}
                    {defaultCardNotice && (
                      <span className="hint exp-default-card-notice" role="status">
                        {defaultCardNotice}
                      </span>
                    )}
                  </div>
                </Field>
              );
            })()}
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
        onSubmit={saveIncomeEntry}
        busy={busy}
        submitLabel={incomeEditId !== null ? 'Save changes' : 'Add income entry'}
        cancelLabel="Close"
        returnFocusRef={incomeTriggerRef}
      >
        {actionError && <p className="form-error" role="alert">{actionError}</p>}
        {notice && !actionError && <Notice>{notice}</Notice>}

        <IncomeEntriesList
          monthEntries={monthIncomeEntries}
          legacyRows={monthLegacyIncomeRows}
          totalPaise={monthIncomeTotalPaise}
          split={monthIncomeSplit}
          editingId={incomeEditId}
          busy={busy}
          onEdit={startEditIncomeEntry}
          onDelete={(entry) => void deleteIncomeEntry(entry)}
          onClearLegacy={(row) => void clearIncomeRow(row)}
        />

        <div className="exp-income-form-head">
          <strong>{incomeEditId !== null ? 'Edit income entry' : 'Add income entry'}</strong>
          {incomeEditId !== null && (
            <button
              type="button"
              className="btn-link"
              disabled={busy}
              onClick={resetIncomeForm}
            >
              Cancel edit
            </button>
          )}
        </div>

        <div className="form-grid">
          <Field label="Label" htmlFor="inc-label">
            <input
              id="inc-label"
              className="input"
              placeholder="e.g. Salary, Freelance - Acme"
              value={incomeDraftLabel}
              onChange={(event) => setIncomeDraftLabel(event.target.value)}
              required
            />
          </Field>
          <Field label="Category" htmlFor="inc-category">
            <select
              id="inc-category"
              className="input"
              value={incomeDraftCategory}
              onChange={(event) => setIncomeDraftCategory(event.target.value as IncomeCategory)}
            >
              {INCOME_CATEGORY_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Amount (₹)" htmlFor="inc-amount">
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
          <Field label="Received on (optional)" htmlFor="inc-received-on">
            <input
              id="inc-received-on"
              className="input"
              type="date"
              value={incomeDraftReceivedOn}
              onChange={(event) => setIncomeDraftReceivedOn(event.target.value)}
            />
          </Field>
          <Field label="Note (optional)" htmlFor="inc-note">
            <input
              id="inc-note"
              className="input"
              placeholder="Optional note"
              value={incomeDraftNote}
              onChange={(event) => setIncomeDraftNote(event.target.value)}
            />
          </Field>
        </div>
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

      <Sheet
        open={removeTarget !== null}
        title="Remove this expense?"
        onClose={cancelRemoveExpense}
        busy={busy}
        returnFocusRef={removeTriggerRef}
        initialFocus="heading"
      >
        {removeTarget && (
          <>
            {actionError && <ErrorNote message={actionError} />}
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
                onClick={cancelRemoveExpense}
              >
                Cancel
              </button>
            </div>
          </>
        )}
      </Sheet>
    </div>
  );
}
